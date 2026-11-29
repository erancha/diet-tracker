from dataclasses import asdict

from conftest import APP_CONFIG, meal

from common import appconfig, day_close

MEALS = [meal("2026-11-27T09:00:00+02:00", "carb_grade_3", vegetables=True),
         meal("2026-11-27T19:00:00+02:00", "carb_grade_2")]


def test_floors_are_the_meal_derivation_plus_the_water_floor():
    questionnaire = appconfig.load(APP_CONFIG).questionnaire
    derived = day_close.derived(questionnaire, MEALS)
    assert (derived.meals, derived.vegetables, derived.eating_window) == (2, 1, 10)
    assert day_close.floors(questionnaire, MEALS, 2750) == {**asdict(derived), "drinking": 3}


def test_floors_cover_exactly_the_questions_a_close_answers():
    questionnaire = appconfig.load(APP_CONFIG).questionnaire
    floors = day_close.floors(questionnaire, MEALS, 0)
    assert set(floors) == {question.id for question in questionnaire.questions}
    questionnaire.validate_answers(floors, floors=floors)
