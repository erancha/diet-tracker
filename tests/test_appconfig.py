import json

import pytest
from conftest import APP_CONFIG

from common import appconfig


LEGAL_MEALS = {"max_per_day": 5}

LEGAL_DAY_CLOSE = {"close_until": "02:00", "delete_until": "01:30", "min_window_hours": 6,
                   "close_from": "20:00", "highlight_from": "22:00"}


LEGAL_TREAT_DAY = {"weekday": "FRI"}

LEGAL_MORNING = {"hour": 8, "debrief": {"score_factor": 1.5, "treat_day_score_factor": 2}}

LEGAL_WATER = {"amounts_cc": [200, 300, 400, 500]}


def write(tmp_path, weight, meals=LEGAL_MEALS, day_close=LEGAL_DAY_CLOSE, treat_day=LEGAL_TREAT_DAY,
          morning=LEGAL_MORNING, water=LEGAL_WATER):
    raw = {
        "questionnaire": {
            "version": 1,
            "questions": [{"id": "carbs", "type": "points", "text": "carbs", "max": 30, "heavy_meal": 4, "extra_fruit": 2,
                           "excluded_grade": 6, "excluded_additions": [],
                           "choices": [{"id": "no_carbs", "label": "none", "value": 0}]}],
            "rules": [{"id": "heavy_day", "question_id": "carbs", "at_least": 8}],
        },
        "weight": weight,
        "meals": meals,
        "day_close": day_close,
        "treat_day": treat_day,
        "morning_notifications": morning,
        "water": water,
    }
    path = tmp_path / "app.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


LEGAL_WEIGHT = {"chart_months": 3, "limits": {"min_kg": 20, "max_kg": 400}}


def test_repo_config_carries_every_section():
    config = appconfig.load(APP_CONFIG)
    assert config.questionnaire.question("carbs").type == "points"
    assert config.morning_notifications.hour == 8
    assert config.morning_notifications.debrief.score_factor == 1.5
    assert config.morning_notifications.debrief.treat_day_score_factor == 2
    assert config.weight.chart_months == 3
    assert (config.weight.limits.min_kg, config.weight.limits.max_kg) == (40, 200)
    assert config.meals.max_per_day == 5
    assert config.day_close.close_until == "02:00"
    assert config.day_close.delete_until == "01:30"
    assert config.day_close.min_window_hours == 6
    assert config.day_close.close_from == "20:00"
    assert config.day_close.highlight_from == "22:00"


def test_day_close_bounds_must_be_padded_wall_clock_times(tmp_path):
    # The bounds are compared as strings against the zero-padded clock, so "2:00" would sort
    # before every real morning time and silently shut the window.
    for bad in ("2:00", "02:60", "24:00", 2, None, "0200"):
        path = write(tmp_path, LEGAL_WEIGHT, day_close={**LEGAL_DAY_CLOSE, "close_until": bad})
        with pytest.raises(ValueError, match="close_until"):
            appconfig.load(path)


def test_day_close_min_window_must_be_a_positive_number_of_hours(tmp_path):
    for bad in (0, -3, True, "6", None):
        path = write(tmp_path, LEGAL_WEIGHT,
                     day_close={**LEGAL_DAY_CLOSE, "min_window_hours": bad})
        with pytest.raises(ValueError, match="min_window_hours"):
            appconfig.load(path)


def test_day_close_evening_bound_must_be_a_padded_wall_clock_time(tmp_path):
    for bad in ("8:00", "20:60", 20, None):
        path = write(tmp_path, LEGAL_WEIGHT, day_close={**LEGAL_DAY_CLOSE, "close_from": bad})
        with pytest.raises(ValueError, match="close_from"):
            appconfig.load(path)


def test_day_close_evening_bound_must_fall_after_the_small_hours_close_bound(tmp_path):
    # The tracker reads a clock past close_from as an evening and one under close_until as the
    # previous day's small hours; a close_from inside the small hours would make both true.
    path = write(tmp_path, LEGAL_WEIGHT, day_close={**LEGAL_DAY_CLOSE, "close_from": "01:00"})
    with pytest.raises(ValueError, match="close_from"):
        appconfig.load(path)


def test_day_close_delete_bound_may_not_outlive_the_close_bound(tmp_path):
    # A yesterday deletable after it can no longer be re-closed would strand a permanent gap.
    path = write(tmp_path, LEGAL_WEIGHT,
                 day_close={**LEGAL_DAY_CLOSE, "close_until": "01:30", "delete_until": "02:00"})
    with pytest.raises(ValueError, match="delete_until"):
        appconfig.load(path)


def test_max_meals_per_day_must_be_a_positive_integer(tmp_path):
    for cap in (0, -1, 2.5, True, "5"):
        path = write(tmp_path, LEGAL_WEIGHT, meals={"max_per_day": cap})
        with pytest.raises(ValueError, match="max_per_day"):
            appconfig.load(path)


def test_weight_declares_no_weigh_in_of_its_own(tmp_path):
    # The weigh-in reminder goes out with the morning notifications, at their hour on the treat
    # day; a weigh_in element under weight would read as a second declaration the loader silently
    # ignores.
    path = write(tmp_path, {**LEGAL_WEIGHT, "weigh_in": {"hour": 8}})
    with pytest.raises(ValueError, match="weigh_in"):
        appconfig.load(path)


def test_treat_day_weekday_must_be_a_scheduler_token(tmp_path):
    path = write(tmp_path, LEGAL_WEIGHT, treat_day={"weekday": "Friday"})
    with pytest.raises(ValueError, match="weekday"):
        appconfig.load(path)


def test_morning_hour_must_be_an_hour_of_the_day(tmp_path):
    for hour in (24, -1, 8.5, True, "8"):
        path = write(tmp_path, LEGAL_WEIGHT, morning={**LEGAL_MORNING, "hour": hour})
        with pytest.raises(ValueError, match="hour"):
            appconfig.load(path)


def test_debrief_factors_must_be_numbers_of_at_least_one(tmp_path):
    # A factor under 1 would debrief a day the app does not call heavy; a boolean or a string is
    # a typo the arithmetic would otherwise swallow.
    for key in ("score_factor", "treat_day_score_factor"):
        for factor in (0.5, 0, True, "1.5"):
            debrief = {**LEGAL_MORNING["debrief"], key: factor}
            path = write(tmp_path, LEGAL_WEIGHT, morning={**LEGAL_MORNING, "debrief": debrief})
            with pytest.raises(ValueError, match=key):
                appconfig.load(path)
    config = appconfig.load(write(tmp_path, LEGAL_WEIGHT, morning={
        **LEGAL_MORNING, "debrief": {"score_factor": 1, "treat_day_score_factor": 1}}))
    assert config.morning_notifications.debrief.score_factor == 1


def test_chart_months_must_name_a_span_the_selector_offers(tmp_path):
    # The configured span opens the chart on one of the range chips; a value with no chip would
    # open on a range the reader has no control to return to.
    path = write(tmp_path, {**LEGAL_WEIGHT, "chart_months": 4})
    with pytest.raises(ValueError, match="chart_months"):
        appconfig.load(path)
    assert appconfig.load(write(tmp_path, {**LEGAL_WEIGHT, "chart_months": None})).weight.chart_months is None


def test_weight_limits_must_span_a_range(tmp_path):
    path = write(tmp_path, {**LEGAL_WEIGHT, "limits": {"min_kg": 400, "max_kg": 20}})
    with pytest.raises(ValueError, match="span no range"):
        appconfig.load(path)


def test_missing_keys_surface_instead_of_defaulting(tmp_path):
    path = write(tmp_path, {"chart_months": 3})
    with pytest.raises(KeyError):
        appconfig.load(path)


def test_repo_config_names_the_treat_day_the_recap_counts_around():
    from conftest import APP_CONFIG

    assert appconfig.load(APP_CONFIG).treat_day.weekday == "FRI"


def test_day_close_highlight_may_not_precede_the_evening_close(tmp_path):
    path = write(tmp_path, LEGAL_WEIGHT, day_close={**LEGAL_DAY_CLOSE, "highlight_from": "19:59"})
    with pytest.raises(ValueError, match="highlight_from"):
        appconfig.load(path)


def test_water_amounts_are_read_in_declared_order():
    assert appconfig.load(APP_CONFIG).water.amounts_cc == (200, 300, 400, 500)


@pytest.mark.parametrize("amounts", [[], [0, 330], [500, 500], [500, "330"], [500, True]])
def test_water_amounts_must_be_distinct_positive_integers(tmp_path, amounts):
    with pytest.raises(ValueError, match="amounts_cc"):
        appconfig.load(write(tmp_path, LEGAL_WEIGHT, water={"amounts_cc": amounts}))
