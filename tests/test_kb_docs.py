"""The knowledge-base app guide quotes values that live in config/app.json — the meal cap,
grade scale, addition points, portion percents, thresholds and day-close bounds. The chat's RAG
service answers from an uploaded copy of the guide, so a doc that drifts from config becomes
confidently wrong answers. Each test pins a quoted value to its config source; a config change
that fails here is the reminder to update docs/kb/app-guide-he.md and re-upload it. The guide's
classification extension, docs/kb/app-guide-classify-he.md, is pinned the same way to the meal
record's fields and to the retrieval window it has to fit, and so are its fat-servings extension,
docs/kb/app-guide-fat-he.md, and its night-fall debrief, docs/kb/app-guide-fall-he.md. The
classification continuation, docs/kb/app-guide-classify-2-he.md, is pinned to the same window."""

import json
import re
from pathlib import Path

from common import appconfig

ROOT = Path(__file__).parent.parent
DOC = (ROOT / "docs" / "kb" / "app-guide-he.md").read_text()
CONFIG = json.loads((ROOT / "config" / "app.json").read_text())
CARBS = next(q for q in CONFIG["questionnaire"]["questions"] if q["id"] == "carbs")
RULES = {rule["id"]: rule for rule in CONFIG["questionnaire"]["rules"]}


def _doc_line(fragment) -> str:
    """The single doc line containing the fragment — the row a value must sit on."""
    lines = [line for line in DOC.splitlines() if fragment in line]
    assert len(lines) == 1, f"expected exactly one doc line with {fragment!r}, got {lines}"
    return lines[0]


def _doc_row(first_cell) -> str:
    """The single table row whose first cell is the given value. Anchored at the row's start
    because a bare number reads as a cell anywhere in the guide's tables — a grade, an amount's
    cost, a streak length — and only the leading cell names the row."""
    rows = [line for line in DOC.splitlines() if line.startswith(f"| {first_cell} | ")]
    assert len(rows) == 1, f"expected exactly one doc row starting with {first_cell!r}, got {rows}"
    return rows[0]


def _doc_section(title, level="## ") -> str:
    """The guide's text under one heading of the given depth, as one whitespace-normalized
    string: a prose claim wraps across lines, so unlike the table rows above it cannot be pinned
    line by line. The block runs to the next heading of that depth or shallower, so a section
    carries its own subsections."""
    lines = DOC.splitlines()
    heads = [i for i, line in enumerate(lines) if line.startswith(level) and line.endswith(title)]
    assert len(heads) == 1, f"expected exactly one {title!r} section, got {len(heads)}"
    closes = re.compile(r"#{1,%d} " % len(level.strip()))
    end = next((i for i in range(heads[0] + 1, len(lines)) if closes.match(lines[i])), len(lines))
    return " ".join(" ".join(lines[heads[0]:end]).split())


def test_questionnaire_version_stamp():
    assert f"גרסת שאלון {CONFIG['questionnaire']['version']}" in DOC


def test_meal_cap():
    assert f"עד {CONFIG['meals']['max_per_day']} ארוחות ביום" in DOC


def test_grade_scale_span_and_rows():
    values = [choice["value"] for choice in CARBS["choices"]]
    assert f"בסולם של {min(values)} עד {max(values)}" in DOC
    for choice in CARBS["choices"]:
        row = _doc_row(choice["value"])
        for example in choice["examples"].split(" | "):
            assert example in row, f"grade {choice['value']} row is missing {example!r}"


def test_addition_points():
    for addition in CARBS["additions"]:
        label = addition["label"].split(" (")[0]
        assert f"| +{addition['value']} |" in _doc_line(f"| {label} |")


def test_addition_amount_scale():
    # The guide spells out what each addition costs at each amount, so the arithmetic it quotes
    # is pinned to the surcharges and percents the app actually prices with.
    amounts = CARBS["amounts"]
    default = next(o for o in amounts["options"] if o["id"] == amounts["default"])
    assert f"ברירת המחדל היא **{default['label']}**" in DOC
    for option in amounts["options"]:
        row = _doc_row(option["label"])
        assert f"| {option['percent']}% |" in row
        for addition in CARBS["additions"]:
            cost = addition["value"] * option["percent"] / 100
            assert f"| {cost:g} |" in row, f"{option['id']} row is missing {cost:g}"


def test_fat_servings_budget_cap_and_serving_definitions():
    # The form's hint and the guide both teach what a serving is, so the guide carries the
    # config's wording verbatim and the meal ceiling and bounds it quotes are the config's.
    fat = next(q for q in CONFIG["questionnaire"]["questions"] if q["id"] == "fat")
    section = _doc_section("מנות שומן — מכסה, לא תוספת", level="### ")
    assert fat["tooltip"].split(". ")[0] in section
    assert f"עד {fat['per_meal_max']} מנות בארוחה" in section
    assert f"מעל {RULES['too_much_fat']['above']} מנות" in section
    assert f"פחות מ־{fat['warn_below']} מנות" in section


def test_portion_choices():
    portions = CARBS["portions"]
    assert f"מדרגה {portions['from_value']} ומעלה" in DOC
    for option in portions["options"]:
        assert option["label"] in DOC
        assert f"{option['percent']}%" in DOC
    lower = [o for o in portions["options"] if "from_value" in o]
    for value in {o["from_value"] for o in lower}:
        labels = [f"**{o['label']}**" for o in lower if o["from_value"] == value]
        assert f"בדרגה {value} אפשר לבחור רק {', '.join(labels[:-1])} או {labels[-1]}" in DOC


def test_second_source_bounds():
    assert f"לצד מקור עיקרי **עד דרגה {CARBS['second_source']['primary_grade_max']}**" in DOC
    assert f"דרגה 1 או {CARBS['second_source']['light_grade_max']}" in DOC
    classify = (ROOT / "docs" / "kb" / "app-guide-classify-he.md").read_text()
    assert f"לצד מקור עיקרי עד דרגה {CARBS['second_source']['primary_grade_max']};" in classify


def test_score_bounds():
    assert f"ציון יומי מקסימלי לרישום: {CARBS['max']}" in DOC
    assert f"היא **{CARBS['heavy_meal']} ומעלה**" in DOC
    assert f"**{RULES['heavy_day']['at_least']} ומעלה**" in DOC


# Hebrew day names for the scheduler weekday tokens the config declares, so a retargeted treat
# day fails here rather than leaving the guide naming the wrong day.
WEEKDAY_NAMES = appconfig.WEEKDAY_NAMES


def test_bounds_are_judged_day_by_day_with_no_streak():
    rows = {
        "heavy_day": "ציון יומי",
        "low_drinking": f"פחות מ־{RULES['low_drinking']['below']} ליטר",
        "no_vegetables": "אף ארוחה עם ירקות",
        "too_much_fat": f"מעל {RULES['too_much_fat']['above']} מנות שומן",
        "long_eating_window": f"מעל {RULES['long_eating_window']['above']} שעות",
        "too_many_meals": f"מעל {RULES['too_many_meals']['at_least'] - 1} ארוחות",
    }
    section = _doc_section("ימים חריגים ויום הפינוק")
    for fragment in rows.values():
        assert fragment in section
    # A streak is not a concept the app has: no day is read against the day before it.
    assert "ברצף" not in DOC and "רצופים" not in DOC


def test_the_treat_day_is_judged_like_any_day_and_marked_softer():
    weekday = WEEKDAY_NAMES[CONFIG["treat_day"]["weekday"]]
    section = _doc_section("ימים חריגים ויום הפינוק")
    assert f"יום הפינוק (יום {weekday}) נשפט לפי אותם ספים" in section
    assert "בכתום" in section


def test_extra_fruit_surcharge():
    # The fruit rule names the surcharge each fruit after the day's first adds, so a repriced
    # config must reach the sentence the chat answers from.
    section = _doc_section("כלל הפרי")
    assert f"מוסיפה **{CARBS['extra_fruit']} נקודות**" in section


def test_trend_chart_excluded_line():
    # The guide spells out what the chart's second line sums, so a config that excludes another
    # grade or another addition must reach the sentence.
    section = _doc_section("גרף המגמה")
    assert f"בדרגה {CARBS['excluded_grade']} ומעלה" in section
    labels = {addition["id"]: addition["label"] for addition in CARBS["additions"]}
    for addition in CARBS["excluded_additions"]:
        assert f'"{labels[addition]}"' in section


def test_additions_name_the_one_the_excluded_line_counts():
    # The additions section is where a user decides whether to mark something, so it has to name
    # which addition also lands in the chart's flour-and-sugar line — otherwise that consequence
    # is reachable only from the trend chart's section, which nobody reads while recording a meal.
    section = _doc_section("מה התוספת עושה ומה לא", level="### ")
    for addition in CARBS["additions"]:
        quoted = '"{}"'.format(addition["label"])
        assert (quoted in section) == (addition["id"] in CARBS["excluded_additions"]), \
            f"{addition['id']} is named wrongly for the excluded line"


def test_trend_chart_treat_day():
    weekday = WEEKDAY_NAMES[CONFIG["treat_day"]["weekday"]]
    assert f"יום {weekday}" in _doc_section("גרף המגמה")


def test_weekly_recap_names_the_night_it_is_sent_on():
    # The recap goes out on the weigh-in day, which is the treat day, so a retargeted treat day
    # moves it. The guide is what the RAG service answers from, and a wrong day there is a
    # confidently wrong answer.
    weekday = WEEKDAY_NAMES[CONFIG["treat_day"]["weekday"]]
    assert f"ונשלח ביום {weekday}" in _doc_line("הסיכום השבועי מתייחס")


def test_the_reminders_section_quotes_the_debrief_factors_and_its_chat_title():
    # The guide is what the chat answers "why did the app ask me this" from, so the factors it
    # quotes are the config's and the title it names is the one the transcript shows.
    from common import debrief
    debrief_config = CONFIG["morning_notifications"]["debrief"]
    section = _doc_section("16. תזכורות")
    assert f"פי {debrief_config['score_factor']:g} ומעלה מסף היום הכבד" in section
    assert f"פי {debrief_config['treat_day_score_factor']:g} ומעלה כשהיום היה יום הפינוק" in section
    assert f'"{debrief.TITLE}"' in section
    assert "מדריך האפליקציה — נפלתי בלילה" in section


def test_day_close_bounds():
    day_close = CONFIG["day_close"]
    assert f"עד {day_close['close_until']} בלילה" in DOC
    assert f"עד {day_close['delete_until']}" in DOC
    assert f"{day_close['min_window_hours']} שעות" in _doc_line("משתרעות על")
    assert f"מהשעה {day_close['close_from']}" in _doc_line("משתרעות על")


def test_water_recording_amounts_and_the_automatic_close():
    amounts = CONFIG["water"]["amounts_cc"]
    assert f"{', '.join(str(cc) for cc in amounts[:-1])} או {amounts[-1]} סמ״ק" in DOC
    assert f"ב־{CONFIG['day_close']['close_until']} בלילה הוא נסגר מעצמו" in DOC


def test_mail_confirmation_section_names_the_senders_a_user_must_look_for():
    # The confirmation request comes from Amazon's own sender, and the reminders from the deployed
    # SesSender, so the guide's spam-filter steps have to name both. The deployed sender is a
    # setting of the gitignored scripts/lib/params.sh, so the check is that some other address
    # stands beside Amazon's.
    section = _doc_section("אישור כתובת המייל")
    assert "no-reply-aws@amazon.com" in section
    addresses = set(re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", section))
    assert addresses - {"no-reply-aws@amazon.com"}


def test_the_guide_states_the_tracking_scope_as_a_design_choice():
    """The guide names the tracking boundary as deliberate, protein by name, so the chat cannot
    present it as a deduction from the meal fields."""
    section = _doc_section("1. רישום ארוחה")
    assert "חלבון" in section
    assert "בכוונה תחילה" in section


def test_next_meal_hours():
    next_meal = CONFIG["next_meal"]
    assert f"עד שעה {next_meal['suggest_before_hours']} לפני" in DOC
    assert f"בת פחות משעה {next_meal['reuse_within_hours']} פותחת" in DOC


def test_the_classification_doc_walks_every_meal_field_in_one_chunk():
    """A user asking how to classify a dish records it from the answer, so the classification
    extension has the chat walk every field of the meal record rather than leave fat servings or
    additions for a follow-up. Retrieval embeds the question alone and the knowledge base splits
    documents into windows of 2,000 characters, so the doc stays within one window to be
    retrieved whole for a question that names only a dish."""
    doc = (ROOT / "docs" / "kb" / "app-guide-classify-he.md").read_text()
    assert len(doc) <= 2000
    for field in ("מקור הפחמימה", "גודל המנה", "מקור פחמימה נוסף", "ירקות", "פרי",
                  "מנות שומן", "תוספות"):
        assert field in doc
    # The app prices a meal the moment it is recorded, and the pricing rules live in guide
    # sections retrieval does not always bring along, so the answer leaves the points out.
    assert "אינה מחשבת את נקודות" in doc
    assert "נקודות —" not in doc and 'סה"כ' not in doc
    assert "בטווח" in doc
    assert "הרחבה של סעיף 3" in doc
    # The answer stays inside the record: it never proposes a field the app lacks, and the one
    # common dish part with no field of its own, a coating, has a ruling.
    assert "גם לא כהצעה" in doc
    assert "**ציפוי**" in doc
    # Portion percents stay out of the doc: the app never shows them, so an answer quoting
    # one confuses.
    assert "%" not in doc.replace("15% שומן", "")
    assert "מדריך האפליקציה — איך לסווג ולרשום ארוחה" in _doc_section("3. סיווג מאכלים נפוצים — הכרעות האפליקציה")


def test_the_classification_continuation_fits_one_chunk_and_names_its_parent():
    """The classification doc has no room left in its retrieval window, so further worked
    examples live in a continuation that also fits one window and names the doc it continues."""
    doc = (ROOT / "docs" / "kb" / "app-guide-classify-2-he.md").read_text()
    assert len(doc) <= 2000
    assert '"מדריך האפליקציה — איך לסווג ולרשום ארוחה"' in doc


def test_the_fat_doc_quotes_the_day_bounds_in_one_chunk():
    """Whether a fatty cut is a fat serving is asked about a dish, which retrieval matches to the
    program's dish lists rather than to the guide's prose, so the answer lives in its own doc,
    within one retrieval window, and quotes the day's bounds the app judges by."""
    doc = (ROOT / "docs" / "kb" / "app-guide-fat-he.md").read_text()
    fat = next(q for q in CONFIG["questionnaire"]["questions"] if q["id"] == "fat")
    assert len(doc) <= 2000
    assert f"{fat['warn_below']}–{RULES['too_much_fat']['above']} מנות הן תקרה" in doc
    assert f"אין לרדת מ־{fat['warn_below']} מנות ביום" in doc


def test_the_fall_doc_maps_the_debrief_to_the_data_block_in_one_chunk():
    """A "why did I fall last night" question lists the dishes eaten, which retrieval matches to
    the program's recipe pages rather than to its debrief guides, so the debrief's mapping onto
    the asker's data lives in its own doc within one retrieval window. It names the data block's
    own fields and the day bounds the app judges by, points at the program's guides instead of
    restating them, and is reachable from the guide's night-eating section."""
    doc = (ROOT / "docs" / "kb" / "app-guide-fall-he.md").read_text()
    fat = next(q for q in CONFIG["questionnaire"]["questions"] if q["id"] == "fat")
    vegetables = next(q for q in CONFIG["questionnaire"]["questions"] if q["id"] == "vegetables")
    assert len(doc) <= 2000
    assert "הרחבה של סעיף 12" in doc
    for field in ("שעת הארוחה הראשונה", "ירקות", "מנות שומן", "ציון יומי",
                  "סיכום הימים האחרונים", "שתיה"):
        assert field in doc
    assert f"מעל {RULES['too_much_fat']['above']} ביום" in doc
    assert f"פחות מ־{fat['warn_below']} ביום" in doc
    assert f"פחות מ־{vegetables['warn_below']} ארוחות עם ירקות" in doc
    assert f"פחות מ־{RULES['low_drinking']['below']} ליטר" in doc
    assert f"ל־{CONFIG['day_close']['close_until']}" in doc
    for guide in ("המדריך הפארטו לנפילות טובות", "פרוטוקול גלגלי הצלה"):
        assert guide in doc
    # Sleep, stress and hunger have no field, and the doc says so rather than letting the chat
    # read their absence as a habit.
    assert "אינם במעקב האפליקציה" in doc
    assert "מדריך האפליקציה — נפלתי בלילה" in _doc_section(
        "12. התעוררתי באמצע הלילה ואכלתי — מה עושים עם החלון הענק?")
