import dataclasses
import json
import logging
import urllib.error

import boto3
import pytest

from conftest import APP_CONFIG, meal, signed_up, user_pool

from common import appconfig, chat_history, day_close, debrief, notify, rules, undelivered, water
from common.dates import days_before, today
from common.store import Store
from common.users import User
from handlers import nudge

VIOLATING = {"drinking": 3, "vegetables": 2, "fat": 2, "eating_window": 13, "meals": 3, "carbs": 3}
CLEAN = {"drinking": 3, "vegetables": 2, "fat": 2, "eating_window": 10, "meals": 3, "carbs": 3}

INSIGHTS = "לשבוע הבא: להקדים את הארוחה האחרונה בשעה."
SOURCES = [{"fileName": "week.pdf", "score": 0.51}]


@pytest.fixture
def answering(monkeypatch):
    """The answering service, stubbed for every job in this module: records what it was asked and
    replies with a fixed reading of the week, so no test reaches the real one."""
    asked = []

    def ask(api_url, key, question, context=None, timeout=None):
        asked.append({"question": question, "context": context, "timeout": timeout})
        return {"answer": INSIGHTS, "sources": SOURCES}

    monkeypatch.setattr(nudge.chat, "ask", ask)
    return asked


@pytest.fixture
def env(monkeypatch, ddb, answering):
    sent = []
    monkeypatch.setattr(nudge.notify, "send_telegram", lambda token, chat, text: sent.append(("tg", chat, text)))
    monkeypatch.setattr(nudge.notify, "send_email",
                        lambda ses, sender, to, subject, body, app_url: sent.append(("mail", to, body)))
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    monkeypatch.setenv("DAYS_TABLE", "days")
    monkeypatch.setenv("MEALS_TABLE", "meals")
    monkeypatch.setenv("STATE_TABLE", "state")
    monkeypatch.setenv("WEIGHTS_TABLE", "weights")
    # The hour the last call is scheduled at: it asks about the running day unless a test moves
    # the clock past midnight.
    monkeypatch.setattr("common.dates.clock_time", lambda: "21:30")
    e = nudge.NudgeEnv(
        store=Store("days", "meals", "state", "weights"),
        questionnaire=appconfig.load(APP_CONFIG).questionnaire,
        treat_weekday=appconfig.load(APP_CONFIG).treat_day.weekday,
        close_until=appconfig.load(APP_CONFIG).day_close.close_until,
        debrief=appconfig.load(APP_CONFIG).morning_notifications.debrief,
        users=[User("u1", "a@gmail.com"), User("u2", "b@gmail.com")],
        telegram=("TOKEN", {"a@gmail.com": "111", "b@gmail.com": "222"}),
        # A real (mocked) SES client, not a stub: _send classifies a refusal by the client's own
        # MessageRejected exception class, so the tests must raise the genuine one.
        ses=boto3.client("ses", region_name="eu-central-1"),
        undelivered=ddb.Table("undelivered"),
        chat_history=ddb.Table("chat_history"),
        water=ddb.Table("water"),
        sender="me@x.com", app_url="https://app.example",
        rag_url="https://rag.example", rag_key="the-key",
        question_queue=boto3.resource("sqs", region_name="eu-central-1").create_queue(
            QueueName="app-question"),
    )
    return e, sent


def _consume(e):
    """Answers every queued message the way the consumer does, one user at a time, dispatching
    on the job the message names."""
    jobs = {"recap": nudge._recap, "debrief": nudge._debrief}
    for message in e.question_queue.receive_messages(MaxNumberOfMessages=10):
        body = json.loads(message.body)
        jobs[body["job"]](e, User(body["sub"], body["email"]), body["day"])


def _run_weekly(e):
    """The weekly job end to end: the scheduler's half queues one message per user, then each
    message is answered the way the consumer answers it."""
    nudge._weekly(e)
    _consume(e)


def _queued(e) -> list:
    messages = e.question_queue.receive_messages(MaxNumberOfMessages=10)
    return sorted((json.loads(m.body) for m in messages), key=lambda body: body["sub"])


# Fixed days for the morning job, whose behavior turns on the weekday: the repo config's treat day
# is Friday, so 2026-09-25 is a treat day, 2026-09-26 the day after it and 2026-09-28 a Monday.
TREAT_DAY, AFTER_TREAT_DAY, MONDAY = "2026-09-25", "2026-09-26", "2026-09-28"


def _morning_on(e, monkeypatch, day):
    """Runs the morning job as if `day` were today."""
    monkeypatch.setattr(nudge, "today", lambda: day)
    nudge._morning_notifications(e)


def test_handler_logs_job_start_and_completion(env, monkeypatch, caplog):
    e, sent = env
    monkeypatch.setattr(nudge, "_build_env", lambda audience: e)
    with caplog.at_level(logging.INFO):
        nudge.handler({"job": "last_call"}, None)
    assert "job=last_call" in caplog.text
    assert "users=2" in caplog.text
    assert "completed" in caplog.text


def test_last_call_targets_only_users_missing_today(env):
    e, sent = env
    e.store.put_day("u1", today(), CLEAN, 1, "t")
    nudge._last_call(e)
    assert [(kind, target) for kind, target, _ in sent] == [("tg", "222"), ("mail", "b@gmail.com")]


def test_last_call_past_midnight_asks_about_the_day_that_just_ended(env, monkeypatch):
    e, sent = env
    monkeypatch.setattr("common.dates.clock_time", lambda: "00:30")
    e.store.put_day("u1", days_before(today(), 1), CLEAN, 1, "t")
    nudge._last_call(e)
    assert [(kind, target) for kind, target, _ in sent] == [("tg", "222"), ("mail", "b@gmail.com")]


def test_last_call_sends_only_email_when_telegram_disabled(env):
    e, sent = env
    e = dataclasses.replace(e, telegram=None)
    nudge._last_call(e)
    assert [kind for kind, _, _ in sent] == ["mail", "mail"]


def test_weekly_queues_one_recap_per_user_and_sends_nothing_itself(env):
    # The scheduler's invocation returns in seconds whatever the pool size: each user's recap is
    # produced by its own invocation, off the queue, so one slow reading delays no one else.
    e, sent = env
    nudge._weekly(e)
    assert _queued(e) == [{"job": "recap", "sub": "u1", "email": "a@gmail.com", "day": today()},
                          {"job": "recap", "sub": "u2", "email": "b@gmail.com", "day": today()}]
    assert sent == []


def test_the_consumer_answers_the_one_user_its_message_names(env, monkeypatch):
    e, sent = env
    monkeypatch.setattr(nudge, "_build_env",
                        lambda audience: dataclasses.replace(e, users=audience(e.store)))
    e.store.put_day("u2", days_before(today(), 1), CLEAN, 1, "t")
    nudge.queued_handler({"Records": [{"body": json.dumps(
        {"job": "recap", "sub": "u2", "email": "b@gmail.com", "day": today()})}]}, None)
    assert [target for _, target, _ in sent] == ["222", "b@gmail.com"]
    assert "נסגרו 1 מתוך 7 ימים." in sent[1][2]


def test_the_consumer_takes_exactly_one_message_per_invocation(env, monkeypatch):
    # The event source mapping is configured to hand over one message at a time; a batch would
    # make one user's crash requeue the others, so the consumer refuses to guess at one.
    e, _ = env
    monkeypatch.setattr(nudge, "_build_env", lambda audience: e)
    record = {"body": json.dumps({"job": "recap", "sub": "u1", "email": "a@gmail.com",
                                  "day": today()})}
    with pytest.raises(ValueError):
        nudge.queued_handler({"Records": [record, record]}, None)


def test_a_rerun_follows_up_on_the_chat_a_crashed_run_left_behind(env):
    # A consumer that crashed after storing the findings leaves them in the transcript. The rerun
    # finds that chat and answers it instead of storing a second one, so the week keeps its one
    # chat and the redrive of a dead-lettered message is safe.
    e, sent = env
    e.store.put_day("u1", days_before(today(), 1), CLEAN, 1, "t")
    title = nudge.weekly_recap.chat_title(days_before(today(), 7), days_before(today(), 1))
    chat_history.append(e.chat_history, "u1", title, "ממצאי הריצה שקרסה", [], app=True)
    nudge._recap(e, User("u1", "a@gmail.com"), today())
    (stored,) = chat_history.turns(e.chat_history, "u1")
    assert stored["question"].startswith(f"{chat_history.ORIGINAL_QUESTION_LABEL} {title}")
    assert stored["answer"] == INSIGHTS
    assert [target for _, target, _ in sent] == ["111", "a@gmail.com"]


def test_running_the_recap_twice_leaves_the_weeks_one_chat(env):
    e, _ = env
    e.store.put_day("u1", days_before(today(), 1), CLEAN, 1, "t")
    _run_weekly(e)
    _run_weekly(e)
    assert len(chat_history.turns(e.chat_history, "u1")) == 1


def test_weekly_sends_the_recap_to_every_user(env):
    e, sent = env
    e.store.put_day("u1", days_before(today(), 1), CLEAN, 1, "t")
    _run_weekly(e)
    targets = [target for _, target, _ in sent]
    assert targets == ["111", "a@gmail.com", "222", "b@gmail.com"]
    assert any("נסגרו 1 מתוך 7 ימים." in text for _, _, text in sent)
    assert any("לא נסגרו ימים השבוע." in text for _, _, text in sent)


def test_weekly_ends_the_week_yesterday_while_the_day_it_runs_in_is_open(env):
    # Counting a day still open in the tracker would report six closed days out of seven however
    # diligent the user was, so the window stops the day before it.
    e, sent = env
    for offset in range(1, 8):
        e.store.put_day("u1", days_before(today(), offset), CLEAN, 1, "t")
    _run_weekly(e)
    body = next(text for _, target, text in sent if target == "a@gmail.com")
    assert "נסגרו 7 מתוך 7 ימים." in body
    stored = chat_history.turns(e.chat_history, "u1")
    title = nudge.weekly_recap.chat_title(days_before(today(), 7), days_before(today(), 1))
    assert title in stored[0]["question"]


def test_weekly_ends_the_week_today_once_the_user_has_closed_it(env):
    # A day already closed when the job runs belongs to the week it ends: the window takes it and
    # lets the day a week back go, so the week is still seven days.
    e, sent = env
    for offset in range(0, 8):
        e.store.put_day("u1", days_before(today(), offset), VIOLATING if offset in (0, 7) else CLEAN,
                        1, "t")
    _run_weekly(e)
    body = next(text for _, target, text in sent if target == "a@gmail.com")
    assert "נסגרו 7 מתוך 7 ימים." in body
    # Today's breach is this week's; the one seven days back now counts as last week's.
    assert notify.table_row(["↔️", "חריגות חלון אכילה (שעות)", "1", "1"]) in body
    stored = chat_history.turns(e.chat_history, "u1")
    assert nudge.weekly_recap.chat_title(days_before(today(), 6), today()) in stored[0]["question"]


def test_each_user_gets_the_window_their_own_days_decide(env):
    e, sent = env
    e.store.put_day("u1", today(), CLEAN, 1, "t")
    e.store.put_day("u2", days_before(today(), 1), CLEAN, 1, "t")
    _run_weekly(e)
    titles = {sub: chat_history.turns(e.chat_history, sub)[0]["question"] for sub in ("u1", "u2")}
    assert nudge.weekly_recap.chat_title(days_before(today(), 6), today()) in titles["u1"]
    assert nudge.weekly_recap.chat_title(days_before(today(), 7),
                                         days_before(today(), 1)) in titles["u2"]


def test_weekly_stores_the_answered_follow_up_as_the_weeks_one_chat(env):
    e, _ = env
    e.store.put_day("u1", days_before(today(), 1), CLEAN, 1, "t")
    _run_weekly(e)
    stored = chat_history.turns(e.chat_history, "u1")
    # The follow-up replaces the recap it extends, so the week leaves one chat behind, holding the
    # conversation: the recap under the title that names its week, and the reading as the answer.
    title = nudge.weekly_recap.chat_title(days_before(today(), 7), days_before(today(), 1))
    assert len(stored) == 1
    assert stored[0]["question"].startswith(f"{chat_history.ORIGINAL_QUESTION_LABEL} {title}")
    assert stored[0]["question"].endswith(
        f"{chat_history.FOLLOW_UP_LABEL} {nudge.weekly_recap.INSIGHTS_QUESTION}")
    assert stored[0]["answer"] == INSIGHTS
    assert stored[0]["sources"] == SOURCES
    # The app asked it, not the user — a follow-up keeps the mark of the chat it extends.
    assert stored[0]["app"] is True


def test_weekly_asks_the_service_the_follow_up_a_user_would_have_asked(env, answering):
    e, _ = env
    for offset in range(1, 8):
        e.store.put_day("u1", days_before(today(), offset), VIOLATING, 1, "t")
    e.store.put_day("u1", days_before(today(), 9), CLEAN, 1, "t")
    e.store.put_day("u1", days_before(today(), 20), CLEAN, 1, "t")
    _run_weekly(e)
    # One question per user with a week to recap; u2 closed no day, so nothing is asked for it.
    assert len(answering) == 1
    question = answering[0]["question"]
    # Retrieval reads the question alone, so the week's findings have to ride inside it.
    assert "חלון אכילה" in question
    # Last week closed a day and crossed nothing, so the row reads 7 against 0 and worse.
    assert notify.table_row(["🔴", "חריגות חלון אכילה (שעות)", "7", "0"]) in question
    assert question.endswith(f"{chat_history.FOLLOW_UP_LABEL} "
                             f"{nudge.weekly_recap.INSIGHTS_QUESTION}")
    # How to answer rides beside the data rather than in the stored question.
    assert nudge.weekly_recap.INSIGHTS_BRIEF not in question
    assert answering[0]["context"].startswith(nudge.weekly_recap.INSIGHTS_BRIEF)
    # The week and the one before it ride beside the question, in place of the recent-data block
    # a question typed in the app carries: a day three weeks back is out of view, and so are
    # today's meals.
    context = json.loads(answering[0]["context"].partition("(JSON):\n")[2])
    assert [week["ימים שנסגרו"] for week in context["שבועות"]] == [7, 1]
    assert "היום" not in context
    # Composing the reading outruns the client's default wait, so the job spends its own.
    assert answering[0]["timeout"] == nudge.APP_QUESTION_TIMEOUT_SECONDS


def test_the_weekly_email_compares_the_week_with_the_one_before(env):
    e, sent = env
    for back in (1, 2, 8, 9, 10):
        e.store.put_day("u1", days_before(today(), back), VIOLATING if back > 7 else CLEAN, 1, "t")
    _run_weekly(e)
    body = next(text for _, target, text in sent if target == "a@gmail.com")
    assert body.split("\n")[1] == notify.table_row(["", "", "השבוע", "שבוע שעבר"])
    assert notify.table_row(["✅", "חריגות חלון אכילה (שעות)", "0", "3"]) in body


def test_the_weekly_email_carries_the_reading_under_the_findings(env):
    e, sent = env
    e.store.put_day("u1", days_before(today(), 1), CLEAN, 1, "t")
    _run_weekly(e)
    body = next(text for _, target, text in sent if target == "a@gmail.com")
    assert "נסגרו 1 מתוך 7 ימים." in body
    # The trends pointer stays last: notify.send_email hangs the app's address off it.
    assert body.index(INSIGHTS) < body.index("הגרפים והטבלה")


def test_a_deployment_without_an_answering_service_sends_the_findings_alone(env, answering):
    e, sent = env
    e = dataclasses.replace(e, rag_url="", rag_key=None)
    e.store.put_day("u1", days_before(today(), 1), CLEAN, 1, "t")
    _run_weekly(e)
    assert answering == []
    body = next(text for _, target, text in sent if target == "a@gmail.com")
    assert INSIGHTS not in body
    # The recap still lands in the transcript, where the user can ask the follow-up themselves.
    stored = chat_history.turns(e.chat_history, "u1")
    assert [turn["question"] for turn in stored] == [
        nudge.weekly_recap.chat_title(days_before(today(), 7), days_before(today(), 1))]


def test_an_unreachable_service_costs_only_the_reading(env, monkeypatch, caplog):
    """The findings are the app's own arithmetic and go out either way; the recap stays in the
    transcript as the chat it was, so the user can still ask the follow-up in the app."""
    e, sent = env

    def unreachable(api_url, key, question, context=None, timeout=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(nudge.chat, "ask", unreachable)
    e.store.put_day("u1", days_before(today(), 1), CLEAN, 1, "t")
    with caplog.at_level(logging.WARNING):
        _run_weekly(e)

    body = next(text for _, target, text in sent if target == "a@gmail.com")
    assert "נסגרו 1 מתוך 7 ימים." in body
    assert INSIGHTS not in body
    assert "a@gmail.com" in caplog.text
    stored = chat_history.turns(e.chat_history, "u1")
    assert [turn["answer"] for turn in stored] == [body]


def test_weigh_in_targets_only_users_who_have_not_weighed_on_the_day(env):
    e, sent = env
    e.store.put_weight("u1", today(), 77.4, "07:20")
    nudge._weigh_in(e)
    assert [(kind, target) for kind, target, _ in sent] == [("tg", "222"), ("mail", "b@gmail.com")]
    assert sent[0][2] == nudge.weight.REMINDER_TEXT


def test_a_weighing_earlier_in_the_week_no_longer_excuses_the_reminder(env):
    """The job runs on the weigh-in weekday, so weighing on some other day is the drift the
    reminder exists to pull back — it silences nothing."""
    e, sent = env
    e.store.put_weight("u1", days_before(today(), 1), 77.4, "07:30")
    e.store.put_weight("u2", days_before(today(), 6), 90, "21:00")
    nudge._weigh_in(e)
    assert [target for _, target, _ in sent] == ["111", "a@gmail.com", "222", "b@gmail.com"]


def test_the_morning_job_is_dispatchable_by_name(env, monkeypatch):
    e, sent = env
    monkeypatch.setattr(nudge, "_build_env", lambda audience: e)
    monkeypatch.setattr(nudge, "today", lambda: TREAT_DAY)
    nudge.handler({"job": "morning_notifications"}, None)
    assert len(sent) == 4


def test_the_morning_sends_the_weigh_in_reminder_on_the_treat_day_alone(env, monkeypatch):
    # One daily job carries both morning messages, so the weekly one has to read the weekday
    # itself: the reminder goes out on the treat day, the weigh-in's day, and on no other.
    e, sent = env
    _morning_on(e, monkeypatch, MONDAY)
    assert sent == []
    _morning_on(e, monkeypatch, TREAT_DAY)
    assert [text for _, _, text in sent] == [nudge.weight.REMINDER_TEXT] * 4


def test_the_morning_queues_a_debrief_for_a_yesterday_at_the_factor_of_the_heavy_bound(env,
                                                                                       monkeypatch):
    # The heavy-day bound is 12 and the factor 1.5, so a yesterday closed at 18 earns the debrief
    # and one closed just under it does not. The debrief waits on the answering service, so it is
    # queued for the consumer rather than produced here, and the message names the heavy day.
    e, sent = env
    yesterday = days_before(MONDAY, 1)
    e.store.put_day("u1", yesterday, {**CLEAN, "carbs": 18}, 1, "t")
    e.store.put_day("u2", yesterday, {**CLEAN, "carbs": 17.9}, 1, "t")
    _morning_on(e, monkeypatch, MONDAY)
    assert _queued(e) == [{"job": "debrief", "sub": "u1", "email": "a@gmail.com",
                           "day": yesterday}]
    assert sent == []


def test_a_treat_day_yesterday_earns_the_debrief_only_at_its_own_factor(env, monkeypatch):
    # The treat meal is expected to cost, so the treat day's factor is 2: a Friday closed at 23 is
    # not debriefed on Saturday morning, one closed at 24 is.
    e, _ = env
    e.store.put_day("u1", TREAT_DAY, {**CLEAN, "carbs": 23}, 1, "t")
    e.store.put_day("u2", TREAT_DAY, {**CLEAN, "carbs": 24}, 1, "t")
    _morning_on(e, monkeypatch, AFTER_TREAT_DAY)
    assert [body["sub"] for body in _queued(e)] == ["u2"]


def test_an_unclosed_yesterday_earns_no_debrief(env, monkeypatch):
    # The debrief judges the closed record alone: meals left in an open day are never scored into
    # one by this job.
    e, _ = env
    record_meal(e.store, "u1", days_before(MONDAY, 1))
    _morning_on(e, monkeypatch, MONDAY)
    assert _queued(e) == []


def test_a_deployment_without_an_answering_service_queues_no_debrief(env, monkeypatch):
    e, _ = env
    e = dataclasses.replace(e, rag_url="", rag_key=None)
    e.store.put_day("u1", days_before(MONDAY, 1), {**CLEAN, "carbs": 30}, 1, "t")
    _morning_on(e, monkeypatch, MONDAY)
    assert _queued(e) == []


def test_the_debrief_asks_over_the_users_recent_data_and_stores_the_answer_as_an_app_chat(
        env, answering):
    e, sent = env
    yesterday = days_before(today(), 1)
    e.store.put_day("u1", yesterday, {**CLEAN, "carbs": 22.5}, 1, "t")
    record_meal(e.store, "u1", yesterday, "23:55:00")
    nudge._debrief(e, User("u1", "a@gmail.com"), yesterday)

    (ask,) = answering
    asked = debrief.question(yesterday, 22.5)
    assert ask["question"] == asked
    # The question names the day and its score, so the stored chat stands on its own, and asks
    # the way a user asks about a fall, since retrieval reads the question alone.
    assert f"{debrief.day_label(yesterday)} נסגר בציון 22.5" in asked
    assert "למה נפלתי" in asked
    # The fields the night-fall page reads the cause from ride in the question, so retrieval
    # matches that page rather than the guide's eating-window section.
    for field in ("שעת הארוחה הראשונה", "ירקות", "מנות השומן", "דרגה גבוהה"):
        assert field in asked
    assert asked.endswith("ומה הצעד האחד ליום שאחריו?")
    # The heavy day rides as yesterday in the asker's own recent-data block.
    context = json.loads(ask["context"].partition("(JSON):\n")[2])
    assert [meal["שעת הארוחה"] for meal in context["אתמול"]["ארוחות"]] == ["23:55"]
    assert ask["timeout"] == nudge.APP_QUESTION_TIMEOUT_SECONDS

    (stored,) = chat_history.turns(e.chat_history, "u1")
    assert (stored["question"], stored["answer"], stored["app"]) == (asked, INSIGHTS, True)
    assert stored["sources"] == SOURCES
    # The email carries the question and the answer, the same two the chat holds.
    assert [(kind, target) for kind, target, _ in sent] == [("tg", "111"), ("mail", "a@gmail.com")]
    assert sent[1][2] == f"{asked}\n{INSIGHTS}"


def test_a_redriven_debrief_finds_its_chat_and_sends_nothing_again(env, answering):
    e, sent = env
    yesterday = days_before(today(), 1)
    e.store.put_day("u1", yesterday, {**CLEAN, "carbs": 22.5}, 1, "t")
    nudge._debrief(e, User("u1", "a@gmail.com"), yesterday)
    nudge._debrief(e, User("u1", "a@gmail.com"), yesterday)
    assert len(answering) == 1
    assert len(chat_history.turns(e.chat_history, "u1")) == 1
    assert len(sent) == 2


def test_an_unreachable_service_costs_the_whole_debrief(env, monkeypatch, caplog):
    # Unlike the recap, the debrief has no findings of the app's own to send alone: without an
    # answer there is nothing to store or mail, and the failure is logged against the user.
    e, sent = env

    def unreachable(api_url, key, question, context=None, timeout=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(nudge.chat, "ask", unreachable)
    yesterday = days_before(today(), 1)
    e.store.put_day("u1", yesterday, {**CLEAN, "carbs": 22.5}, 1, "t")
    with caplog.at_level(logging.WARNING):
        nudge._debrief(e, User("u1", "a@gmail.com"), yesterday)
    assert sent == []
    assert chat_history.turns(e.chat_history, "u1") == []
    assert "a@gmail.com" in caplog.text


def test_the_consumer_dispatches_a_queued_debrief(env, monkeypatch):
    e, sent = env
    monkeypatch.setattr(nudge, "_build_env",
                        lambda audience: dataclasses.replace(e, users=audience(e.store)))
    yesterday = days_before(today(), 1)
    e.store.put_day("u2", yesterday, {**CLEAN, "carbs": 20}, 1, "t")
    nudge.queued_handler({"Records": [{"body": json.dumps(
        {"job": "debrief", "sub": "u2", "email": "b@gmail.com", "day": yesterday})}]}, None)
    assert [target for _, target, _ in sent] == ["222", "b@gmail.com"]
    assert sent[1][2].startswith(debrief.TITLE)


def record_meal(store, sub, day, at_time="09:10:00"):
    store.add_meal(sub, day, {"at": f"{day}T{at_time}+03:00", "carbs_choice": "carb_grade_3",
                             "vegetables": True, "fruit": False, "fat_servings": 0,
                             "additions": [], "portion": None, "second_source": None})


def test_last_call_tells_a_user_who_recorded_meals_that_the_day_is_still_open(env):
    e, sent = env
    record_meal(e.store, "u1", today())
    e.store.put_day("u2", today(), CLEAN, 1, "t")
    nudge._last_call(e)
    assert [(target, text) for _, target, text in sent] == [
        ("111", nudge.OPEN_DAY_TEXT), ("a@gmail.com", nudge.OPEN_DAY_TEXT)]


def test_last_call_keeps_the_plain_fill_reminder_for_a_day_with_nothing_recorded(env):
    e, sent = env
    e.store.put_day("u2", today(), CLEAN, 1, "t")
    nudge._last_call(e)
    assert [text for _, _, text in sent] == [nudge.REMINDER_TEXT, nudge.REMINDER_TEXT]


def test_last_call_leaves_a_submitted_day_alone(env):
    e, sent = env
    record_meal(e.store, "u1", today())
    e.store.put_day("u1", today(), CLEAN, 1, "t")
    e.store.put_day("u2", today(), CLEAN, 1, "t")
    nudge._last_call(e)
    assert sent == []


def test_the_last_call_job_is_dispatchable_by_name(env, monkeypatch):
    e, sent = env
    monkeypatch.setattr(nudge, "_build_env", lambda audience: e)
    e.store.put_day("u2", today(), CLEAN, 1, "t")
    nudge.handler({"job": "last_call"}, None)
    assert [target for _, target, _ in sent] == ["111", "a@gmail.com"]


def _message_rejected(ses):
    """The error SES raises when it refuses a send outright — what an address the sending account
    may not write to earns while the account sits in the sandbox."""
    return ses.exceptions.MessageRejected(
        {"Error": {"Code": "MessageRejected", "Message": "Email address is not verified"}},
        "SendEmail")


def test_a_failing_address_does_not_starve_the_rest_of_the_pool(env, monkeypatch, caplog):
    e, sent = env

    def rejecting_send(ses, sender, to, subject, body, app_url):
        if to == "a@gmail.com":
            raise RuntimeError("connection reset")
        sent.append(("mail", to, body))

    monkeypatch.setattr(nudge.notify, "send_email", rejecting_send)
    with caplog.at_level(logging.ERROR):
        nudge._last_call(e)
    assert [target for kind, target, _ in sent if kind == "mail"] == ["b@gmail.com"]
    assert "a@gmail.com" in caplog.text


def test_a_refused_message_is_kept_for_its_recipient_to_read_in_the_app(env, monkeypatch):
    e, sent = env

    def rejecting_send(ses, sender, to, subject, body, app_url):
        if to == "a@gmail.com":
            raise _message_rejected(ses)
        sent.append(("mail", to, body))

    monkeypatch.setattr(nudge.notify, "send_email", rejecting_send)
    nudge._last_call(e)

    kept = undelivered.messages(e.undelivered, "u1")
    assert [(m["subject"], m["body"]) for m in kept] == [
        (nudge.REMINDER_SUBJECT, nudge.REMINDER_TEXT)]
    # The refusal is one recipient's; the rest of the pool is delivered to as usual and keeps
    # nothing.
    assert [target for kind, target, _ in sent if kind == "mail"] == ["b@gmail.com"]
    assert undelivered.messages(e.undelivered, "u2") == []


def test_a_transient_failure_keeps_no_message(env, monkeypatch):
    """Only SES refusing the message outright is worth surfacing: a failure the next run may well
    get through is left to the logs, so the bell does not fill with messages that did arrive."""
    e, _ = env

    def failing_send(ses, sender, to, subject, body, app_url):
        raise RuntimeError("connection reset")

    monkeypatch.setattr(nudge.notify, "send_email", failing_send)
    nudge._last_call(e)
    assert undelivered.messages(e.undelivered, "u1") == []


def test_muted_users_are_dropped_from_every_jobs_audience(env):
    e, _ = env
    e.store.set_muted("u1", True)
    assert nudge._notifiable(e.store, e.users) == [User("u2", "b@gmail.com")]


def test_weekly_counts_the_clean_days_off_the_treat_day(env):
    e, sent = env
    for back in (1, 2, 3):
        e.store.put_day("u1", days_before(today(), back), CLEAN, 1, "t")
    # Grade 6 is flour and sugar, which the program's six non-treat days leave out; grade 2 is not.
    # Whichever weekday the test runs on, the flour lands on a day that is not the treat day.
    flour_day, plain_day = [day for day in (days_before(today(), back) for back in (1, 2, 3))
                            if not rules.falls_on(day, e.treat_weekday)][:2]
    e.store.add_meal("u1", flour_day, meal(f"{flour_day}T12:00:00+03:00", "carb_grade_6"))
    e.store.add_meal("u1", plain_day, meal(f"{plain_day}T12:00:00+03:00", "carb_grade_2"))

    _run_weekly(e)

    body = next(text for _, target, text in sent if target == "a@gmail.com")
    off_treat = sum(1 for back in (1, 2, 3)
                    if not rules.falls_on(days_before(today(), back), e.treat_weekday))
    assert notify.table_row(["", "ימים נקיים מקמחים וסוכרים", str(off_treat - 1), "–"]) in body


def test_a_week_inside_every_bound_names_no_finding(env):
    e, sent = env
    e.store.put_day("u1", days_before(today(), 1), CLEAN, 1, "t")

    _run_weekly(e)

    body = next(text for _, target, text in sent if target == "a@gmail.com")
    title = nudge.weekly_recap.chat_title(days_before(today(), 7), days_before(today(), 1))
    assert body.startswith(f"{title} — נסגרו 1 מתוך 7 ימים.")
    assert "חריגות" not in body


def test_an_empty_week_stores_no_chat(env):
    e, sent = env

    _run_weekly(e)

    assert chat_history.turns(e.chat_history, "u1") == []


# The automatic close runs at the close bound of the day after the one it closes.
CLOSED_DAY, CLOSE_RUNS_ON = "2026-11-27", "2026-11-28"
DAY_MEALS = [meal(f"{CLOSED_DAY}T09:00:00+02:00", "carb_grade_3", vegetables=True),
             meal(f"{CLOSED_DAY}T19:00:00+02:00", "carb_grade_2")]


def _at(monkeypatch, clock, day=CLOSE_RUNS_ON):
    monkeypatch.setattr("common.dates.today", lambda: day)
    monkeypatch.setattr("common.dates.clock_time", lambda: clock)


def _auto_close(e, monkeypatch, clock="02:00"):
    _at(monkeypatch, clock)
    nudge._auto_close(e)


def _record(e, sub, day=CLOSED_DAY):
    return e.store.get_days_range(sub, day, day)


def test_auto_close_stores_the_day_from_its_meals_and_water(env, monkeypatch):
    e, sent = env
    for recorded in DAY_MEALS:
        e.store.add_meal("u1", CLOSED_DAY, recorded)
    for at in ("08:00", "11:00", "14:00", "17:00", "20:00"):
        water.add(e.water, "u1", CLOSED_DAY, 500, f"{CLOSED_DAY}T{at}:00+02:00")
    water.add(e.water, "u1", CLOSED_DAY, 330, f"{CLOSED_DAY}T21:00:00+02:00")
    _auto_close(e, monkeypatch)
    answers = _record(e, "u1")[CLOSED_DAY]
    assert answers == day_close.floors(e.questionnaire, DAY_MEALS, 2830)
    assert answers["drinking"] == 3 and answers["meals"] == 2
    item = e.store._days.get_item(Key={"pk": "u1", "sk": CLOSED_DAY})["Item"]
    assert item["questionnaire_version"] == e.questionnaire.version


def test_auto_close_with_no_water_stores_under_two_and_a_half_litres(env, monkeypatch):
    e, sent = env
    e.store.add_meal("u1", CLOSED_DAY, DAY_MEALS[0])
    _auto_close(e, monkeypatch)
    assert _record(e, "u1")[CLOSED_DAY]["drinking"] == 2.0


def test_auto_close_includes_a_meal_timed_past_midnight(env, monkeypatch):
    e, sent = env
    e.store.add_meal("u1", CLOSED_DAY, DAY_MEALS[1])
    e.store.add_meal("u1", CLOSED_DAY, meal(f"{CLOSE_RUNS_ON}T00:30:00+02:00", "carb_grade_2"))
    _auto_close(e, monkeypatch)
    answers = _record(e, "u1")[CLOSED_DAY]
    assert answers["meals"] == 2 and answers["eating_window"] > 0
    assert _record(e, "u1", CLOSE_RUNS_ON) == {}


def test_auto_close_leaves_a_day_closed_by_hand_as_it_was(env, monkeypatch):
    e, sent = env
    e.store.add_meal("u1", CLOSED_DAY, DAY_MEALS[0])
    water.add(e.water, "u1", CLOSED_DAY, 500, f"{CLOSED_DAY}T08:00:00+02:00")
    by_hand = {**CLEAN, "drinking": 4}
    e.store.put_day("u1", CLOSED_DAY, by_hand, 1, "by-hand")
    _auto_close(e, monkeypatch)
    assert _record(e, "u1")[CLOSED_DAY] == by_hand
    item = e.store._days.get_item(Key={"pk": "u1", "sk": CLOSED_DAY})["Item"]
    assert item["submitted_at"] == "by-hand"


def test_auto_close_leaves_a_day_without_meals_unrecorded(env, monkeypatch):
    e, sent = env
    water.add(e.water, "u1", CLOSED_DAY, 500, f"{CLOSED_DAY}T08:00:00+02:00")
    _auto_close(e, monkeypatch)
    assert _record(e, "u1") == {} and _record(e, "u2") == {}


def test_auto_close_closes_each_users_own_day_and_sends_nothing(env, monkeypatch):
    e, sent = env
    e.store.add_meal("u1", CLOSED_DAY, DAY_MEALS[0])
    e.store.add_meal("u2", CLOSED_DAY, DAY_MEALS[1])
    _auto_close(e, monkeypatch)
    assert CLOSED_DAY in _record(e, "u1") and CLOSED_DAY in _record(e, "u2")
    assert sent == []


def test_auto_close_reaches_a_user_who_muted_notifications(env, monkeypatch):
    e, sent = env
    cognito, pool_id = user_pool(monkeypatch)
    muted = signed_up(cognito, pool_id, "muted@gmail.com")
    e.store.set_muted(muted, True)
    e.store.add_meal(muted, CLOSED_DAY, DAY_MEALS[0])
    monkeypatch.setattr(nudge, "_build_env",
                        lambda audience: dataclasses.replace(e, users=audience(e.store)))
    _at(monkeypatch, "02:00")
    nudge.handler({"job": "auto_close"}, None)
    assert CLOSED_DAY in _record(e, muted)


def test_the_messaging_jobs_still_skip_a_muted_user(env, monkeypatch):
    e, sent = env
    cognito, pool_id = user_pool(monkeypatch)
    e.store.set_muted(signed_up(cognito, pool_id, "muted@gmail.com"), True)
    monkeypatch.setattr(nudge, "_build_env",
                        lambda audience: dataclasses.replace(e, users=audience(e.store)))
    nudge.handler({"job": "last_call"}, None)
    assert sent == []


def test_auto_close_run_before_the_bound_leaves_the_day_still_open_to_closing(env, monkeypatch):
    e, sent = env
    e.store.add_meal("u1", CLOSED_DAY, DAY_MEALS[0])
    _auto_close(e, monkeypatch, clock="00:30")
    assert _record(e, "u1") == {}


def test_auto_close_catches_up_a_day_a_missed_night_left_open(env, monkeypatch):
    # The schedule skips a night whose local 02:00 does not exist, the clocks' spring change.
    e, sent = env
    missed, too_old = days_before(CLOSED_DAY, 2), days_before(CLOSED_DAY, 3)
    for day in (missed, too_old):
        e.store.add_meal("u1", day, meal(f"{day}T09:00:00+02:00", "carb_grade_3"))
    _auto_close(e, monkeypatch)
    assert missed in _record(e, "u1", missed)
    assert _record(e, "u1", too_old) == {}


def test_auto_close_closes_the_other_users_when_one_users_day_fails_and_then_fails_loudly(
        env, monkeypatch):
    e, sent = env
    e.store.add_meal("u1", CLOSED_DAY, DAY_MEALS[0])
    e.store.add_meal("u2", CLOSED_DAY, DAY_MEALS[1])
    e.store._meals.put_item(Item={"pk": "u1", "sk": f"{CLOSED_DAY}#99:00:00-bad", "at": "x",
                                  "carbs_choice": "no_such_grade"})
    with pytest.raises(RuntimeError, match="a@gmail.com"):
        _auto_close(e, monkeypatch)
    assert _record(e, "u1") == {}
    assert CLOSED_DAY in _record(e, "u2")
