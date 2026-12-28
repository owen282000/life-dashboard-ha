"""Cycle tracking records: what is kept, how a record can change, and what the action returns.

Plain tests on cycle.py and history.py; the action itself is in test_cycle_action.py.
"""

import json
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.life_dashboard.cycle import (
    CYCLE_KINDS,
    _built_uuid,
    clean_cycle,
    cycle_records,
    has_cycle_records,
    prune_cycle,
)
from custom_components.life_dashboard.history import Ledger, apply_payload, prune
from custom_components.life_dashboard.payload import APP_PACKAGE, HEALTH_ARRAYS

TZ = ZoneInfo("Europe/Amsterdam")
CYCLE_APP = "com.example.cycleapp"

# Amsterdam is two hours ahead in October, so local midnight is 22:00 UTC the day before.
# The period and the flow day sit on that edge: locally the period starts on the 1st and the
# flow day is the 2nd, while in UTC they are the 30th and the 1st.
PERIOD = {
    "start_time": "2026-09-30T22:00:00Z",
    "end_time": "2026-10-04T22:00:00Z",
    "uuid": "period-1",
    "source": CYCLE_APP,
}
FLOW = {"flow": "medium", "time": "2026-10-01T22:00:00Z", "uuid": "flow-1", "source": CYCLE_APP}
BLEEDING = {"time": "2026-10-10T08:00:00Z", "uuid": "bleeding-1", "source": CYCLE_APP}
TEST = {"result": "positive", "time": "2026-10-14T06:00:00Z", "uuid": "test-1", "source": CYCLE_APP}
# Without a source, so the entry the action returns has none either.
MUCUS = {
    "appearance": "egg_white",
    "sensation": "medium",
    "time": "2026-10-13T06:00:00Z",
    "uuid": "m",
}

PERIOD_LISTED = {
    "start": "2026-10-01T00:00:00+02:00",
    "end": "2026-10-05T00:00:00+02:00",
    "source": CYCLE_APP,
}
FLOW_LISTED = {"time": "2026-10-02T00:00:00+02:00", "flow": "medium", "source": CYCLE_APP}


def _payload(timestamp: str = "2026-10-14T12:00:00Z", **extra) -> dict:
    return {"timestamp": timestamp, "source": "health_connect", **extra}


def _listed(ledger: Ledger, **window) -> dict[str, list[dict]]:
    return cycle_records(ledger.cycle, tz=TZ, **window)


def _flows(ledger: Ledger) -> list[str]:
    return [row["flow"] for row in _listed(ledger)["flow"]]


def _deleted(*uuids: str, kind: str = "menstruation_flow") -> list[dict]:
    return [{"type": kind, "uuid": uuid} for uuid in uuids]


# --- The option ------------------------------------------------------------

# The two tests here leave keep_cycle at its default, off, as Keep cycle tracking records is
# until it is turned on. Every other test that folds a payload passes keep_cycle=True.


def test_nothing_is_kept_unless_the_option_is_on() -> None:
    """Keep cycle tracking records is off by default: the records go, as they always did."""
    ledger = Ledger()
    change = apply_payload(
        ledger,
        _payload(
            menstruation_period=[PERIOD],
            menstruation_flow=[FLOW],
        ),
        tz=TZ,
    )
    assert change.cycle is False
    assert ledger.cycle == {}
    assert "cycle" not in ledger.to_dict()


def test_with_the_option_off_a_deletion_leaves_no_trace_either() -> None:
    """With the option on, a deletion is remembered even for a record that isn't kept, so an
    older copy can't bring it back (test_a_deletion_that_overtakes_its_record_still_counts).
    With it off, nothing is remembered: the file must not show that the phone tracks a cycle
    at all."""
    ledger = Ledger()
    change = apply_payload(ledger, _payload(deleted_records=_deleted("flow-0")), tz=TZ)
    assert change.cycle is False
    assert ledger.cycle == {}
    assert "cycle" not in ledger.to_dict()


# --- What is kept ----------------------------------------------------------


def test_every_kind_is_kept_and_returned_in_its_own_list() -> None:
    """Each kind goes to its own list of the response, and nothing reaches the statistics."""
    ledger = Ledger()
    change = apply_payload(
        ledger,
        _payload(
            menstruation_period=[PERIOD],
            menstruation_flow=[FLOW],
            intermenstrual_bleeding=[BLEEDING],
            ovulation_test=[TEST],
            cervical_mucus=[MUCUS],
        ),
        tz=TZ,
        keep_cycle=True,
    )
    assert change.cycle is True
    # Nothing for the statistics: only the ledger is written.
    assert change.is_empty

    assert _listed(ledger) == {
        "periods": [PERIOD_LISTED],
        "flow": [FLOW_LISTED],
        "intermenstrual_bleeding": [{"time": "2026-10-10T10:00:00+02:00", "source": CYCLE_APP}],
        "ovulation_tests": [
            {"time": "2026-10-14T08:00:00+02:00", "result": "positive", "source": CYCLE_APP}
        ],
        "cervical_mucus": [
            {"time": "2026-10-13T08:00:00+02:00", "appearance": "egg_white", "sensation": "medium"}
        ],
    }


def test_every_cycle_kind_is_a_payload_array() -> None:
    """What is kept is what the apps send; sexual activity is the one left out."""
    kept = {kind.key for kind in CYCLE_KINDS}
    assert kept <= HEALTH_ARRAYS
    assert "sexual_activity" not in kept


def test_sexual_activity_is_not_kept() -> None:
    ledger = Ledger()
    change = apply_payload(
        ledger,
        _payload(sexual_activity=[{"protection_used": "protected", "time": FLOW["time"]}]),
        tz=TZ,
        keep_cycle=True,
    )
    assert change.cycle is False
    assert not has_cycle_records(ledger.cycle)
    assert "cycle" not in ledger.to_dict()


@pytest.mark.parametrize(
    ("sent", "kept"),
    [
        ("light", "light"),
        (" Heavy ", "heavy"),
        ("spotting", "unknown"),
        ("", "unknown"),
        (3, "unknown"),
        (None, "unknown"),
    ],
)
def test_flow_values(sent, kept: str) -> None:
    ledger = Ledger()
    record = {**FLOW, "flow": sent}
    apply_payload(ledger, _payload(menstruation_flow=[record]), tz=TZ, keep_cycle=True)
    assert _flows(ledger) == [kept]


def test_no_other_text_is_kept() -> None:
    """Only the known values and the source are kept, so no other text gets into the file."""
    ledger = Ledger()
    record = {**FLOW, "flow": "spotting", "notes": "a private note"}
    apply_payload(ledger, _payload(menstruation_flow=[record]), tz=TZ, keep_cycle=True)
    assert _flows(ledger) == ["unknown"]
    saved = json.dumps(ledger.to_dict())
    assert "spotting" not in saved
    assert "private" not in saved


def test_a_record_that_cannot_be_read_is_skipped() -> None:
    """A record that can't be read is left out, and the rest of the payload is still kept."""
    ledger = Ledger()
    apply_payload(
        ledger,
        _payload(
            menstruation_period=[
                {**PERIOD, "end_time": "2026-09-29T22:00:00Z"},  # ends before it starts
                {**PERIOD, "start_time": None},  # no start
                "not a record",
            ],
            menstruation_flow=[
                {**FLOW, "time": "2026-10-02T00:00:00", "flow": "light"},  # no time zone
                {**FLOW, "time": "yesterday", "flow": "light"},  # not a time
                {**FLOW, "uuid": "fine", "flow": "heavy"},  # a valid record
            ],
            ovulation_test={"not": "a list"},
        ),
        tz=TZ,
        keep_cycle=True,
    )
    records = ledger.cycle["records"]
    assert list(records) == ["menstruation_flow"]
    assert list(records["menstruation_flow"]) == ["fine"]
    assert records["menstruation_flow"]["fine"]["flow"] == "heavy"


def test_a_record_the_app_wrote_itself_is_skipped() -> None:
    """A record the Life Dashboard app wrote into Health Connect itself has its package as
    source; it is skipped, as for every other type."""
    ledger = Ledger()
    apply_payload(
        ledger,
        _payload(menstruation_flow=[{**FLOW, "source": APP_PACKAGE}]),
        tz=TZ,
        keep_cycle=True,
    )
    assert _flows(ledger) == []


def test_a_payload_that_is_a_test_keeps_nothing() -> None:
    """The app's connection test keeps nothing, even with records in it."""
    ledger = Ledger()
    change = apply_payload(
        ledger, _payload(test=True, menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True
    )
    assert change.cycle is False
    assert _flows(ledger) == []


# --- What get_cycle returns ------------------------------------------------


def test_every_list_is_there_before_anything_is_kept() -> None:
    """So a template can read every list without checking that it is there. The names are
    spelled out as well, since templates use them."""
    assert _listed(Ledger()) == {kind.listed: [] for kind in CYCLE_KINDS}
    assert set(_listed(Ledger())) == {
        "periods",
        "flow",
        "intermenstrual_bleeding",
        "ovulation_tests",
        "cervical_mucus",
    }


def test_each_list_is_oldest_first() -> None:
    """A period goes by its start, the other kinds by their time."""
    ledger = Ledger()
    later = {**FLOW, "uuid": "flow-2", "flow": "light", "time": "2026-10-03T22:00:00Z"}
    earlier = {**FLOW, "uuid": "flow-0", "flow": "heavy", "time": "2026-09-30T22:00:00Z"}
    period_before = {
        **PERIOD,
        "uuid": "period-0",
        "start_time": "2026-09-02T22:00:00Z",
        "end_time": "2026-09-06T22:00:00Z",
    }
    apply_payload(
        ledger,
        _payload(
            menstruation_flow=[later, FLOW, earlier], menstruation_period=[PERIOD, period_before]
        ),
        tz=TZ,
        keep_cycle=True,
    )
    assert _flows(ledger) == ["heavy", "medium", "light"]
    assert [row["start"] for row in _listed(ledger)["periods"]] == [
        "2026-09-03T00:00:00+02:00",
        PERIOD_LISTED["start"],
    ]


def test_a_window_takes_each_record_by_its_local_day() -> None:
    ledger = Ledger()
    # 23:30 in UTC on 2 October is 01:30 on 3 October in Amsterdam.
    late = {**FLOW, "uuid": "late", "flow": "light", "time": "2026-10-02T23:30:00Z"}
    apply_payload(ledger, _payload(menstruation_flow=[FLOW, late]), tz=TZ, keep_cycle=True)

    def flows(**window) -> list[str]:
        return [row["flow"] for row in _listed(ledger, **window)["flow"]]

    assert flows(start=date(2026, 10, 3)) == ["light"]
    assert flows(end=date(2026, 10, 2)) == ["medium"]
    assert flows(start=date(2026, 10, 2), end=date(2026, 10, 2)) == ["medium"]
    assert flows(start=date(2026, 10, 4)) == []


def test_a_period_is_in_a_window_when_any_of_its_days_is() -> None:
    """So one that began before the window, or is still going at its end, is in it."""
    ledger = Ledger()
    apply_payload(ledger, _payload(menstruation_period=[PERIOD]), tz=TZ, keep_cycle=True)

    def periods(start: date, end: date) -> list[dict]:
        return _listed(ledger, start=start, end=end)["periods"]

    assert periods(date(2026, 10, 3), date(2026, 10, 31)) == [PERIOD_LISTED]
    assert periods(date(2026, 9, 1), date(2026, 10, 1)) == [PERIOD_LISTED]
    assert periods(date(2026, 10, 2), date(2026, 10, 3)) == [PERIOD_LISTED]
    assert periods(date(2026, 9, 1), date(2026, 9, 30)) == []
    assert periods(date(2026, 10, 6), date(2026, 10, 31)) == []


# --- Repeats and edits -----------------------------------------------------


def test_a_record_that_arrives_again_changes_nothing() -> None:
    """The same records again, as a backfill sends them, change nothing and write nothing."""
    ledger = Ledger()
    payload = _payload(menstruation_period=[PERIOD], menstruation_flow=[FLOW])
    assert apply_payload(ledger, payload, tz=TZ, keep_cycle=True).cycle is True
    before = json.dumps(ledger.to_dict(), sort_keys=True)
    assert apply_payload(ledger, payload, tz=TZ, keep_cycle=True).cycle is False
    assert json.dumps(ledger.to_dict(), sort_keys=True) == before


def test_a_repeat_from_a_later_payload_only_moves_its_moment() -> None:
    """The phone still had the record then, so a deletion made before that, which arrives
    last, is about an earlier version. Nothing to report: what is returned stays the same."""
    ledger = Ledger()
    apply_payload(ledger, _payload(menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True)
    again = _payload("2026-10-14T16:00:00Z", menstruation_flow=[FLOW])
    assert apply_payload(ledger, again, tz=TZ, keep_cycle=True).cycle is False
    late = _payload("2026-10-14T14:00:00Z", deleted_records=_deleted("flow-1"))
    assert apply_payload(ledger, late, tz=TZ, keep_cycle=True).cycle is False
    assert _listed(ledger)["flow"] == [FLOW_LISTED]


def test_a_record_without_a_uuid_is_not_kept_twice() -> None:
    ledger = Ledger()
    no_uuid_entry = {key: value for key, value in FLOW.items() if key != "uuid"}
    apply_payload(ledger, _payload(menstruation_flow=[no_uuid_entry]), tz=TZ, keep_cycle=True)
    apply_payload(ledger, _payload(menstruation_flow=[no_uuid_entry]), tz=TZ, keep_cycle=True)
    assert _listed(ledger)["flow"] == [FLOW_LISTED]  # one record, not two


def test_an_edited_record_replaces_itself() -> None:
    """A period that grows by a day comes again under the same uuid."""
    ledger = Ledger()
    apply_payload(ledger, _payload(menstruation_period=[PERIOD]), tz=TZ, keep_cycle=True)
    longer = {**PERIOD, "end_time": "2026-10-05T22:00:00Z"}
    change = apply_payload(
        ledger,
        _payload("2026-10-15T12:00:00Z", menstruation_period=[longer]),
        tz=TZ,
        keep_cycle=True,
    )
    assert change.cycle is True
    assert [row["end"] for row in _listed(ledger)["periods"]] == ["2026-10-06T00:00:00+02:00"]


def test_an_older_payload_does_not_replace_a_newer_version() -> None:
    ledger = Ledger()
    heavy = {**FLOW, "flow": "heavy"}
    apply_payload(
        ledger, _payload("2026-10-14T14:00:00Z", menstruation_flow=[heavy]), tz=TZ, keep_cycle=True
    )
    change = apply_payload(
        ledger, _payload("2026-10-14T13:00:00Z", menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True
    )
    assert change.cycle is False
    assert _flows(ledger) == ["heavy"]


# --- Deletions -------------------------------------------------------------


def test_a_deletion_takes_the_record_of_its_kind_away() -> None:
    """A deletion names a type and a uuid, and both have to match."""
    ledger = Ledger()
    apply_payload(
        ledger, _payload(menstruation_flow=[FLOW], cervical_mucus=[MUCUS]), tz=TZ, keep_cycle=True
    )
    # The same uuid, but another type: nothing is deleted.
    apply_payload(
        ledger,
        _payload("2026-10-15T12:00:00Z", deleted_records=_deleted("flow-1", kind="sleep")),
        tz=TZ,
        keep_cycle=True,
    )
    assert _flows(ledger) == ["medium"]

    # Both match: the flow record goes, the mucus record stays.
    change = apply_payload(
        ledger,
        _payload("2026-10-15T12:05:00Z", deleted_records=_deleted("flow-1")),
        tz=TZ,
        keep_cycle=True,
    )
    assert change.cycle is True
    assert _flows(ledger) == []
    assert len(_listed(ledger)["cervical_mucus"]) == 1


def test_an_older_payload_does_not_bring_a_deleted_record_back() -> None:
    """A payload that waited in the outbox arrives after the deletion made later."""
    ledger = Ledger()
    apply_payload(
        ledger, _payload("2026-10-14T12:00:00Z", menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True
    )
    apply_payload(
        ledger,
        _payload("2026-10-14T14:00:00Z", deleted_records=_deleted("flow-1")),
        tz=TZ,
        keep_cycle=True,
    )
    apply_payload(
        ledger, _payload("2026-10-14T13:00:00Z", menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True
    )
    assert _flows(ledger) == []
    assert list(ledger.cycle["gone"]["menstruation_flow"]) == ["flow-1"]

    # A payload made after the deletion has the record again: it is kept, and the deletion
    # is forgotten.
    apply_payload(
        ledger, _payload("2026-10-14T15:00:00Z", menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True
    )
    assert _flows(ledger) == ["medium"]
    assert ledger.cycle["gone"] == {}


def test_a_deletion_that_overtakes_its_record_still_counts() -> None:
    """The deletion comes first, for a record not kept yet. It is remembered, and the older
    payload with the record, which waited in the outbox, doesn't bring the record in."""
    ledger = Ledger()
    apply_payload(
        ledger,
        _payload("2026-10-14T14:00:00Z", deleted_records=_deleted("flow-1")),
        tz=TZ,
        keep_cycle=True,
    )
    apply_payload(
        ledger, _payload("2026-10-14T13:00:00Z", menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True
    )
    assert _flows(ledger) == []


def test_an_older_deletion_does_not_take_a_newer_record() -> None:
    ledger = Ledger()
    apply_payload(
        ledger, _payload("2026-10-14T14:00:00Z", menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True
    )
    apply_payload(
        ledger,
        _payload("2026-10-14T13:00:00Z", deleted_records=_deleted("flow-1")),
        tz=TZ,
        keep_cycle=True,
    )
    assert _flows(ledger) == ["medium"]


def test_a_deletion_and_a_record_in_one_payload_keeps_the_record() -> None:
    """Fitbit deletes a record and writes it again under the same uuid, and app versions
    before 1.21.1 sent both in one payload. The record wins."""
    ledger = Ledger()
    apply_payload(
        ledger,
        _payload(menstruation_flow=[FLOW], deleted_records=_deleted("flow-1")),
        tz=TZ,
        keep_cycle=True,
    )
    assert _flows(ledger) == ["medium"]


# --- The file and pruning --------------------------------------------------


def test_a_ledger_with_records_is_written_and_read_back() -> None:
    ledger = Ledger()
    apply_payload(
        ledger,
        _payload(menstruation_period=[PERIOD], menstruation_flow=[FLOW], cervical_mucus=[MUCUS]),
        tz=TZ,
        keep_cycle=True,
    )
    apply_payload(
        ledger,
        _payload("2026-10-15T12:00:00Z", deleted_records=_deleted("never-kept")),
        tz=TZ,
        keep_cycle=True,
    )
    data = json.loads(json.dumps(ledger.to_dict()))
    again = Ledger.from_dict(data)
    assert again.cycle == ledger.cycle
    assert _listed(again) == _listed(ledger)
    assert set(data["cycle"]["gone"]["menstruation_flow"]) == {"never-kept"}


def test_a_ledger_without_records_writes_none() -> None:
    assert "cycle" not in Ledger().to_dict()
    assert Ledger.from_dict({"days": {}}).cycle == {}


def test_a_row_that_cannot_be_read_is_dropped_not_fatal() -> None:
    """One bad row in the file must not make every later payload fail."""
    good = {"time": 1_790_000_000.0, "flow": "medium"}
    store = clean_cycle(
        {
            "records": {
                "menstruation_flow": {
                    "good": good,
                    "no-time": {"flow": "medium"},
                    "odd-value": {"time": 1_790_000_000.0, "flow": "spotting"},
                    "not-a-row": [1, 2],
                    "a-list": {"time": 1_790_000_000.0, "flow": ["medium"]},
                    "odd-at": {**good, "at": "x"},
                    "odd-source": {**good, "source": 3},
                    "too-far": {**good, "time": 1e300},
                    "too-big": {**good, "time": 10**400},
                },
                "menstruation_period": {"backwards": {"start": 2.0, "end": 1.0}},
                "sexual_activity": {"x": {"time": 1.0}},
            },
            "gone": {"menstruation_flow": {"a": 1.0, "b": "later"}, "nope": {"c": 1.0}},
        }
    )
    assert store == {
        "records": {"menstruation_flow": {"good": good}},
        "gone": {"menstruation_flow": {"a": 1.0}},
    }
    assert clean_cycle(None) == {}
    assert clean_cycle({"records": "nonsense"}) == {"records": {}, "gone": {}}


def _prune(ledger: Ledger, before: date) -> bool:
    return prune_cycle(ledger.cycle, before=before, tz=TZ)


def test_pruning_lets_old_records_and_old_deletions_go() -> None:
    ledger = Ledger()
    old_period = {
        **PERIOD,
        "uuid": "period-0",
        "start_time": "2024-12-30T23:00:00Z",
        "end_time": "2025-01-03T23:00:00Z",
    }
    old_flow = {**FLOW, "uuid": "flow-0", "time": "2024-12-31T23:00:00Z"}
    apply_payload(
        ledger,
        _payload(menstruation_period=[old_period, PERIOD], menstruation_flow=[old_flow, FLOW]),
        tz=TZ,
        keep_cycle=True,
    )
    apply_payload(
        ledger,
        _payload("2025-06-01T12:00:00Z", deleted_records=_deleted("never-kept")),
        tz=TZ,
        keep_cycle=True,
    )
    assert _prune(ledger, date(2024, 12, 31)) is False

    assert _prune(ledger, date(2026, 1, 1)) is True
    assert _listed(ledger)["periods"] == [PERIOD_LISTED]
    assert _listed(ledger)["flow"] == [FLOW_LISTED]
    assert ledger.cycle["gone"] == {}
    assert _prune(ledger, date(2026, 1, 1)) is False


def test_a_period_still_going_at_the_cutoff_is_kept() -> None:
    ledger = Ledger()
    across = {**PERIOD, "start_time": "2025-12-30T23:00:00Z", "end_time": "2026-01-02T23:00:00Z"}
    apply_payload(ledger, _payload(menstruation_period=[across]), tz=TZ, keep_cycle=True)
    assert _prune(ledger, date(2026, 1, 1)) is False
    assert len(_listed(ledger)["periods"]) == 1


def test_a_prune_of_the_statistics_leaves_the_records() -> None:
    """It counts from the newest day in the ledger; the records go by today, on their own
    (test_cycle_action.py)."""
    ledger = Ledger()
    apply_payload(ledger, _payload(menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True)
    assert prune(ledger, before=date(2027, 1, 1), tz=TZ) is False
    assert _listed(ledger)["flow"] == [FLOW_LISTED]


# --- Odd payloads and clocks -------------------------------------------------


@pytest.mark.parametrize("keep_cycle", [True, False])
@pytest.mark.parametrize(
    "entry",
    [{"type": ["sleep"], "uuid": "x"}, {"type": "hydration", "uuid": ["x"]}, {"type": {}}, 3],
)
def test_a_deletion_that_cannot_be_read_is_skipped(entry, keep_cycle: bool) -> None:
    ledger = Ledger()
    payload = _payload(menstruation_flow=[FLOW], deleted_records=[entry])
    apply_payload(ledger, payload, tz=TZ, keep_cycle=keep_cycle)
    assert _flows(ledger) == (["medium"] if keep_cycle else [])


def test_a_record_from_the_future_is_skipped() -> None:
    """A day ahead is still possible, for a phone that is in a time zone further east."""
    ledger = Ledger()
    now = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
    far = {**FLOW, "uuid": "far", "time": "9999-12-31T23:59:59Z"}
    soon = {**FLOW, "uuid": "soon", "time": "2026-10-02T13:00:00Z"}
    endless = {**PERIOD, "end_time": "9999-12-31T23:59:59Z"}
    apply_payload(
        ledger,
        _payload(
            "2026-10-01T12:00:00Z",
            menstruation_flow=[FLOW, far, soon],
            menstruation_period=[endless],
        ),
        tz=TZ,
        now=now,
        keep_cycle=True,
    )
    assert _listed(ledger)["flow"] == [FLOW_LISTED]
    assert _listed(ledger)["periods"] == []


def test_a_time_from_before_1970_is_skipped() -> None:
    """The year 1 has no local time west of UTC, and the action would fail on it."""
    ledger = Ledger()
    flow = {**FLOW, "uuid": "old", "time": "0001-01-01T00:00:00Z"}
    period = {**PERIOD, "start_time": "0001-01-01T00:00:00Z"}
    apply_payload(
        ledger,
        _payload(menstruation_flow=[FLOW, flow], menstruation_period=[period]),
        tz=TZ,
        keep_cycle=True,
    )
    listed = cycle_records(ledger.cycle, tz=ZoneInfo("America/New_York"))
    assert len(listed["flow"]) == 1
    assert listed["periods"] == []


def test_a_phone_whose_clock_ran_ahead_can_still_edit_and_delete() -> None:
    """A payload from 2099 counts as made when it arrived, so the ones after the clock was
    set right are newer."""
    ledger = Ledger()

    def sync(timestamp: str, hour: int, **extra) -> None:
        now = datetime(2026, 10, 14, hour, 0, tzinfo=UTC)
        payload = _payload(timestamp, **extra)
        apply_payload(ledger, payload, tz=TZ, now=now, keep_cycle=True)

    other = {**FLOW, "uuid": "flow-2", "flow": "light"}
    sync("2099-01-01T00:00:00Z", 12, menstruation_flow=[FLOW, other])
    sync(
        "2026-10-14T13:00:00Z",
        13,
        menstruation_flow=[{**FLOW, "flow": "heavy"}],
        deleted_records=_deleted("flow-2"),
    )
    assert _flows(ledger) == ["heavy"]


# --- An iPhone ---------------------------------------------------------------

# Apple Health has no record for a period. The iPhone app sends the flow days with
# HealthKit's uuids and the name of the app as source, and builds each period from them,
# under a uuid derived from its first day, so the period keeps it while it grows. Its end is
# the end of the last flow day, which for a day logged in Apple Health is that day's start.
# IPHONE_PERIOD belongs to the flow day `flow-1`.
IPHONE_APP = "Cycle App"
IPHONE_PERIOD = "306D9EAF-B128-58ED-BDAB-DD39EF5F157B"


def _iphone_flow(uuid: str, time: str, flow: str = "medium") -> dict:
    return {"flow": flow, "time": time, "uuid": uuid, "source": IPHONE_APP}


def _iphone_period(start: str, end: str) -> dict:
    return {"start_time": start, "end_time": end, "uuid": IPHONE_PERIOD, "source": IPHONE_APP}


def _iphone(timestamp: str, **extra) -> dict:
    return {"timestamp": timestamp, "source": "healthkit_ios", **extra}


def test_an_iphone_period_grows_with_its_flow_days() -> None:
    ledger = Ledger()
    first = _iphone_flow("flow-1", "2026-09-30T22:00:00Z", "heavy")
    second = _iphone_flow("flow-2", "2026-10-01T22:00:00Z")
    third = _iphone_flow("flow-3", "2026-10-02T22:00:00Z", "light")
    apply_payload(
        ledger,
        _iphone(
            "2026-10-02T20:00:00Z",
            menstruation_flow=[first, second],
            menstruation_period=[_iphone_period(first["time"], second["time"])],
        ),
        tz=TZ,
        keep_cycle=True,
    )
    # The next sync reads the day just logged, and sends the period with it again, longer.
    apply_payload(
        ledger,
        _iphone(
            "2026-10-03T20:00:00Z",
            menstruation_flow=[third],
            menstruation_period=[_iphone_period(first["time"], third["time"])],
        ),
        tz=TZ,
        keep_cycle=True,
    )

    listed = _listed(ledger)
    assert listed["periods"] == [
        {
            "start": "2026-10-01T00:00:00+02:00",
            "end": "2026-10-03T00:00:00+02:00",
            "source": IPHONE_APP,
        }
    ]
    assert [(row["time"][:10], row["flow"]) for row in listed["flow"]] == [
        ("2026-10-01", "heavy"),
        ("2026-10-02", "medium"),
        ("2026-10-03", "light"),
    ]
    # The end is the start of the last day, and that day is still the period's.
    assert _listed(ledger, start=date(2026, 10, 3))["periods"] == listed["periods"]
    # A day on its own is a period that starts and ends at once.
    single = _iphone_period("2026-10-30T23:00:00Z", "2026-10-30T23:00:00Z")
    apply_payload(
        ledger,
        _iphone("2026-10-31T20:00:00Z", menstruation_period=[{**single, "uuid": "P2"}]),
        tz=TZ,
        keep_cycle=True,
    )
    assert [row["start"][:10] for row in _listed(ledger)["periods"]] == [
        "2026-10-01",
        "2026-10-31",
    ]
    assert [row["end"][:10] for row in _listed(ledger)["periods"]] == [
        "2026-10-03",
        "2026-10-31",
    ]


def test_an_iphone_names_a_deleted_flow_day_but_never_a_period() -> None:
    """The flow day goes, and the period no longer has it either."""
    ledger = Ledger()
    first = _iphone_flow("flow-1", "2026-09-30T22:00:00Z")
    second = _iphone_flow("flow-2", "2026-10-01T22:00:00Z")
    apply_payload(
        ledger,
        _iphone(
            "2026-10-02T20:00:00Z",
            menstruation_flow=[first, second],
            menstruation_period=[_iphone_period(first["time"], second["time"])],
        ),
        tz=TZ,
        keep_cycle=True,
    )
    apply_payload(
        ledger,
        _iphone("2026-10-03T20:00:00Z", deleted_records=_deleted("flow-2")),
        tz=TZ,
        keep_cycle=True,
    )
    assert [row["time"][:10] for row in _listed(ledger)["flow"]] == ["2026-10-01"]
    assert [row["end"][:10] for row in _listed(ledger)["periods"]] == ["2026-10-01"]


def test_the_uuid_of_an_iphone_period() -> None:
    """Fixed values from the iPhone app and the protocol's vector `ios-period-new-uuid`."""
    assert _built_uuid("flow-1") == IPHONE_PERIOD
    first = "0F7C3B92-5E1A-4D68-B2C7-4A9E8D1F6053"
    assert _built_uuid(first) == "30F5B8F5-5D1C-5977-886E-81935B192986"


# The tests below write a sync as days of November 2026. A flow day is (day, uuid), or only
# the day; a period is (first day, last day, uuid of its first flow day), or without the uuid.


def _nov(day: int) -> str:
    """The start of a day in Amsterdam, as the app sends it."""
    local = datetime(2026, 11, day, tzinfo=TZ)
    return local.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _sync(ledger: Ledger, minute: int | None, *, flows=(), periods=(), deleted=()) -> bool:
    """One payload of an iPhone, made on 25 November at this minute past noon; None sends no
    timestamp. All of them arrive that evening."""
    flows = [flow if isinstance(flow, tuple) else (flow, f"flow-{flow}") for flow in flows]
    periods = [span if len(span) == 3 else (*span, f"flow-{span[0]}") for span in periods]
    payload = _iphone(
        f"2026-11-25T12:{minute:02}:00Z" if minute is not None else None,
        menstruation_flow=[_iphone_flow(uuid, _nov(day)) for day, uuid in flows],
        menstruation_period=[
            {**_iphone_period(_nov(first), _nov(last)), "uuid": _built_uuid(uuid)}
            for first, last, uuid in periods
        ],
        deleted_records=_deleted(*(f"flow-{item}" for item in deleted)),
    )
    now = datetime(2026, 11, 25, 20, 0, tzinfo=UTC)
    return apply_payload(ledger, payload, tz=TZ, now=now, keep_cycle=True).cycle


def _logged(first: int, last: int) -> list[dict]:
    """A period as it is logged: each day a sync with that flow day, and the period the app
    builds from it and the 14 days before."""
    return [
        {"flows": [day], "periods": [(max(first, day - 14), day)]} for day in range(first, last + 1)
    ]


def _spans(ledger: Ledger, **window) -> list[tuple[int, int]]:
    """The periods as (first day, last day)."""
    periods = _listed(ledger, **window)["periods"]
    return [(int(row["start"][8:10]), int(row["end"][8:10])) for row in periods]


NEW_FIRST_DAY = {"flows": [(16, "new")], "periods": [(16, 17, "new")]}
#: Flow on the 1st, 3rd and 5th: one period, as no gap is over 48 hours.
EVERY_OTHER_DAY = [{"flows": [day], "periods": [(1, day)]} for day in (1, 3, 5)]
#: The option was turned on on the 3rd: the app sends the whole period, but not its first days.
FROM_THE_THIRD = [{"flows": [day], "periods": [(1, day)]} for day in (3, 4, 5, 6)]


@pytest.mark.parametrize(
    ("syncs", "expected"),
    [
        pytest.param([*_logged(16, 17), {"deleted": [16, 17]}], [], id="every day deleted"),
        pytest.param(
            [*_logged(16, 17), {"deleted": [16]}, {"deleted": [17]}], [], id="deleted one by one"
        ),
        pytest.param([*_logged(16, 17), {"deleted": [16]}], [(17, 17)], id="first day deleted"),
        pytest.param([*_logged(16, 17), {"deleted": [17]}], [(16, 16)], id="last day deleted"),
        pytest.param(
            [*_logged(1, 3), {"deleted": [2]}], [(1, 3)], id="middle day deleted, 48 hours left"
        ),
        pytest.param(
            [*EVERY_OTHER_DAY, {"deleted": [3]}],
            [(1, 1), (5, 5)],
            id="middle day deleted, more than 48 hours left",
        ),
        pytest.param(
            [*EVERY_OTHER_DAY, {"deleted": [3], "flows": [6], "periods": [(5, 6)]}],
            [(1, 1), (5, 6)],
            id="middle day deleted and the second part grew",
        ),
        pytest.param(
            [*_logged(16, 17), {"flows": [15], "periods": [(15, 17)]}],
            [(15, 17)],
            id="earlier day logged",
        ),
        pytest.param(
            [*_logged(16, 17), {"deleted": [16], **NEW_FIRST_DAY}],
            [(16, 17)],
            id="first day edited",
        ),
        pytest.param(
            [*_logged(16, 17), {"deleted": [16]}, NEW_FIRST_DAY],
            [(16, 17)],
            id="first day edited, the deletion before it",
        ),
        pytest.param(
            [*_logged(16, 17), NEW_FIRST_DAY, {"deleted": [16]}],
            [(16, 17)],
            id="first day edited, the deletion after it",
        ),
        pytest.param(
            [
                *_logged(16, 17),
                {"deleted": [16, 17], "flows": [(16, "a"), (17, "b")], "periods": [(16, 17, "a")]},
            ],
            [(16, 17)],
            id="imported again under new ids",
        ),
        pytest.param(
            [*_logged(16, 17), {"deleted": [17], "periods": [(16, 16)]}],
            [(16, 16)],
            id="last day deleted and the period sent again",
        ),
        pytest.param(
            [*_logged(1, 2), *_logged(6, 7), {"flows": [4], "periods": [(1, 7)]}],
            [(1, 7)],
            id="gap between two periods filled",
        ),
        # Longer than the 14 days the app reads around a change: it sends only a part.
        pytest.param(_logged(1, 20), [(1, 20)], id="20 days"),
        pytest.param(
            [*_logged(1, 20), {"deleted": [3], "flows": [(3, "new")], "periods": [(1, 16)]}],
            [(1, 20)],
            id="20 days, the 3rd edited",
        ),
        pytest.param(
            [*_logged(1, 20), {"deleted": [1], "flows": [(1, "new")], "periods": [(1, 14, "new")]}],
            [(1, 20)],
            id="20 days, the 1st edited",
        ),
        pytest.param(
            [
                *_logged(1, 20),
                {
                    "deleted": [2, 18],
                    "flows": [(2, "a"), (18, "b")],
                    "periods": [(1, 15), (4, 20)],
                },
            ],
            [(1, 20)],
            id="20 days, the 2nd and the 18th edited",
        ),
        pytest.param(
            [
                *_logged(1, 20),
                {"flows": [1, 2, 3], "periods": [(1, 15)]},
                {"flows": [4, 5, 6], "periods": [(1, 17)]},
            ],
            [(1, 20)],
            id="20 days, Send history halfway",
        ),
        pytest.param([*_logged(1, 20), {"deleted": [1]}], [(2, 20)], id="20 days, the 1st deleted"),
        pytest.param(
            [*_logged(1, 20), {"deleted": [10, 11]}],
            [(1, 9), (12, 20)],
            id="20 days, two in the middle deleted",
        ),
        pytest.param(FROM_THE_THIRD, [(1, 6)], id="option halfway"),
        pytest.param([*FROM_THE_THIRD, {"deleted": [3]}], [(1, 6)], id="option halfway, 3rd gone"),
        pytest.param([*FROM_THE_THIRD, {"deleted": [6]}], [(1, 5)], id="option halfway, last gone"),
        pytest.param(
            [*FROM_THE_THIRD, {"deleted": [5, 6]}], [(1, 4)], id="option halfway, last two gone"
        ),
        # The start is no longer known: the 2nd, which is not held, may be a flow day.
        pytest.param([*FROM_THE_THIRD, {"deleted": [1]}], [(3, 6)], id="option halfway, 1st gone"),
        pytest.param(
            [{"flows": [5], "periods": [(1, 5)]}, {"deleted": [5]}],
            [(1, 4)],
            id="option on the last day, and that day gone",
        ),
        # One sample can cover a whole period: only the period says where it ends.
        pytest.param([{"flows": [10], "periods": [(10, 14)]}], [(10, 14)], id="one long sample"),
        pytest.param(
            [{"flows": [10], "periods": [(10, 14)]}, {"deleted": [10]}],
            [],
            id="one long sample deleted",
        ),
        # Samples of 24 hours: the period ends at the end of the 3rd, which is the 4th at 0:00.
        pytest.param([{"flows": [1, 2, 3], "periods": [(1, 4)]}], [(1, 4)], id="24-hour samples"),
        pytest.param(
            [{"flows": [1, 2, 3], "periods": [(1, 4)]}, {"deleted": [3]}],
            [(1, 2)],
            id="24-hour samples, last day deleted",
        ),
        pytest.param(
            [{"flows": [3], "periods": [(1, 4)]}, {"deleted": [3]}],
            [(1, 2)],
            id="24-hour samples, option on the last day, and that day gone",
        ),
    ],
)
def test_an_iphone_period_follows_its_flow_days(syncs, expected) -> None:
    ledger = Ledger()
    for minute, sync in enumerate(syncs):
        _sync(ledger, minute, **sync)
    assert _spans(ledger) == expected
    # And the same after a restart, or without timestamps, when what arrives last wins.
    assert _spans(Ledger.from_dict(json.loads(json.dumps(ledger.to_dict())))) == expected
    timeless = Ledger()
    for sync in syncs:
        _sync(timeless, None, **sync)
    assert _spans(timeless) == expected


BOTH_DAYS = {"flows": [16, 17], "periods": [(16, 17)]}
FOUR_DAYS = list(enumerate(_logged(1, 4), start=1))
FIFTH_DAY = {"flows": [5], "periods": [(1, 5)]}


@pytest.mark.parametrize(
    ("syncs", "expected"),
    [
        pytest.param([(9, {"deleted": [16, 17]}), (1, BOTH_DAYS)], [], id="both days deleted"),
        pytest.param([(9, {"deleted": [16]}), (1, BOTH_DAYS)], [(17, 17)], id="first deleted"),
        pytest.param([(9, {"deleted": [17]}), (1, BOTH_DAYS)], [(16, 16)], id="last deleted"),
        pytest.param(
            [*FOUR_DAYS, (9, {"deleted": [1, 2, 3, 4]}), FOUR_DAYS[3]],
            [],
            id="four days deleted, the fourth payload again",
        ),
        pytest.param(
            [*FOUR_DAYS, (9, {"deleted": [1, 2, 3, 4]}), (5, FIFTH_DAY)],
            [(5, 5)],
            id="four days deleted, then a late fifth",
        ),
        pytest.param(
            [*FOUR_DAYS, (9, {"deleted": [2, 3, 4]}), (5, FIFTH_DAY)],
            [(1, 1), (5, 5)],
            id="three of four days deleted, then a late fifth",
        ),
        pytest.param(
            [(9, {"deleted": [2, 3]}), *FOUR_DAYS[:2], (5, FIFTH_DAY)],
            [(1, 1), (5, 5)],
            id="the deletion before everything else",
        ),
        pytest.param(
            [(9, {"flows": [15, 16, 17], "periods": [(15, 17)]}), (1, BOTH_DAYS)],
            [(15, 17)],
            id="older period after a newer one",
        ),
        pytest.param(
            [(1, BOTH_DAYS), (9, BOTH_DAYS), (5, {"deleted": [16, 17]})],
            [(16, 17)],
            id="older deletion after the period was sent again",
        ),
        pytest.param([(1, BOTH_DAYS), (1, {"deleted": [16]})], [(17, 17)], id="same moment"),
    ],
)
def test_an_iphone_payload_that_arrives_out_of_order(syncs, expected) -> None:
    """The number is the minute the payload was made; the list is the order of arrival."""
    ledger = Ledger()
    for minute, sync in syncs:
        _sync(ledger, minute, **sync)
    assert _spans(ledger) == expected


def test_a_window_takes_the_whole_iphone_period() -> None:
    """Also when no part the app sent has a day in the window, and how the parts are kept is
    no part of the response."""
    ledger = Ledger()
    for minute, sync in enumerate([*_logged(1, 20), {"deleted": [10]}]):
        _sync(ledger, minute, **sync)
    assert _spans(ledger, start=date(2026, 11, 10), end=date(2026, 11, 10)) == [(1, 20)]
    assert _spans(ledger, start=date(2026, 11, 21)) == []
    listed = _listed(ledger)
    assert listed["periods"][0].keys() == {"start", "end", "source"}
    assert listed["flow"][0].keys() == {"time", "flow", "source"}


def test_an_iphone_period_that_gets_an_earlier_day_from_another_app() -> None:
    """The period goes by the app of its first day, so its source changes with it."""
    ledger = Ledger()
    _sync(ledger, 1, **BOTH_DAYS)
    earlier = {**_iphone_flow("flow-15", _nov(15)), "source": "Health"}
    period = {
        "start_time": _nov(15),
        "end_time": _nov(17),
        "uuid": _built_uuid("flow-15"),
        "source": "Health",
    }
    apply_payload(
        ledger,
        _iphone("2026-11-25T09:00:00Z", menstruation_flow=[earlier], menstruation_period=[period]),
        tz=TZ,
        keep_cycle=True,
    )
    assert _spans(ledger) == [(15, 17)]
    assert _listed(ledger)["periods"][0]["source"] == "Health"

    # Without that day, the source is that of the first day left.
    _sync(ledger, 9, deleted=[15])
    assert _spans(ledger) == [(16, 17)]
    assert _listed(ledger)["periods"][0]["source"] == IPHONE_APP


def test_an_iphone_period_without_a_uuid_comes_from_the_flow_days() -> None:
    """The app sent no uuid before 1.5.0. Such a period could never be replaced or deleted, so
    it is not kept."""
    ledger = Ledger()
    for minute, last in enumerate((1, 2, 3)):
        apply_payload(
            ledger,
            _iphone(
                f"2026-11-25T12:{minute:02}:00Z",
                menstruation_flow=[{"flow": "medium", "time": _nov(last)}],
                menstruation_period=[{"start_time": _nov(1), "end_time": _nov(last)}],
            ),
            tz=TZ,
            keep_cycle=True,
        )
    assert _spans(ledger) == [(1, 3)]
    assert list(ledger.cycle["records"]) == ["menstruation_flow"]


def test_an_android_period_goes_by_its_uuid_only() -> None:
    """There a period is a record of its own. Two apps can each have one for the same days,
    and a deleted flow day says nothing about it."""
    ledger = Ledger()
    other = {**PERIOD, "uuid": "period-2", "source": "com.example.other"}
    apply_payload(
        ledger,
        _payload(menstruation_period=[PERIOD], menstruation_flow=[FLOW]),
        tz=TZ,
        keep_cycle=True,
    )
    apply_payload(
        ledger,
        _payload(
            "2026-10-15T12:00:00Z",
            menstruation_period=[other],
            deleted_records=_deleted("flow-1"),
        ),
        tz=TZ,
        keep_cycle=True,
    )
    assert _listed(ledger)["periods"] == [
        PERIOD_LISTED,
        {**PERIOD_LISTED, "source": "com.example.other"},
    ]
    assert set(ledger.cycle["gone"]) == {"menstruation_flow"}


def test_the_flow_of_an_android_phone_makes_no_period() -> None:
    ledger = Ledger()
    apply_payload(ledger, _payload(menstruation_flow=[FLOW]), tz=TZ, keep_cycle=True)
    assert _listed(ledger)["periods"] == []
