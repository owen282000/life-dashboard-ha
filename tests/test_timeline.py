"""Test the screen time timeline: slots kept per phone, and one sensor that shows them."""

import json
from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.life_dashboard.const import (
    CONF_SECRET,
    CONF_URL_CHOICE,
    CONF_WEBHOOK_ID,
    DOMAIN,
    URL_CHOICE_INTERNAL,
)
from custom_components.life_dashboard.payload import (
    SIGNATURE_HEADER,
    parse_payload,
    signature_for,
    slot_minutes,
    slots,
)
from custom_components.life_dashboard.timeline import FULL_DAYS, KEPT_DAYS

WEBHOOK_ID = "a" * 64
SECRET = "b" * 64
URL = f"/api/webhook/{WEBHOOK_ID}"
ENTRY_ID = "01TIMELINE00000000000000000"
TIMELINE = "sensor.owen_s_pixel_screen_time_timeline"
# 13:00 in Amsterdam, which is an hour ahead of UTC in November.
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)

YOUTUBE = "com.google.android.youtube"
WHATSAPP = "com.whatsapp"
APPS = [
    {"package": YOUTUBE, "name": "YouTube", "minutes": 120},
    {"package": WHATSAPP, "name": "WhatsApp", "minutes": 40},
]


@pytest.fixture
async def entry(hass: HomeAssistant, freezer) -> MockConfigEntry:
    freezer.move_to(NOW)
    await async_process_ha_core_config(hass, {"time_zone": "Europe/Amsterdam"})
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Owen's Pixel",
        unique_id=WEBHOOK_ID,
        entry_id=ENTRY_ID,
        data={
            CONF_WEBHOOK_ID: WEBHOOK_ID,
            CONF_SECRET: SECRET,
            CONF_URL_CHOICE: URL_CHOICE_INTERNAL,
        },
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def loaded(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _slot(start: str, minutes: float, **apps: float) -> dict:
    """A slot; the apps by a short name, so `youtube=9.1`."""
    packages = {"youtube": YOUTUBE, "whatsapp": WHATSAPP}
    return {
        "start": start,
        "minutes": minutes,
        "apps": [{"package": packages[name], "minutes": amount} for name, amount in apps.items()],
    }


def _day(day: str, *day_slots: dict, **extra) -> dict:
    return {
        "date": day,
        "total_screen_time_minutes": 160,
        "apps": APPS,
        "slot_minutes": 15,
        "slots": list(day_slots),
        **extra,
    }


def _screen_time(*days: dict, timestamp: str = "2026-11-20T12:00:00Z") -> dict:
    return {
        "timestamp": timestamp,
        "app_version": "1.33.0",
        "device": "Google Pixel 8",
        "source": "screen_time",
        "screen_time": list(days),
    }


def _night(wake: str, hours: int = 7) -> dict:
    """A night that ended at 07:00 in Amsterdam on its wake date."""
    end = f"{wake}T06:00:00Z"
    begin = datetime.fromisoformat(end.replace("Z", "+00:00")) - timedelta(hours=hours)
    return {
        "uuid": f"night-{wake}",
        "session_end_time": end,
        "duration_seconds": hours * 3600,
        "source": "com.watch",
        "stages": [
            {
                "stage": "deep",
                "start_time": begin.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "end_time": end,
            }
        ],
    }


def _health(*nights: dict) -> dict:
    return {
        "timestamp": "2026-11-20T12:00:00Z",
        "app_version": "1.33.0",
        "source": "health_connect",
        "sleep": list(nights),
    }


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


def _stored(hass_storage) -> dict:
    return hass_storage[f"{DOMAIN}.{ENTRY_ID}.timeline"]["data"]


TODAY = _day(
    "2026-11-20",
    _slot("2026-11-20T08:00:00+01:00", 6.5, whatsapp=6.5),
    _slot("2026-11-20T12:45:00+01:00", 12.4, whatsapp=3.3, youtube=9.1),
)


# --- Reading the payload ---------------------------------------------------


def test_rows_that_are_not_a_time_and_a_number_are_left_out() -> None:
    day = _day(
        "2026-11-20",
        _slot("2026-11-20T08:15:00+01:00", 4),
        "a slot",
        None,
        {"minutes": 5},
        {"start": "2026-11-20T08:30:00", "minutes": 5},
        {"start": "half past eight", "minutes": 5},
        {"start": 1795000000, "minutes": 5},
        {"start": "2026-11-20T08:45:00+01:00"},
        {"start": "2026-11-20T09:00:00+01:00", "minutes": "5"},
        {"start": "2026-11-20T09:15:00+01:00", "minutes": True},
        {"start": "2026-11-20T09:30:00+01:00", "minutes": float("nan")},
        {"start": "2026-11-20T09:45:00+01:00", "minutes": float("inf")},
        {"start": "2026-11-20T10:00:00+01:00", "minutes": 0},
        {"start": "2026-11-20T10:15:00+01:00", "minutes": -3},
        _slot("2026-11-20T08:00:00+01:00", 6.52, whatsapp=6.52),
    )
    usable = slots(day)
    # Oldest first, to one decimal.
    assert [(slot.start.isoformat(), slot.minutes) for slot in usable] == [
        ("2026-11-20T08:00:00+01:00", 6.5),
        ("2026-11-20T08:15:00+01:00", 4.0),
    ]
    assert usable[0].apps == {WHATSAPP: 6.5}


def test_an_app_in_a_slot_needs_a_package_and_minutes() -> None:
    day = _day(
        "2026-11-20",
        {
            "start": "2026-11-20T08:00:00+01:00",
            "minutes": 10,
            "apps": [
                {"package": YOUTUBE, "minutes": 4.04},
                {"package": YOUTUBE, "minutes": 2},
                {"package": WHATSAPP, "minutes": "3"},
                {"package": "", "minutes": 3},
                {"minutes": 3},
                {"package": "com.example", "minutes": float("nan")},
                "an app",
            ],
        },
        {"start": "2026-11-20T08:15:00+01:00", "minutes": 2, "apps": "none"},
    )
    assert [slot.apps for slot in slots(day)] == [{YOUTUBE: 6.0}, {}]


def test_an_hour_that_comes_twice_is_two_hours() -> None:
    """The night the clock goes back: the same local time, told apart by its offset."""
    day = _day(
        "2026-10-25",
        _slot("2026-10-25T02:15:00+01:00", 3),
        _slot("2026-10-25T02:15:00+02:00", 5),
        # The same instant as the first, written in UTC: one slot, the row that came last.
        _slot("2026-10-25T01:15:00Z", 4),
    )
    assert [(slot.start.astimezone(UTC).hour, slot.minutes) for slot in slots(day)] == [
        (0, 5.0),
        (1, 4.0),
    ]


def test_a_day_without_slots_says_nothing_and_an_empty_one_says_no_use() -> None:
    assert slots({"date": "2026-11-20", "apps": []}) is None
    assert slots({"date": "2026-11-20", "slots": {"start": "x"}}) is None
    assert slots({"date": "2026-11-20", "slots": []}) == []


def test_the_slot_length() -> None:
    assert slot_minutes({"slots": []}) == 15
    assert slot_minutes({"slot_minutes": 10.0}) == 10
    for wrong in (0, -15, 90, "15", None, True, float("nan")):
        assert slots({"slot_minutes": wrong, "slots": [_slot("2026-11-20T08:00:00Z", 5)]}) is None


def test_slots_change_nothing_about_the_other_sensors() -> None:
    """A payload with slots passes the rules there were: the same updates as without."""
    tz = UTC
    with_slots = _screen_time(TODAY, _day("2026-11-19", _slot("2026-11-19T23:15:00+01:00", 3)))
    without = json.loads(json.dumps(with_slots))
    for day in without["screen_time"]:
        del day["slots"], day["slot_minutes"]
    updates = parse_payload(with_slots, tz=tz)
    assert updates == parse_payload(without, tz=tz)
    assert {update.key for update in updates} == {
        "screen_time_today",
        "screen_time_yesterday",
        "screen_time_top_app",
        "screen_time_apps",
        "last_screen_time_sync",
    }


def test_the_protocol_vector_with_slots_reads_as_slots() -> None:
    vectors = Path(__file__).parent.parent / "protocol" / "vectors" / "exchanges.json"
    cases = json.loads(vectors.read_text(encoding="utf-8"))["cases"]
    case = next(case for case in cases if case["name"] == "screen-time-sync-with-slots")
    data = json.loads(case["request"]["body"])
    today, yesterday, before = data["screen_time"]
    assert [(slot.minutes, slot.apps) for slot in slots(yesterday)] == [
        (12.4, {YOUTUBE: 9.1, WHATSAPP: 3.3}),
        (0.4, {WHATSAPP: 0.4}),
    ]
    assert slots(yesterday)[0].start == datetime(2026, 11, 19, 22, 15, tzinfo=UTC)
    assert len(slots(today)) == 1
    assert slots(before) == []
    assert {update.key for update in parse_payload(data, tz=UTC)} == {
        "screen_time_today",
        "screen_time_yesterday",
        "screen_time_top_app",
        "screen_time_apps",
        "last_screen_time_sync",
    }


# --- The store and the sensor ----------------------------------------------


async def test_slots_are_kept_and_shown(
    hass: HomeAssistant,
    hass_client_no_auth,
    loaded,
    hass_storage,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _screen_time(TODAY))

    state = hass.states.get(TIMELINE)
    # The newest slot, as an instant.
    assert state.state == "2026-11-20T11:45:00+00:00"
    assert state.attributes["device_class"] == SensorDeviceClass.TIMESTAMP
    assert state.attributes["slot_minutes"] == 15
    assert state.attributes["since"] == "2026-11-20T00:00:00+01:00"
    assert state.attributes["slots"] == [
        {
            "start": "2026-11-20T08:00:00+01:00",
            "minutes": 6.5,
            "apps": [{"package": WHATSAPP, "name": "WhatsApp", "minutes": 6.5}],
        },
        {
            "start": "2026-11-20T12:45:00+01:00",
            "minutes": 12.4,
            "apps": [
                {"package": YOUTUBE, "name": "YouTube", "minutes": 9.1},
                {"package": WHATSAPP, "name": "WhatsApp", "minutes": 3.3},
            ],
        },
    ]

    # On the phone's device, next to the other sensors.
    registered = entity_registry.async_get(TIMELINE)
    assert registered.unique_id == f"{ENTRY_ID}_screen_time_timeline"
    assert registered.disabled_by is None
    devices = dr.async_entries_for_config_entry(device_registry, ENTRY_ID)
    assert [device.id for device in devices] == [registered.device_id]

    assert await hass.config_entries.async_unload(loaded.entry_id)
    stored = _stored(hass_storage)
    assert stored["slot_minutes"] == 15
    assert stored["names"] == {YOUTUBE: "YouTube", WHATSAPP: "WhatsApp"}
    assert list(stored["days"]) == ["2026-11-20"]
    assert stored["days"]["2026-11-20"]["slots"][1] == [
        int(datetime(2026, 11, 20, 11, 45, tzinfo=UTC).timestamp()),
        12.4,
        {YOUTUBE: 9.1, WHATSAPP: 3.3},
    ]


async def test_a_phone_that_sends_no_slots_gets_no_sensor(
    hass: HomeAssistant, hass_client_no_auth, loaded, entity_registry: er.EntityRegistry
) -> None:
    client = await hass_client_no_auth()
    day = {key: value for key, value in TODAY.items() if key not in ("slots", "slot_minutes")}
    await _post(hass, client, _screen_time(day))
    assert hass.states.get("sensor.owen_s_pixel_screen_time_today") is not None
    assert entity_registry.async_get(TIMELINE) is None


async def test_the_attributes_stay_out_of_the_recorder(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _screen_time(TODAY))
    state = hass.states.get(TIMELINE)
    sensor = hass.data["sensor"].get_entity(TIMELINE)
    for attribute in ("slot_minutes", "since", "slots"):
        assert attribute in state.attributes
        assert attribute in sensor._state_info["unrecorded_attributes"]


async def test_a_day_is_replaced_by_a_newer_payload_only(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _screen_time(TODAY))
    more = _day("2026-11-20", *TODAY["slots"], _slot("2026-11-20T13:00:00+01:00", 2, youtube=2))
    await _post(hass, client, _screen_time(more, timestamp="2026-11-20T12:10:00Z"))
    assert len(hass.states.get(TIMELINE).attributes["slots"]) == 3

    # The first payload again, late from the outbox: the day keeps its newer version.
    await _post(hass, client, _screen_time(TODAY))
    assert len(hass.states.get(TIMELINE).attributes["slots"]) == 3

    # A day sent without slots says nothing about the ones that are kept.
    bare = {key: value for key, value in TODAY.items() if key != "slots"}
    await _post(hass, client, _screen_time(bare, timestamp="2026-11-20T12:20:00Z"))
    assert len(hass.states.get(TIMELINE).attributes["slots"]) == 3

    # A day sent with none has none.
    await _post(hass, client, _screen_time(_day("2026-11-20"), timestamp="2026-11-20T12:30:00Z"))
    state = hass.states.get(TIMELINE)
    assert state.attributes["slots"] == []
    assert state.attributes["since"] == "2026-11-20T00:00:00+01:00"
    assert state.state == "unknown"


async def test_unreadable_rows_cost_only_themselves(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    day = _day(
        "2026-11-20",
        {"start": "2026-11-20T09:00:00", "minutes": 5},
        {"start": "2026-11-20T09:15:00+01:00", "minutes": None},
        _slot("2026-11-20T09:30:00+01:00", 5, youtube=5),
        ["2026-11-20T09:45:00+01:00", 5],
    )
    await _post(hass, client, _screen_time(day, "not a day", {"date": "soon", "slots": []}))
    assert hass.states.get(TIMELINE).attributes["slots"] == [
        {
            "start": "2026-11-20T09:30:00+01:00",
            "minutes": 5.0,
            "apps": [{"package": YOUTUBE, "name": "YouTube", "minutes": 5.0}],
        }
    ]


async def test_a_test_ping_and_a_health_payload_keep_nothing(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, {**_screen_time(TODAY), "test": True})
    await _post(hass, client, {**_screen_time(TODAY), "source": "health_connect"})
    assert loaded.runtime_data.timeline.days == {}
    assert hass.states.get(TIMELINE) is None


async def test_days_are_pruned_after_31_days(
    hass: HomeAssistant, hass_client_no_auth, loaded, hass_storage, freezer
) -> None:
    client = await hass_client_no_auth()
    edge = _day("2026-10-20", _slot("2026-10-20T22:00:00+02:00", 5, youtube=5))
    past = _day("2026-10-19", _slot("2026-10-19T22:00:00+02:00", 5, youtube=5))
    await _post(hass, client, _screen_time(TODAY, edge, past))
    # 31 days back is kept, the day before it is not taken in.
    assert sorted(loaded.runtime_data.timeline.days) == ["2026-10-20", "2026-11-20"]
    assert hass.states.get(TIMELINE).attributes["since"] == "2026-10-20T00:00:00+02:00"

    # A day later the next write lets the oldest day go.
    freezer.move_to(NOW + timedelta(days=1))
    await _post(
        hass,
        client,
        _screen_time(
            _day("2026-11-21", _slot("2026-11-21T09:00:00+01:00", 3, whatsapp=3)),
            timestamp="2026-11-21T12:00:00Z",
        ),
    )
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert sorted(_stored(hass_storage)["days"]) == ["2026-11-20", "2026-11-21"]


async def test_a_day_out_of_reach_leaves_the_sensor_without_a_write(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """The sensor reads the same 31 days as the store keeps, also between two syncs."""
    client = await hass_client_no_auth()
    await _post(hass, client, _screen_time(TODAY))
    timeline = loaded.runtime_data.timeline
    tz = dt_util.get_default_time_zone()
    assert timeline.update({}, now=NOW + timedelta(days=KEPT_DAYS), tz=tz) is not None
    assert timeline.update({}, now=NOW + timedelta(days=KEPT_DAYS + 1), tz=tz) is None


async def test_names_follow_the_kept_slots(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _screen_time(TODAY))
    # Uninstalled since: the phone makes a name up from the package. The real one stays.
    apps = [{"package": YOUTUBE, "name": "youtube", "minutes": 9}]
    day = _day("2026-11-20", _slot("2026-11-20T12:45:00+01:00", 9.1, youtube=9.1), apps=apps)
    await _post(hass, client, _screen_time(day, timestamp="2026-11-20T12:10:00Z"))
    timeline = loaded.runtime_data.timeline
    # WhatsApp is in no slot any more, so its name is not kept either.
    assert timeline.names == {YOUTUBE: "YouTube"}

    # A package the day's apps do not name gets the stand-in the app sensors use.
    day = _day("2026-11-20", _slot("2026-11-20T12:45:00+01:00", 2, whatsapp=2), apps=[])
    await _post(hass, client, _screen_time(day, timestamp="2026-11-20T12:20:00Z"))
    assert hass.states.get(TIMELINE).attributes["slots"][0]["apps"] == [
        {"package": WHATSAPP, "name": "whatsapp", "minutes": 2.0}
    ]


async def test_another_slot_length_starts_again(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _screen_time(TODAY, _day("2026-11-19")))
    day = _day("2026-11-20", _slot("2026-11-20T12:50:00+01:00", 4), slot_minutes=10)
    await _post(hass, client, _screen_time(day, timestamp="2026-11-20T12:10:00Z"))
    state = hass.states.get(TIMELINE)
    assert state.attributes["slot_minutes"] == 10
    assert state.attributes["since"] == "2026-11-20T00:00:00+01:00"
    assert [slot["start"] for slot in state.attributes["slots"]] == ["2026-11-20T12:50:00+01:00"]


# --- Older days: only the hours before a night ------------------------------


OLD = (
    # The night of 4 to 5 November began at 00:00 in Amsterdam.
    _day(
        "2026-11-04",
        _slot("2026-11-04T12:00:00+01:00", 14, youtube=14),
        # Ends where the three hours begin.
        _slot("2026-11-04T20:45:00+01:00", 15, youtube=15),
        _slot("2026-11-04T21:00:00+01:00", 8.5, youtube=5, whatsapp=3.5),
        _slot("2026-11-04T23:45:00+01:00", 11, whatsapp=11),
    ),
    # In the night itself, and an evening no night followed.
    _day(
        "2026-11-05",
        _slot("2026-11-05T00:00:00+01:00", 2, whatsapp=2),
        _slot("2026-11-05T23:00:00+01:00", 9, youtube=9),
    ),
)


async def test_older_days_keep_only_the_totals_before_a_main_night(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _health(_night("2026-11-05")))
    await _post(hass, client, _screen_time(TODAY, *OLD))

    attributes = hass.states.get(TIMELINE).attributes
    assert attributes["since"] == "2026-11-04T00:00:00+01:00"
    assert attributes["slots"][:2] == [
        {"start": "2026-11-04T21:00:00+01:00", "minutes": 8.5},
        {"start": "2026-11-04T23:45:00+01:00", "minutes": 11.0},
    ]
    # Today is whole, with its apps.
    assert [slot["start"] for slot in attributes["slots"][2:]] == [
        "2026-11-20T08:00:00+01:00",
        "2026-11-20T12:45:00+01:00",
    ]
    assert all("apps" in slot for slot in attributes["slots"][2:])
    # The store still has every slot, with its apps.
    assert len(loaded.runtime_data.timeline.days["2026-11-04"]["slots"]) == 4


async def test_a_night_that_arrives_later_brings_its_evening(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _screen_time(TODAY, *OLD))
    assert len(hass.states.get(TIMELINE).attributes["slots"]) == 2

    await _post(hass, client, _health(_night("2026-11-05")))
    assert len(hass.states.get(TIMELINE).attributes["slots"]) == 4


async def test_the_last_eight_days_are_whole(
    hass: HomeAssistant, hass_client_no_auth, loaded, freezer
) -> None:
    client = await hass_client_no_auth()
    first_whole = date(2026, 11, 20) - timedelta(days=FULL_DAYS - 1)
    days = [
        _day(f"{day}", _slot(f"{day}T12:00:00+01:00", 5, youtube=5))
        for day in (first_whole, first_whole - timedelta(days=1))
    ]
    await _post(hass, client, _screen_time(*days))
    slots_shown = hass.states.get(TIMELINE).attributes["slots"]
    assert [slot["start"] for slot in slots_shown] == ["2026-11-13T12:00:00+01:00"]

    # At midnight that day is an older one too, without a sync.
    freezer.move_to(datetime(2026, 11, 20, 23, 0, 6, tzinfo=UTC))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(TIMELINE).attributes["slots"] == []
    assert hass.states.get(TIMELINE).state == "2026-11-13T11:00:00+00:00"


# --- Restart and removal ---------------------------------------------------


async def test_a_restart_keeps_the_slots(
    hass: HomeAssistant, hass_client_no_auth, loaded, hass_storage
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _health(_night("2026-11-05")))
    await _post(hass, client, _screen_time(TODAY, *OLD))
    before = hass.states.get(TIMELINE)

    assert await hass.config_entries.async_unload(loaded.entry_id)
    await hass.async_block_till_done()
    assert len(_stored(hass_storage)["days"]) == 3
    assert await hass.config_entries.async_setup(loaded.entry_id)
    await hass.async_block_till_done()

    after = hass.states.get(TIMELINE)
    assert after.state == before.state
    assert after.attributes["slots"] == before.attributes["slots"]
    assert after.attributes["since"] == before.attributes["since"]


async def test_a_store_with_unreadable_days_keeps_the_rest(
    hass: HomeAssistant, entry, hass_storage
) -> None:
    hass_storage[f"{DOMAIN}.{ENTRY_ID}.timeline"] = {
        "version": 1,
        "key": f"{DOMAIN}.{ENTRY_ID}.timeline",
        "data": {
            "slot_minutes": 15,
            "names": {YOUTUBE: "YouTube", WHATSAPP: 7},
            "days": {
                "2026-11-20": {"at": 1795089600, "slots": [[1795089600, 5.0, {YOUTUBE: 5.0}]]},
                "2026-11-19": {"at": 1795089600, "slots": [["noon", 5.0, {}]]},
                "someday": {"at": 1795089600, "slots": []},
                "2026-11-18": "gone",
            },
        },
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    timeline = entry.runtime_data.timeline
    assert list(timeline.days) == ["2026-11-20"]
    assert timeline.names == {YOUTUBE: "YouTube"}
    assert len(hass.states.get(TIMELINE).attributes["slots"]) == 1


async def test_removing_the_phone_removes_its_slots(
    hass: HomeAssistant, hass_client_no_auth, loaded, hass_storage
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, _screen_time(TODAY))
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert f"{DOMAIN}.{ENTRY_ID}.timeline" in hass_storage

    await hass.config_entries.async_remove(loaded.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{ENTRY_ID}.timeline" not in hass_storage


# --- How big the state gets -------------------------------------------------

HEAVY_APPS = [
    ("com.google.android.youtube", "YouTube"),
    ("com.whatsapp", "WhatsApp"),
    ("com.instagram.android", "Instagram"),
    ("com.android.chrome", "Chrome"),
    ("com.spotify.music", "Spotify"),
    ("com.reddit.frontpage", "Reddit"),
    ("com.google.android.apps.maps", "Maps"),
    ("org.telegram.messenger", "Telegram"),
]


def _heavy_day(day: date) -> dict:
    """Ten hours of the day touched: 40 quarters from 14:00 to midnight, one to four apps
    in each, which is what a day on the phone from the afternoon on looks like."""
    start = datetime(day.year, day.month, day.day, 13, 0, tzinfo=UTC)
    day_slots = []
    for index in range(40):
        count = 1 + index % 4
        apps = [
            {"package": HEAVY_APPS[(index + n) % len(HEAVY_APPS)][0], "minutes": 12.4 / count}
            for n in range(count)
        ]
        begin = (start + timedelta(minutes=15 * index)).strftime("%Y-%m-%dT%H:%M:%SZ")
        day_slots.append({"start": begin, "minutes": 12.4, "apps": apps})
    return {
        "date": day.isoformat(),
        "total_screen_time_minutes": 496,
        "apps": [{"package": package, "name": name, "minutes": 62} for package, name in HEAVY_APPS],
        "slot_minutes": 15,
        "slots": day_slots,
    }


async def test_the_state_of_a_heavy_phone_stays_small(
    hass: HomeAssistant, hass_client_no_auth, loaded, hass_storage
) -> None:
    """Every day of the 32 a heavy one, and a night after each: the most there can be."""
    client = await hass_client_no_auth()
    today = date(2026, 11, 20)
    days = [today - timedelta(days=back) for back in range(KEPT_DAYS + 1)]
    await _post(hass, client, _health(*(_night(day.isoformat()) for day in days)))
    await _post(hass, client, _screen_time(*(_heavy_day(day) for day in days)))

    state = hass.states.get(TIMELINE)
    shown = state.attributes["slots"]
    whole = [slot for slot in shown if "apps" in slot]
    assert len(whole) == FULL_DAYS * 40
    # Twelve quarters before each of the 24 older nights (the oldest day has no evening
    # before it in the store, and its own evening belongs to the night after).
    assert len(shown) - len(whole) == (KEPT_DAYS + 1 - FULL_DAYS) * 12

    size = len(state.as_dict_json)
    assert await hass.config_entries.async_unload(loaded.entry_id)
    stored = len(json.dumps(_stored(hass_storage), separators=(",", ":")))
    print(f"\ntimeline state: {size} bytes, {len(shown)} slots; store: {stored} bytes")
    assert size < 100_000
