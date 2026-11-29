import pytest
from conftest import APP_CONFIG

from common import appconfig, water

DAY = "2026-11-27"


@pytest.fixture
def table(ddb):
    return ddb.Table("water")


@pytest.mark.parametrize("cc, expected", [
    (0, 2.0), (2240, 2.0), (2250, 2.5), (2740, 2.5), (2750, 3), (3240, 3),
    (3250, 3.5), (3740, 3.5), (3750, 4), (6000, 4)])
def test_a_total_maps_to_the_nearest_answer_a_tie_going_up(cc, expected):
    question = appconfig.load(APP_CONFIG).questionnaire.question("drinking")
    assert water.floor(question, cc) == expected


def test_entries_come_back_oldest_first_with_their_amounts(table):
    water.add(table, "u1", DAY, 330, "2026-11-27T13:15:00+02:00")
    water.add(table, "u1", DAY, 500, "2026-11-27T09:40:00+02:00")
    entries = water.entries(table, "u1", DAY)
    assert [(e["at"], e["cc"]) for e in entries] == [
        ("2026-11-27T09:40:00+02:00", 500), ("2026-11-27T13:15:00+02:00", 330)]
    assert all(type(e["cc"]) is int for e in entries)
    assert water.total_cc(entries) == 830


def test_a_day_with_no_entries_totals_nothing(table):
    assert water.entries(table, "u1", DAY) == []
    assert water.total_cc([]) == 0


def test_two_taps_in_one_second_are_both_stored(table):
    first = water.add(table, "u1", DAY, 180, "2026-11-27T09:40:00+02:00")
    second = water.add(table, "u1", DAY, 180, "2026-11-27T09:40:00+02:00")
    assert first != second
    assert water.total_cc(water.entries(table, "u1", DAY)) == 360


def test_an_entry_past_midnight_sorts_last_in_the_day_it_belongs_to(table):
    water.add(table, "u1", DAY, 330, "2026-11-28T00:30:00+02:00")
    water.add(table, "u1", DAY, 500, "2026-11-27T23:50:00+02:00")
    assert [e["cc"] for e in water.entries(table, "u1", DAY)] == [500, 330]


def test_entries_belong_to_their_own_day_and_user(table):
    water.add(table, "u1", DAY, 500, "2026-11-27T09:40:00+02:00")
    assert water.entries(table, "u1", "2026-11-28") == []
    assert water.entries(table, "u2", DAY) == []


def test_deleting_removes_one_entry_and_an_unknown_id_raises(table):
    kept = water.add(table, "u1", DAY, 500, "2026-11-27T09:40:00+02:00")
    gone = water.add(table, "u1", DAY, 330, "2026-11-27T10:00:00+02:00")
    water.delete(table, "u1", DAY, gone)
    assert [e["id"] for e in water.entries(table, "u1", DAY)] == [kept]
    with pytest.raises(KeyError):
        water.delete(table, "u1", DAY, "nope")
