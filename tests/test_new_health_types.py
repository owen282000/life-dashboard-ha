"""The types the apps added after the first 34: floors, elevation, wheelchair pushes,
power and cadence on Android; the activity rings, time in daylight, the walking measures,
the wrist temperature, the body mass index and the waist circumference on an iPhone.

Every payload here is made up, in the shape the apps' payload pages give.
"""

import json
from datetime import UTC, date, datetime
from http import HTTPStatus
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant.components.recorder.common import (
    async_wait_recording_done,
    statistics_during_period,
)

from custom_components.life_dashboard.const import (
    CONF_SECRET,
    CONF_URL_CHOICE,
    CONF_WEBHOOK_ID,
    DOMAIN,
    URL_CHOICE_INTERNAL,
)
from custom_components.life_dashboard.history import (
    DAY_KEYS,
    HOUR_KEYS,
    Ledger,
    apply_payload,
    day_rows,
)
from custom_components.life_dashboard.payload import (
    KEY_LAST_HEALTH_SYNC,
    SENSOR_SPECS,
    SIGNATURE_HEADER,
    day_total_zeros,
    is_heartbeat,
    parse_payload,
    signature_for,
)
from custom_components.life_dashboard.statistics import statistic_id

TZ = ZoneInfo("Europe/Amsterdam")

# Sunday 4 October 2026, 14:00 in Amsterdam (UTC+2).
NOON = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
TODAY = "2026-10-04"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    """Overrides the conftest fixture: the recorder's database has to exist before
    the hass fixture starts, and enable_custom_integrations pulls hass in."""
    yield


def _android(**parts) -> dict:
    return {
        "timestamp": "2026-10-04T12:00:00Z",
        "app_version": "1.40.0",
        "source": "health_connect",
        **parts,
    }


def _iphone(**parts) -> dict:
    return {
        "timestamp": "2026-10-04T12:00:00Z",
        "app_version": "1.9.0",
        "source": "healthkit_ios",
        **parts,
    }


def _span(start: str, end: str, uuid: str, source: str, **fields) -> dict:
    return {
        "start_time": f"{TODAY}T{start}:00Z",
        "end_time": f"{TODAY}T{end}:00Z",
        "uuid": uuid,
        "source": source,
        **fields,
    }


WATCH = "com.example.watch"
BIKE = "com.example.bikecomputer"
APPLE_WATCH = "com.apple.health.watch"

ANDROID = _android(
    daily_totals=[
        {
            "date": TODAY,
            "steps": 8200,
            "floors_climbed": 12.0,
            "elevation_gained_meters": 36.5,
            "wheelchair_pushes": 240,
        }
    ],
    floors_climbed=[_span("08:00", "08:05", "floors-1", WATCH, floors=3.0)],
    elevation_gained=[_span("08:00", "08:05", "elevation-1", WATCH, meters=9.5)],
    wheelchair_pushes=[_span("09:00", "09:10", "pushes-1", WATCH, count=120)],
    power=[
        {"watts": 180.0, "time": f"{TODAY}T10:00:05Z", "uuid": "ride-1#1791367205000"},
        {"watts": 220.0, "time": f"{TODAY}T10:00:10Z", "uuid": "ride-1#1791367210000"},
    ],
    cycling_pedaling_cadence=[
        {"rpm": 84.0, "time": f"{TODAY}T10:00:05Z", "uuid": "ride-2#1791367205000", "source": BIKE},
        {"rpm": 90.0, "time": f"{TODAY}T10:00:10Z", "uuid": "ride-2#1791367210000", "source": BIKE},
    ],
    steps_cadence=[
        {
            "steps_per_minute": 162.0,
            "time": f"{TODAY}T07:30:00Z",
            "uuid": "run-1#1791358200000",
            "source": WATCH,
        }
    ],
    planned_exercise=[
        {
            "uuid": "plan-1",
            "source": WATCH,
            "type": "56",
            "name": "running",
            "title": "Intervals",
            "notes": "6 x 400 m",
            "start_time": "2026-10-06T16:00:00Z",
            "end_time": "2026-10-06T16:45:00Z",
            "duration_seconds": 2700,
            "has_explicit_time": True,
            "completed_exercise_uuid": None,
            "blocks": [],
        }
    ],
)

RINGS = {
    "date": TODAY,
    "move_kcal": 412.0,
    "move_goal_kcal": 500.0,
    "exercise_minutes": 28.0,
    "exercise_goal_minutes": 30.0,
    "stand_hours": 9.0,
    "stand_goal_hours": 12.0,
}

IPHONE = _iphone(
    daily_totals=[
        {"date": TODAY, "steps": 6400, "floors_climbed": 7, "time_in_daylight_minutes": 48.0}
    ],
    activity_rings=[RINGS],
    floors_climbed=[_span("08:00", "08:05", "ios-floors-1", APPLE_WATCH, floors=2)],
    time_in_daylight=[_span("09:00", "09:30", "daylight-1", APPLE_WATCH, minutes=22.0)],
    walking_speed=[
        _span("09:00", "09:05", "speed-1", "com.apple.health", meters_per_second=1.2),
        _span("11:00", "11:05", "speed-2", "com.apple.health", meters_per_second=1.4),
    ],
    walking_step_length=[_span("11:00", "11:05", "length-1", "com.apple.health", meters=0.72)],
    walking_asymmetry=[_span("11:00", "11:05", "asym-1", "com.apple.health", percentage=3.0)],
    walking_double_support=[
        _span("11:00", "11:05", "double-1", "com.apple.health", percentage=28.5)
    ],
    walking_steadiness=[
        _span(
            "06:00", "06:00", "steady-1", "com.apple.health", percentage=82.0, classification="ok"
        )
    ],
    sleeping_wrist_temperature=[_span("00:30", "06:30", "wrist-1", APPLE_WATCH, celsius=35.42)],
)


def _updates(payload: dict) -> dict:
    return {update.key: update for update in parse_payload(payload, tz=TZ)}


# --- Android ------------------------------------------------------------------


def test_the_android_day_totals_become_day_sensors() -> None:
    updates = _updates(ANDROID)
    midnight = datetime(2026, 10, 4, tzinfo=TZ)

    assert updates["floors_climbed_today"].value == 12.0
    assert updates["elevation_gained_today"].value == 36.5
    pushes = updates["wheelchair_pushes_today"]
    assert pushes.value == 240 and isinstance(pushes.value, int)
    for key in ("floors_climbed_today", "elevation_gained_today", "wheelchair_pushes_today"):
        assert updates[key].attributes == {"date": TODAY}
        assert updates[key].measured_at == midnight
        assert updates[key].last_reset == midnight
    assert "time_in_daylight_today" not in updates


def test_the_android_samples_become_latest_values() -> None:
    updates = _updates(ANDROID)

    assert updates["power"].value == 220.0
    assert updates["power"].measured_at == datetime(2026, 10, 4, 10, 0, 10, tzinfo=UTC)
    assert updates["power"].attributes == {"uuid": "ride-1#1791367210000"}
    assert updates["cycling_pedaling_cadence"].value == 90.0
    assert updates["cycling_pedaling_cadence"].attributes["source"] == BIKE
    assert updates["steps_cadence"].value == 162.0


@pytest.mark.parametrize(
    ("key", "unit", "device_class"),
    [
        ("floors_climbed_today", "floors", None),
        ("elevation_gained_today", "m", "distance"),
        ("wheelchair_pushes_today", "pushes", None),
        ("time_in_daylight_today", "min", "duration"),
        ("power", "W", None),
        ("cycling_pedaling_cadence", "rpm", None),
        ("steps_cadence", "steps/min", None),
        ("walking_speed", "m/s", "speed"),
        ("walking_step_length", "m", "distance"),
        ("walking_asymmetry", "%", None),
        ("walking_double_support", "%", None),
        ("walking_steadiness", "%", None),
        ("sleeping_wrist_temperature", "°C", "temperature"),
        ("breathing_disturbances", "events/h", None),
        ("body_mass_index", None, None),
        ("waist_circumference", "m", "distance"),
        ("move_ring_today", "kcal", None),
        ("move_ring_time_today", "min", "duration"),
        ("exercise_ring_today", "min", "duration"),
        ("stand_ring_today", "h", None),
    ],
)
def test_the_units(key: str, unit: str, device_class: str | None) -> None:
    spec = SENSOR_SPECS[key]
    assert (spec.unit, spec.device_class, spec.state_class) == (unit, device_class, None)


def test_a_planned_workout_gets_no_sensor_but_counts_as_a_record() -> None:
    payload = _android(planned_exercise=ANDROID["planned_exercise"], writeback={"types": []})
    updates = parse_payload(payload, tz=TZ)

    assert [update.key for update in updates] == [KEY_LAST_HEALTH_SYNC]
    assert updates[0].attributes["record_count"] == 1
    assert not is_heartbeat(payload)
    assert apply_payload(Ledger(), payload, tz=TZ).is_empty


def test_the_android_types_go_into_the_ledger() -> None:
    ledger = Ledger()
    change = apply_payload(ledger, ANDROID, tz=TZ)

    assert ledger.days["floors_climbed"] == {TODAY: 12.0}
    assert ledger.days["elevation_gained"] == {TODAY: 36.5}
    assert ledger.days["wheelchair_pushes"] == {TODAY: 240.0}
    assert "time_in_daylight" not in ledger.days
    assert {"floors_climbed", "elevation_gained", "wheelchair_pushes"} <= set(change.day_keys)

    hour = "2026-10-04T10:00:00+00:00"
    power = ledger.hours["power"][hour]
    assert (power.count, power.mean, power.minimum, power.maximum) == (2, 200.0, 180.0, 220.0)
    assert ledger.hours["cycling_pedaling_cadence"][hour].mean == 87.0
    assert ledger.hours["steps_cadence"]["2026-10-04T07:00:00+00:00"].mean == 162.0
    assert set(ledger.days) <= DAY_KEYS and set(ledger.hours) <= HOUR_KEYS


def test_a_day_total_that_is_sent_again_replaces_itself() -> None:
    ledger = Ledger()
    apply_payload(ledger, ANDROID, tz=TZ)
    later = _android(daily_totals=[{"date": TODAY, "floors_climbed": 15.0}])
    change = apply_payload(ledger, later, tz=TZ)

    assert ledger.days["floors_climbed"] == {TODAY: 15.0}
    assert set(change.day_keys) == {"floors_climbed"}
    assert apply_payload(ledger, later, tz=TZ).is_empty


# --- iPhone -------------------------------------------------------------------


def test_the_rings_become_sensors_with_the_goal_as_an_attribute() -> None:
    updates = _updates(IPHONE)
    midnight = datetime(2026, 10, 4, tzinfo=TZ)

    assert updates["move_ring_today"].value == 412.0
    assert updates["move_ring_today"].attributes == {"date": TODAY, "goal": 500.0}
    assert updates["exercise_ring_today"].value == 28.0
    assert updates["exercise_ring_today"].attributes == {"date": TODAY, "goal": 30.0}
    assert updates["stand_ring_today"].value == 9.0
    assert updates["stand_ring_today"].attributes == {"date": TODAY, "goal": 12.0}
    assert updates["stand_ring_today"].measured_at == midnight
    assert updates["stand_ring_today"].last_reset == midnight
    assert "move_ring_time_today" not in updates


def test_a_move_ring_in_minutes_gets_its_own_sensor() -> None:
    day = {
        "date": TODAY,
        "move_minutes": 41.0,
        "move_goal_minutes": 60.0,
        "exercise_minutes": 12.0,
        "stand_hours": 4.0,
    }
    updates = _updates(_iphone(activity_rings=[day]))

    assert updates["move_ring_time_today"].value == 41.0
    assert updates["move_ring_time_today"].attributes == {"date": TODAY, "goal": 60.0}
    assert "move_ring_today" not in updates
    # No goal from HealthKit, so none on the sensor.
    assert updates["exercise_ring_today"].attributes == {"date": TODAY}
    assert updates["stand_ring_today"].attributes == {"date": TODAY}


def test_a_paused_day_says_so() -> None:
    day = {"date": TODAY, "move_kcal": 80.0, "paused": True}
    updates = _updates(_iphone(activity_rings=[day]))

    assert updates["move_ring_today"].attributes == {"date": TODAY, "paused": True}
    assert "exercise_ring_today" not in updates


def test_the_newest_ring_day_speaks_for_today() -> None:
    yesterday = {**RINGS, "date": "2026-10-03", "move_kcal": 640.0}
    updates = _updates(_iphone(activity_rings=[RINGS, yesterday]))

    assert updates["move_ring_today"].value == 412.0
    assert updates["move_ring_today"].attributes["date"] == TODAY


def test_rings_alone_are_a_sync_and_no_heartbeat() -> None:
    payload = _iphone(activity_rings=[RINGS], writeback={"types": []})

    assert not is_heartbeat(payload)
    updates = _updates(payload)
    assert "move_ring_today" in updates
    # A day of rings is no record.
    assert updates[KEY_LAST_HEALTH_SYNC].attributes["record_count"] == 0


def test_unreadable_rings_are_skipped() -> None:
    payload = _iphone(
        activity_rings=[
            "rings",
            {"date": "not a day", "move_kcal": 1.0},
            {"date": TODAY, "move_kcal": True, "exercise_minutes": "28", "stand_hours": 9},
        ]
    )
    updates = _updates(payload)

    assert updates["stand_ring_today"].value == 9.0
    assert "move_ring_today" not in updates and "exercise_ring_today" not in updates
    ledger = Ledger()
    apply_payload(ledger, payload, tz=TZ)
    assert ledger.days == {"stand_ring": {TODAY: 9.0}}


def test_the_iphone_day_totals_become_day_sensors() -> None:
    updates = _updates(IPHONE)

    assert updates["floors_climbed_today"].value == 7.0
    assert updates["time_in_daylight_today"].value == 48.0
    assert updates["time_in_daylight_today"].attributes == {"date": TODAY}
    assert "elevation_gained_today" not in updates
    assert "wheelchair_pushes_today" not in updates


def test_the_iphone_measures_become_latest_values() -> None:
    updates = _updates(IPHONE)
    eleven = datetime(2026, 10, 4, 11, 5, tzinfo=UTC)

    # The newest of two, at the end of the stretch it covers.
    assert updates["walking_speed"].value == 1.4
    assert updates["walking_speed"].measured_at == eleven
    assert updates["walking_speed"].attributes == {"source": "com.apple.health", "uuid": "speed-2"}
    assert updates["walking_step_length"].value == 0.72
    assert updates["walking_asymmetry"].value == 3.0
    assert updates["walking_double_support"].value == 28.5
    assert updates["walking_steadiness"].value == 82.0
    assert updates["walking_steadiness"].attributes == {
        "source": "com.apple.health",
        "uuid": "steady-1",
        "classification": "ok",
    }
    assert updates["sleeping_wrist_temperature"].value == 35.42
    assert updates["sleeping_wrist_temperature"].measured_at == datetime(
        2026, 10, 4, 6, 30, tzinfo=UTC
    )


def test_the_iphone_types_go_into_the_ledger() -> None:
    ledger = Ledger()
    apply_payload(ledger, IPHONE, tz=TZ)

    assert ledger.days["floors_climbed"] == {TODAY: 7.0}
    assert ledger.days["time_in_daylight"] == {TODAY: 48.0}
    assert ledger.days["move_ring"] == {TODAY: 412.0}
    assert ledger.days["exercise_ring"] == {TODAY: 28.0}
    assert ledger.days["stand_ring"] == {TODAY: 9.0}
    assert "move_ring_time" not in ledger.days

    assert ledger.hours["walking_speed"]["2026-10-04T09:00:00+00:00"].mean == 1.2
    assert ledger.hours["walking_speed"]["2026-10-04T11:00:00+00:00"].mean == 1.4
    assert ledger.hours["walking_steadiness"]["2026-10-04T06:00:00+00:00"].mean == 82.0
    assert ledger.hours["sleeping_wrist_temperature"]["2026-10-04T06:00:00+00:00"].mean == 35.42
    assert set(ledger.days) <= DAY_KEYS and set(ledger.hours) <= HOUR_KEYS


def test_a_ring_day_that_changed_replaces_itself_by_its_date() -> None:
    ledger = Ledger()
    saturday = {**RINGS, "date": "2026-10-03", "move_kcal": 640.0, "exercise_minutes": 45.0}
    apply_payload(ledger, _iphone(activity_rings=[saturday, RINGS]), tz=TZ)

    grown = {**RINGS, "move_kcal": 530.0, "stand_hours": 11.0}
    change = apply_payload(ledger, _iphone(activity_rings=[grown]), tz=TZ)

    assert ledger.days["move_ring"] == {"2026-10-03": 640.0, TODAY: 530.0}
    assert ledger.days["stand_ring"] == {"2026-10-03": 9.0, TODAY: 11.0}
    # Exercise did not change, so its rows are left alone.
    assert change.day_keys == {"move_ring": date(2026, 10, 4), "stand_ring": date(2026, 10, 4)}

    rows = day_rows(ledger, "move_ring", date(2026, 10, 3), tz=TZ)
    assert [(row["state"], row["sum"]) for row in rows] == [(640.0, 640.0), (530.0, 1170.0)]
    # The same day once more changes nothing.
    assert apply_payload(ledger, _iphone(activity_rings=[grown]), tz=TZ).is_empty


# --- Deletions, and what stays away ----------------------------------------------


def test_a_deleted_record_of_a_new_type_takes_nothing_along() -> None:
    """Their day figures come from daily_totals, which the phone sends again without the
    record, and an hour's mean keeps no record to take out, as for heart rate."""
    ledger = Ledger()
    apply_payload(ledger, ANDROID, tz=TZ)
    apply_payload(ledger, IPHONE, tz=TZ)
    before = ledger.to_dict()

    deleted = [
        {"type": name, "uuid": uuid}
        for name, uuid in (
            ("floors_climbed", "floors-1"),
            ("elevation_gained", "elevation-1"),
            ("wheelchair_pushes", "pushes-1"),
            ("power", "ride-1"),
            ("cycling_pedaling_cadence", "ride-2"),
            ("steps_cadence", "run-1"),
            ("planned_exercise", "plan-1"),
            ("time_in_daylight", "daylight-1"),
            ("walking_speed", "speed-2"),
            ("walking_step_length", "length-1"),
            ("walking_asymmetry", "asym-1"),
            ("walking_double_support", "double-1"),
            ("walking_steadiness", "steady-1"),
            ("sleeping_wrist_temperature", "wrist-1"),
        )
    ]
    payload = _android(deleted_records=deleted)

    assert apply_payload(ledger, payload, tz=TZ).is_empty
    assert ledger.to_dict() == before
    assert [update.key for update in parse_payload(payload, tz=TZ)] == [KEY_LAST_HEALTH_SYNC]


def test_the_day_after_a_deletion_the_total_is_the_phones_new_figure() -> None:
    ledger = Ledger()
    apply_payload(ledger, ANDROID, tz=TZ)
    payload = _android(
        deleted_records=[{"type": "floors_climbed", "uuid": "floors-1"}],
        daily_totals=[{"date": TODAY, "floors_climbed": 9.0}],
    )
    apply_payload(ledger, payload, tz=TZ)

    assert ledger.days["floors_climbed"] == {TODAY: 9.0}
    assert _updates(payload)["floors_climbed_today"].value == 9.0


def test_a_payload_without_the_new_types_emits_none_of_them() -> None:
    payload = _android(
        daily_totals=[{"date": TODAY, "steps": 100}],
        heart_rate=[{"bpm": 61, "time": f"{TODAY}T10:00:00Z"}],
    )

    assert set(_updates(payload)) == {"steps_today", "heart_rate", KEY_LAST_HEALTH_SYNC}
    ledger = Ledger()
    apply_payload(ledger, payload, tz=TZ)
    assert set(ledger.days) == {"steps"} and set(ledger.hours) == {"heart_rate"}


def test_only_the_day_sensors_that_exist_start_again_at_0() -> None:
    known = _updates(IPHONE)
    monday = date(2026, 10, 5)
    zeros = {update.key: update for update in day_total_zeros(known, monday, tz=TZ)}

    assert set(zeros) == {
        "steps_today",
        "floors_climbed_today",
        "time_in_daylight_today",
        "move_ring_today",
        "exercise_ring_today",
        "stand_ring_today",
    }
    assert zeros["move_ring_today"].value == 0.0
    # The goal comes back with the day's first figures.
    assert zeros["move_ring_today"].attributes == {"date": "2026-10-05"}


# --- In Home Assistant ----------------------------------------------------------

PIXEL = ("c" * 64, "d" * 64, "01NEWTYPESPIXEL00000000000", "Owen's Pixel")
PHONE = ("e" * 64, "f" * 64, "01NEWTYPESIPHONE0000000000", "Owen's iPhone")


async def _entry(hass: HomeAssistant, phone: tuple[str, str, str, str]) -> MockConfigEntry:
    webhook_id, secret, entry_id, title = phone
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=title,
        unique_id=webhook_id,
        entry_id=entry_id,
        data={
            CONF_WEBHOOK_ID: webhook_id,
            CONF_SECRET: secret,
            CONF_URL_CHOICE: URL_CHOICE_INTERNAL,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _post(hass: HomeAssistant, client, phone: tuple[str, str, str, str], payload: dict):
    body = json.dumps(payload).encode()
    response = await client.post(
        f"/api/webhook/{phone[0]}",
        data=body,
        headers={SIGNATURE_HEADER: signature_for(phone[1], body)},
    )
    assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()


@pytest.fixture
async def phones(hass: HomeAssistant, freezer) -> tuple[MockConfigEntry, MockConfigEntry]:
    freezer.move_to(NOON)
    await async_process_ha_core_config(hass, {"time_zone": "Europe/Amsterdam"})
    return await _entry(hass, PIXEL), await _entry(hass, PHONE)


def _sensor(hass: HomeAssistant, entity_id: str) -> tuple[str, str | None]:
    state = hass.states.get(f"sensor.{entity_id}")
    assert state is not None, entity_id
    return state.state, state.attributes.get("unit_of_measurement")


def _day_states(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> list[tuple]:
    """A day sum's rows as (the day's amount, the running sum), oldest first."""
    sid = statistic_id(entry, key)
    rows = statistics_during_period(
        hass, datetime(2020, 1, 1, tzinfo=UTC), None, {sid}, "hour", None, {"state", "sum"}
    ).get(sid, [])
    # The row at local midnight is the day; the one at 23:00 closes the evening before.
    return [
        (row["state"], row["sum"])
        for row in rows
        if datetime.fromtimestamp(row["start"], TZ).hour == 0
    ]


async def test_an_android_phone_and_an_iphone_side_by_side(
    hass: HomeAssistant, hass_client_no_auth, phones
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, PIXEL, ANDROID)
    await _post(hass, client, PHONE, IPHONE)

    assert _sensor(hass, "owen_s_pixel_floors_climbed_today") == ("12.0", "floors")
    assert _sensor(hass, "owen_s_pixel_elevation_gained_today") == ("36.5", "m")
    assert _sensor(hass, "owen_s_pixel_wheelchair_pushes_today") == ("240", "pushes")
    assert _sensor(hass, "owen_s_pixel_power") == ("220.0", "W")
    assert _sensor(hass, "owen_s_pixel_cycling_pedaling_cadence") == ("90.0", "rpm")
    assert _sensor(hass, "owen_s_pixel_steps_cadence") == ("162.0", "steps/min")

    assert _sensor(hass, "owen_s_iphone_floors_climbed_today") == ("7.0", "floors")
    assert _sensor(hass, "owen_s_iphone_time_in_daylight_today") == ("48.0", "min")
    assert _sensor(hass, "owen_s_iphone_move_ring_today") == ("412.0", "kcal")
    assert _sensor(hass, "owen_s_iphone_exercise_ring_today") == ("28.0", "min")
    assert _sensor(hass, "owen_s_iphone_stand_ring_today") == ("9.0", "h")
    assert _sensor(hass, "owen_s_iphone_walking_speed") == ("1.4", "m/s")
    assert _sensor(hass, "owen_s_iphone_walking_step_length") == ("0.72", "m")
    assert _sensor(hass, "owen_s_iphone_walking_asymmetry") == ("3.0", "%")
    assert _sensor(hass, "owen_s_iphone_walking_double_support") == ("28.5", "%")
    assert _sensor(hass, "owen_s_iphone_walking_steadiness") == ("82.0", "%")
    assert _sensor(hass, "owen_s_iphone_sleeping_wrist_temperature") == ("35.42", "°C")

    move = hass.states.get("sensor.owen_s_iphone_move_ring_today")
    assert move.attributes["goal"] == 500.0 and move.attributes["date"] == TODAY
    steadiness = hass.states.get("sensor.owen_s_iphone_walking_steadiness")
    assert steadiness.attributes["classification"] == "ok"

    # Each phone has only what it sent.
    for missing in (
        "owen_s_pixel_time_in_daylight_today",
        "owen_s_pixel_move_ring_today",
        "owen_s_pixel_walking_speed",
        "owen_s_pixel_sleeping_wrist_temperature",
        "owen_s_pixel_next_planned_workout",
        "owen_s_iphone_elevation_gained_today",
        "owen_s_iphone_wheelchair_pushes_today",
        "owen_s_iphone_power",
        "owen_s_iphone_cycling_pedaling_cadence",
        "owen_s_iphone_move_ring_time_today",
    ):
        assert hass.states.get(f"sensor.{missing}") is None, missing


async def test_the_new_types_get_statistics_in_their_own_units(
    hass: HomeAssistant, hass_client_no_auth, phones
) -> None:
    from homeassistant.components.recorder.statistics import async_list_statistic_ids

    pixel, iphone = phones
    client = await hass_client_no_auth()
    await _post(hass, client, PIXEL, ANDROID)
    await _post(hass, client, PHONE, IPHONE)
    await async_wait_recording_done(hass)

    listed = {item["statistic_id"]: item for item in await async_list_statistic_ids(hass)}

    def unit(entry: MockConfigEntry, key: str) -> tuple[str, bool]:
        item = listed[statistic_id(entry, key)]
        return item["statistics_unit_of_measurement"], item["has_sum"]

    assert unit(pixel, "floors_climbed") == ("floors", True)
    assert unit(pixel, "elevation_gained") == ("m", True)
    assert unit(pixel, "wheelchair_pushes") == ("pushes", True)
    assert unit(pixel, "power") == ("W", False)
    assert unit(pixel, "cycling_pedaling_cadence") == ("rpm", False)
    assert unit(pixel, "steps_cadence") == ("steps/min", False)
    assert unit(iphone, "floors_climbed") == ("floors", True)
    assert unit(iphone, "time_in_daylight") == ("h", True)
    assert unit(iphone, "move_ring") == ("kcal", True)
    assert unit(iphone, "exercise_ring") == ("h", True)
    assert unit(iphone, "stand_ring") == ("h", True)
    assert unit(iphone, "walking_speed") == ("m/s", False)
    assert unit(iphone, "walking_steadiness") == ("%", False)
    assert unit(iphone, "sleeping_wrist_temperature") == ("°C", False)
    # Nothing for a type a phone did not send.
    assert statistic_id(pixel, "move_ring") not in listed
    assert statistic_id(iphone, "elevation_gained") not in listed
    assert statistic_id(iphone, "move_ring_time") not in listed

    assert _day_states(hass, pixel, "floors_climbed") == [(12.0, 12.0)]
    assert _day_states(hass, iphone, "time_in_daylight") == [
        (pytest.approx(0.8), pytest.approx(0.8))
    ]
    assert _day_states(hass, iphone, "stand_ring") == [(9.0, 9.0)]

    sid = statistic_id(pixel, "power")
    hours = statistics_during_period(
        hass, datetime(2020, 1, 1, tzinfo=UTC), None, {sid}, "hour", None, {"mean", "min", "max"}
    )[sid]
    assert [(row["mean"], row["min"], row["max"]) for row in hours] == [(200.0, 180.0, 220.0)]


async def test_a_ring_day_sent_again_replaces_the_sensor_and_the_statistic(
    hass: HomeAssistant, hass_client_no_auth, phones
) -> None:
    _, iphone = phones
    client = await hass_client_no_auth()
    saturday = {**RINGS, "date": "2026-10-03", "move_kcal": 640.0, "exercise_minutes": 45.0}
    await _post(hass, client, PHONE, _iphone(activity_rings=[saturday, RINGS]))

    grown = {**RINGS, "move_kcal": 530.0, "exercise_minutes": 36.0, "move_goal_kcal": 550.0}
    await _post(
        hass, client, PHONE, _iphone(activity_rings=[grown], timestamp="2026-10-04T12:15:00Z")
    )
    await async_wait_recording_done(hass)

    move = hass.states.get("sensor.owen_s_iphone_move_ring_today")
    assert (move.state, move.attributes["goal"], move.attributes["date"]) == ("530.0", 550.0, TODAY)
    assert _sensor(hass, "owen_s_iphone_exercise_ring_today") == ("36.0", "min")

    assert _day_states(hass, iphone, "move_ring") == [(640.0, 640.0), (530.0, 1170.0)]
    assert _day_states(hass, iphone, "exercise_ring") == [
        (pytest.approx(0.75), pytest.approx(0.75)),
        (pytest.approx(0.6), pytest.approx(1.35)),
    ]

    # A late copy of Saturday corrects its statistic, and leaves today's sensor alone.
    await _post(hass, client, PHONE, _iphone(activity_rings=[{**saturday, "move_kcal": 655.0}]))
    await async_wait_recording_done(hass)
    assert _sensor(hass, "owen_s_iphone_move_ring_today") == ("530.0", "kcal")
    assert _day_states(hass, iphone, "move_ring") == [(655.0, 655.0), (530.0, 1185.0)]


async def test_the_new_day_sensors_start_again_at_midnight(
    hass: HomeAssistant, hass_client_no_auth, phones, freezer
) -> None:
    client = await hass_client_no_auth()
    await _post(hass, client, PIXEL, ANDROID)
    await _post(hass, client, PHONE, IPHONE)

    # 00:00:05 on Monday in Amsterdam.
    midnight = datetime(2026, 10, 4, 22, 0, 5, tzinfo=UTC)
    freezer.move_to(midnight)
    async_fire_time_changed(hass, midnight)
    await hass.async_block_till_done()

    for entity_id, state in (
        ("owen_s_pixel_floors_climbed_today", "0.0"),
        ("owen_s_pixel_wheelchair_pushes_today", "0"),
        ("owen_s_iphone_time_in_daylight_today", "0.0"),
        ("owen_s_iphone_move_ring_today", "0.0"),
        ("owen_s_iphone_stand_ring_today", "0.0"),
    ):
        found = hass.states.get(f"sensor.{entity_id}")
        assert (found.state, found.attributes["date"]) == (state, "2026-10-05"), entity_id
    assert "goal" not in hass.states.get("sensor.owen_s_iphone_move_ring_today").attributes
    # A latest value is no day figure, and stays.
    assert _sensor(hass, "owen_s_pixel_power") == ("220.0", "W")

    # Monday's first figures bring the goal back.
    monday = {**RINGS, "date": "2026-10-05", "move_kcal": 35.0, "stand_hours": 1.0}
    await _post(
        hass, client, PHONE, _iphone(activity_rings=[monday], timestamp="2026-10-04T23:00:00Z")
    )
    move = hass.states.get("sensor.owen_s_iphone_move_ring_today")
    assert (move.state, move.attributes["goal"]) == ("35.0", 500.0)


def test_every_new_sensor_has_a_name_and_an_icon_in_both_languages() -> None:
    folder = "custom_components/life_dashboard"
    with open(f"{folder}/icons.json") as handle:
        icons = json.load(handle)["entity"]["sensor"]
    with open(f"{folder}/translations/en.json") as handle:
        english = json.load(handle)["entity"]["sensor"]
    with open(f"{folder}/translations/de.json", encoding="utf-8") as handle:
        german = json.load(handle)["entity"]["sensor"]

    new = {update for update in _updates(ANDROID)} | {update for update in _updates(IPHONE)}
    new |= {"move_ring_time_today"}
    new -= {"steps_today", KEY_LAST_HEALTH_SYNC}
    assert len(new) == 17
    for key in new:
        assert icons[key]["default"].startswith("mdi:"), key
        assert english[key]["name"] and german[key]["name"], key
        assert english[key]["name"] != german[key]["name"] or key == "power", key


# --- Breathing disturbances -----------------------------------------------------

# One record per night, for the whole of it: asleep at 22:40 the evening before, awake at
# 06:30. Apple Health's figure, per hour of sleep.
BREATHING = [
    {
        "count": 3.4,
        "start_time": "2026-10-03T22:40:00Z",
        "end_time": "2026-10-04T06:30:00Z",
        "uuid": "breathing-1",
        "source": APPLE_WATCH,
    }
]
BREATHING_IPHONE = {**IPHONE, "breathing_disturbances": BREATHING}


def test_the_breathing_disturbances_of_a_night_are_a_latest_value() -> None:
    update = _updates(BREATHING_IPHONE)["breathing_disturbances"]

    assert update.value == 3.4
    # The moment it describes is the waking up, not the falling asleep.
    assert update.measured_at == datetime(2026, 10, 4, 6, 30, tzinfo=UTC)
    assert update.attributes == {"source": APPLE_WATCH, "uuid": "breathing-1"}


def test_the_newest_night_of_several_is_the_one_shown() -> None:
    before = {
        "count": 11.0,
        "start_time": "2026-10-02T23:00:00Z",
        "end_time": "2026-10-03T07:00:00Z",
        "uuid": "breathing-0",
        "source": APPLE_WATCH,
    }
    ledger = Ledger()
    payload = _iphone(breathing_disturbances=[*BREATHING, before])
    apply_payload(ledger, payload, tz=TZ)

    assert _updates(payload)["breathing_disturbances"].value == 3.4
    # Each night in the hour it ended.
    assert {hour: row.mean for hour, row in ledger.hours["breathing_disturbances"].items()} == {
        "2026-10-03T07:00:00+00:00": 11.0,
        "2026-10-04T06:00:00+00:00": 3.4,
    }


def test_a_payload_without_breathing_disturbances_has_none() -> None:
    """A phone without the watch for it, or an app before 1.15.0, sends no such key."""
    ledger = Ledger()
    apply_payload(ledger, IPHONE, tz=TZ)

    assert "breathing_disturbances" not in _updates(IPHONE)
    assert "breathing_disturbances" not in ledger.hours
    assert "breathing_disturbances" not in _updates(_iphone(breathing_disturbances=[]))
    # Everything else of the payload is as it was with the type next to it.
    without, others = _updates(IPHONE), _updates(BREATHING_IPHONE)
    del others["breathing_disturbances"]
    # The night is one record more in the count of the sync.
    counts = [
        each.pop(KEY_LAST_HEALTH_SYNC).attributes["record_count"] for each in (without, others)
    ]
    assert counts[1] == counts[0] + 1
    assert others == without


def test_a_breathing_record_that_cannot_be_read_is_left_out() -> None:
    unreadable = [
        {**BREATHING[0], "count": "many"},
        {**BREATHING[0], "count": None},
        {"count": 5.0, "uuid": "breathing-2", "source": APPLE_WATCH},
    ]
    assert "breathing_disturbances" not in _updates(_iphone(breathing_disturbances=unreadable))


async def test_breathing_disturbances_in_home_assistant(
    hass: HomeAssistant, hass_client_no_auth, phones
) -> None:
    from homeassistant.components.recorder.statistics import async_list_statistic_ids

    pixel, iphone = phones
    client = await hass_client_no_auth()
    # The Android phone sends everything it has, and that is not this.
    await _post(hass, client, PIXEL, ANDROID)
    await _post(hass, client, PHONE, IPHONE)
    assert hass.states.get("sensor.owen_s_iphone_breathing_disturbances") is None

    await _post(hass, client, PHONE, {**BREATHING_IPHONE, "timestamp": "2026-10-04T12:15:00Z"})
    await async_wait_recording_done(hass)

    state = hass.states.get("sensor.owen_s_iphone_breathing_disturbances")
    assert (state.state, state.attributes["unit_of_measurement"]) == ("3.4", "events/h")
    assert "device_class" not in state.attributes
    assert state.attributes["measured_at"] == "2026-10-04T06:30:00+00:00"
    assert state.attributes["source"] == APPLE_WATCH
    assert hass.states.get("sensor.owen_s_pixel_breathing_disturbances") is None
    # The sensors that were there stay as they were.
    assert _sensor(hass, "owen_s_iphone_sleeping_wrist_temperature") == ("35.42", "°C")

    listed = {item["statistic_id"]: item for item in await async_list_statistic_ids(hass)}
    sid = statistic_id(iphone, "breathing_disturbances")
    assert listed[sid]["statistics_unit_of_measurement"] == "events/h"
    assert listed[sid]["has_sum"] is False
    assert statistic_id(pixel, "breathing_disturbances") not in listed
    hours = statistics_during_period(
        hass, datetime(2020, 1, 1, tzinfo=UTC), None, {sid}, "hour", None, {"mean", "min", "max"}
    )[sid]
    assert [(row["start"], row["mean"], row["min"], row["max"]) for row in hours] == [
        (datetime(2026, 10, 4, 6, tzinfo=UTC).timestamp(), 3.4, 3.4, 3.4)
    ]


# --- Body mass index and waist circumference --------------------------------------

# Two instant body measures only Apple Health keeps, sent by the iPhone app from 1.16.0.
# A body mass index as the Health app or a scale's app writes it, twice in one hour.
HEALTH_APP = "com.apple.Health"
BODY_MASS_INDEX = [
    {
        "kilograms_per_square_meter": 23.6,
        "time": f"{TODAY}T07:05:00Z",
        "uuid": "bmi-1",
        "source": HEALTH_APP,
    },
    {
        "kilograms_per_square_meter": 23.4,
        "time": f"{TODAY}T07:40:00Z",
        "uuid": "bmi-2",
        "source": HEALTH_APP,
    },
]
WAIST = [{"meters": 0.845, "time": f"{TODAY}T07:10:00Z", "uuid": "waist-1", "source": HEALTH_APP}]
BODY_IPHONE = {
    **IPHONE,
    "app_version": "1.16.0",
    "body_mass_index": BODY_MASS_INDEX,
    "waist_circumference": WAIST,
}


def test_the_body_mass_index_and_the_waist_are_latest_values() -> None:
    updates = _updates(BODY_IPHONE)

    bmi = updates["body_mass_index"]
    # The newest of the two.
    assert bmi.value == 23.4
    assert bmi.measured_at == datetime(2026, 10, 4, 7, 40, tzinfo=UTC)
    assert bmi.attributes == {"source": HEALTH_APP, "uuid": "bmi-2"}
    waist = updates["waist_circumference"]
    assert waist.value == 0.845
    assert waist.measured_at == datetime(2026, 10, 4, 7, 10, tzinfo=UTC)
    assert waist.attributes == {"source": HEALTH_APP, "uuid": "waist-1"}


def test_the_body_mass_index_and_the_waist_go_into_the_ledger() -> None:
    ledger = Ledger()
    change = apply_payload(ledger, BODY_IPHONE, tz=TZ)

    hour = "2026-10-04T07:00:00+00:00"
    bmi = ledger.hours["body_mass_index"][hour]
    assert (bmi.count, bmi.minimum, bmi.maximum) == (2, 23.4, 23.6)
    assert bmi.mean == pytest.approx(23.5)
    waist = ledger.hours["waist_circumference"][hour]
    assert (waist.count, waist.mean, waist.minimum, waist.maximum) == (1, 0.845, 0.845, 0.845)
    assert {"body_mass_index", "waist_circumference"} <= set(change.hour_keys)
    assert set(ledger.hours) <= HOUR_KEYS


def test_a_deleted_body_mass_index_or_waist_takes_nothing_along() -> None:
    """As for weight and height: an hour's mean keeps no record to take out, and the
    sensor keeps the newest reading it had."""
    ledger = Ledger()
    apply_payload(ledger, BODY_IPHONE, tz=TZ)
    before = ledger.to_dict()
    payload = _iphone(
        app_version="1.16.0",
        deleted_records=[
            {"type": "body_mass_index", "uuid": "bmi-2"},
            {"type": "waist_circumference", "uuid": "waist-1"},
        ],
    )

    assert apply_payload(ledger, payload, tz=TZ).is_empty
    assert ledger.to_dict() == before
    assert [update.key for update in parse_payload(payload, tz=TZ)] == [KEY_LAST_HEALTH_SYNC]


def test_a_payload_without_them_has_neither() -> None:
    """An Android phone, or an iPhone app before 1.16.0, sends no such key."""
    for payload in (ANDROID, IPHONE, _iphone(body_mass_index=[], waist_circumference=[])):
        ledger = Ledger()
        apply_payload(ledger, payload, tz=TZ)
        updates = _updates(payload)
        for key in ("body_mass_index", "waist_circumference"):
            assert key not in updates
            assert key not in ledger.hours

    # Everything else of the payload is as it was with the two next to it, which are three
    # records more in the count of the sync.
    without, others = _updates(IPHONE), _updates(BODY_IPHONE)
    del others["body_mass_index"], others["waist_circumference"]
    counts = [
        each.pop(KEY_LAST_HEALTH_SYNC).attributes["record_count"] for each in (without, others)
    ]
    assert counts[1] == counts[0] + 3
    assert others == without


def test_a_body_record_that_cannot_be_read_is_left_out() -> None:
    unreadable = _iphone(
        body_mass_index=[
            {**BODY_MASS_INDEX[0], "kilograms_per_square_meter": "23"},
            {**BODY_MASS_INDEX[0], "kilograms_per_square_meter": None},
            {"kilograms_per_square_meter": 22.0, "uuid": "bmi-3"},
        ],
        waist_circumference=[{**WAIST[0], "meters": True}, {**WAIST[0], "time": "yesterday"}],
    )
    updates = _updates(unreadable)

    assert "body_mass_index" not in updates and "waist_circumference" not in updates


def test_the_body_mass_index_and_the_waist_have_a_name_and_an_icon() -> None:
    folder = "custom_components/life_dashboard"
    with open(f"{folder}/icons.json") as handle:
        icons = json.load(handle)["entity"]["sensor"]
    with open(f"{folder}/translations/en.json") as handle:
        english = json.load(handle)["entity"]["sensor"]
    with open(f"{folder}/translations/de.json", encoding="utf-8") as handle:
        german = json.load(handle)["entity"]["sensor"]

    assert icons["body_mass_index"]["default"] == "mdi:human"
    assert icons["waist_circumference"]["default"] == "mdi:tape-measure"
    assert english["body_mass_index"]["name"] == "Body mass index"
    assert english["waist_circumference"]["name"] == "Waist circumference"
    assert german["body_mass_index"]["name"] == "Body-Mass-Index"
    assert german["waist_circumference"]["name"] == "Taillenumfang"


async def test_the_body_mass_index_and_the_waist_in_home_assistant(
    hass: HomeAssistant, hass_client_no_auth, phones
) -> None:
    from homeassistant.components.recorder.statistics import async_list_statistic_ids

    pixel, iphone = phones
    client = await hass_client_no_auth()
    # The Android phone and an iPhone app before 1.16.0 send everything they have, and
    # that is not these.
    await _post(hass, client, PIXEL, ANDROID)
    await _post(hass, client, PHONE, IPHONE)
    for phone in ("owen_s_pixel", "owen_s_iphone"):
        for key in ("body_mass_index", "waist_circumference"):
            assert hass.states.get(f"sensor.{phone}_{key}") is None, (phone, key)

    await _post(hass, client, PHONE, {**BODY_IPHONE, "timestamp": "2026-10-04T12:15:00Z"})
    await async_wait_recording_done(hass)

    bmi = hass.states.get("sensor.owen_s_iphone_body_mass_index")
    assert bmi.state == "23.4"
    assert "unit_of_measurement" not in bmi.attributes
    assert "device_class" not in bmi.attributes
    assert "state_class" not in bmi.attributes
    assert bmi.attributes["measured_at"] == "2026-10-04T07:40:00+00:00"
    assert (bmi.attributes["source"], bmi.attributes["uuid"]) == (HEALTH_APP, "bmi-2")

    waist = hass.states.get("sensor.owen_s_iphone_waist_circumference")
    assert (waist.state, waist.attributes["unit_of_measurement"]) == ("0.845", "m")
    assert waist.attributes["device_class"] == "distance"
    assert "state_class" not in waist.attributes
    assert waist.attributes["measured_at"] == "2026-10-04T07:10:00+00:00"
    assert (waist.attributes["source"], waist.attributes["uuid"]) == (HEALTH_APP, "waist-1")

    for key in ("body_mass_index", "waist_circumference"):
        assert hass.states.get(f"sensor.owen_s_pixel_{key}") is None, key
    # The sensors that were there stay as they were.
    assert _sensor(hass, "owen_s_iphone_sleeping_wrist_temperature") == ("35.42", "°C")

    listed = {item["statistic_id"]: item for item in await async_list_statistic_ids(hass)}
    expected = {"body_mass_index": None, "waist_circumference": "m"}
    for key, unit in expected.items():
        sid = statistic_id(iphone, key)
        assert listed[sid]["statistics_unit_of_measurement"] == unit, key
        assert listed[sid]["has_sum"] is False, key
        assert statistic_id(pixel, key) not in listed, key

    def hours(key: str) -> list[tuple]:
        sid = statistic_id(iphone, key)
        rows = statistics_during_period(
            hass,
            datetime(2020, 1, 1, tzinfo=UTC),
            None,
            {sid},
            "hour",
            None,
            {"mean", "min", "max"},
        )[sid]
        return [(row["start"], row["mean"], row["min"], row["max"]) for row in rows]

    seven = datetime(2026, 10, 4, 7, tzinfo=UTC).timestamp()
    assert hours("body_mass_index") == [(seven, pytest.approx(23.5), 23.4, 23.6)]
    assert hours("waist_circumference") == [(seven, 0.845, 0.845, 0.845)]

    # A deletion leaves the sensors and the statistics as they were.
    deletion = _iphone(
        app_version="1.16.0",
        timestamp="2026-10-04T12:30:00Z",
        deleted_records=[
            {"type": "body_mass_index", "uuid": "bmi-2"},
            {"type": "waist_circumference", "uuid": "waist-1"},
        ],
    )
    await _post(hass, client, PHONE, deletion)
    await async_wait_recording_done(hass)
    assert hass.states.get("sensor.owen_s_iphone_body_mass_index").state == "23.4"
    assert _sensor(hass, "owen_s_iphone_waist_circumference") == ("0.845", "m")
    assert hours("body_mass_index") == [(seven, pytest.approx(23.5), 23.4, 23.6)]
