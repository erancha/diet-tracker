"""Scheduled jobs: the night's last call, the automatic close of a day left open, the weekly
recap, and the morning notifications — the weekly weigh-in reminder on the treat day and the
debrief of a heavy yesterday.

Two entry points, each deployed as a Lambda function of its own from this one module. The nudge
function's handler is invoked by EventBridge Scheduler with {"job": ...}. A job that messages
users addresses every user in the pool who has not opted out of notifications; the automatic
close messages no one and addresses the whole pool. The jobs that ask the
answering service on a user's behalf — the weekly recap, and the morning debrief for whoever
earned one — only put one SQS message per user on the app-question queue, naming the job; the
app-question function's queued_handler is invoked by that queue with one message and produces
that one user's recap or debrief: the question, the service's answer, the stored chat, the email.
NudgeEnv gathers all AWS-derived inputs once so job logic stays pure and testable."""

import json
import os
import urllib.error
from dataclasses import dataclass

import boto3

from common import (appconfig, chat, chat_context, chat_history, chat_question, day_close,
                    debrief, derive, notify, rules, undelivered, users, water, weekly_recap,
                    weight)
from common.dates import closing_day, days_before, now_iso, today
from common.log import get_logger
from common.store import Store

logger = get_logger(__name__)

REMINDER_SUBJECT = "תזכורת — רישום ארוחות"
REMINDER_TEXT = "עדיין לא רשמת ארוחות היום 🌙"

# What the last call says to a day whose meals are logged: closing it in the tracker is all that
# is left, so the nudge names that rather than repeating the reminder above.
OPEN_DAY_SUBJECT = "תזכורת — היום עדיין פתוח"
OPEN_DAY_TEXT = "רשמת היום ארוחות ולא סגרת את היום 🌙 אפשר לסגור אותו עכשיו ביומן"

# How long a queued job waits for the answering service: just under the 60s the service's API
# Gateway and the Lambda behind it both allow. The recap's follow-up carries the whole recap in
# its question, and composing the reading runs past chat.TIMEOUT_SECONDS. No browser waits on
# these jobs; the budget they spend is the consumer's own timeout, one user per invocation.
APP_QUESTION_TIMEOUT_SECONDS = 55

# How many days the automatic close reads back from the newest closable one. The schedule skips
# the one night a year whose local close bound does not exist, when the clocks move forward, and
# may miss another to an outage; three days cover a missed night with one to spare.
AUTO_CLOSE_DAYS = 3

@dataclass(frozen=True)
class NudgeEnv:
    store: object
    questionnaire: object
    users: list  # already narrowed to the pool members who accept notifications
    telegram: tuple | None  # (bot_token, chat_map) when the Telegram channel is active, else None
    ses: object
    undelivered: object  # table the messages SES refuses are kept in, for the app to show
    chat_history: object  # transcript table the recap and the debrief are stored in, as app chats
    water: object  # table of the water users record, read by the automatic close
    treat_weekday: str  # the week's treat day: the weigh-in's day, outside the clean-day count
    close_until: str  # the small-hours bound until which the last call still addresses yesterday
    debrief: object  # appconfig.DebriefConfig: when a closed day earns the morning debrief
    sender: str
    app_url: str  # the deployed frontend, cited under every user-facing email's body
    rag_url: str  # empty when the deployment configures no answering service
    rag_key: str | None  # None exactly when rag_url is empty
    question_queue: object  # SQS queue the recap and debrief jobs hand one message per user to


def handler(event, context):
    # Each job beside the audience it addresses.
    jobs = {"last_call": (_last_call, _notifiable_pool),
            "weekly": (_weekly, _notifiable_pool),
            "morning_notifications": (_morning_notifications, _notifiable_pool),
            "auto_close": (_auto_close, _whole_pool)}
    job, audience = jobs[event["job"]]
    env = _build_env(audience)
    logger.info("job=%s starting users=%d", event["job"], len(env.users))
    job(env)
    logger.info("job=%s completed", event["job"])


def queued_handler(event, context):
    """One user's recap or debrief, from the message a scheduled job queued for them, which
    names the job and the day it is about.

    The event source mapping hands over one message per invocation, so a slow answer for one
    user is that invocation's alone and a crash dead-letters that one message. The day rides in
    the message, so every user is measured from the same day however late their message is
    answered."""
    jobs = {"recap": _recap, "debrief": _debrief}
    (record,) = event["Records"]
    message = json.loads(record["body"])
    user = users.User(message["sub"], message["email"])
    env = _build_env(lambda store: [user])
    logger.info("%s starting user=%s day=%s", message["job"], user.email, message["day"])
    jobs[message["job"]](env, user, message["day"])
    logger.info("%s completed user=%s", message["job"], user.email)


def _notifiable(store, pool) -> list:
    """The pool members a job may message: everyone who has not opted out.

    The opt-out is account-wide, so narrowing the audience once here is what silences every job
    for a muted user — including the weekly recap, which is otherwise unconditional."""
    return [user for user in pool if not store.get_nudge_state(user.sub)["muted"]]


def _whole_pool(store) -> list:
    return users.list_users(boto3.client("cognito-idp"), os.environ["USER_POOL_ID"])


def _notifiable_pool(store) -> list:
    return _notifiable(store, _whole_pool(store))


def _build_env(audience) -> NudgeEnv:
    """audience: given the store, the users this invocation addresses — the pool a scheduled job
    is paired with in handler, the one user a queued message names for its consumer."""
    ssm = boto3.client("ssm")
    dynamodb = boto3.resource("dynamodb")
    store = Store(os.environ["DAYS_TABLE"], os.environ["MEALS_TABLE"], os.environ["STATE_TABLE"],
                  os.environ["WEIGHTS_TABLE"])
    config = appconfig.load(os.environ["APP_CONFIG_PATH"])
    # Only the recap's follow-up and the debrief ask the answering service; every other job runs
    # whether or not the deployment configures one.
    rag_url = os.environ["RAG_API_URL"]
    return NudgeEnv(
        store=store,
        questionnaire=config.questionnaire,
        treat_weekday=config.treat_day.weekday,
        close_until=config.day_close.close_until,
        debrief=config.morning_notifications.debrief,
        users=audience(store),
        telegram=notify.telegram_config(ssm, os.environ["BOT_TOKEN_PARAM"], os.environ["CHAT_MAP_PARAM"]),
        ses=boto3.client("ses"),
        undelivered=dynamodb.Table(os.environ["UNDELIVERED_TABLE"]),
        chat_history=dynamodb.Table(os.environ["CHAT_HISTORY_TABLE"]),
        water=dynamodb.Table(os.environ["WATER_TABLE"]),
        sender=os.environ["SES_SENDER"],
        app_url=os.environ["APP_URL"],
        rag_url=rag_url,
        rag_key=chat.api_key(ssm, os.environ["RAG_API_KEY_PARAM"])
                if chat.configured(rag_url) else None,
        question_queue=boto3.resource("sqs").Queue(os.environ["APP_QUESTION_QUEUE_URL"]),
    )


def _send(env, user, subject, text) -> bool:
    """Delivers one nudge over the active channels and reports whether delivery happened.

    A delivery failure is logged and absorbed here, at the single choke point every job sends
    through, so one unreachable user — a missing Telegram binding, an SES call that fails —
    cannot starve the rest of the pool.

    SES refusing the message outright is the one failure retrying cannot mend, so the message is
    kept for the recipient to read in the app instead of ending in the logs alone. The body is
    kept as the job wrote it, before send_email closes it with the app's address and the mute
    footnote — in the app, both are already at hand."""
    try:
        if env.telegram is not None:
            bot_token, chat_map = env.telegram
            notify.send_telegram(bot_token, users.chat_id_for(chat_map, user.email), text)
        notify.send_email(env.ses, env.sender, user.email, subject, text, env.app_url)
    except env.ses.exceptions.MessageRejected:
        logger.exception("SES refused the message to %s; keeping it for the app", user.email)
        undelivered.record(env.undelivered, user.sub, subject, text)
        return False
    except Exception:
        logger.exception("delivery to %s failed; continuing with the remaining users", user.email)
        return False
    return True


def _unsubmitted(env, day) -> list:
    """The users whose day holds no closed record — the ones the last call addresses."""
    return [user for user in env.users if not env.store.has_day(user.sub, day)]


def _last_call(env):
    """The tracking reminder, fired by each of the night's schedules. The evening firings ask
    about the running day; the one past midnight still asks about the day just ended, which
    stays open to closing until the configured small-hours bound.

    It nudges every user whose day remains open, and tells one whose meals are already logged
    that the day awaits its closing rather than its meals: everything but the water is recorded,
    and the tracker's close button is what seals it. A day carrying no meals gets the plain
    record-your-meals reminder; a day that stays without meals goes unrecorded."""
    day = closing_day(env.close_until)
    for user in _unsubmitted(env, day):
        if env.store.get_meals(user.sub, day):
            _send(env, user, OPEN_DAY_SUBJECT, OPEN_DAY_TEXT)
        else:
            _send(env, user, REMINDER_SUBJECT, REMINDER_TEXT)


def _auto_close(env):
    """Closes, for every user, each recent day that holds meals and was left open, once that day
    can no longer be closed by hand. Fired at the close bound (day_close.close_until), from which
    the day that just ended takes no more meals, water or closing.

    The record holds what the tracker's close would have been held to at the least: the meal
    log's derived values, and the water answer the recorded water reaches — the lowest answer
    when none was recorded. A day without meals stays unrecorded, whatever water it holds.

    It reads AUTO_CLOSE_DAYS days back from the newest one whose close window has shut, so a day
    whose own night the schedule missed is closed on a following night. One user's
    failure does not cost the users after them their close; the run fails once all are done."""
    newest = days_before(closing_day(env.close_until), 1)
    failed = []
    for user in env.users:
        try:
            for back in range(AUTO_CLOSE_DAYS):
                _close_if_left_open(env, user, days_before(newest, back))
        except Exception:
            logger.exception("automatic close failed for %s; continuing with the remaining users",
                             user.email)
            failed.append(user.email)
    if failed:
        raise RuntimeError(f"automatic close failed for {failed}")


def _close_if_left_open(env, user, day):
    if env.store.has_day(user.sub, day):
        return
    meals = env.store.get_meals(user.sub, day)
    if not meals:
        return
    recorded = water.total_cc(water.entries(env.water, user.sub, day))
    env.store.put_day(user.sub, day, day_close.floors(env.questionnaire, meals, recorded),
                      env.questionnaire.version, now_iso())
    logger.info("closed %s for %s", day, user.email)


def _weekly(env):
    """Queues one recap per user, for queued_handler to answer each in an invocation of its own.

    The message names the user and the night the job ran on: the consumer reads the week itself,
    so the payload stays small, and the night fixes the window however late the message is
    answered."""
    day = today()
    for user in env.users:
        _queue(env, "recap", user, day)


def _queue(env, job, user, day):
    """Hands one user's `job` about `day` to the consumer."""
    env.question_queue.send_message(MessageBody=json.dumps(
        {"job": job, "sub": user.sub, "email": user.email, "day": day}))


def _morning_notifications(env):
    """The morning's messages, fired daily at the configured hour: the weekly weigh-in reminder
    when the day is the treat day, and the debrief of yesterday for whoever closed it far over
    the heavy-day bound — queued, since each debrief waits on the answering service."""
    day = today()
    if rules.falls_on(day, env.treat_weekday):
        _weigh_in(env)
    _queue_debriefs(env, day)


def _queue_debriefs(env, day):
    """Queues a debrief of the day before `day` for each user whose closed record of it qualifies
    (debrief.qualifies). A day without meals has no record to judge and earns none, and a
    deployment without an answering service has no one to ask, so nothing is queued."""
    if not chat.configured(env.rag_url):
        return
    yesterday = days_before(day, 1)
    on_treat_day = rules.falls_on(yesterday, env.treat_weekday)
    for user in env.users:
        closed = env.store.get_days_range(user.sub, yesterday, yesterday)
        if yesterday in closed and debrief.qualifies(env.questionnaire, env.debrief,
                                                    closed[yesterday], on_treat_day):
            _queue(env, "debrief", user, yesterday)


def _debrief(env, user, day):
    """One user's debrief of `day`, the heavy day the morning job queued them for: the app's
    question about it, answered over the user's recent data the way a question typed in the app
    is, stored as a chat of theirs and emailed with its answer.

    The transcript is what makes a rerun safe: a message redriven after a crash finds the day's
    chat already stored and does nothing again. A service that fails to answer costs the whole
    debrief — the question has no findings of the app's own to send alone — and the failure is
    logged; the morning's other messages are unaffected."""
    score = env.store.get_days_range(user.sub, day, day)[day]["carbs"]
    asked = debrief.question(day, score)
    if chat_history.find(env.chat_history, user.sub, asked) is not None:
        logger.info("debrief of %s already stored for %s", day, user.email)
        return
    try:
        answered = chat_question.answer(env.rag_url, env.rag_key, env.store, env.questionnaire,
                                        env.chat_history, user.sub, asked, app=True,
                                        timeout=APP_QUESTION_TIMEOUT_SECONDS)
    except (urllib.error.URLError, TimeoutError):
        logger.warning("debrief of %s failed for %s; nothing sent", day, user.email,
                       exc_info=True)
        return
    _send(env, user, debrief.subject(day), debrief.email_body(asked, answered["answer"]))


def _recap(env, user, day):
    """One user's recap: the seven days ending on their last closed day among the day the job
    ran on and the day before it.

    The schedule fires at midday on the weigh-in day, while that day is normally still open in the
    tracker, so the week reported ends the day before it — the day whose own close window shut that
    morning. A user who has already closed the weighing day by then has it counted in the week it
    ends instead; one still open would be counted as missing however diligent the user was. Each
    user's own days decide, so the week reported is whatever seven days they have most recently had
    the chance to close."""
    week_end = day if env.store.has_day(user.sub, day) else days_before(day, 1)
    week_start = days_before(week_end, 6)
    # The reading is asked over the weeks behind the recap's, so the range read covers them all
    # and the recap's own week is the newest slice of it. What a day cost in flours and sugars is
    # derived from the meals on read, never stored with the day.
    span_start = days_before(week_end, chat_context.RECAP_WEEKS * 7 - 1)
    days = env.store.get_days_range(user.sub, span_start, week_end)
    excluded = derive.excluded_by_day(
        env.questionnaire, env.store.get_meals_range(user.sub, span_start, week_end))
    weights = env.store.get_weights(user.sub)
    context = chat_context.week_context(env.questionnaire, days, excluded, week_end,
                                        env.treat_weekday, weights,
                                        env.store.get_target(user.sub),
                                        weekly_recap.INSIGHTS_BRIEF)
    _send(env, user, f"{weekly_recap.chat_title(week_start, week_end)} — {notify.APP_NAME}",
          _weekly_body(env, user, days, excluded, weights, week_start, week_end, context))


def _weekly_body(env, user, days, excluded, weights, week_start, week_end, context) -> str:
    """The week's findings and its comparison with the week before, and under them the answering
    service's reading of the weeks behind them, `context` being those weeks as the block the
    service reads.

    The findings are stored as a chat of the user's under the recap's title, and the reading is
    asked for as a follow-up on that chat — the same path the user's own follow-up takes, so the
    service is asked in the shape a user asks in and the answered conversation lands in the
    transcript ready to be continued. Retrieval reads the question, which carries the week's
    actual table, so the guidance that comes back is about what this user's weeks did; the brief
    on how to read them opens the context block instead, out of the transcript.

    A week with no closed day has nothing to recap, and is neither stored nor asked about. A week
    whose chat the transcript already holds — a run that crashed after storing it, then redriven —
    is followed up on that chat rather than stored again, so a week never has two."""
    findings = weekly_recap.text(env.questionnaire, week_start, week_end, days, excluded,
                                 env.treat_weekday, weights)
    if not any(week_start <= day <= week_end for day in days):
        return findings
    title = weekly_recap.chat_title(week_start, week_end)
    at = chat_history.find(env.chat_history, user.sub, title)
    if at is None:
        at = chat_history.append(env.chat_history, user.sub, title, findings, [], app=True)
    insights = _insights(env, user, title, findings, at, context)
    if insights is None:
        return findings
    return weekly_recap.text(env.questionnaire, week_start, week_end, days, excluded,
                             env.treat_weekday, weights, insights)


def _insights(env, user, title, findings, at, context) -> str | None:
    """The answering service's reading of the weeks, or None when there is none to be had — a
    deployment configuring no service, or a service that failed to answer.

    A failed call costs only the reading: the findings are the app's own and go out either way,
    and the stored recap stays the chat it was, so the user can ask the same follow-up in the app.
    The wait is spent inside the consumer's own budget, one user per invocation."""
    if not chat.configured(env.rag_url):
        return None
    question = chat_history.follow_up(title, findings, weekly_recap.INSIGHTS_QUESTION)
    try:
        return chat_question.answer(env.rag_url, env.rag_key, env.store, env.questionnaire,
                                    env.chat_history, user.sub, question, at=at, app=True,
                                    timeout=APP_QUESTION_TIMEOUT_SECONDS, context=context)["answer"]
    except (urllib.error.URLError, TimeoutError):
        logger.warning("weekly insights failed for %s; sending the findings alone", user.email,
                       exc_info=True)
        return None


def _weigh_in(env):
    """Weekly weigh-in reminder, sent by the morning job on the treat day — the weigh-in's day, and
    weighing on it is the thing being asked for. A weighing on any other day is the drift the
    weekly rhythm loses itself to, so only the day's own weighing excuses the reminder."""
    day = today()
    for user in env.users:
        if env.store.get_weights_range(user.sub, day, day):
            continue
        _send(env, user, weight.REMINDER_SUBJECT, weight.REMINDER_TEXT)
