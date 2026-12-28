"""The option Keep cycle tracking records and the action life_dashboard.get_cycle, through
the webhook, the options and a restart.

What is kept and how a record can change is in test_cycle.py.
"""

import asyncio
import json
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from unittest.mock import patch

import pytest
import yaml
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.life_dashboard.const import (
    CONF_SECRET,
    CONF_URL_CHOICE,
    CONF_WEBHOOK_ID,
    DOMAIN,
    URL_CHOICE_INTERNAL,
)
from custom_components.life_dashboard.diagnostics import async_get_config_entry_diagnostics
from custom_components.life_dashboard.history import Ledger
from custom_components.life_dashboard.payload import SIGNATURE_HEADER, signature_for
from custom_components.life_dashboard.statistics import HistoryWriter
from custom_components.life_dashboard.writeback_queue import WRITEBACK_TYPES

WEBHOOK_ID = "a" * 64
SECRET = "b" * 64
URL = f"/api/webhook/{WEBHOOK_ID}"
ENTRY_ID = "01CYCLERECORDS000000000000"
NOW = datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
CYCLE_APP = "com.example.cycleapp"

PERIOD = {
    "start_time": "2026-09-30T22:00:00Z",
    "end_time": "2026-10-04T22:00:00Z",
    "uuid": "period-1",
    "source": CYCLE_APP,
}
FLOW = {"flow": "medium", "time": "2026-10-01T22:00:00Z", "uuid": "flow-1", "source": CYCLE_APP}
BLEEDING = {"time": "2026-10-10T08:00:00Z", "uuid": "bleeding-1", "source": CYCLE_APP}
TEST = {"result": "positive", "time": "2026-10-14T06:00:00Z", "uuid": "test-1", "source": CYCLE_APP}
MUCUS = {
    "appearance": "egg_white",
    "sensation": "medium",
    "time": "2026-10-13T06:00:00Z",
    "uuid": "mucus-1",
    "source": CYCLE_APP,
}
SEX = {"protection_used": "protected", "time": "2026-10-12T20:00:00Z", "uuid": "sex-1"}

FLOW_LISTED = {"time": "2026-10-02T00:00:00+02:00", "flow": "medium", "source": CYCLE_APP}
EVERYTHING_LISTED = {
    "periods": [
        {
            "start": "2026-10-01T00:00:00+02:00",
            "end": "2026-10-05T00:00:00+02:00",
            "source": CYCLE_APP,
        }
    ],
    "flow": [FLOW_LISTED],
    "intermenstrual_bleeding": [{"time": "2026-10-10T10:00:00+02:00", "source": CYCLE_APP}],
    "ovulation_tests": [
        {"time": "2026-10-14T08:00:00+02:00", "result": "positive", "source": CYCLE_APP}
    ],
    "cervical_mucus": [
        {
            "time": "2026-10-13T08:00:00+02:00",
            "appearance": "egg_white",
            "sensation": "medium",
            "source": CYCLE_APP,
        }
    ],
}
NOTHING_LISTED = {key: [] for key in EVERYTHING_LISTED}


@pytest.fixture
async def entry(hass: HomeAssistant, freezer) -> MockConfigEntry:
    freezer.move_to(NOW)
    await async_process_ha_core_config(hass, {"time_zone": "Europe/Amsterdam"})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="User's Pixel",
        unique_id=WEBHOOK_ID,
        entry_id=ENTRY_ID,
        data={
            CONF_WEBHOOK_ID: WEBHOOK_ID,
            CONF_SECRET: SECRET,
            CONF_URL_CHOICE: URL_CHOICE_INTERNAL,
        },
        # Turned on here; the test off_by_default checks the default.
        options={"keep_cycle_records": True},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def loaded(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _ledger_key() -> str:
    return f"{DOMAIN}.{ENTRY_ID}.history"


def _health(timestamp: str = "2026-10-14T12:00:00Z", **extra) -> dict:
    return {
        "timestamp": timestamp,
        "app_version": "1.23.0",
        "source": "health_connect",
        **extra,
    }


def _full_cycle_payload() -> dict:
    """One record of every kind, sexual activity included, which must not be kept."""
    return _health(
        menstruation_period=[PERIOD],
        menstruation_flow=[FLOW],
        intermenstrual_bleeding=[BLEEDING],
        ovulation_test=[TEST],
        cervical_mucus=[MUCUS],
        sexual_activity=[SEX],
    )


async def _post(hass: HomeAssistant, client, payload: dict) -> None:
    body = json.dumps(payload).encode()
    response = await client.post(
        URL,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            SIGNATURE_HEADER: signature_for(SECRET, body),
        },
    )
    assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()


async def _cycle(hass: HomeAssistant, **data) -> dict[str, list[dict]]:
    return await hass.services.async_call(
        DOMAIN, "get_cycle", data, blocking=True, return_response=True
    )


async def _save_options(
    hass: HomeAssistant, entry: MockConfigEntry, *, keep_cycle_records: bool
) -> None:
    """Save the options of an Android phone, as Submit in the form does."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "min_workout_minutes": 0,
            "keep_cycle_records": keep_cycle_records,
            **{kind: {} for kind in WRITEBACK_TYPES},
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["keep_cycle_records"] is keep_cycle_records


async def _assert_get_cycle_is_off(hass: HomeAssistant) -> None:
    with pytest.raises(ServiceValidationError) as refused:
        await _cycle(hass)
    assert refused.value.translation_key == "cycle_records_off"
    assert refused.value.translation_placeholders == {"phone": "User's Pixel"}


# --- The option ----------------------------------------------------------------


async def test_off_by_default_nothing_is_kept_and_the_action_says_where_to_turn_it_on(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, entry: MockConfigEntry
) -> None:
    # A phone whose options were never saved with the new field.
    hass.config_entries.async_update_entry(entry, options={})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())

    assert entry.runtime_data.history.ledger.cycle == {}
    await _assert_get_cycle_is_off(hass)

    # Written on unload, which is when a restart flushes it: nothing in there either.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert "cycle" not in hass_storage[_ledger_key()]["data"]


async def test_turning_it_off_deletes_what_was_kept(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, loaded
) -> None:
    # The option is on, from the fixture.
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())
    assert await _cycle(hass) == EVERYTHING_LISTED

    await _save_options(hass, loaded, keep_cycle_records=False)
    # Saving the options reloads the entry; the records are gone, from the file too.
    assert loaded.runtime_data.history.ledger.cycle == {}
    assert "cycle" not in hass_storage[_ledger_key()]["data"]
    await _assert_get_cycle_is_off(hass)

    # With the option off, a sync keeps nothing.
    await _post(hass, client, _full_cycle_payload())
    assert loaded.runtime_data.history.ledger.cycle == {}

    # On again: nothing comes back, and what is sent from then on is kept.
    await _save_options(hass, loaded, keep_cycle_records=True)
    assert await _cycle(hass) == NOTHING_LISTED
    await _post(hass, client, _health("2026-10-14T12:30:00Z", menstruation_flow=[FLOW]))
    assert await _cycle(hass) == {**NOTHING_LISTED, "flow": [FLOW_LISTED]}


async def test_the_form_shows_whether_it_is_on(hass: HomeAssistant, loaded) -> None:
    async def shown() -> bool:
        result = await hass.config_entries.options.async_init(loaded.entry_id)
        hass.config_entries.options.async_abort(result["flow_id"])
        marker = next(m for m in result["data_schema"].schema if m == "keep_cycle_records")
        return marker.description["suggested_value"]

    assert await shown() is True
    hass.config_entries.async_update_entry(loaded, options={})
    assert await shown() is False


async def test_an_iphone_has_the_option_and_its_records_are_kept_too(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """An iPhone sends the flow days and the period in one payload, as an Android phone does;
    only its options form is another one."""
    # Two flow days, 1 and 2 October locally, and the period the app built from them.
    flows = [
        {"flow": "heavy", "time": "2026-09-30T22:00:00Z", "uuid": "flow-1", "source": "Cycle App"},
        {"flow": "medium", "time": "2026-10-01T22:00:00Z", "uuid": "flow-2", "source": "Cycle App"},
    ]
    period = {
        "start_time": "2026-09-30T22:00:00Z",
        "end_time": "2026-10-01T22:00:00Z",
        "uuid": "306D9EAF-B128-58ED-BDAB-DD39EF5F157B",
        "source": "Cycle App",
    }
    client = await hass_client_no_auth()
    # The source tells the integration that this phone is an iPhone.
    await _post(
        hass,
        client,
        {
            **_health(menstruation_flow=flows, menstruation_period=[period]),
            "source": "healthkit_ios",
        },
    )

    # The action returns both, as it does for an Android phone.
    listed = await _cycle(hass)
    assert listed["periods"] == [
        {
            "start": "2026-10-01T00:00:00+02:00",
            "end": "2026-10-02T00:00:00+02:00",
            "source": "Cycle App",
        }
    ]
    assert [row["flow"] for row in listed["flow"]] == ["heavy", "medium"]

    # Configure opens the iPhone's own form, and the option is there, on.
    result = await hass.config_entries.options.async_init(loaded.entry_id)
    assert result["step_id"] == "iphone"
    marker = next(m for m in result["data_schema"].schema if m == "keep_cycle_records")
    assert marker.description == {"suggested_value": True}

    # Turned off in that form: the records go, and the action refuses.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"min_workout_minutes": 0, "keep_cycle_records": False}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.runtime_data.history.ledger.cycle == {}
    await _assert_get_cycle_is_off(hass)


# --- The action ----------------------------------------------------------------


async def test_the_action_returns_what_the_phone_sent(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())

    assert await _cycle(hass) == EVERYTHING_LISTED
    # No sensor for any of it, as before.
    words = ("cycle", "menstruation", "flow", "bleeding", "ovulation", "mucus", "sexual")
    assert not [
        entity_id
        for entity_id in hass.states.async_entity_ids("sensor")
        if any(word in entity_id for word in words)
    ]


async def test_a_deletion_on_the_phone_leaves_the_list(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())
    await _post(
        hass,
        client,
        _health(
            "2026-10-14T12:15:00Z",
            deleted_records=[{"type": "menstruation_flow", "uuid": "flow-1"}],
        ),
    )
    assert await _cycle(hass) == {**EVERYTHING_LISTED, "flow": []}


async def test_the_action_takes_a_window_of_days(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())

    async def kinds(**data) -> list[str]:
        return [key for key, rows in (await _cycle(hass, **data)).items() if rows]

    assert await kinds() == list(EVERYTHING_LISTED)
    assert await kinds(start="2026-10-10") == [
        "intermenstrual_bleeding",
        "ovulation_tests",
        "cervical_mucus",
    ]
    # The period runs from 1 to 5 October, so a window of its last day has it.
    assert await kinds(start="2026-10-05", end="2026-10-09") == ["periods"]
    assert await kinds(end="2026-10-01") == ["periods"]
    assert await kinds(start="2026-10-15") == []
    with pytest.raises(ServiceValidationError) as refused:
        await _cycle(hass, start="2026-10-14", end="2026-10-13")
    assert refused.value.translation_key == "end_before_start"


async def test_the_action_before_any_record_and_with_two_phones(
    hass: HomeAssistant, loaded
) -> None:
    """Before any record it returns the five empty lists. With two phones it needs
    config_entry, and it refuses an entry that isn't loaded."""
    assert await _cycle(hass) == NOTHING_LISTED

    other = MockConfigEntry(
        domain=DOMAIN,
        title="Second phone",
        unique_id="c" * 64,
        data={
            CONF_WEBHOOK_ID: "c" * 64,
            CONF_SECRET: SECRET,
            CONF_URL_CHOICE: URL_CHOICE_INTERNAL,
        },
    )
    other.add_to_hass(hass)
    assert await hass.config_entries.async_setup(other.entry_id)
    await hass.async_block_till_done()

    with pytest.raises(ServiceValidationError) as refused:
        await _cycle(hass)
    assert refused.value.translation_key == "choose_a_phone"
    with pytest.raises(ServiceValidationError) as refused:
        await _cycle(hass, config_entry="nope")
    assert refused.value.translation_key == "phone_not_loaded"
    assert await _cycle(hass, config_entry=loaded.entry_id) == NOTHING_LISTED


async def test_the_action_has_its_texts_everywhere() -> None:
    folder = "custom_components/life_dashboard"
    with open(f"{folder}/strings.json") as handle:
        strings = json.load(handle)
    with open(f"{folder}/translations/en.json") as handle:
        english = json.load(handle)
    with open(f"{folder}/translations/de.json") as handle:
        german = json.load(handle)
    with open(f"{folder}/icons.json") as handle:
        icons = json.load(handle)
    with open(f"{folder}/services.yaml") as handle:
        described = yaml.safe_load(handle)
    assert strings == english
    fields = set(described["get_cycle"]["fields"])
    assert fields == {"config_entry", "start", "end"}
    for texts in (strings, german):
        service = texts["services"]["get_cycle"]
        assert service["name"] and service["description"]
        assert set(service["fields"]) == fields
    assert german["services"]["get_cycle"] != strings["services"]["get_cycle"]
    assert icons["services"]["get_cycle"]["service"].startswith("mdi:")


async def test_a_ledger_of_1_10_1_starts_without_cycle_records(
    hass: HomeAssistant, hass_storage, entry: MockConfigEntry
) -> None:
    """After an update from 1.10.1 the file goes from format 1.7 to 1.8: the steps and nights
    in it stay as they are, and there are no cycle records yet."""
    key = _ledger_key()
    old = {
        "days": {"steps": {"2026-10-03": 9000.0}},
        "sessions": {"sleep_minutes": {"night": ["2026-10-03", 450.0]}},
        "hours": {},
        "workouts": {},
        "units": 3,
    }
    hass_storage[key] = {"version": 1, "minor_version": 7, "key": key, "data": old}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    saved = hass_storage[key]
    assert (saved["version"], saved["minor_version"]) == (1, 8)
    assert saved["data"]["cycle"] == {}
    assert {name: saved["data"][name] for name in old} == old
    ledger = entry.runtime_data.history.ledger
    assert ledger.days == old["days"]
    assert ledger.sessions == old["sessions"]
    assert await _cycle(hass) == NOTHING_LISTED


async def test_the_records_are_written_and_an_older_release_reads_the_file(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())
    assert await hass.config_entries.async_unload(loaded.entry_id)
    await hass.async_block_till_done()

    saved = hass_storage[_ledger_key()]
    assert (saved["version"], saved["minor_version"]) == (1, 8)
    assert saved["data"]["cycle"]["records"]["menstruation_flow"] == {
        "flow-1": {
            "time": datetime(2026, 10, 1, 22, 0, tzinfo=UTC).timestamp(),
            "flow": "medium",
            "source": CYCLE_APP,
            "at": NOW.timestamp(),
        }
    }
    assert "sexual_activity" not in saved["data"]["cycle"]["records"]
    # A downgrade to 1.10.1 takes the keys it knows and leaves the records out.
    old = Ledger.from_dict(
        {name: value for name, value in saved["data"].items() if name != "cycle"}
    )
    assert old.cycle == {}

    # A restart reads them back.
    assert await hass.config_entries.async_setup(loaded.entry_id)
    await hass.async_block_till_done()
    assert await _cycle(hass) == EVERYTHING_LISTED


async def test_the_records_leave_no_trace_in_the_diagnostics(
    hass: HomeAssistant, hass_client_no_auth, entry: MockConfigEntry
) -> None:
    """Not even how many: that a phone tracks a cycle at all is health data itself."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())
    assert entry.runtime_data.history.ledger.cycle["records"]

    # Called directly rather than over HTTP: the clock is set back to NOW here, and an
    # access token for the diagnostics endpoint is then refused with 401. The endpoint
    # itself is covered in test_diagnostics.py, without a frozen clock.
    result = await async_get_config_entry_diagnostics(hass, entry)

    dump = json.dumps(result, default=str).lower()
    for word in ("cycle", "menstruation", "bleeding", "ovulation", "mucus", "egg_white", CYCLE_APP):
        assert word not in dump


# --- When it is written, and when it goes ----------------------------------------


async def _later(hass: HomeAssistant, moment: datetime) -> None:
    async_fire_time_changed(hass, moment)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_sync_with_only_cycle_records_is_written(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, loaded
) -> None:
    """After a few seconds, without waiting for a restart."""
    client = await hass_client_no_auth()
    await _post(hass, client, _health(menstruation_flow=[FLOW]))
    await _later(hass, NOW + timedelta(seconds=10))
    saved = hass_storage[_ledger_key()]["data"]["cycle"]["records"]
    assert list(saved["menstruation_flow"]) == ["flow-1"]


async def test_nothing_of_the_records_is_logged(
    hass: HomeAssistant, hass_client_no_auth, loaded, caplog: pytest.LogCaptureFixture
) -> None:
    client = await hass_client_no_auth()
    caplog.clear()
    caplog.set_level(logging.DEBUG)
    await _post(hass, client, _full_cycle_payload())
    await _post(
        hass,
        client,
        _health(
            "2026-10-14T12:15:00Z",
            deleted_records=[{"type": "menstruation_flow", "uuid": "flow-1"}],
        ),
    )
    await _later(hass, NOW + timedelta(seconds=10))
    assert caplog.text
    words = ("menstruation", "bleeding", "ovulation", "mucus", "egg_white", "flow-1", CYCLE_APP)
    assert not [word for word in words if word in caplog.text]


async def test_after_the_option_is_off_the_old_writer_writes_nothing(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())
    old = loaded.runtime_data.history
    await _save_options(hass, loaded, keep_cycle_records=False)
    assert loaded.runtime_data.history is not old

    old.async_apply(_health(daily_totals=[{"date": "2026-10-14", "steps": 500}]))
    await _later(hass, NOW + timedelta(seconds=10))
    saved = hass_storage[_ledger_key()]["data"]
    assert "cycle" not in saved
    assert saved["days"] == {}


async def test_no_save_has_the_records_once_the_option_is_off(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, loaded
) -> None:
    """Also before the reload that follows, or when that reload fails."""
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())
    hass.config_entries.async_update_entry(loaded, options={})
    await _later(hass, NOW + timedelta(seconds=10))
    assert "cycle" not in hass_storage[_ledger_key()]["data"]


async def test_the_file_of_a_removed_phone_stays_deleted(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, loaded
) -> None:
    """Also when a save was waiting, or a task of the phone ends after it was removed."""
    client = await hass_client_no_auth()
    await _post(hass, client, _full_cycle_payload())
    old = loaded.runtime_data.history
    await hass.config_entries.async_remove(loaded.entry_id)
    await hass.async_block_till_done()
    await old.async_flush()
    old.closed = False
    old._save_later()
    await _later(hass, NOW + timedelta(seconds=10))
    assert _ledger_key() not in hass_storage


async def test_a_record_goes_after_400_days_without_a_sync(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, loaded, freezer
) -> None:
    """At the new day, for a phone that sends nothing else or no longer syncs."""
    client = await hass_client_no_auth()
    oldest = {**FLOW, "uuid": "oldest", "time": "2025-09-09T10:00:00Z"}
    await _post(hass, client, _health(menstruation_flow=[oldest, FLOW]))
    assert len((await _cycle(hass))["flow"]) == 2
    await _later(hass, NOW + timedelta(seconds=10))

    # 00:00:05 on 15 October in Amsterdam: 9 September of last year is now 401 days ago.
    midnight = datetime(2026, 10, 14, 22, 0, 5, tzinfo=UTC)
    freezer.move_to(midnight)
    await _later(hass, midnight)
    assert await _cycle(hass) == {**NOTHING_LISTED, "flow": [FLOW_LISTED]}

    await _later(hass, midnight + timedelta(seconds=10))
    saved = hass_storage[_ledger_key()]["data"]["cycle"]["records"]
    assert list(saved["menstruation_flow"]) == ["flow-1"]


async def test_the_400_days_count_from_today(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """Not from the newest day the ledger holds, which here is in June."""
    client = await hass_client_no_auth()
    old = {**FLOW, "uuid": "old", "time": "2025-08-01T10:00:00Z"}
    await _post(
        hass,
        client,
        _health(daily_totals=[{"date": "2026-06-01", "steps": 500}], menstruation_flow=[old, FLOW]),
    )
    assert await _cycle(hass) == {**NOTHING_LISTED, "flow": [FLOW_LISTED]}


async def test_records_that_got_too_old_while_home_assistant_was_off_go_at_the_start(
    hass: HomeAssistant, hass_storage, entry: MockConfigEntry
) -> None:
    key = _ledger_key()
    row = {"time": datetime(2025, 8, 1, 10, 0, tzinfo=UTC).timestamp(), "flow": "light"}
    data = {"days": {}, "cycle": {"records": {"menstruation_flow": {"old": row}}, "gone": {}}}
    hass_storage[key] = {"version": 1, "minor_version": 8, "key": key, "data": data}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert await _cycle(hass) == NOTHING_LISTED


async def test_with_the_option_off_the_start_takes_the_records_out_of_the_file(
    hass: HomeAssistant, hass_storage, entry: MockConfigEntry
) -> None:
    """For an option that was turned off while the phone was disabled."""
    key = _ledger_key()
    row = {"time": NOW.timestamp(), "flow": "light"}
    data = {"days": {}, "cycle": {"records": {"menstruation_flow": {"x": row}}, "gone": {}}}
    hass_storage[key] = {"version": 1, "minor_version": 8, "key": key, "data": data}
    hass.config_entries.async_update_entry(entry, options={})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert "cycle" not in hass_storage[key]["data"]


# --- Unloading ---------------------------------------------------------------------


def _carry(history, amount: float) -> None:
    """What a fill of old history does to the ledger at its end (`_async_import_old`)."""
    history.ledger.kept_from = "2025-09-09"
    history.ledger.carried["steps"] = amount
    history._save_later()


async def _settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


@pytest.mark.parametrize("remove", [False, True])
async def test_a_fill_that_ends_during_the_unload(
    hass: HomeAssistant, hass_storage, loaded, remove: bool
) -> None:
    """What it added is there after a reload, and a removed phone leaves no file."""
    old = loaded.runtime_data.history
    await old._old_lock.acquire()
    entries = hass.config_entries
    act = entries.async_remove if remove else entries.async_reload
    task = hass.async_create_task(act(loaded.entry_id))
    await _settle()
    assert old.closed
    _carry(old, 500.0)
    old._old_lock.release()
    await task
    await _later(hass, NOW + timedelta(seconds=10))
    if remove:
        assert _ledger_key() not in hass_storage
    else:
        assert loaded.runtime_data.history is not old
        assert loaded.runtime_data.history.ledger.carried == {"steps": 500.0}


async def test_a_fill_that_ends_after_the_reload_leaves_the_new_ledger_alone(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, loaded
) -> None:
    """Home Assistant waits 10 seconds for the unload and then goes on. The ledger is written
    by then, and the old writer doesn't write over the new one afterwards."""
    client = await hass_client_no_auth()
    await _post(hass, client, _health(daily_totals=[{"date": "2026-10-14", "steps": 500}]))
    old = loaded.runtime_data.history
    await old._old_lock.acquire()
    closing = hass.async_create_task(old.async_close())
    await _settle()
    assert hass_storage[_ledger_key()]["data"]["days"] == {"steps": {"2026-10-14": 500.0}}

    # As the setup that follows: another writer, which has saved a newer ledger.
    loaded.runtime_data = replace(loaded.runtime_data, history=HistoryWriter(hass, loaded))
    await loaded.runtime_data.history.async_load()
    loaded.runtime_data.history.ledger.days["steps"]["2026-10-14"] = 900.0
    await loaded.runtime_data.history.async_flush()
    _carry(old, 500.0)
    old._old_lock.release()
    await closing
    await _later(hass, NOW + timedelta(seconds=10))
    saved = hass_storage[_ledger_key()]["data"]
    assert saved["days"] == {"steps": {"2026-10-14": 900.0}}
    assert "carried" not in saved


async def test_a_payload_during_the_unload_is_there_after_the_reload(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    unload = hass.config_entries.async_unload_platforms

    async def busy(*args) -> bool:
        body = json.dumps(_health(menstruation_flow=[FLOW])).encode()
        headers = {SIGNATURE_HEADER: signature_for(SECRET, body)}
        assert (await client.post(URL, data=body, headers=headers)).status == HTTPStatus.OK
        return await unload(*args)

    with patch.object(hass.config_entries, "async_unload_platforms", busy):
        assert await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    assert await _cycle(hass) == {**NOTHING_LISTED, "flow": [FLOW_LISTED]}


@pytest.mark.parametrize("state", ["gone", "setting up", "closed"])
async def test_a_payload_the_reload_would_lose_is_refused(
    hass: HomeAssistant, hass_client_no_auth, loaded, state: str
) -> None:
    """With a 503 the app keeps it and sends it again; a 200 would drop it."""
    runtime = loaded.runtime_data
    if state == "gone":
        object.__delattr__(loaded, "runtime_data")
    elif state == "setting up":
        loaded.runtime_data = replace(runtime, timeline=None)
    else:
        runtime.history.closed = True
    client = await hass_client_no_auth()
    body = json.dumps(_health(menstruation_flow=[FLOW])).encode()
    headers = {SIGNATURE_HEADER: signature_for(SECRET, body)}
    response = await client.post(URL, data=body, headers=headers)
    assert response.status == HTTPStatus.SERVICE_UNAVAILABLE
    assert runtime.history.ledger.cycle == {}
    loaded.runtime_data = runtime


async def test_after_a_failed_unload_syncs_are_still_saved(
    hass: HomeAssistant, hass_storage, hass_client_no_auth, loaded
) -> None:
    async def refuse(*args) -> bool:
        return False

    with patch.object(hass.config_entries, "async_unload_platforms", refuse):
        assert not await hass.config_entries.async_unload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.FAILED_UNLOAD
    client = await hass_client_no_auth()
    await _post(hass, client, _health(menstruation_flow=[FLOW]))
    await _later(hass, NOW + timedelta(seconds=10))
    saved = hass_storage[_ledger_key()]["data"]["cycle"]["records"]
    assert list(saved["menstruation_flow"]) == ["flow-1"]
    # Home Assistant leaves the timers of an entry in this state running.
    await loaded._async_process_on_unload(hass)
