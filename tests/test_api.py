import json
import logging
from datetime import datetime, timedelta
from decimal import Decimal

import boto3
import pytest
from conftest import APP_CONFIG, FakeSes, signed_up, user_pool

from common import appconfig, notify, undelivered
from common.dates import days_before, today
from handlers import api

ANSWERS = {"drinking": 3, "vegetables": 2, "fat": 2, "eating_window": 13, "meals": 3, "carbs": 4}

# Weigh-in stamp the API is pinned to below, so the payload assertions do not straddle the
# minute boundary a real clock would cross mid-test.
WEIGH_IN_AT = "07:42"


@pytest.fixture
def env(monkeypatch, ddb):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    monkeypatch.setenv("DAYS_TABLE", "days")
    monkeypatch.setenv("MEALS_TABLE", "meals")
    monkeypatch.setenv("STATE_TABLE", "state")
    monkeypatch.setenv("WEIGHTS_TABLE", "weights")
    monkeypatch.setenv("UNDELIVERED_TABLE", "undelivered")
    monkeypatch.setenv("WATER_TABLE", "water")
    monkeypatch.setenv("APP_CONFIG_PATH", str(APP_CONFIG))
    monkeypatch.setattr(api.dates, "clock_time", lambda: WEIGH_IN_AT)


def request(route, body=None, path_params=None, email="a@gmail.com"):
    return {
        "routeKey": route,
        "body": json.dumps(body) if body else None,
        "pathParameters": path_params,
        "requestContext": {"authorizer": {"jwt": {"claims": {"sub": "u1", "email": email}}}},
    }


def body_of(response):
    return json.loads(response["body"])


def tomorrow():
    """The date a meal timed past midnight carries while still belonging to today's record."""
    return days_before(today(), -1)


def meal_body(carbs_choice, vegetables, fruit, additions, at_time, portion, second_source,
              day=None, fat_servings=0):
    """The body both recording and correcting a meal take, so the two helpers cannot drift."""
    return {"at": f"{day or today()}T{at_time}+03:00", "carbs_choice": carbs_choice,
            "vegetables": vegetables, "fruit": fruit, "fat_servings": fat_servings,
            "additions": list(additions), "portion": portion, "second_source": second_source}


def add_meal(carbs_choice="carb_grade_3", vegetables=True, fruit=False, additions=(),
             at_time="09:10:00", portion=None, second_source=None, day=None, fat_servings=0):
    return api.handler(request("POST /meals", meal_body(
        carbs_choice, vegetables, fruit, additions, at_time, portion, second_source, day,
        fat_servings)), None)


def update_meal(meal_id, carbs_choice="carb_grade_3", vegetables=True, fruit=False, additions=(),
                portion=None,
                at_time="09:10:00", date=None, second_source=None, day=None):
    return api.handler(request("PUT /meals/{date}/{id}", meal_body(
        carbs_choice, vegetables, fruit, additions, at_time, portion, second_source, day),
        path_params={"date": date or today(), "id": meal_id}), None)


def test_handler_logs_route_and_caller(env, caplog):
    with caplog.at_level(logging.INFO):
        api.handler(request("GET /days"), None)
    assert "GET /days" in caplog.text
    assert "u1" in caplog.text


def test_submit_stores_numeric_answers_and_replies_with_the_day(env):
    response = api.handler(request("POST /days", {"answers": ANSWERS}), None)
    assert response["statusCode"] == 200
    assert body_of(response) == {"date": today()}
    history = body_of(api.handler(request("GET /days"), None))
    # A day closed with nothing recorded excludes nothing: the chart's second line rests on the
    # baseline while the score line plots the answers.
    assert history["days"][0] == {"date": today(), "answers": ANSWERS, "excluded": 0}


def test_submit_rejects_non_numeric_answers(env):
    response = api.handler(request("POST /days", {"answers": {**ANSWERS, "carbs": "carb_grade_3"}}), None)
    assert response["statusCode"] == 400
    assert "number" in body_of(response)["error"]


def test_submit_below_meal_floor_is_rejected_naming_the_field(env):
    add_meal("carb_grade_6")
    add_meal("carb_grade_6", at_time="13:00:00")
    response = api.handler(request("POST /days", {"answers": {**ANSWERS, "carbs": 4}}), None)
    assert response["statusCode"] == 400
    assert "carbs" in body_of(response)["error"]


def test_submit_at_exactly_the_floor_is_accepted(env):
    add_meal("carb_grade_6")
    add_meal("carb_grade_6", vegetables=False, at_time="19:34:00")
    answers = {"drinking": 3, "vegetables": 1, "fat": 0, "eating_window": 11, "meals": 2, "carbs": 16}
    response = api.handler(request("POST /days", {"answers": answers}), None)
    assert response["statusCode"] == 200


def test_get_days_returns_today_and_yesterday_payloads(env):
    add_meal()
    payload = body_of(api.handler(request("GET /days"), None))
    assert payload["today"]["date"] == today()
    assert [m["carbs_choice"] for m in payload["today"]["meals"]] == ["carb_grade_3"]
    assert payload["today"]["derived"] == {"carbs": 3, "meals": 1, "vegetables": 1, "eating_window": 0, "fat": 0}
    assert payload["yesterday"]["date"] == days_before(today(), 1)
    assert payload["yesterday"]["meals"] == []


def test_get_days_reports_each_day_score_beside_its_excluded_part(env):
    from common.store import Store
    store = Store("days", "meals", "state", "weights")
    older = days_before(today(), 3)
    for day, choice, additions in ((older, "carb_grade_6", []),
                                   (days_before(today(), 2), "carb_grade_3",
                                    [{"id": "nuts", "amount": "regular"}])):
        store.add_meal("u1", day, meal_body(choice, True, False, additions, "09:10:00", None, None,
                                            day=day))
        store.put_day("u1", day, ANSWERS, 3, "t")
    payload = body_of(api.handler(request("GET /days"), None))
    # White flour is excluded from the six non-treat days; a grade 3 plate with nuts is not, so
    # its whole score stayed within the program.
    assert {d["date"]: d["excluded"] for d in payload["days"]} == {
        older: 6, days_before(today(), 2): 0}


def test_get_days_derives_the_excluded_part_from_meals_recorded_before_it_existed(env):
    # The subtotal is read from the stored meals rather than written with the day, so a day
    # closed before the chart drew this line is still decomposed.
    from common.store import Store
    store = Store("days", "meals", "state", "weights")
    day = days_before(today(), 4)
    store.add_meal("u1", day, meal_body("carb_grade_5", True, False,
                                        [{"id": "sweet", "amount": "much"}], "09:10:00", None,
                                        None, day=day))
    store.put_day("u1", day, ANSWERS, 3, "t")
    payload = body_of(api.handler(request("GET /days"), None))
    # Whole wheat at grade 5 plus a generous sweet: 5 + 3 × 150%.
    assert payload["days"][0]["excluded"] == 9.5


def test_get_days_keeps_yesterday_floors_once_submitted(env):
    from common.store import Store
    store = Store("days", "meals", "state", "weights")
    yesterday = days_before(today(), 1)
    store.add_meal("u1", yesterday, meal_body("carb_grade_3", True, False, [], "09:10:00", None,
                                              None) | {"at": f"{yesterday}T09:10:00+03:00"})
    store.put_day("u1", yesterday, ANSWERS, 3, "t")
    payload = body_of(api.handler(request("GET /days"), None))
    assert payload["yesterday"]["date"] == yesterday
    assert payload["yesterday"]["derived"]["vegetables"] == 1


def test_delete_day_and_backfill_window_rejection(env):
    api.handler(request("POST /days", {"answers": ANSWERS}), None)
    ok = api.handler(request("DELETE /days/{date}", path_params={"date": today()}), None)
    assert ok["statusCode"] == 200
    missing = api.handler(request("DELETE /days/{date}", path_params={"date": today()}), None)
    assert missing["statusCode"] == 404
    old = api.handler(request("DELETE /days/{date}",
                              path_params={"date": days_before(today(), 5)}), None)
    assert old["statusCode"] == 400


def test_yesterday_closes_only_inside_the_small_hours_window(env, monkeypatch):
    yesterday = days_before(today(), 1)
    # The env clock reads 07:42 — morning, past the configured 02:00 bound.
    shut = api.handler(request("POST /days", {"answers": ANSWERS, "date": yesterday}), None)
    assert shut["statusCode"] == 400
    monkeypatch.setattr(api.dates, "clock_time", lambda: "01:59")
    still_open = api.handler(request("POST /days", {"answers": ANSWERS, "date": yesterday}), None)
    assert still_open["statusCode"] == 200


def test_yesterday_deletes_only_before_its_own_earlier_bound(env, monkeypatch):
    yesterday = days_before(today(), 1)
    monkeypatch.setattr(api.dates, "clock_time", lambda: "01:00")
    api.handler(request("POST /days", {"answers": ANSWERS, "date": yesterday}), None)
    # 01:45 sits between the 01:30 delete bound and the 02:00 close bound: the record may still
    # be re-closed but no longer deleted, so no deletion can strand an uncloseable gap.
    monkeypatch.setattr(api.dates, "clock_time", lambda: "01:45")
    denied = api.handler(request("DELETE /days/{date}", path_params={"date": yesterday}), None)
    assert denied["statusCode"] == 400
    monkeypatch.setattr(api.dates, "clock_time", lambda: "01:00")
    ok = api.handler(request("DELETE /days/{date}", path_params={"date": yesterday}), None)
    assert ok["statusCode"] == 200


def test_meals_for_yesterday_write_inside_the_close_window(env, monkeypatch):
    yesterday = days_before(today(), 1)
    monkeypatch.setattr(api.dates, "clock_time", lambda: "01:00")
    added = api.handler(request("POST /meals", meal_body(
        "carb_grade_3", True, False, (), "21:10:00", None, None, day=yesterday)), None)
    assert added["statusCode"] == 200
    payload = body_of(added)
    assert payload["date"] == yesterday
    meal_id = payload["meals"][0]["id"]
    updated = api.handler(request("PUT /meals/{date}/{id}", meal_body(
        "no_carbs", False, False, (), "21:40:00", None, None, day=yesterday),
        path_params={"date": yesterday, "id": meal_id}), None)
    assert updated["statusCode"] == 200
    new_id = body_of(updated)["meals"][0]["id"]
    deleted = api.handler(request("DELETE /meals/{date}/{id}",
                                  path_params={"date": yesterday, "id": new_id}), None)
    assert deleted["statusCode"] == 200
    assert body_of(deleted)["meals"] == []


def test_meals_for_a_submitted_yesterday_are_still_refused(env, monkeypatch):
    yesterday = days_before(today(), 1)
    monkeypatch.setattr(api.dates, "clock_time", lambda: "01:00")
    api.handler(request("POST /days", {"answers": ANSWERS, "date": yesterday}), None)
    closed = api.handler(request("POST /meals", meal_body(
        "carb_grade_3", True, False, (), "21:10:00", None, None, day=yesterday)), None)
    assert closed["statusCode"] == 409


def test_add_meal_records_and_returns_recomputed_day(env):
    payload = body_of(add_meal("no_carbs"))
    assert payload["derived"] == {"carbs": 0, "meals": 1, "vegetables": 1, "eating_window": 0, "fat": 0}
    payload = body_of(add_meal("carb_grade_6", vegetables=False, at_time="13:30:00"))
    assert payload["derived"]["carbs"] == 6
    assert payload["derived"]["eating_window"] == 5


def test_a_meal_past_the_daily_cap_is_rejected(env):
    cap = appconfig.load(APP_CONFIG).meals.max_per_day
    for i in range(cap):
        assert add_meal(at_time=f"{9 + i:02d}:10:00")["statusCode"] == 200
    response = add_meal(at_time="20:10:00")
    assert response["statusCode"] == 409
    assert str(cap) in body_of(response)["error"]


def test_correcting_a_meal_stays_open_at_the_daily_cap(env):
    cap = appconfig.load(APP_CONFIG).meals.max_per_day
    for i in range(cap):
        payload = body_of(add_meal(at_time=f"{9 + i:02d}:10:00"))
    assert update_meal(payload["meals"][0]["id"], "no_carbs")["statusCode"] == 200


def test_meal_additions_add_their_costs_on_top_of_its_grade(env):
    payload = body_of(add_meal("carb_grade_2", additions=[
        {"id": "sweet", "amount": "regular"}, {"id": "alcohol", "amount": "regular"}]))
    assert payload["derived"]["carbs"] == 8


def test_an_additions_recorded_amount_scales_its_cost(env):
    # The surcharge prices the routine amount, so a taste costs less and a heaped one more.
    little = body_of(add_meal("no_carbs", additions=[{"id": "sweet", "amount": "little"}]))
    assert little["derived"]["carbs"] == 1.5
    payload = body_of(update_meal(little["meals"][0]["id"], "no_carbs",
                                  additions=[{"id": "sweet", "amount": "very_much"}]))
    assert payload["derived"]["carbs"] == 6
    assert payload["meals"][0]["additions"] == [{"id": "sweet", "amount": "very_much"}]


def test_a_heavy_second_source_is_priced_at_its_helping_beside_the_meals_own_grade(env):
    # A grade 2 plate carrying a slice of white bread: the plate keeps its grade, and the bread
    # costs 80% of grade 6 as the medium helping it was.
    payload = body_of(add_meal("carb_grade_2", second_source={
        "carbs_choice": "carb_grade_6", "portion": "medium"}))
    assert payload["derived"]["carbs"] == 6.8
    assert payload["meals"][0]["second_source"] == {"carbs_choice": "carb_grade_6",
                                                    "portion": "medium"}


def test_a_reduced_portion_prices_the_meals_own_grade_at_its_percent(env):
    payload = body_of(add_meal("carb_grade_6", portion="small"))
    assert payload["derived"]["carbs"] == 3.6
    assert payload["meals"][0]["portion"] == "small"


def test_the_full_portion_keeps_the_grades_whole_weight(env):
    payload = body_of(add_meal("carb_grade_6", portion="full"))
    assert payload["derived"]["carbs"] == 6
    assert payload["meals"][0]["portion"] == "full"


def test_a_large_helping_is_offered_below_the_reduced_ones(env):
    payload = body_of(add_meal("carb_grade_3", portion="large"))
    assert payload["derived"]["carbs"] == 4.5
    assert payload["meals"][0]["portion"] == "large"


def test_add_meal_rejects_a_portion_that_breaks_the_offer_rule(env):
    # A helping exists only from its threshold grade up; below it a meal cannot carry it.
    below_threshold = add_meal("carb_grade_3", portion="small")
    assert below_threshold["statusCode"] == 400
    assert add_meal("carb_grade_2", portion="large")["statusCode"] == 400
    unknown = add_meal("carb_grade_6", portion="crumb")
    assert unknown["statusCode"] == 400
    assert "crumb" in body_of(unknown)["error"]
    unstructured = add_meal("carb_grade_6", portion=True)
    assert unstructured["statusCode"] == 400


def test_a_heavy_second_source_may_ride_at_the_full_helping(env):
    payload = body_of(add_meal("carb_grade_2", second_source={
        "carbs_choice": "carb_grade_6", "portion": "full"}))
    assert payload["derived"]["carbs"] == 8


def test_a_primary_at_the_bound_may_carry_a_second_source(env):
    # White rice (4) beside a light second source: the higher grade speaks for both.
    payload = body_of(add_meal("carb_grade_4", portion="full", second_source={
        "carbs_choice": "carb_grade_2", "portion": None}))
    assert payload["derived"]["carbs"] == 4


def test_a_light_second_source_merges_into_the_higher_grade(env):
    # Quinoa beside beans: two light sources are one method-approved plate, so the higher grade
    # speaks for both.
    payload = body_of(add_meal("carb_grade_2", second_source={
        "carbs_choice": "carb_grade_1", "portion": None}))
    assert payload["derived"]["carbs"] == 2


def test_correcting_a_meal_can_drop_its_second_carb_source(env):
    meal_id = body_of(add_meal("carb_grade_2", second_source={
        "carbs_choice": "carb_grade_6", "portion": "small"}))["meals"][0]["id"]
    payload = body_of(update_meal(meal_id, "carb_grade_2"))
    assert payload["meals"][0]["second_source"] is None
    assert payload["derived"]["carbs"] == 2


def test_add_meal_rejects_an_unknown_second_carb_source(env):
    response = add_meal("carb_grade_2", second_source={"carbs_choice": "nope",
                                                       "portion": "medium"})
    assert response["statusCode"] == 400
    assert "nope" in body_of(response)["error"]


def test_add_meal_rejects_the_no_carb_grade_as_a_second_source(env):
    # Drawing on no carb source is what carrying no second source says, so the grade that names it
    # would be a second way of saying the same thing.
    response = add_meal("carb_grade_2", second_source={"carbs_choice": "no_carbs",
                                                       "portion": None})
    assert response["statusCode"] == 400
    assert "no_carbs" in body_of(response)["error"]


def test_add_meal_rejects_a_second_source_beside_a_primary_past_the_bound(env):
    # A second source rides only on a primary graded up to the bound; a no-carb plate's only carb
    # would simply be the primary.
    heavy = add_meal("carb_grade_5", second_source={"carbs_choice": "carb_grade_6",
                                                    "portion": "medium"})
    assert heavy["statusCode"] == 400
    assert "beside a primary graded up to 4" in body_of(heavy)["error"]
    no_carb = add_meal("no_carbs", second_source={"carbs_choice": "carb_grade_1",
                                                  "portion": None})
    assert no_carb["statusCode"] == 400


def test_add_meal_rejects_a_helping_that_breaks_the_second_source_contract(env):
    # A light second grade merges and carries no helping; a heavier one must carry a declared one.
    light_with_helping = add_meal("carb_grade_2", second_source={
        "carbs_choice": "carb_grade_1", "portion": "medium"})
    assert light_with_helping["statusCode"] == 400
    heavy_without = add_meal("carb_grade_2", second_source={
        "carbs_choice": "carb_grade_6", "portion": None})
    assert heavy_without["statusCode"] == 400
    unknown_helping = add_meal("carb_grade_2", second_source={
        "carbs_choice": "carb_grade_6", "portion": "crumb"})
    assert unknown_helping["statusCode"] == 400
    assert "crumb" in body_of(unknown_helping)["error"]


def test_add_meal_rejects_a_second_source_that_is_not_a_grade_and_a_helping(env):
    missing = add_meal("carb_grade_2", second_source={"carbs_choice": "carb_grade_6"})
    assert missing["statusCode"] == 400
    stray = add_meal("carb_grade_2", second_source={"carbs_choice": "carb_grade_6",
                                                    "portion": "medium", "fruit": True})
    assert stray["statusCode"] == 400
    unstructured = add_meal("carb_grade_2", second_source="carb_grade_6")
    assert unstructured["statusCode"] == 400


def test_add_meal_rejects_an_unknown_addition(env):
    response = add_meal("carb_grade_2", additions=[{"id": "nope", "amount": "regular"}])
    assert response["statusCode"] == 400
    assert "nope" in body_of(response)["error"]


def test_add_meal_rejects_an_unknown_addition_amount(env):
    response = add_meal("carb_grade_2", additions=[{"id": "sweet", "amount": "crumb"}])
    assert response["statusCode"] == 400
    assert "crumb" in body_of(response)["error"]


def test_add_meal_rejects_an_addition_that_is_not_an_id_beside_an_amount(env):
    # A bare id predates the amount scale: legal to read back, never legal to record.
    assert add_meal("carb_grade_2", additions=["sweet"])["statusCode"] == 400
    assert add_meal("carb_grade_2", additions=[{"id": "sweet"}])["statusCode"] == 400
    stray = add_meal("carb_grade_2",
                     additions=[{"id": "sweet", "amount": "regular", "fruit": True}])
    assert stray["statusCode"] == 400


def test_add_meal_stores_fat_servings_and_derives_the_days_fat(env):
    response = add_meal("no_carbs", fat_servings=2)
    assert response["statusCode"] == 200
    assert body_of(response)["derived"]["fat"] == 2
    assert body_of(response)["meals"][0]["fat_servings"] == 2


def test_add_meal_rejects_fat_servings_outside_the_contract(env):
    for bad in (True, -1, 1.5, "2", 6):
        response = add_meal("no_carbs", fat_servings=bad)
        assert response["statusCode"] == 400, bad
        assert "fat_servings" in body_of(response)["error"]


def test_add_meal_rejects_non_list_additions(env):
    response = api.handler(request("POST /meals", {
        "at": f"{today()}T09:00:00+03:00", "carbs_choice": "carb_grade_3",
        "vegetables": False, "fruit": False, "fat_servings": 0, "additions": "sweet",
        "portion": None}), None)
    assert response["statusCode"] == 400
    assert "additions" in body_of(response)["error"]


def test_add_meal_rejects_a_naive_timestamp(env):
    response = api.handler(request("POST /meals", {
        "at": f"{today()}T09:00:00", "carbs_choice": "carb_grade_3", "vegetables": False}), None)
    assert response["statusCode"] == 400


def test_add_meal_rejects_an_unparseable_timestamp(env):
    response = api.handler(request("POST /meals", {
        "at": f"{today()}Tnot-a-time", "carbs_choice": "carb_grade_3", "vegetables": False}), None)
    assert response["statusCode"] == 400


def test_add_meal_rejects_other_dates_unknown_choices_and_submitted_days(env):
    stale = api.handler(request("POST /meals", {
        "at": f"{days_before(today(), 1)}T09:00:00+03:00",
        "carbs_choice": "carb_grade_3", "vegetables": False}), None)
    assert stale["statusCode"] == 400
    unknown = api.handler(request("POST /meals", {
        "at": f"{today()}T09:00:00+03:00", "carbs_choice": "off_reset", "vegetables": False}), None)
    assert unknown["statusCode"] == 400
    api.handler(request("POST /days", {"answers": ANSWERS}), None)
    closed = add_meal()
    assert closed["statusCode"] == 409


def test_update_meal_rewrites_every_recorded_field_and_recomputes_the_day(env):
    meal_id = body_of(add_meal("carb_grade_3"))["meals"][0]["id"]
    payload = body_of(update_meal(meal_id, "no_carbs", vegetables=False, fruit=True,
                                  additions=[{"id": "sweet", "amount": "regular"}],
                                  at_time="13:30:00"))
    assert len(payload["meals"]) == 1
    meal = payload["meals"][0]
    assert meal["at"] == f"{today()}T13:30:00+03:00"
    assert (meal["carbs_choice"], meal["vegetables"], meal["fruit"], meal["additions"]) \
        == ("no_carbs", False, True, [{"id": "sweet", "amount": "regular"}])
    assert payload["derived"]["vegetables"] == 0


def test_update_meal_rejects_an_unknown_choice_and_a_naive_timestamp(env):
    meal_id = body_of(add_meal())["meals"][0]["id"]
    unknown = update_meal(meal_id, carbs_choice="off_reset")
    assert unknown["statusCode"] == 400
    naive = api.handler(request("PUT /meals/{date}/{id}",
                                {"at": f"{today()}T09:00:00", "carbs_choice": "carb_grade_3",
                                 "vegetables": False, "fruit": False, "fat_servings": 0,
                                 "additions": [], "portion": None},
                                path_params={"date": today(), "id": meal_id}), None)
    assert naive["statusCode"] == 400


def test_update_meal_guards_missing_meals_other_dates_and_submitted_days(env):
    meal_id = body_of(add_meal())["meals"][0]["id"]
    missing = update_meal("09:10:00-abcdef")
    assert missing["statusCode"] == 404
    stale = update_meal(meal_id, date=days_before(today(), 1))
    assert stale["statusCode"] == 400
    api.handler(request("POST /days", {"answers": ANSWERS}), None)
    closed = update_meal(meal_id)
    assert closed["statusCode"] == 409


def test_get_day_returns_any_past_days_meals_and_derived(env):
    from common.store import Store
    old = days_before(today(), 30)
    Store("days", "meals", "state", "weights").add_meal("u1", old, meal_body(
        "carb_grade_3", True, False, [], "09:10:00", None, None) | {"at": f"{old}T09:10:00+03:00"})
    payload = body_of(api.handler(request("GET /days/{date}", path_params={"date": old}), None))
    assert payload["date"] == old
    assert [m["carbs_choice"] for m in payload["meals"]] == ["carb_grade_3"]
    assert payload["derived"] == {"carbs": 3, "meals": 1, "vegetables": 1, "eating_window": 0, "fat": 0}


def test_get_day_rejects_a_malformed_date(env):
    response = api.handler(request("GET /days/{date}", path_params={"date": "not-a-date"}), None)
    assert response["statusCode"] == 400


def test_delete_meal_updates_day_and_guards_dates(env):
    meal_id = body_of(add_meal())["meals"][0]["id"]
    payload = body_of(api.handler(request("DELETE /meals/{date}/{id}",
                                          path_params={"date": today(), "id": meal_id}), None))
    assert payload["meals"] == [] and payload["derived"]["meals"] == 0
    missing = api.handler(request("DELETE /meals/{date}/{id}",
                                  path_params={"date": today(), "id": meal_id}), None)
    assert missing["statusCode"] == 404
    stale = api.handler(request("DELETE /meals/{date}/{id}",
                                path_params={"date": days_before(today(), 1), "id": meal_id}), None)
    assert stale["statusCode"] == 400


def get_weight():
    return body_of(api.handler(request("GET /weight"), None))


def record_weight(kg):
    return api.handler(request("PUT /weight", {"kg": kg}), None)


def set_target(kg):
    return api.handler(request("PUT /weight/target", {"kg": kg}), None)


def test_weight_starts_empty_with_no_target(env):
    assert get_weight() == {"target": None, "entries": []}


def test_recording_a_weight_returns_the_whole_payload(env):
    payload = body_of(record_weight(76.5))
    assert payload == {"target": None,
                       "entries": [{"date": today(), "kg": 76.5, "at": WEIGH_IN_AT}]}


def test_re_recording_today_corrects_the_value_rather_than_adding_a_point(env):
    record_weight(765)
    payload = body_of(record_weight(76.5))
    assert payload["entries"] == [{"date": today(), "kg": 76.5, "at": WEIGH_IN_AT}]


def test_the_target_rides_in_every_weight_payload(env):
    assert body_of(set_target(72))["target"] == 72
    assert body_of(record_weight(76.5))["target"] == 72
    assert get_weight()["target"] == 72


def test_entries_come_back_oldest_first(env):
    from common.store import Store
    store = Store("days", "meals", "state", "weights")
    for day_offset, kg in ((14, 78), (7, 77), (0, 76)):
        store.put_weight("u1", days_before(today(), day_offset), kg, "07:30")
    assert [e["date"] for e in get_weight()["entries"]] == [
        days_before(today(), 14), days_before(today(), 7), today()]


def test_a_recorded_weight_carries_the_clock_time_it_was_taken_at(env):
    """The weigh-in time is stamped from the server clock rather than taken from the body: the
    weighing and the recording are the same moment, and the time is what makes the weekly rhythm
    readable. test_dates covers the stamp's own format."""
    entry = body_of(record_weight(76.5))["entries"][-1]
    assert entry["date"] == today()
    assert entry["at"] == WEIGH_IN_AT


def test_a_weight_stored_before_times_were_kept_reads_with_none(env):
    from common.store import Store
    old = days_before(today(), 30)
    boto3.resource("dynamodb").Table("weights").put_item(
        Item={"pk": "u1", "sk": old, "kg": Decimal("80")})
    assert body_of(record_weight(76.5))["entries"][0] == {"date": old, "kg": 80, "at": None}


def test_weight_bodies_outside_the_plausible_range_are_rejected(env):
    for kg in (7.65, 765, "76", True, None):
        assert record_weight(kg)["statusCode"] == 400
        assert set_target(kg)["statusCode"] == 400
    assert get_weight() == {"target": None, "entries": []}


def test_deleting_a_weight_works_at_any_date_unlike_a_day_or_a_meal(env):
    from common.store import Store
    old = days_before(today(), 200)
    Store("days", "meals", "state", "weights").put_weight("u1", old, 80, "07:30")
    payload = body_of(api.handler(request("DELETE /weight/{date}", path_params={"date": old}), None))
    assert payload["entries"] == []


def test_deleting_a_date_holding_no_weight_is_a_404(env):
    response = api.handler(request("DELETE /weight/{date}", path_params={"date": today()}), None)
    assert response["statusCode"] == 404


def test_deleting_a_malformed_date_is_a_400(env):
    response = api.handler(request("DELETE /weight/{date}", path_params={"date": "not-a-date"}), None)
    assert response["statusCode"] == 400


def test_weights_are_scoped_to_the_authenticated_user(env):
    record_weight(76.5)
    set_target(72)
    other = {**request("GET /weight"), "requestContext":
             {"authorizer": {"jwt": {"claims": {"sub": "u2", "email": "b@gmail.com"}}}}}
    assert body_of(api.handler(other, None)) == {"target": None, "entries": []}


def test_notifications_route_mutes_and_unmutes_the_account(env):
    assert body_of(api.handler(request("PUT /notifications", {"muted": True}), None)) == {"muted": True}
    assert body_of(api.handler(request("GET /days"), None))["muted"] is True
    assert body_of(api.handler(request("PUT /notifications", {"muted": False}), None)) == {"muted": False}
    assert body_of(api.handler(request("GET /days"), None))["muted"] is False


def test_notifications_route_rejects_a_non_boolean(env):
    response = api.handler(request("PUT /notifications", {"muted": "yes"}), None)
    assert response["statusCode"] == 400


def test_history_carries_the_messages_that_never_reached_the_user(env, ddb):
    at = undelivered.record(ddb.Table("undelivered"), "u1", "תזכורת", "עדיין לא רשמת ארוחות היום")
    assert body_of(api.handler(request("GET /days"), None))["undelivered"] == [
        {"at": at, "subject": "תזכורת", "body": "עדיין לא רשמת ארוחות היום",
         "html": notify.rtl_html("עדיין לא רשמת ארוחות היום")}]


def test_a_refused_message_carries_the_html_its_email_would_have_shown(env, ddb):
    # The app shows the mail itself, so the HTML is rendered from the stored body on every read
    # rather than kept beside it, where the two could drift apart.
    undelivered.record(ddb.Table("undelivered"), "u1", "נושא", "שורה\nשורה שנייה")
    message = body_of(api.handler(request("GET /days"), None))["undelivered"][0]
    assert 'dir="rtl"' in message["html"]
    assert "<strong>שורה</strong><br>שורה שנייה" in message["html"]


def test_history_carries_no_undelivered_messages_for_a_user_holding_none(env):
    assert body_of(api.handler(request("GET /days"), None))["undelivered"] == []


def test_dismissing_an_undelivered_message_drops_it_from_the_history(env, ddb):
    at = undelivered.record(ddb.Table("undelivered"), "u1", "תזכורת", "גוף")
    assert body_of(api.handler(request("DELETE /undelivered/{at}",
                                       path_params={"at": at}), None)) == {"at": at}
    assert body_of(api.handler(request("GET /days"), None))["undelivered"] == []


def test_dismissing_an_unknown_undelivered_message_is_a_404(env):
    response = api.handler(request("DELETE /undelivered/{at}",
                                   path_params={"at": "2026-09-07T10:00:00+00:00"}), None)
    assert response["statusCode"] == 404


def test_another_users_undelivered_message_cannot_be_dismissed(env, ddb):
    table = ddb.Table("undelivered")
    at = undelivered.record(table, "u2", "תזכורת", "גוף")
    response = api.handler(request("DELETE /undelivered/{at}", path_params={"at": at}), None)
    assert response["statusCode"] == 404
    assert [m["at"] for m in undelivered.messages(table, "u2")] == [at]


@pytest.fixture
def admin_env(env, monkeypatch):
    """The admin listing's environment on top of env: a mocked user pool the handler may list,
    the admin address the caller is recognized by, and the chat transcript table the listing
    counts questions from."""
    cognito, pool_id = user_pool(monkeypatch)
    monkeypatch.setenv("ADMIN_EMAIL", "admin@gmail.com")
    monkeypatch.setenv("CHAT_HISTORY_TABLE", "chat_history")
    return cognito, pool_id


def test_admin_activity_refuses_every_other_account(admin_env):
    response = api.handler(request("GET /admin/activity"), None)
    assert response["statusCode"] == 403


def test_admin_activity_splits_week_and_total_and_orders_by_the_week_alone(admin_env):
    from common import chat_history
    from common.store import Store
    cognito, pool_id = admin_env
    active = signed_up(cognito, pool_id, "active@gmail.com")
    quiet = signed_up(cognito, pool_id, "quiet@gmail.com")
    signed_up(cognito, pool_id, "admin@gmail.com")
    store = Store("days", "meals", "state", "weights")
    store.put_day(active, today(), ANSWERS, 3, "t")
    store.put_day(active, days_before(today(), 6), ANSWERS, 3, "t")
    store.put_day(active, days_before(today(), 7), ANSWERS, 3, "t")
    store.add_meal(active, today(), meal_body("carb_grade_3", True, False, (), "09:10:00",
                                              False, None))
    store.add_meal(active, days_before(today(), 8),
                   meal_body("carb_grade_3", True, False, (), "09:10:00", False, None,
                             day=days_before(today(), 8)))
    store.put_weight(active, today(), 80, "07:00")
    store.put_weight(active, days_before(today(), 7), 81, "07:00")
    store.put_target(active, 70)
    chats = boto3.resource("dynamodb").Table("chat_history")
    chat_history.append(chats, active, "שאלה מהשבוע", "תשובה", [])
    chats.put_item(Item={"pk": active, "sk": f"{days_before(today(), 8)}T10:00:00+00:00",
                         "question": "שאלה ישנה", "answer": "תשובה", "sources": "[]"})
    # A pile of old days gives the quiet account the larger all-time sum, so its place below the
    # week's active account is what proves the ordering reads the trailing week alone.
    for offset in range(8, 16):
        store.put_day(quiet, days_before(today(), offset), ANSWERS, 3, "t")
    # The admin claim matches case-insensitively, like the sign-up allowlist.
    response = api.handler(request("GET /admin/activity", email="Admin@Gmail.com"), None)
    assert response["statusCode"] == 200
    listed = body_of(response)["users"]
    assert listed[0] == {"email": "active@gmail.com",
                         "days": {"week": 2, "total": 3},
                         "meals": {"week": 1, "total": 2},
                         "chats": {"week": 1, "total": 2},
                         "weights": 2, "target": True}
    assert listed[1] == {"email": "quiet@gmail.com",
                         "days": {"week": 0, "total": 8},
                         "meals": {"week": 0, "total": 0},
                         "chats": {"week": 0, "total": 0},
                         "weights": 0, "target": False}
    assert {"email": "admin@gmail.com",
            "days": {"week": 0, "total": 0},
            "meals": {"week": 0, "total": 0},
            "chats": {"week": 0, "total": 0},
            "weights": 0, "target": False} in listed
    # Counts, flags and the address only — an activity overview must never carry recorded content,
    # which is why the target arrives as a boolean and never as the kilograms themselves.
    assert all(set(user) == {"email", "days", "meals", "chats", "weights", "target"}
               for user in listed)


@pytest.fixture
def ses(monkeypatch):
    fake = FakeSes()
    real_client = api.boto3.client
    monkeypatch.setattr(
        api.boto3, "client",
        lambda service, **kw: fake if service == "ses" else real_client(service, **kw))
    return fake


def test_history_reports_a_verified_address(env, ses):
    ses.verification = {"a@gmail.com": "Success"}
    assert body_of(api.handler(request("GET /days"), None))["email_verified"] is True


@pytest.mark.parametrize("known", [{}, {"a@gmail.com": "Pending"}, {"a@gmail.com": "Failed"}])
def test_history_reports_an_unverified_address(env, ses, known):
    ses.verification = known
    assert body_of(api.handler(request("GET /days"), None))["email_verified"] is False


@pytest.mark.parametrize("start", [
    lambda: add_meal(),
    lambda: api.handler(request("PUT /weight", {"kg": 70}), None),
    lambda: api.handler(request("PUT /weight/target", {"kg": 65}), None),
])
def test_history_of_a_started_account_still_reports_the_address_state(env, ses, start):
    """The mail step outlives the first visit, so an account that has begun tracking still has to
    be told its address is undeliverable."""
    start()
    ses.verification = {"a@gmail.com": "Failed"}
    assert body_of(api.handler(request("GET /days"), None))["email_verified"] is False


def test_a_mixed_case_address_claim_finds_the_lowercased_identity(env, ses):
    """SES email identities are case sensitive and sign-up creates them from the lowercased
    address, so a claim carrying uppercase must not read as an address SES has never heard of."""
    ses.verification = {"a@gmail.com": "Success"}
    verified = body_of(api.handler(request("GET /days", email="A@GMail.com"), None))
    assert verified["email_verified"] is True
    assert ses.verification_lookups == [["a@gmail.com"]]


def test_a_stored_verification_reading_answers_the_next_request(env, ses):
    """SES rate-limits the lookup account-wide, so a reload inside the minute reports the stored
    reading rather than asking again — even though the address has since been verified."""
    ses.verification = {"a@gmail.com": "Failed"}
    api.handler(request("GET /days"), None)
    ses.verification = {"a@gmail.com": "Success"}
    assert body_of(api.handler(request("GET /days"), None))["email_verified"] is False
    assert ses.verification_lookups == [["a@gmail.com"]]


def test_a_verification_reading_older_than_a_minute_is_taken_again(env, ses):
    ses.verification = {"a@gmail.com": "Failed"}
    api.handler(request("GET /days"), None)
    _age_verification_reading(minutes=2)
    ses.verification = {"a@gmail.com": "Success"}
    assert body_of(api.handler(request("GET /days"), None))["email_verified"] is True
    assert len(ses.verification_lookups) == 2


def _age_verification_reading(minutes):
    """Backdates the stored reading, standing in for the time a test cannot wait out."""
    store = api._store()
    state = store.get_nudge_state("u1")
    aged = datetime.fromisoformat(state["ses"]["at"]) - timedelta(minutes=minutes)
    store.put_nudge_state("u1", {**state, "ses": {**state["ses"], "at": aged.isoformat()}})


def test_a_meal_eaten_past_midnight_lands_on_the_day_it_ran_out_of(env):
    """An eating day stretches into the small hours, so a meal timed past midnight belongs to the
    day that ran into it — and widens that day's eating window rather than opening the next."""
    payload = body_of(add_meal("no_carbs", at_time="09:10:00"))
    assert payload["date"] == today()
    payload = body_of(add_meal("no_carbs", at_time="00:30:00", day=tomorrow()))
    assert payload["date"] == today()
    assert [m["at"][11:16] for m in payload["meals"]] == ["09:10", "00:30"]
    assert payload["derived"]["eating_window"] == 16


def test_correcting_a_meal_into_the_small_hours_keeps_it_in_its_own_day(env):
    meal_id = body_of(add_meal("no_carbs", at_time="21:40:00"))["meals"][0]["id"]
    payload = body_of(update_meal(meal_id, "no_carbs", at_time="00:30:00",
                                  day=tomorrow()))
    assert payload["date"] == today()
    assert [m["at"][11:16] for m in payload["meals"]] == ["00:30"]


def add_water(cc=500, date=None):
    body = {"cc": cc} if date is None else {"cc": cc, "date": date}
    return api.handler(request("POST /water", body), None)


def delete_water(entry_id, date=None):
    return api.handler(request("DELETE /water/{date}/{id}",
                               path_params={"date": date or today(), "id": entry_id}), None)


def test_posting_water_stores_it_and_answers_the_day_with_its_water(env):
    response = add_water(500)
    assert response["statusCode"] == 200
    payload = body_of(response)
    assert payload["date"] == today()
    assert payload["water"]["total_cc"] == 500
    assert payload["water"]["floor"] == 2.0
    (entry,) = payload["water"]["entries"]
    assert entry["cc"] == 500 and entry["at"].startswith(today())
    assert set(payload["derived"]) == {"carbs", "meals", "vegetables", "eating_window", "fat"}


def test_recorded_water_adds_up_and_raises_the_floor(env):
    for _ in range(5):
        add_water(500)
    payload = body_of(add_water(300))
    assert payload["water"]["total_cc"] == 2800
    assert payload["water"]["floor"] == 3
    assert len(payload["water"]["entries"]) == 6


def test_water_takes_yesterday_inside_the_close_window(env, monkeypatch):
    yesterday = days_before(today(), 1)
    monkeypatch.setattr(api.dates, "clock_time", lambda: "01:00")
    payload = body_of(add_water(300, date=yesterday))
    assert payload["date"] == yesterday and payload["water"]["total_cc"] == 300
    assert body_of(api.handler(request("GET /days"), None))["today"]["water"]["total_cc"] == 0


def test_water_for_a_date_outside_the_window_is_refused(env):
    assert add_water(500, date=days_before(today(), 1))["statusCode"] == 400
    assert add_water(500, date="not-a-date")["statusCode"] == 400


@pytest.mark.parametrize("cc", [250, "500", True, None, -500, 500.0])
def test_only_a_configured_amount_is_accepted(env, cc):
    response = add_water(cc)
    assert response["statusCode"] == 400
    assert "cc" in body_of(response)["error"]
    assert body_of(api.handler(request("GET /days"), None))["today"]["water"]["entries"] == []


def test_water_for_a_closed_day_is_refused(env):
    api.handler(request("POST /days", {"answers": ANSWERS}), None)
    assert add_water(500)["statusCode"] == 409
    day = body_of(api.handler(request("GET /days/{date}", path_params={"date": today()}), None))
    assert day["water"]["entries"] == []


def test_deleting_a_water_entry_answers_the_day_without_it(env):
    add_water(500)
    entries = body_of(add_water(300))["water"]["entries"]
    gone = next(entry["id"] for entry in entries if entry["cc"] == 300)
    response = delete_water(gone)
    assert response["statusCode"] == 200
    assert [entry["cc"] for entry in body_of(response)["water"]["entries"]] == [500]
    assert body_of(response)["water"]["total_cc"] == 500


def test_deleting_an_unknown_water_entry_is_not_found(env):
    assert delete_water("nope")["statusCode"] == 404


def test_deleting_water_outside_the_window_is_refused(env):
    assert delete_water("nope", date=days_before(today(), 1))["statusCode"] == 400


def test_deleting_water_of_a_closed_day_is_refused(env):
    entry_id = body_of(add_water(500))["water"]["entries"][0]["id"]
    api.handler(request("POST /days", {"answers": ANSWERS}), None)
    assert delete_water(entry_id)["statusCode"] == 409


def test_a_close_below_the_recorded_water_is_refused(env):
    for _ in range(6):
        add_water(500)
    response = api.handler(request("POST /days", {"answers": {**ANSWERS, "drinking": 2.5}}), None)
    assert response["statusCode"] == 400
    assert "drinking" in body_of(response)["error"]


@pytest.mark.parametrize("drinking", [3, 4])
def test_a_close_at_or_above_the_recorded_water_is_stored(env, drinking):
    for _ in range(6):
        add_water(500)
    response = api.handler(request("POST /days", {"answers": {**ANSWERS, "drinking": drinking}}),
                           None)
    assert response["statusCode"] == 200


def test_history_carries_the_water_of_today_and_yesterday(env):
    add_water(200)
    history = body_of(api.handler(request("GET /days"), None))
    assert history["today"]["water"]["total_cc"] == 200
    assert history["yesterday"]["water"] == {"entries": [], "total_cc": 0, "floor": 2.0}
