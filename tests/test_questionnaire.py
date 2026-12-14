import pytest
from conftest import APP_CONFIG

from common import appconfig
from common.questionnaire import parse


def minimal(**overrides):
    raw = {
        "version": 1,
        "questions": [{
            "id": "carbs", "type": "points", "text": "carbs", "max": 30, "heavy_meal": 4, "extra_fruit": 2,
            "excluded_grade": 6, "excluded_additions": [],
            "choices": [{"id": "no_carbs", "label": "none", "value": 0},
                        {"id": "grade3", "label": "g3", "value": 3}],
        }],
        "rules": [{"id": "heavy", "question_id": "carbs", "at_least": 8}],
    }
    raw.update(overrides)
    return raw


def test_repo_config_loads_with_numeric_choices_and_threshold_rules():
    q = appconfig.load(APP_CONFIG).questionnaire
    assert q.version == 17
    carbs = q.question("carbs")
    assert carbs.type == "points" and carbs.max == 35
    # One bound defines a heavy meal, another a heavy day; the day bound lives on its rule.
    assert carbs.heavy_meal == 4
    # The day value is the whole day's score, not a carbs quantity, so its heading stands alone.
    assert carbs.day_heading == carbs.day_title == "ציון יומי"
    # A question with no day qualifier names the unit it measures in instead, which is what lets
    # the values under that heading read as bare quantities.
    assert q.question("drinking").day_heading == f'{q.question("drinking").text} (ליטר)'
    # The grade ladder ranks a meal by its carb source alone: one row per grade, weighted by the
    # grade itself, with no rung standing for a portion of another.
    assert [w for g, w in q.carb_weights().items() if g != "no_carbs"] == [1, 2, 3, 4, 5, 6]
    assert q.carb_weights()["no_carbs"] == 0
    # Grades that stood for a quantity, or collapsed two of the scale's steps into one, are gone
    # from the picker; the meals recorded under them were migrated to the current ids in the table.
    assert not {"grade6_7", "grade7_light", "grade7_heavy"} & set(q.carb_weights())
    # Fat is an accompaniment of any grade, not a grade of its own, so it never returns to the
    # scale as the heavy no-carb grade it replaced.
    assert "no_carbs_heavy" not in q.carb_weights()
    # Quantity is one shared scale for both of a plate's carb sources; the primary picker offers
    # it only from the threshold grade up.
    assert [p.percent for p in q.portions().options] == [60, 80, 100, 150]
    assert q.portions().from_value == 4
    # Every helping but the small one reaches one grade further down.
    assert [p.id for p in q.portions().options if q.portions().option_offered(p.id, 3)] == [
        "medium", "full", "large"]
    # The helping a picker opens on is the one that charges the grade whole.
    assert q.portions().percent(q.portions().default) == 100
    assert q.addition_values() == {"sweet": 3, "alcohol": 3, "dry_alcohol": 3}
    # The program allows one dry drink a day before it counts; sugary alcohol never gets one.
    assert q.addition_allowances() == {"dry_alcohol": 1}
    assert set(q.excluded().additions) == {"sweet", "alcohol"}
    # An addition's surcharge prices a routine amount, so its scale reaches past 100% and opens
    # on the step that charges the surcharge whole.
    assert [a.percent for a in q.amounts().options] == [50, 100, 150, 200]
    assert q.amounts().percent(q.amounts().default) == 100
    # Additions are accompaniments, never grades — they must not leak into the grade picker.
    assert not set(q.addition_values()) & set(q.carb_weights())
    assert {r.id for r in q.rules} == {
        "low_drinking", "no_vegetables", "too_much_fat", "long_eating_window", "too_many_meals",
        "heavy_day"}


def test_repo_config_orders_questions_like_the_day_dashboard_with_carbs_last():
    # Question order drives the history table's columns and the order trend panels chart within
    # their group. The three the table tabulates read in the day dashboard's order — the meal
    # count, how many of those meals carried vegetables, then the fat servings — with the carbs
    # score closing the list.
    q = appconfig.load(APP_CONFIG).questionnaire
    assert [question.id for question in q.questions] == [
        "drinking", "meals", "vegetables", "fat", "eating_window", "carbs"]


def test_additions_missing_from_config_raises():
    q = parse(minimal())
    with pytest.raises(ValueError, match="additions"):
        q.addition_values()


def test_addition_without_numeric_value_is_rejected():
    raw = minimal()
    raw["questions"][0]["additions"] = [{"id": "sweet", "label": "sweet", "value": "4"}]
    with pytest.raises(ValueError, match="sweet"):
        parse(raw)


def test_addition_daily_allowance_must_be_a_non_negative_number():
    for bad in ("1", True, -1):
        raw = minimal()
        raw["questions"][0]["additions"] = [
            {"id": "beer", "label": "beer", "value": 3, "daily_allowance": bad}]
        with pytest.raises(ValueError, match="daily_allowance"):
            parse(raw)


def test_amounts_missing_from_config_raises():
    q = parse(minimal())
    with pytest.raises(ValueError, match="amounts"):
        q.amounts()


def test_an_amount_scale_defaulting_to_an_undeclared_step_is_rejected():
    # The default is the step the meal form opens a newly checked addition on; an id the scale
    # does not declare would leave the form recording an amount nothing can price.
    raw = minimal()
    raw["questions"][0]["amounts"] = {
        "default": "nope", "options": [{"id": "regular", "label": "regular", "percent": 100}]}
    with pytest.raises(ValueError, match="nope"):
        parse(raw)


def test_a_portion_scale_defaulting_to_an_undeclared_step_is_rejected():
    # The default is the step either portion picker opens on; a meal must be able to price it.
    raw = minimal()
    raw["questions"][0]["portions"] = {
        "from_value": 4, "default": "nope",
        "options": [{"id": "full", "label": "full", "percent": 100}]}
    with pytest.raises(ValueError, match="nope"):
        parse(raw)


def test_points_question_without_heavy_meal_is_rejected():
    raw = minimal()
    del raw["questions"][0]["heavy_meal"]
    with pytest.raises(ValueError, match="heavy_meal"):
        parse(raw)


def test_non_numeric_heavy_meal_is_rejected():
    raw = minimal()
    raw["questions"][0]["heavy_meal"] = "4"
    with pytest.raises(ValueError, match="heavy_meal"):
        parse(raw)


def test_points_question_without_the_excluded_bounds_is_rejected():
    # The trend chart plots the excluded part of every day score beside the score itself; a
    # question that declares neither bound leaves that line reading as a clean day.
    raw = minimal()
    del raw["questions"][0]["excluded_grade"]
    with pytest.raises(ValueError, match="excluded_grade"):
        parse(raw)
    raw = minimal()
    del raw["questions"][0]["excluded_additions"]
    with pytest.raises(ValueError, match="excluded"):
        parse(raw)


def test_non_numeric_excluded_grade_is_rejected():
    raw = minimal()
    raw["questions"][0]["excluded_grade"] = "6"
    with pytest.raises(ValueError, match="excluded_grade"):
        parse(raw)


def test_excluding_an_addition_the_question_does_not_declare_is_rejected():
    # The excluded set names additions by id, so an id no addition carries would silently price
    # nothing into the excluded part.
    raw = minimal()
    raw["questions"][0]["additions"] = [{"id": "sweet", "label": "sweet", "value": 3}]
    raw["questions"][0]["excluded_additions"] = ["sugar"]
    with pytest.raises(ValueError, match="sugar"):
        parse(raw)


def test_repo_config_excludes_the_flour_grades_and_the_sugary_additions():
    # Grades 5 and 6 are the flours and sugar the program's six non-treat days exclude
    # absolutely, while grade 4 — white rice, sweet potato — is permitted within them: a bound
    # one grade lower would lift the excluded line on most days. Of the additions,
    # a sweet and sugary alcohol are excluded from the first serving; a dry drink is allowed
    # within its daily allowance, so it never lands on the excluded line.
    excluded = appconfig.load(APP_CONFIG).questionnaire.excluded()
    assert excluded.grade == 5
    assert excluded.additions == ("sweet", "alcohol")
    assert not excluded.counts_source(4) and excluded.counts_source(5)
    assert excluded.counts_addition("sweet") and excluded.counts_addition("alcohol")
    assert not excluded.counts_addition("dry_alcohol")


def test_excluded_missing_from_config_raises():
    raw = minimal()
    raw["questions"][0]["type"] = "single"
    del raw["questions"][0]["excluded_grade"]
    del raw["questions"][0]["excluded_additions"]
    raw["rules"] = []
    with pytest.raises(ValueError, match="excluded"):
        parse(raw).excluded()


def test_points_question_without_an_over_rule_is_rejected():
    with pytest.raises(ValueError, match="at_least or above"):
        parse(minimal(rules=[]))
    raw = minimal(rules=[{"id": "low", "question_id": "carbs", "below": 2}])
    with pytest.raises(ValueError, match="at_least or above"):
        parse(raw)


def test_rule_violates_compares_numerically():
    q = parse(minimal())
    rule = q.rules[0]
    assert rule.violates(8) and rule.violates(11)
    assert not rule.violates(7.9)


def test_below_rule_violates_under_threshold():
    raw = minimal()
    raw["rules"].append({"id": "low", "question_id": "carbs", "below": 2})
    rule = parse(raw).rules[1]
    assert rule.violates(1.9) and not rule.violates(2)


def test_above_rule_violates_strictly_over_threshold():
    raw = minimal(rules=[{"id": "long", "question_id": "carbs", "above": 12}])
    rule = parse(raw).rules[0]
    assert rule.violates(12.5) and not rule.violates(12)
    assert rule.threshold == 12


def test_rule_must_have_exactly_one_comparator():
    raw = minimal(rules=[{"id": "bad", "question_id": "carbs", "at_least": 8, "below": 2}])
    with pytest.raises(ValueError, match="exactly one"):
        parse(raw)
    raw = minimal(rules=[{"id": "bad", "question_id": "carbs", "at_least": 8, "above": 12}])
    with pytest.raises(ValueError, match="exactly one"):
        parse(raw)
    raw = minimal(rules=[{"id": "bad", "question_id": "carbs"}])
    with pytest.raises(ValueError, match="exactly one"):
        parse(raw)


def test_choice_without_value_is_rejected():
    raw = minimal()
    del raw["questions"][0]["choices"][0]["value"]
    with pytest.raises(ValueError, match="value"):
        parse(raw)


def test_validate_answers_accepts_numbers_and_rejects_everything_else():
    q = parse(minimal())
    q.validate_answers({"carbs": 12})
    q.validate_answers({"carbs": 0.5})
    with pytest.raises(ValueError, match="number"):
        q.validate_answers({"carbs": "grade3"})
    with pytest.raises(ValueError, match="number"):
        q.validate_answers({"carbs": True})
    with pytest.raises(ValueError, match="negative"):
        q.validate_answers({"carbs": -1})
    with pytest.raises(ValueError, match="missing"):
        q.validate_answers({})
    with pytest.raises(ValueError, match="unknown"):
        q.validate_answers({"carbs": 1, "extra": 2})


def with_meals_question(extra_choices=()):
    raw = minimal()
    raw["questions"].append({
        "id": "meals", "type": "single", "text": "meals",
        "choices": [{"id": "m2", "label": "two", "value": 2},
                    {"id": "m3", "label": "three", "value": 3}, *extra_choices],
    })
    return raw


def test_validate_answers_enforces_choice_membership_and_points_range():
    q = parse(with_meals_question())
    q.validate_answers({"carbs": 12, "meals": 3})
    with pytest.raises(ValueError, match="meals"):
        q.validate_answers({"carbs": 12, "meals": 999})
    with pytest.raises(ValueError, match="meals"):
        q.validate_answers({"carbs": 12, "meals": 2.5})
    with pytest.raises(ValueError, match="carbs"):
        q.validate_answers({"carbs": 31, "meals": 3})


def test_validate_answers_accepts_tracked_floors_above_the_choice_scale():
    q = parse(with_meals_question())
    q.validate_answers({"carbs": 40, "meals": 5}, floors={"carbs": 40, "meals": 5})
    with pytest.raises(ValueError, match="meals"):
        q.validate_answers({"carbs": 12, "meals": 5}, floors={"meals": 4})


def test_value_label_carries_the_unit_on_a_value_no_choice_names():
    # A closed day's eating window can hold a value no choice names; without the unit it reads as
    # a bare number beside labelled neighbours in the same history column.
    q = appconfig.load(APP_CONFIG).questionnaire.question("eating_window")
    assert q.value_label(8) == "8 שעות"
    assert q.value_label(7.5) == "7.5 שעות"
    assert q.value_label(13.5) == "13.5 שעות"


def test_value_label_leaves_a_unitless_questions_unmatched_value_bare():
    raw = minimal()
    raw["questions"].append({
        "id": "meals", "type": "single", "text": "meals",
        "choices": [{"id": "m3", "label": "three", "value": 3}],
    })
    assert parse(raw).question("meals").value_label(2.5) == "2.5"


def test_value_label_maps_single_choices_but_keeps_points_scores_numeric():
    raw = minimal()
    raw["questions"].append({
        "id": "meals", "type": "single", "text": "meals",
        "choices": [{"id": "m3", "label": "three", "value": 3}],
    })
    q = parse(raw)
    assert q.question("meals").value_label(3) == "three"
    assert q.question("meals").value_label(2.5) == "2.5"
    # A points score is a meal-weight sum, not a picked choice — 3 must not read as grade3.
    assert q.question("carbs").value_label(3) == "3"
    assert q.question("carbs").value_label(17) == "17"


def test_repo_config_carries_the_grade_ladders_example_foods():
    q = appconfig.load(APP_CONFIG).questionnaire
    examples = {choice.label: choice.examples for choice in q.question("carbs").choices}
    assert examples["דרגה 4"] == "אורז לבן | בטטה | סלק | תירס"
    assert examples["ללא מקור פחמימה"] == "ירקות | חלבון | שומן"
    # Only the grade ladder names foods; a daily question's choices are quantities of their own
    # unit, and nothing exemplifies them.
    assert all(choice.examples is None for choice in q.question("drinking").choices)


def test_the_fat_question_sums_per_meal_servings_under_one_cap():
    q = appconfig.load(APP_CONFIG).questionnaire
    fat = q.question("fat")
    assert fat.per_meal_max == 5
    assert q.question("carbs").per_meal_max is None
    (rule,) = [r for r in q.rules if r.question_id == "fat"]
    assert rule.above == 3
