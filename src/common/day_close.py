"""What a day's close is held to: the values its recorded meals derive, and the floor its
recorded water sets under the water answer. The API validates a close against these floors, the
tracker's day payload reports them, and the scheduled close stores them as the day's answers.

- derived: the meal log's derived values, scored by the questionnaire's tables
- floors: one floor per question a close answers"""

from dataclasses import asdict

from common import water
from common.derive import Derived, derive

# The question whose answer the recorded water bounds.
WATER_QUESTION = "drinking"


def derived(questionnaire, meals) -> Derived:
    return derive(meals, questionnaire.carb_weights(), questionnaire.addition_values(),
                  questionnaire.addition_allowances(), questionnaire.amounts(),
                  questionnaire.portions(), questionnaire.second_source(),
                  questionnaire.excluded(), questionnaire.extra_fruit())


def floors(questionnaire, meals, water_cc) -> dict:
    """The lowest answer each question may take at the close of a day holding `meals` and
    `water_cc` of recorded water, keyed by question id."""
    return {**asdict(derived(questionnaire, meals)),
            WATER_QUESTION: water.floor(questionnaire.question(WATER_QUESTION), water_cc)}
