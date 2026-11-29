"""HTTP API handler: day submission held to the floors the day's meals and recorded water set,
history with per-day read-only lookups, day deletion, intraday meal reporting with whole-meal
corrections, the water recorded as it is drunk, the weight log —
measurements and the target the chart reads them against — the account's own opt-out from
being notified at all, the dismissal of a message SES refused to deliver, and the admin's
per-user activity overview.

The caller's identity comes exclusively from the JWT claims the API Gateway authorizer
verified — the request body never names a user."""

import json
import os
from datetime import date, datetime, timedelta

import boto3

from common import (appconfig, chat_history, dates, day_close, notify, ses_identity,
                    undelivered, users, water, weight)
from common.dates import closing_day, days_before, meal_day, now_iso, today
from common.derive import excluded_by_day, excluded_points
from common.log import get_logger
from common.store import Store
from common.webapi import response as _response

logger = get_logger(__name__)

# Days of history the history endpoint serves.
LOOKBACK_DAYS = 30

# How long a stored SES verification reading stands before the address is asked about again.
_VERIFICATION_MAX_AGE = timedelta(minutes=1)


def handler(event, context):
    claims = event["requestContext"]["authorizer"]["jwt"]["claims"]
    route = event["routeKey"]
    sub = claims["sub"]
    logger.info("request route=%s sub=%s", route, sub)
    if route == "POST /days":
        return _submit(sub, json.loads(event["body"]))
    if route == "GET /days":
        return _history(sub, claims["email"])
    if route == "GET /days/{date}":
        return _get_day(sub, event["pathParameters"]["date"])
    if route == "DELETE /days/{date}":
        return _delete_day(sub, event["pathParameters"]["date"])
    if route == "POST /meals":
        return _add_meal(sub, json.loads(event["body"]))
    if route == "PUT /meals/{date}/{id}":
        return _update_meal(sub, event["pathParameters"]["date"], event["pathParameters"]["id"],
                            json.loads(event["body"]))
    if route == "DELETE /meals/{date}/{id}":
        return _delete_meal(sub, event["pathParameters"]["date"], event["pathParameters"]["id"])
    if route == "POST /water":
        return _add_water(sub, json.loads(event["body"]))
    if route == "DELETE /water/{date}/{id}":
        return _delete_water(sub, event["pathParameters"]["date"], event["pathParameters"]["id"])
    if route == "GET /weight":
        return _weight(sub)
    if route == "PUT /weight":
        return _record_weight(sub, json.loads(event["body"]))
    if route == "PUT /weight/target":
        return _set_target(sub, json.loads(event["body"]))
    if route == "DELETE /weight/{date}":
        return _delete_weight(sub, event["pathParameters"]["date"])
    if route == "PUT /notifications":
        return _set_muted(sub, json.loads(event["body"]))
    if route == "DELETE /undelivered/{at}":
        return _dismiss_undelivered(sub, event["pathParameters"]["at"])
    if route == "GET /admin/activity":
        return _admin_activity(claims["email"])
    raise ValueError(f"unhandled route {route!r}")


def _config():
    return appconfig.load(os.environ["APP_CONFIG_PATH"])


def _questionnaire():
    return _config().questionnaire


def _store():
    return Store(os.environ["DAYS_TABLE"], os.environ["MEALS_TABLE"], os.environ["STATE_TABLE"],
                 os.environ["WEIGHTS_TABLE"])


def _water_table():
    return boto3.resource("dynamodb").Table(os.environ["WATER_TABLE"])


def _undelivered_table():
    return boto3.resource("dynamodb").Table(os.environ["UNDELIVERED_TABLE"])


def _reject_malformed_date(chosen):
    """The 400 response for a path date that is not an ISO calendar date, or None when it is."""
    try:
        date.fromisoformat(chosen)
    except ValueError:
        return _response(400, {"error": f"{chosen!r} is not a valid ISO date"})
    return None


def _grace_window(until):
    """The days a write may target: today always, and yesterday while the clock still sits before
    the given small-hours "HH:MM" bound — the stretch just after midnight in which the prior day
    may still be closed, its meals corrected, or (under the earlier bound) its record deleted."""
    day = today()
    return day, {day, closing_day(until)}


def _reject_outside_window(chosen, allowed):
    """Returns the 400 response for a date outside the allowed grace-window days, or None when it
    is legal."""
    if chosen in allowed:
        return None
    return _response(400, {"error": f"date must be one of {sorted(allowed)}"})


def _day_payload(store, questionnaire, sub, day) -> dict:
    """The tracker's view of one day: its meals and their derived values, and its recorded water
    with the floor the total sets. The derived values and that floor are the day-end floors."""
    meals = store.get_meals(sub, day)
    entries = water.entries(_water_table(), sub, day)
    total = water.total_cc(entries)
    floors = day_close.floors(questionnaire, meals, total)
    return {"date": day, "meals": meals,
            "derived": {field: floor for field, floor in floors.items()
                        if field != day_close.WATER_QUESTION},
            "water": {"entries": entries, "total_cc": total,
                      "floor": floors[day_close.WATER_QUESTION]}}


def _submit(sub, body):
    config = _config()
    questionnaire = config.questionnaire
    answers = body["answers"]
    day, allowed = _grace_window(config.day_close.close_until)
    chosen = body.get("date", day)
    rejection = _reject_outside_window(chosen, allowed)
    if rejection:
        return rejection
    store = _store()
    floors = day_close.floors(questionnaire, store.get_meals(sub, chosen),
                              water.total_cc(water.entries(_water_table(), sub, chosen)))
    try:
        questionnaire.validate_answers(answers, floors=floors)
    except ValueError as error:
        return _response(400, {"error": str(error)})
    for field, floor in floors.items():
        # 1e-9 absorbs float representation noise; a genuinely lower value still rejects.
        if answers[field] < floor - 1e-9:
            return _response(400, {
                "error": f"{field} ({answers[field]}) is below the tracked floor ({floor})"})
    store.put_day(sub, chosen, answers, questionnaire.version, now_iso())
    return _response(200, {"date": chosen})


def _delete_day(sub, chosen):
    # Deletion shuts earlier than closing, so a deleted yesterday can always still be re-closed.
    _, allowed = _grace_window(_config().day_close.delete_until)
    rejection = _reject_outside_window(chosen, allowed)
    if rejection:
        return rejection
    try:
        _store().delete_day(sub, chosen)
    except KeyError:
        return _response(404, {"error": f"no record for {chosen}"})
    return _response(200, {"date": chosen})


def _history(sub, email):
    store = _store()
    questionnaire = _questionnaire()
    day = today()
    yesterday = days_before(day, 1)
    start = days_before(day, LOOKBACK_DAYS)
    history = store.get_days_range(sub, start, day)
    # Derived on read rather than written with the day: every recorded day charts its subtotal
    # without a stored one to backfill.
    excluded = excluded_by_day(questionnaire, store.get_meals_range(sub, start, day))
    today_payload = _day_payload(store, questionnaire, sub, day)
    yesterday_payload = _day_payload(store, questionnaire, sub, yesterday)
    nudge_state = store.get_nudge_state(sub)
    return _response(200, {
        # A day recorded with no meals — one closed before the meal log — excludes nothing.
        "days": [{"date": d, "answers": a, "excluded": excluded.get(d, 0)}
                 for d, a in sorted(history.items(), reverse=True)],
        "today": today_payload,
        # Yesterday rides along for the small-hours grace window, in which the tracker still
        # targets it: its meals and floors are what that view records and closes against.
        "yesterday": yesterday_payload,
        "muted": nudge_state["muted"],
        # Rides along with muted rather than costing its own request: both answer the header
        # alone, which the app has already loaded this payload to draw.
        "undelivered": _undelivered_messages(sub),
        "email_verified": _email_verified(store, sub, email, nudge_state),
    })


def _email_verified(store, sub, email, nudge_state) -> bool:
    """Whether SES will deliver to the caller's address. Reported on every history read: an
    address stays undeliverable however much the account has recorded, so the answer is needed
    long past the first visit.

    SES rate-limits the lookup to one call a second account-wide, which is why the answer is kept
    beside the account's nudge state and the address is asked about again only once the stored
    reading is older than _VERIFICATION_MAX_AGE.

    The address is lowercased for the lookup: SES email identities are case sensitive, and the
    identity was created from the lowercased address, while the Cognito claim carries whatever
    the identity provider sent."""
    now = now_iso()
    if "ses" in nudge_state:
        stored = nudge_state["ses"]
        age = datetime.fromisoformat(now) - datetime.fromisoformat(stored["at"])
        if age < _VERIFICATION_MAX_AGE:
            return stored["status"] == ses_identity.VERIFIED
    status = ses_identity.verification_status(boto3.client("ses"), email.lower())
    store.put_nudge_state(sub, {**nudge_state, "ses": {"status": status, "at": now}})
    return status == ses_identity.VERIFIED


def _get_day(sub, chosen):
    """Read-only tracker payload for any stored day, however old — fetched on demand when a
    history row is opened."""
    rejection = _reject_malformed_date(chosen)
    if rejection is not None:
        return rejection
    return _response(200, _day_payload(_store(), _questionnaire(), sub, chosen))


# A plate drawing on no carb source says so by carrying none at all, so the plain no-carb grade is
# never a second one. Mirrors NO_CARBS_CHOICE in frontend/src/components/DayTracker.tsx, which
# keeps it out of the second grade group.
NO_CARBS_CHOICE = "no_carbs"


def _second_source_rejection(body, questionnaire):
    """The 400 a meal's second carb source earns, or None when it is storable. A second source
    rides only on a primary graded up to the contract's bound; a light second grade merges and
    carries no portion, while a heavier one must carry one of the declared helping sizes."""
    second = body["second_source"]
    rule = questionnaire.second_source()
    weights = questionnaire.carb_weights()
    if not isinstance(second, dict) or set(second) != {"carbs_choice", "portion"}:
        return _response(400, {
            "error": "second_source must carry exactly a carbs_choice and a portion"})
    if second["carbs_choice"] not in weights:
        return _response(400, {"error": f"unknown carbs choice {second['carbs_choice']!r}"})
    if second["carbs_choice"] == NO_CARBS_CHOICE:
        return _response(400, {"error": f"{NO_CARBS_CHOICE!r} is not a second carb source"})
    if not rule.allows_primary(weights[body["carbs_choice"]]):
        return _response(400, {
            "error": f"a second source is allowed only beside a primary graded up to "
                     f"{rule.primary_grade_max:g}"})
    if rule.is_light(weights[second["carbs_choice"]]):
        if second["portion"] is not None:
            return _response(400, {"error": "a light second source carries no portion"})
    elif not any(portion.id == second["portion"]
                 for portion in questionnaire.portions().options):
        return _response(400, {"error": f"unknown portion {second['portion']!r}"})
    return None


def _additions_rejection(additions, questionnaire):
    """The 400 a meal's additions earn, or None when they are storable. Each names one declared
    accompaniment and the amount of it that was eaten, from the declared amount scale."""
    if not isinstance(additions, list):
        return _response(400, {"error": "additions must be a list"})
    values = questionnaire.addition_values()
    amounts = questionnaire.amounts()
    for addition in additions:
        if not isinstance(addition, dict) or set(addition) != {"id", "amount"}:
            return _response(400, {
                "error": "each addition must carry exactly an id and an amount"})
        if addition["id"] not in values:
            return _response(400, {"error": f"unknown addition {addition['id']!r}"})
        if all(option.id != addition["amount"] for option in amounts.options):
            return _response(400, {"error": f"unknown amount {addition['amount']!r}"})
    return None


def _meal_rejection(body, allowed, stretch_until, questionnaire):
    """The 400 response a meal body earns when a field cannot be stored, or None when the whole
    body is legal. Recording and correcting a meal take identical bodies, so they share it. The
    day a meal lands on is derived from its own timestamp against the stretch bound, and must be
    among the allowed days."""
    try:
        at = datetime.fromisoformat(body["at"])
    except ValueError:
        return _response(400, {"error": f"at ({body['at']!r}) is not a valid ISO timestamp"})
    if at.tzinfo is None:
        return _response(400, {"error": f"at ({body['at']!r}) must include a UTC offset"})
    if meal_day(body["at"], stretch_until) not in allowed:
        return _response(400,
                         {"error": f"meals can only be recorded for {sorted(allowed)}"})
    if body["carbs_choice"] not in questionnaire.carb_weights():
        return _response(400, {"error": f"unknown carbs choice {body['carbs_choice']!r}"})
    if not isinstance(body["vegetables"], bool):
        return _response(400, {"error": "vegetables must be a boolean"})
    if not isinstance(body["fruit"], bool):
        return _response(400, {"error": "fruit must be a boolean"})
    servings = body["fat_servings"]
    per_meal_max = questionnaire.question("fat").per_meal_max
    if (isinstance(servings, bool) or not isinstance(servings, int)
            or not 0 <= servings <= per_meal_max):
        return _response(400, {
            "error": f"fat_servings must be an integer from 0 to {per_meal_max}"})
    portion = body["portion"]
    if portion is not None:
        rule = questionnaire.portions()
        if not isinstance(portion, str) or all(p.id != portion for p in rule.options):
            return _response(400, {"error": f"unknown portion {portion!r}"})
        if not rule.option_offered(portion, questionnaire.carb_weights()[body["carbs_choice"]]):
            return _response(400, {
                "error": f"portion {portion!r} is not offered for this grade"})
    additions = _additions_rejection(body["additions"], questionnaire)
    if additions is not None:
        return additions
    if body["second_source"] is not None:
        return _second_source_rejection(body, questionnaire)
    return None


def _add_meal(sub, body):
    config = _config()
    stretch_until = config.day_close.close_until
    _, allowed = _grace_window(stretch_until)
    rejection = _meal_rejection(body, allowed, stretch_until, config.questionnaire)
    if rejection is not None:
        return rejection
    day = meal_day(body["at"], stretch_until)
    store = _store()
    if store.has_day(sub, day):
        return _response(409, {"error": f"{day} is already submitted"})
    if len(store.get_meals(sub, day)) >= config.meals.max_per_day:
        return _response(409, {"error": f"{day} already holds {config.meals.max_per_day} meals"})
    store.add_meal(sub, day, body)
    return _response(200, _day_payload(store, config.questionnaire, sub, day))


def _update_meal(sub, date, meal_id, body):
    """Replaces a recorded meal with a new body: every field the tracker sets when recording,
    the time included. A corrected time re-keys the meal, so the reply carries the day's meals in
    their new order along with the re-derived values."""
    config = _config()
    stretch_until = config.day_close.close_until
    _, allowed = _grace_window(stretch_until)
    outside = _reject_outside_window(date, allowed)
    if outside is not None:
        return outside
    # A corrected time stays within the meal's own day record. The timestamp itself may cross
    # midnight, since the day stretches into the small hours of the following date.
    rejection = _meal_rejection(body, {date}, stretch_until, config.questionnaire)
    if rejection is not None:
        return rejection
    store = _store()
    if store.has_day(sub, date):
        return _response(409, {"error": f"{date} is already submitted"})
    try:
        store.replace_meal(sub, date, meal_id, body)
    except KeyError:
        return _response(404, {"error": f"no meal {meal_id!r} for {date}"})
    return _response(200, _day_payload(store, config.questionnaire, sub, date))


def _delete_meal(sub, date, meal_id):
    _, allowed = _grace_window(_config().day_close.close_until)
    outside = _reject_outside_window(date, allowed)
    if outside is not None:
        return outside
    store = _store()
    if store.has_day(sub, date):
        return _response(409, {"error": f"{date} is already submitted"})
    try:
        store.delete_meal(sub, date, meal_id)
    except KeyError:
        return _response(404, {"error": f"no meal {meal_id!r} for {date}"})
    return _response(200, _day_payload(store, _questionnaire(), sub, date))


def _weight_payload(store, sub) -> dict:
    """The weight section's whole view: every measurement in chart order, and the target they are
    read against — null for a user who has never set one."""
    weights = store.get_weights(sub)
    return {"target": store.get_target(sub),
            "entries": [{"date": day, **measurement}
                        for day, measurement in sorted(weights.items())]}


def _add_water(sub, body):
    """Records one amount of water, drunk now, in the day the tracker targets."""
    config = _config()
    day, allowed = _grace_window(config.day_close.close_until)
    chosen = body.get("date", day)
    rejection = _reject_outside_window(chosen, allowed)
    if rejection is not None:
        return rejection
    cc = body["cc"]
    amounts = config.water.amounts_cc
    if isinstance(cc, bool) or not isinstance(cc, int) or cc not in amounts:
        return _response(400, {"error": f"cc must be one of {list(amounts)}"})
    store = _store()
    if store.has_day(sub, chosen):
        return _response(409, {"error": f"{chosen} is already submitted"})
    water.add(_water_table(), sub, chosen, cc, now_iso())
    return _response(200, _day_payload(store, config.questionnaire, sub, chosen))


def _delete_water(sub, date, entry_id):
    config = _config()
    _, allowed = _grace_window(config.day_close.close_until)
    outside = _reject_outside_window(date, allowed)
    if outside is not None:
        return outside
    store = _store()
    if store.has_day(sub, date):
        return _response(409, {"error": f"{date} is already submitted"})
    try:
        water.delete(_water_table(), sub, date, entry_id)
    except KeyError:
        return _response(404, {"error": f"no water entry {entry_id!r} for {date}"})
    return _response(200, _day_payload(store, config.questionnaire, sub, date))


def _weight(sub):
    return _response(200, _weight_payload(_store(), sub))


def _stored_weight(sub, body, store_value):
    """Validates a weight body and writes it through store_value, replying with the whole weight
    payload. Recording a measurement and setting the target differ only in where the kilograms
    land, so they share the rejection and the reply."""
    rejection = weight.rejection(body["kg"], _config().weight.limits)
    if rejection is not None:
        return _response(400, {"error": rejection})
    store = _store()
    store_value(store, body["kg"])
    return _response(200, _weight_payload(store, sub))


def _record_weight(sub, body):
    """The weighing and its recording are the same moment, so the time is stamped from the clock
    rather than taken from the body — which is also what keeps it honest as a record of the hour
    the user actually steps on the scale."""
    return _stored_weight(
        sub, body, lambda store, kg: store.put_weight(sub, today(), kg, dates.clock_time()))


def _set_target(sub, body):
    return _stored_weight(sub, body, lambda store, kg: store.put_target(sub, kg))


def _delete_weight(sub, chosen):
    """Removes one measurement, at any date. Unlike a day record or a meal, a weight feeds no
    derivation and no rule judgment, so removing an old one restates nothing."""
    rejection = _reject_malformed_date(chosen)
    if rejection is not None:
        return rejection
    store = _store()
    try:
        store.delete_weight(sub, chosen)
    except KeyError:
        return _response(404, {"error": f"no weight recorded for {chosen}"})
    return _response(200, _weight_payload(store, sub))


def _admin_activity(email):
    """Every user in the pool with their day, meal and chat-question counts split into the
    trailing week and the account's whole history, their all-time weighing count and whether a
    target weight is set, most active first — for the admin account alone. Counts, flags and
    addresses only, never recorded content: this is an activity overview, not a data export,
    which is why the target arrives as a boolean and never as the kilograms. Chats are
    stamped in UTC while the week runs on local days, so the chat window's edges sit at UTC
    midnight, a few hours after the local day boundary the other counts honour."""
    if email.lower() != os.environ["ADMIN_EMAIL"].lower():
        return _response(403, {"error": "admin only"})
    store = _store()
    chats = boto3.resource("dynamodb").Table(os.environ["CHAT_HISTORY_TABLE"])
    end = today()
    start = days_before(end, 6)
    listed = [{"email": user.email,
               "days": {"week": store.count_days_range(user.sub, start, end),
                        "total": store.count_days(user.sub)},
               "meals": {"week": store.count_meals_range(user.sub, start, end),
                         "total": store.count_meals(user.sub)},
               "chats": {"week": chat_history.count_range(chats, user.sub, start, end),
                         "total": chat_history.count(chats, user.sub)},
               "weights": store.count_weights(user.sub),
               "target": store.get_target(user.sub) is not None}
              for user in users.list_users(boto3.client("cognito-idp"),
                                           os.environ["USER_POOL_ID"])]
    # Most-active-first reads the trailing week alone; folding the all-time counts into the sum
    # would let accumulated history outrank this week's activity.
    listed.sort(key=lambda user: user["days"]["week"] + user["meals"]["week"]
                + user["chats"]["week"], reverse=True)
    return _response(200, {"users": listed})


def _undelivered_messages(sub) -> list:
    """The caller's refused messages, each carrying the right-to-left HTML its email would have
    shown. Rendering it here from the stored body, rather than keeping a copy beside it, is what
    keeps the message the app shows identical to the one SES was handed."""
    return [{**message, "html": notify.rtl_html(message["body"])}
            for message in undelivered.messages(_undelivered_table(), sub)]


def _dismiss_undelivered(sub, at):
    """Drops one message the user has read in the app, by the timestamp it was refused at. The
    conditional delete is scoped to the caller's key, so someone else's timestamp reads as a
    message that does not exist."""
    try:
        undelivered.dismiss(_undelivered_table(), sub, at)
    except KeyError:
        return _response(404, {"error": f"no undelivered message at {at}"})
    return _response(200, {"at": at})


def _set_muted(sub, body):
    """Sets or clears the account's opt-out from every notification the app sends, reported back
    as stored so the caller renders the state the server holds rather than the one it assumed."""
    muted = body["muted"]
    if not isinstance(muted, bool):
        return _response(400, {"error": f"muted must be a boolean, got {muted!r}"})
    _store().set_muted(sub, muted)
    return _response(200, {"muted": muted})
