"""Cycle tracking records: what is kept, how a record can change, and what the action returns.

Plain tests on cycle.py and history.py; the action itself is in test_cycle_action.py.
"""

import json
from datetime import date
from zoneinfo import ZoneInfo

import pytest

from custom_components.life_dashboard.cycle import (
    CYCLE_KINDS,
    clean_cycle,
    cycle_records,
    has_cycle_records,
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
    # Also from a later payload: the same record is the same record.
    assert (
        apply_payload(
            ledger, {**payload, "timestamp": "2026-10-15T12:00:00Z"}, tz=TZ, keep_cycle=True
        ).cycle
        is False
    )
    assert json.dumps(ledger.to_dict(), sort_keys=True) == before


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
    assert prune(ledger, before=date(2024, 12, 31), tz=TZ) is False

    assert prune(ledger, before=date(2026, 1, 1), tz=TZ) is True
    assert _listed(ledger)["periods"] == [PERIOD_LISTED]
    assert _listed(ledger)["flow"] == [FLOW_LISTED]
    assert ledger.cycle["gone"] == {}
    assert prune(ledger, before=date(2026, 1, 1), tz=TZ) is False


def test_a_period_still_going_at_the_cutoff_is_kept() -> None:
    ledger = Ledger()
    across = {**PERIOD, "start_time": "2025-12-30T23:00:00Z", "end_time": "2026-01-02T23:00:00Z"}
    apply_payload(ledger, _payload(menstruation_period=[across]), tz=TZ, keep_cycle=True)
    assert prune(ledger, before=date(2026, 1, 1), tz=TZ) is False
    assert len(_listed(ledger)["periods"]) == 1


def test_a_prune_of_a_taken_over_history_still_prunes_the_records() -> None:
    """After taking over an old phone's history there are no old daily totals to prune, but
    old cycle records can still arrive with a backfill, and those have to go."""
    ledger = Ledger()
    old_flow = {**FLOW, "uuid": "flow-0", "time": "2024-12-31T23:00:00Z"}
    apply_payload(ledger, _payload(menstruation_flow=[old_flow]), tz=TZ, keep_cycle=True)
    ledger.kept_from = "2026-10-01"
    assert prune(ledger, before=date(2026, 1, 1), tz=TZ) is True
    assert _flows(ledger) == []


# --- An iPhone ---------------------------------------------------------------

# Apple Health has no record for a period. The iPhone app sends the flow days with
# HealthKit's uuids and the name of the app as source, and builds each period from them,
# under a uuid derived from its first day, so the period keeps it while it grows. Its end is
# the end of the last flow day, which for a day logged in Apple Health is that day's start.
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
    first = _iphone_flow("F1", "2026-09-30T22:00:00Z", "heavy")
    second = _iphone_flow("F2", "2026-10-01T22:00:00Z")
    third = _iphone_flow("F3", "2026-10-02T22:00:00Z", "light")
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
    """The flow day goes; the period keeps the days it had, as the docs say."""
    ledger = Ledger()
    first = _iphone_flow("F1", "2026-09-30T22:00:00Z")
    second = _iphone_flow("F2", "2026-10-01T22:00:00Z")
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
        _iphone("2026-10-03T20:00:00Z", deleted_records=_deleted("F2")),
        tz=TZ,
        keep_cycle=True,
    )
    assert [row["time"][:10] for row in _listed(ledger)["flow"]] == ["2026-10-01"]
    assert [row["end"][:10] for row in _listed(ledger)["periods"]] == ["2026-10-02"]
