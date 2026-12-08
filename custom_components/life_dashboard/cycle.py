"""Cycle tracking: periods, flow, bleeding between periods, ovulation tests and cervical
mucus, kept as records.

A single value can't represent them honestly, so they get no sensor and no statistic. The
ledger keeps the records instead, by uuid and with the same retention as the sessions.
`cycle_records` returns them for the action `life_dashboard.get_cycle`, so that cards,
templates and scripts can work out a cycle day or a phase themselves.

Sexual activity is not kept: it says nothing about the cycle, and nothing is kept just in
case.

The ledger keeps what is in `Ledger.cycle`:

records: payload key -> identity -> the record: its time, or a period's start and end, in
seconds since the epoch, its values, the app that wrote it (source) and the moment of the
payload it came with (at).
gone: payload key -> identity -> at of the deletion, so a payload made before it cannot
bring the record back, even when it arrives after the deletion.

Nothing here imports from Home Assistant.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, tzinfo
from typing import Any, Final

from .payload import is_own_record, parse_instant

UNKNOWN: Final = "unknown"


@dataclass(frozen=True)
class CycleKind:
    """One kind of cycle record: its payload key, its list in the response and its values."""

    key: str
    listed: str
    #: Field -> the values it can have, as the apps send them. Anything else is unknown.
    values: dict[str, frozenset[str]]
    #: A period has a start and an end; the others have a time.
    interval: bool = False


CYCLE_KINDS: Final[tuple[CycleKind, ...]] = (
    CycleKind("menstruation_period", "periods", {}, interval=True),
    CycleKind(
        "menstruation_flow",
        "flow",
        {"flow": frozenset({"light", "medium", "heavy", UNKNOWN})},
    ),
    CycleKind("intermenstrual_bleeding", "intermenstrual_bleeding", {}),
    CycleKind(
        "ovulation_test",
        "ovulation_tests",
        {"result": frozenset({"positive", "high", "negative", "inconclusive", UNKNOWN})},
    ),
    CycleKind(
        "cervical_mucus",
        "cervical_mucus",
        {
            "appearance": frozenset(
                {"dry", "sticky", "creamy", "watery", "egg_white", "unusual", UNKNOWN}
            ),
            "sensation": frozenset({"light", "medium", "heavy", UNKNOWN}),
        },
    ),
)

_KINDS: Final[dict[str, CycleKind]] = {kind.key: kind for kind in CYCLE_KINDS}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _instant(value: Any) -> datetime | None:
    try:
        return parse_instant(value)
    except ValueError:
        return None


def _value(raw: Any, allowed: frozenset[str]) -> str:
    """A value the apps send, or unknown: no other text of a payload is ever kept."""
    if not isinstance(raw, str):
        return UNKNOWN
    value = raw.strip().lower()
    return value if value in allowed else UNKNOWN


def _seconds(moment: datetime) -> float:
    return round(moment.timestamp(), 3)


def _read(kind: CycleKind, record: Any) -> tuple[str, dict[str, Any]] | None:
    """A record's identity and row, or None when it cannot be read.

    A record without a uuid is stored under its times and values, which identify it well
    enough for the only case that matters: the same batch arriving again.
    """
    if not isinstance(record, dict) or is_own_record(record):
        return None
    row: dict[str, Any]
    if kind.interval:
        start = _instant(record.get("start_time"))
        end = _instant(record.get("end_time"))
        if start is None or end is None or end < start:
            return None
        row = {"start": _seconds(start), "end": _seconds(end)}
        fallback = f"{start.isoformat()}/{end.isoformat()}"
    else:
        moment = _instant(record.get("time"))
        if moment is None:
            return None
        row = {"time": _seconds(moment)}
        row |= {name: _value(record.get(name), allowed) for name, allowed in kind.values.items()}
        fallback = ":".join([moment.isoformat(), *(row[name] for name in kind.values)])
    source = record.get("source")
    if isinstance(source, str) and source:
        row["source"] = source
    uuid = record.get("uuid")
    return (uuid if isinstance(uuid, str) and uuid else fallback), row


def _readable(kind: CycleKind, row: Any) -> bool:
    if not isinstance(row, dict):
        return False
    if kind.interval:
        start = _finite(row.get("start"))
        end = _finite(row.get("end"))
        if start is None or end is None or end < start:
            return False
    elif _finite(row.get("time")) is None:
        return False
    return all(row.get(name) in allowed for name, allowed in kind.values.items())


def clean_cycle(raw: Any) -> dict[str, Any]:
    """Return the cycle records loaded from the file, without the rows that cannot be read.

    A broken row is skipped, so that it does not make every later payload fail.
    """
    if not isinstance(raw, dict):
        return {}
    records = raw.get("records") if isinstance(raw.get("records"), dict) else {}
    gone = raw.get("gone") if isinstance(raw.get("gone"), dict) else {}
    store: dict[str, Any] = {"records": {}, "gone": {}}
    for key, kind in _KINDS.items():
        rows = records.get(key)
        kept = {
            identity: dict(row)
            for identity, row in (rows.items() if isinstance(rows, dict) else ())
            if _readable(kind, row)
        }
        if kept:
            store["records"][key] = kept
        deletions = gone.get(key)
        moments = {
            identity: float(at)
            for identity, at in (deletions.items() if isinstance(deletions, dict) else ())
            if _finite(at) is not None
        }
        if moments:
            store["gone"][key] = moments
    return store


def has_cycle_records(store: dict[str, Any]) -> bool:
    """Whether there is anything to write: a record, or a deletion to remember."""
    return any(any(part.values()) for part in store.values() if isinstance(part, dict))


def _newer_than(row: dict[str, Any] | None, at: float | None) -> bool:
    """Whether a kept record came with a payload made after the moment `at`."""
    return row is not None and at is not None and row.get("at") is not None and row["at"] > at


def _without_at(row: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in row.items() if name != "at"}


def apply_cycle(store: dict[str, Any], data: dict[str, Any], *, at: float | None) -> bool:
    """Fold one payload's cycle records and deletions into the kept ones, by identity.

    `at` is the moment the payload was made (`sleep.payload_moment`), the order that says
    which of two versions is newer: a payload can wait in the app's outbox and arrive after
    a newer one. Without it, what arrives last wins.

    Deletions come first, as for the nights: an older Android app sends one uuid as both a
    record and a deletion, and the record has to survive that. A deletion is remembered
    also for a record that isn't kept, so a record sent before it that arrives after it
    stays deleted. A uuid that was deleted can arrive again later as a record, from a
    payload made after the deletion; it is kept again. Returns whether anything changed.
    """
    records: dict[str, dict[str, dict[str, Any]]] = store.setdefault("records", {})
    gone: dict[str, dict[str, float]] = store.setdefault("gone", {})
    changed = False

    deleted = data.get("deleted_records")
    for entry in deleted if isinstance(deleted, list) else ():
        if not isinstance(entry, dict) or entry.get("type") not in _KINDS:
            continue
        uuid = entry.get("uuid")
        if not isinstance(uuid, str) or not uuid:
            continue
        key = entry["type"]
        known = records.get(key, {})
        if _newer_than(known.get(uuid), at):
            # Written again after this deletion was made.
            continue
        if known.pop(uuid, None) is not None:
            changed = True
        if at is not None and gone.get(key, {}).get(uuid, -math.inf) < at:
            gone.setdefault(key, {})[uuid] = at
            changed = True

    for key, kind in _KINDS.items():
        incoming = data.get(key)
        for record in incoming if isinstance(incoming, list) else ():
            item = _read(kind, record)
            if item is None:
                continue
            identity, row = item
            known = records.get(key, {}).get(identity)
            if at is not None:
                deleted_at = gone.get(key, {}).get(identity)
                if deleted_at is not None and deleted_at > at:
                    continue
                if _newer_than(known, at) and _without_at(known) != row:
                    # An older version of a record that was edited since.
                    continue
            if known is not None and _without_at(known) == row:
                continue
            if at is not None:
                row["at"] = at
            records.setdefault(key, {})[identity] = row
            gone.get(key, {}).pop(identity, None)
            changed = True

    _tidy(store)
    return changed


def _tidy(store: dict[str, Any]) -> None:
    """Leave no empty kind behind, so a ledger without records writes nothing."""
    for part in ("records", "gone"):
        kinds = store.get(part, {})
        for key in [key for key, rows in kinds.items() if not rows]:
            del kinds[key]


def _last_moment(kind: CycleKind, row: dict[str, Any]) -> float:
    return row["end"] if kind.interval else row["time"]


def prune_cycle(store: dict[str, Any], *, before: date, tz: tzinfo) -> bool:
    """Drop the records that ended before the local day `before`, and the deletions
    remembered from before it, as the ledger drops old sessions. Return whether anything was
    dropped."""
    boundary = datetime.combine(before, time.min, tzinfo=tz).timestamp()
    dropped = False
    for key, rows in store.get("records", {}).items():
        kind = _KINDS[key]
        for identity in [i for i, row in rows.items() if _last_moment(kind, row) < boundary]:
            del rows[identity]
            dropped = True
    for moments in store.get("gone", {}).values():
        for identity in [i for i, at in moments.items() if at < boundary]:
            del moments[identity]
            dropped = True
    _tidy(store)
    return dropped


def _local(moment: float, tz: tzinfo) -> str:
    return datetime.fromtimestamp(moment, UTC).astimezone(tz).isoformat(timespec="seconds")


def _day(moment: float, tz: tzinfo) -> date:
    return datetime.fromtimestamp(moment, UTC).astimezone(tz).date()


def _entry(kind: CycleKind, row: dict[str, Any], tz: tzinfo) -> dict[str, Any]:
    """A record as the action returns it, in the local time zone; no source when the phone
    didn't say."""
    if kind.interval:
        entry = {"start": _local(row["start"], tz), "end": _local(row["end"], tz)}
    else:
        entry = {"time": _local(row["time"], tz)}
        entry |= {name: row[name] for name in kind.values}
    if "source" in row:
        entry["source"] = row["source"]
    return entry


def cycle_records(
    store: dict[str, Any],
    *,
    tz: tzinfo,
    start: date | None = None,
    end: date | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """The kept records as data: one list per kind, oldest first, each there also when empty.

    A record is in a list when its local day lies in the window, both ends included; a
    period when any day from its start to its end does, so one that began before the window
    and is still going is in it.
    """
    listed: dict[str, list[dict[str, Any]]] = {}
    for key, kind in _KINDS.items():
        rows = []
        for identity, row in store.get("records", {}).get(key, {}).items():
            first = _day(row["start"] if kind.interval else row["time"], tz)
            last = _day(_last_moment(kind, row), tz)
            if (start is not None and last < start) or (end is not None and first > end):
                continue
            rows.append((row["start"] if kind.interval else row["time"], identity, row))
        listed[kind.listed] = [_entry(kind, row, tz) for *_, row in sorted(rows)]
    return listed


__all__ = [
    "CYCLE_KINDS",
    "CycleKind",
    "apply_cycle",
    "clean_cycle",
    "cycle_records",
    "has_cycle_records",
    "prune_cycle",
]
