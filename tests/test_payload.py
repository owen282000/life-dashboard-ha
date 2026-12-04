"""Test signature verification and payload parsing.

These tests import nothing from Home Assistant, on purpose: the whole contract with
the phone is checked here, so the Home Assistant side has little left to get wrong.
"""

import json
import math
import struct
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.life_dashboard.nutrition import NUTRITION_SENSORS
from custom_components.life_dashboard.payload import (
    APP_PACKAGE,
    KEY_LAST_HEALTH_SYNC,
    KEY_LAST_SCREEN_TIME_SYNC,
    KEY_SCREEN_TIME_APPS,
    SENSOR_SPECS,
    SensorUpdate,
    is_fallback_label,
    is_fresh,
    is_heartbeat,
    parse_instant,
    parse_payload,
    response_body,
    response_key,
    response_signature_for,
    signature_for,
    state_value,
    verify_signature,
)
from custom_components.life_dashboard.sleep import LAST_NIGHT_KEYS
from custom_components.life_dashboard.workouts import day_updates, last_workout_update


def _amsterdam() -> ZoneInfo:
    """A real zone, so local midnight is not the same moment as a UTC one.

    Amsterdam is +02:00 in September, which is what makes the day-total boundary
    worth asserting at all.
    """
    return ZoneInfo("Europe/Amsterdam")


def _by_key(updates: list[SensorUpdate]) -> dict[str, SensorUpdate]:
    return {update.key: update for update in updates}


# --- Signing ---------------------------------------------------------------


def test_known_answer_vector() -> None:
    """The app's own unit test vector, so both sides provably agree.

    From WebhookSupportTest.kt in the companion app.
    """
    expected = "sha256=f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8"
    body = b"The quick brown fox jumps over the lazy dog"
    assert signature_for("key", body) == expected
    assert verify_signature("key", body, expected)


def test_signature_rejects() -> None:
    """A changed body, a wrong secret, a missing header and uppercase hex all fail."""
    body = b'{"test":true}'
    good = signature_for("secret", body)
    assert not verify_signature("secret", body + b" ", good)
    assert not verify_signature("other", body, good)
    assert not verify_signature("secret", body, None)
    assert not verify_signature("secret", body, "")
    assert not verify_signature("secret", body, good.upper())
    assert not verify_signature("secret", body, good.removeprefix("sha256="))


def test_response_key_is_derived_not_the_secret() -> None:
    """The answer is signed with HMAC(secret, label), never with the secret itself.

    Reference values computed independently, so the app's test can carry the same
    vector: secret "key", the fox as body.
    """
    body = b"The quick brown fox jumps over the lazy dog"
    assert response_key("key").hex() == (
        "231a58ff1a4b95092f9b57457cebbb954207bafa208a00982abe19b95a0303c8"
    )
    assert response_signature_for("key", body) == (
        "sha256=1f5e6e7bf7761bb81dcbbb34f09b6ba176523cdeba9e80d9a28dce3f34791e9b"
    )
    # A request signature can never pass as an answer signature.
    assert response_signature_for("key", body) != signature_for("key", body)


@pytest.mark.parametrize(
    ("timestamp", "fresh"),
    [
        ("2026-11-20T12:00:00Z", True),
        ("2026-11-20T11:50:00Z", True),
        ("2026-11-20T12:10:00.000Z", True),
        ("2026-11-20T13:10:00+01:00", True),
        ("2026-11-20T11:49:59Z", False),
        ("2026-11-20T12:10:01Z", False),
        ("2026-11-20T12:00:00", False),
        ("yesterday", False),
        (None, False),
    ],
)
def test_is_fresh(timestamp: str | None, fresh: bool) -> None:
    """Ten minutes either way, the window the phone gives the answer's issued_at."""
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    data = {"source": "health_connect"} if timestamp is None else {"timestamp": timestamp}
    assert is_fresh(data, now) is fresh


def test_response_body_announces_and_only_pages_when_asked() -> None:
    issued = datetime(2026, 9, 27, 6, 35, 1, 500000, tzinfo=UTC)
    plain = response_body(
        version="0.7.0", in_reply_to="sha256=abc", issued_at=issued, configured=["weight"]
    )
    assert plain == {
        "life_dashboard": {"version": "0.7.0", "writeback": 1, "signed_body": 1},
        "writeback": {
            "in_reply_to": "sha256=abc",
            "issued_at": "2026-09-27T06:35:01Z",
            "configured": ["weight"],
        },
    }
    paged = response_body(
        version="0.7.0",
        in_reply_to="sha256=abc",
        issued_at=issued,
        configured=["weight"],
        pending=[],
        more=False,
    )
    assert paged["writeback"]["pending"] == []
    assert paged["writeback"]["more"] is False


# --- Timestamps ------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "microsecond"),
    [
        ("2026-09-15T16:55:02Z", 0),
        ("2026-09-15T16:55:02.123Z", 123000),
        ("2026-09-15T16:55:02.123456Z", 123456),
        # Java can emit nanoseconds; Python accepts six digits.
        ("2026-09-15T16:55:02.123456789Z", 123456),
    ],
)
def test_parse_instant(value: str, microsecond: int) -> None:
    parsed = parse_instant(value)
    assert parsed.microsecond == microsecond
    assert parsed.tzinfo is not None
    assert parsed.astimezone(UTC).hour == 16


@pytest.mark.parametrize("value", ["2026-09-15T16:55:02", "not a date", None, 12345, ""])
def test_parse_instant_rejects(value) -> None:
    with pytest.raises(ValueError):
        parse_instant(value)


# --- Test pings ------------------------------------------------------------


def test_test_ping_health() -> None:
    """A health test ping updates only the diagnostic sensor."""
    updates = parse_payload(
        {
            "test": True,
            "message": "Test ping from Life Dashboard Companion",
            "timestamp": "2026-09-15T16:55:02Z",
            "source": "health_connect",
        },
        tz=_amsterdam(),
    )
    assert [u.key for u in updates] == [KEY_LAST_HEALTH_SYNC]
    update = updates[0]
    assert update.value == parse_instant("2026-09-15T16:55:02Z")
    assert update.attributes["record_count"] == 0
    assert update.attributes["backfill"] is False


def test_test_ping_screen_time() -> None:
    updates = parse_payload(
        {"test": True, "timestamp": "2026-09-15T16:55:02Z", "source": "screen_time"},
        tz=_amsterdam(),
    )
    assert [u.key for u in updates] == [KEY_LAST_SCREEN_TIME_SYNC]


def test_ios_test_ping() -> None:
    """The iOS ping carries app_version as well."""
    updates = parse_payload(
        {
            "test": True,
            "timestamp": "2026-09-15T16:55:02Z",
            "app_version": "1.3.0",
            "source": "healthkit_ios",
        },
        tz=_amsterdam(),
    )
    assert [u.key for u in updates] == [KEY_LAST_HEALTH_SYNC]
    assert updates[0].attributes["app_version"] == "1.3.0"
    assert updates[0].attributes["source"] == "healthkit_ios"


# --- Health payloads -------------------------------------------------------


def test_health_minimal() -> None:
    """Day totals come from daily_totals, never from summing the raw records."""
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-15T16:55:02Z",
                "app_version": "1.15.0",
                "source": "health_connect",
                "daily_totals": [
                    {"date": "2026-09-14", "steps": 8000},
                    {"date": "2026-09-15", "steps": 4212, "distance_meters": 3128.5},
                ],
                "steps": [
                    {
                        "count": 120,
                        "start_time": "2026-09-15T16:50:00Z",
                        "end_time": "2026-09-15T16:55:00Z",
                        "uuid": "abc",
                    }
                ],
            },
            tz=_amsterdam(),
        )
    )

    # The newest day wins, and a missing field produces no sensor rather than a zero.
    assert updates["steps_today"].value == 4212
    assert updates["distance_today"].value == 3128.5 / 1000  # in km since 1.0.0
    assert "active_calories_today" not in updates
    assert "total_calories_today" not in updates

    # Local midnight in Amsterdam, which is 22:00 UTC the day before.
    midnight = updates["steps_today"].last_reset
    assert midnight == datetime(2026, 9, 15, 0, 0, tzinfo=_amsterdam())
    assert midnight.astimezone(UTC).hour == 22
    assert updates["steps_today"].attributes == {"date": "2026-09-15"}

    # Raw step records drive no sensor of their own, but they do count.
    assert updates[KEY_LAST_HEALTH_SYNC].attributes["record_count"] == 1


def test_health_every_latest_sensor() -> None:
    """One record of every mapped type gives every latest-value sensor."""
    time = "2026-09-15T10:00:00Z"
    payload = {
        "timestamp": "2026-09-15T16:55:02Z",
        "source": "health_connect",
        "heart_rate": [{"bpm": 62, "time": time}],
        "resting_heart_rate": [{"bpm": 54, "time": time}],
        "heart_rate_variability": [{"heart_rate_variability_millis": 48.5, "time": time}],
        "speed": [{"meters_per_second": 3.2, "time": time}],
        "sleep": [{"session_end_time": time, "duration_seconds": 27000}],
        "weight": [{"kilograms": 78.4, "time": time}],
        "blood_pressure": [{"systolic": 118.0, "diastolic": 76.0, "time": time}],
        "blood_glucose": [{"mmol_per_liter": 5.4, "time": time}],
        "oxygen_saturation": [{"percentage": 97.0, "time": time}],
        "body_temperature": [{"celsius": 36.7, "time": time}],
        "skin_temperature": [{"delta_celsius": -0.25, "time": time}],
        "basal_body_temperature": [{"celsius": 36.4, "time": time}],
        "respiratory_rate": [{"rate": 14.2, "time": time}],
        "hydration": [{"liters": 0.33, "start_time": time, "end_time": time}],
        "body_fat": [{"percentage": 18.2, "time": time}],
        "lean_body_mass": [{"kilograms": 64.1, "time": time}],
        "bone_mass": [{"kilograms": 3.2, "time": time}],
        "body_water_mass": [{"kilograms": 45.0, "time": time}],
        "basal_metabolic_rate": [{"kilocalories_per_day": 1680.0, "time": time}],
        "vo2_max": [{"vo2_ml_per_min_per_kg": 44.1, "time": time}],
        "height": [{"meters": 1.83, "time": time}],
    }
    updates = _by_key(parse_payload(payload, tz=_amsterdam()))

    assert updates["heart_rate"].value == 62
    assert isinstance(updates["heart_rate"].value, int)
    assert updates["resting_heart_rate"].value == 54
    assert updates["heart_rate_variability"].value == 48.5
    assert updates["speed"].value == 3.2
    # Sleep is sent in seconds and presented in hours.
    assert updates["sleep_duration"].value == 7.5
    assert updates["weight"].value == 78.4
    assert updates["blood_pressure_systolic"].value == 118.0
    assert updates["blood_pressure_diastolic"].value == 76.0
    assert updates["blood_glucose"].value == 5.4
    assert updates["oxygen_saturation"].value == 97.0
    assert updates["body_temperature"].value == 36.7
    assert updates["skin_temperature_delta"].value == -0.25
    assert updates["basal_body_temperature"].value == 36.4
    assert updates["respiratory_rate"].value == 14.2
    assert updates["hydration"].value == 0.33
    assert updates["body_fat"].value == 18.2
    assert updates["lean_body_mass"].value == 64.1
    assert updates["bone_mass"].value == 3.2
    assert updates["body_water_mass"].value == 45.0
    assert updates["basal_metabolic_rate"].value == 1680.0
    assert updates["vo2_max"].value == 44.1
    assert updates["height"].value == 1.83

    # Every one of them describes the record's own moment, not the sync's.
    assert updates["heart_rate"].measured_at == parse_instant(time)
    assert updates[KEY_LAST_HEALTH_SYNC].measured_at == parse_instant("2026-09-15T16:55:02Z")
    # 21 arrays, 22 sensors: blood_pressure yields both systolic and diastolic.
    assert updates[KEY_LAST_HEALTH_SYNC].attributes["record_count"] == 21
    assert len([u for u in updates if u not in {KEY_LAST_HEALTH_SYNC}]) == 22


def test_latest_wins_inside_batch() -> None:
    """Records arrive in no particular order; the newest one is the value."""
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-15T16:55:02Z",
                "source": "health_connect",
                "heart_rate": [
                    {"bpm": 61, "time": "2026-09-15T12:00:00Z", "uuid": "b"},
                    {"bpm": 58, "time": "2026-09-15T08:00:00Z", "uuid": "a"},
                    {"bpm": 70, "time": "2026-09-15T10:00:00Z", "uuid": "c"},
                ],
            },
            tz=_amsterdam(),
        )
    )
    assert updates["heart_rate"].value == 61
    assert updates["heart_rate"].attributes["uuid"] == "b"


def test_record_attributes() -> None:
    """source and uuid ride along; a missing one is simply absent."""
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-15T16:55:02Z",
                "source": "health_connect",
                "weight": [
                    {
                        "kilograms": 78.4,
                        "time": "2026-09-15T10:00:00Z",
                        "uuid": "id-1",
                        "source": "com.google.android.apps.fitness",
                    }
                ],
                "height": [{"meters": 1.83, "time": "2026-09-15T10:00:00Z"}],
            },
            tz=_amsterdam(),
        )
    )
    assert updates["weight"].attributes == {
        "uuid": "id-1",
        "source": "com.google.android.apps.fitness",
    }
    assert updates["height"].attributes == {}


def test_bucketed_measured() -> None:
    """A bucketed average series uses the newest bucket's avg."""
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-15T16:55:02Z",
                "source": "health_connect",
                "heart_rate": [
                    {
                        "bucket_start": "2026-09-15T08:00:00Z",
                        "bucket_end": "2026-09-15T08:01:00Z",
                        "sample_count": 58,
                        "avg": 72.4,
                        "min": 66,
                        "max": 81,
                        "sources": ["com.garmin.android.apps.connectmobile"],
                    },
                    {
                        "bucket_start": "2026-09-15T09:00:00Z",
                        "bucket_end": "2026-09-15T09:01:00Z",
                        "sample_count": 60,
                        "avg": 68.1,
                        "min": 60,
                        "max": 77,
                        "sources": ["com.garmin.android.apps.connectmobile", "com.fitbit"],
                    },
                ],
                "_resolutions": {"heart_rate": "1m"},
            },
            tz=_amsterdam(),
        )
    )
    update = updates["heart_rate"]
    assert update.value == 68.1
    assert update.measured_at == parse_instant("2026-09-15T09:01:00Z")
    assert update.attributes["sample_count"] == 60
    assert update.attributes["min"] == 60
    assert update.attributes["max"] == 77
    assert update.attributes["sources"] == "com.garmin.android.apps.connectmobile, com.fitbit"
    assert "uuid" not in update.attributes


def test_bucketed_accumulated_ignored() -> None:
    """Bucketed steps carry no average; the day figure comes from daily_totals."""
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-15T16:55:02Z",
                "source": "health_connect",
                "steps": [
                    {
                        "bucket_start": "2026-09-15T08:00:00Z",
                        "bucket_end": "2026-09-15T09:00:00Z",
                        "sample_count": 12,
                        "total": 1840,
                    }
                ],
                "_resolutions": {"steps": "1h"},
            },
            tz=_amsterdam(),
        )
    )
    assert set(updates) == {KEY_LAST_HEALTH_SYNC}


def test_unmapped_types_ignored_but_counted() -> None:
    """Event-like types get no sensor, matching the app's MQTT behaviour."""
    updates = parse_payload(
        {
            "timestamp": "2026-09-15T16:55:02Z",
            "source": "health_connect",
            "exercise": [
                {
                    "type": "running",
                    "start_time": "2026-09-15T08:00:00Z",
                    "end_time": "2026-09-15T08:40:00Z",
                    "duration_seconds": 2400,
                }
            ],
            "nutrition": [{"calories": 540.0, "start_time": "2026-09-15T12:00:00Z"}],
            "menstruation_flow": [{"flow": "light", "time": "2026-09-15T07:00:00Z"}],
            "sexual_activity": [{"protection_used": True, "time": "2026-09-14T22:00:00Z"}],
        },
        tz=_amsterdam(),
    )
    assert [u.key for u in updates] == [KEY_LAST_HEALTH_SYNC]
    assert updates[0].attributes["record_count"] == 4


def test_own_records_feed_no_sensor() -> None:
    """What the app wrote to Health Connect for us comes back at the next sync.

    It is what Home Assistant sent, so the sensor keeps the value from the app's
    other sources and looks further back when the own record is the newest.
    """
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-27T07:00:00Z",
                "source": "health_connect",
                "weight": [
                    {"kilograms": 81.35, "time": "2026-09-27T06:30:00Z", "source": APP_PACKAGE},
                    {"kilograms": 80.0, "time": "2026-09-26T06:30:00Z", "source": "Zepp"},
                ],
                "body_fat": [
                    {"percentage": 20.1, "time": "2026-09-27T06:30:00Z", "source": APP_PACKAGE}
                ],
            },
            tz=_amsterdam(),
        )
    )
    assert updates["weight"].value == 80.0
    assert "body_fat" not in updates


def test_heartbeat_yields_nothing() -> None:
    """A heartbeat asks for readings; it is not a sync and moves no sensor."""
    beat = {
        "timestamp": "2026-09-27T06:35:00Z",
        "app_version": "1.20.0",
        "source": "health_connect",
        "writeback": {"protocol": 1, "types": ["weight"], "history": False},
    }
    assert is_heartbeat(beat)
    assert parse_payload(beat, tz=_amsterdam()) == []
    # With records it is an ordinary sync that happens to carry the block.
    sync = {**beat, "weight": [{"kilograms": 80.0, "time": "2026-09-27T06:30:00Z"}]}
    assert not is_heartbeat(sync)
    assert "weight" in _by_key(parse_payload(sync, tz=_amsterdam()))
    # A test ping and a screen time payload are never heartbeats.
    assert not is_heartbeat({**beat, "test": True})
    assert not is_heartbeat({**beat, "source": "screen_time"})
    assert not is_heartbeat({**beat, "daily_totals": []})


def test_bad_record_skipped() -> None:
    """One unreadable record must not cost the user the rest of the sync."""
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-15T16:55:02Z",
                "source": "health_connect",
                "heart_rate": [
                    {"bpm": 61},  # no time
                    {"time": "2026-09-15T12:00:00Z"},  # no value
                    {"bpm": "many", "time": "2026-09-15T13:00:00Z"},  # not a number
                    "not even an object",
                    {"bpm": 64, "time": "2026-09-15T11:00:00Z"},  # the only usable one
                ],
                "weight": [{"kilograms": 78.4, "time": "nonsense"}],
            },
            tz=_amsterdam(),
        )
    )
    assert updates["heart_rate"].value == 64
    assert "weight" not in updates


def test_backfill_moves_no_last_sync() -> None:
    """A backfill chunk gives its records, but not the last-sync timestamp.

    A year of backfill is hundreds of POSTs a second or two apart; a moving last sync
    would put a logbook line and a recorder row in for every one of them.
    """
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-15T16:55:02Z",
                "source": "health_connect",
                "backfill": True,
                "window_start": "2026-09-01T00:00:00Z",
                "window_end": "2026-09-04T00:00:00Z",
                "daily_totals": [{"date": "2026-09-03", "steps": 8100}],
                "weight": [{"kilograms": 77.0, "time": "2026-09-02T07:00:00Z"}],
            },
            tz=_amsterdam(),
        )
    )
    assert KEY_LAST_HEALTH_SYNC not in updates
    # The old records still produce updates; the caller's ordering rule drops them.
    assert updates["weight"].measured_at == parse_instant("2026-09-02T07:00:00Z")
    assert updates["steps_today"].value == 8100


def test_backfill_without_records_gives_nothing() -> None:
    """A chunk with nothing in it moves no sensor at all."""
    payload = {"timestamp": "2026-09-15T16:55:02Z", "source": "healthkit_ios", "backfill": True}
    assert parse_payload(payload, tz=_amsterdam()) == []


def test_a_regular_sync_still_moves_last_sync() -> None:
    """Without the flag, or with it false, the last sync moves as before."""
    for backfill in ({}, {"backfill": False}):
        updates = _by_key(
            parse_payload(
                {"timestamp": "2026-09-15T16:55:02Z", "source": "health_connect", **backfill},
                tz=_amsterdam(),
            )
        )
        assert updates[KEY_LAST_HEALTH_SYNC].attributes["backfill"] is False


def test_healthkit_ios_payload() -> None:
    """An iOS app before 1.4.0 sends no daily_totals, and its blood pressure can lack diastolic."""
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-15T16:55:02Z",
                "app_version": "1.3.0",
                "source": "healthkit_ios",
                "blood_pressure": [
                    {
                        "systolic": 120.0,
                        "diastolic": 78.0,
                        "time": "2026-09-15T08:00:00Z",
                        "uuid": "older-pair",
                    },
                    {
                        "systolic": 124.0,
                        "time": "2026-09-15T10:00:00Z",
                        "uuid": "newer-systolic-only",
                    },
                ],
                "steps": [
                    {
                        "count": 900,
                        "start_time": "2026-09-15T09:00:00Z",
                        "end_time": "2026-09-15T10:00:00Z",
                    }
                ],
            },
            tz=_amsterdam(),
        )
    )
    # No day totals from an iPhone that does not send them.
    assert "steps_today" not in updates
    # Systolic from the newest record, diastolic from the newest one that has it.
    assert updates["blood_pressure_systolic"].value == 124.0
    assert updates["blood_pressure_systolic"].attributes["uuid"] == "newer-systolic-only"
    assert updates["blood_pressure_diastolic"].value == 78.0
    assert updates["blood_pressure_diastolic"].attributes["uuid"] == "older-pair"
    assert updates[KEY_LAST_HEALTH_SYNC].attributes["source"] == "healthkit_ios"


def test_healthkit_ios_daily_totals() -> None:
    """From 1.4.0 the iOS app sends Android's daily_totals: today and two days back.

    A field HealthKit has nothing for is left out rather than sent as 0, so total
    calories are missing on a day without resting energy (no Watch).
    """
    updates = _by_key(
        parse_payload(
            {
                "timestamp": "2026-09-15T16:55:02Z",
                "app_version": "1.4.0",
                "source": "healthkit_ios",
                "daily_totals": [
                    {"date": "2026-09-14", "steps": 8100, "distance_meters": 6100.5},
                    {
                        "date": "2026-09-15",
                        "steps": 4212,
                        "distance_meters": 3150.25,
                        "active_calories": 310.4,
                    },
                    {"date": "2026-09-13", "steps": 9900},
                ],
            },
            tz=_amsterdam(),
        )
    )
    assert updates["steps_today"].value == 4212
    assert updates["steps_today"].attributes == {"date": "2026-09-15"}
    assert updates["distance_today"].value == 3150.25 / 1000
    assert updates["active_calories_today"].value == 310.4
    assert "total_calories_today" not in updates
    assert updates[KEY_LAST_HEALTH_SYNC].attributes["source"] == "healthkit_ios"


def test_health_payload_with_only_empty_arrays() -> None:
    """The documented example payload: every array present, all empty."""
    payload = {
        "timestamp": "2026-09-15T12:00:00Z",
        "app_version": "1.15.0",
        "source": "health_connect",
    }
    from custom_components.life_dashboard.payload import HEALTH_ARRAYS

    payload.update({name: [] for name in HEALTH_ARRAYS})
    updates = parse_payload(payload, tz=_amsterdam())
    assert [u.key for u in updates] == [KEY_LAST_HEALTH_SYNC]
    assert updates[0].attributes["record_count"] == 0


# --- Screen time -----------------------------------------------------------


def _screen_time_payload() -> dict:
    return {
        "timestamp": "2026-09-15T16:55:02Z",
        "app_version": "1.15.0",
        "device": "Google Pixel 8",
        "source": "screen_time",
        "screen_time": [
            {
                "date": "2026-09-14",
                "total_screen_time_minutes": 212,
                "apps": [
                    {
                        "package": "com.spotify.music",
                        "name": "Spotify",
                        "minutes": 95,
                        "last_used": "2026-09-14T22:10:00Z",
                    }
                ],
            },
            {
                "date": "2026-09-15",
                "total_screen_time_minutes": 143,
                "apps": [
                    {
                        "package": "com.android.chrome",
                        "name": "Chrome",
                        "minutes": 61,
                        "last_used": "2026-09-15T16:40:00Z",
                    },
                    {
                        "package": "com.whatsapp",
                        "name": "WhatsApp",
                        "minutes": 44,
                        "last_used": "2026-09-15T16:50:00Z",
                    },
                    {
                        "package": "com.spotify.music",
                        "name": "Spotify",
                        "minutes": 22,
                        "last_used": "2026-09-15T15:00:00Z",
                    },
                ],
            },
        ],
    }


def test_screen_time_backfill_moves_no_last_sync() -> None:
    """The rule holds for screen time too, should it ever send a backfill."""
    updates = _by_key(parse_payload({**_screen_time_payload(), "backfill": True}, tz=_amsterdam()))
    assert KEY_LAST_SCREEN_TIME_SYNC not in updates
    assert "screen_time_today" in updates


def test_screen_time() -> None:
    updates = _by_key(parse_payload(_screen_time_payload(), tz=_amsterdam()))

    assert updates["screen_time_today"].value == pytest.approx(143 / 60, abs=1e-4)
    assert updates["screen_time_today"].last_reset == datetime(
        2026, 9, 15, 0, 0, tzinfo=_amsterdam()
    )
    assert updates["screen_time_today"].attributes["app_count"] == 3
    assert updates["screen_time_today"].attributes["top_apps"] == (
        "Chrome (61 min), WhatsApp (44 min), Spotify (22 min)"
    )
    assert updates["screen_time_today"].attributes["apps"] == [
        {"package": "com.android.chrome", "name": "Chrome", "minutes": 61},
        {"package": "com.whatsapp", "name": "WhatsApp", "minutes": 44},
        {"package": "com.spotify.music", "name": "Spotify", "minutes": 22},
    ]

    assert updates["screen_time_yesterday"].value == pytest.approx(212 / 60, abs=1e-4)
    # Only today's total resets; yesterday is a fixed figure.
    assert updates["screen_time_yesterday"].last_reset is None

    assert updates["screen_time_top_app"].value == "Chrome"
    assert updates["screen_time_top_app"].attributes == {
        "package": "com.android.chrome",
        "minutes": 61,
        "date": "2026-09-15",
    }

    diagnostic = updates[KEY_LAST_SCREEN_TIME_SYNC]
    assert diagnostic.attributes["device"] == "Google Pixel 8"
    assert "record_count" not in diagnostic.attributes


def test_screen_time_single_day() -> None:
    """A fresh install has one day; yesterday simply does not appear."""
    payload = _screen_time_payload()
    payload["screen_time"] = payload["screen_time"][1:]
    updates = _by_key(parse_payload(payload, tz=_amsterdam()))
    assert "screen_time_today" in updates
    assert "screen_time_yesterday" not in updates


def test_screen_time_day_without_apps() -> None:
    """A day with no app rows still gives a total, but no top app."""
    payload = _screen_time_payload()
    payload["screen_time"] = [{"date": "2026-09-15", "total_screen_time_minutes": 12, "apps": []}]
    updates = _by_key(parse_payload(payload, tz=_amsterdam()))
    assert updates["screen_time_today"].value == pytest.approx(12 / 60, abs=1e-4)
    assert updates["screen_time_today"].attributes["top_apps"] == ""
    assert updates["screen_time_today"].attributes["apps"] == []
    assert "screen_time_top_app" not in updates


def test_screen_time_apps_list_has_every_app() -> None:
    """The list goes past five, adds up a package sent twice, names a stand-in like its
    app sensor, and leaves out rows without a package or a whole minute."""
    payload = _screen_time_payload()
    payload["screen_time"] = [
        {
            "date": "2026-09-15",
            "total_screen_time_minutes": 400,
            "apps": [
                *(
                    {"package": f"app.n{n}", "name": f"App {n}", "minutes": n * 10}
                    for n in range(1, 8)
                ),
                {"package": "app.n1", "name": "App 1", "minutes": 25},
                {"package": "org.wakingup.android", "name": "android", "minutes": 12},
                {"package": "", "name": "Nameless", "minutes": 30},
                {"name": "No package", "minutes": 30},
                {"package": "app.short", "name": "Short", "minutes": 0.5},
            ],
        }
    ]
    apps = _by_key(parse_payload(payload, tz=_amsterdam()))["screen_time_today"].attributes["apps"]
    assert [row["package"] for row in apps] == [
        "app.n7",
        "app.n6",
        "app.n5",
        "app.n4",
        "app.n1",
        "app.n3",
        "app.n2",
        "org.wakingup.android",
    ]
    assert apps[4] == {"package": "app.n1", "name": "App 1", "minutes": 35}
    assert apps[-1] == {"package": "org.wakingup.android", "name": "wakingup", "minutes": 12}


def test_screen_time_top_apps_caps_at_five() -> None:
    payload = _screen_time_payload()
    payload["screen_time"] = [
        {
            "date": "2026-09-15",
            "total_screen_time_minutes": 300,
            "apps": [
                {"package": f"app.{n}", "name": f"App {n}", "minutes": n * 10} for n in range(1, 9)
            ],
        }
    ]
    updates = _by_key(parse_payload(payload, tz=_amsterdam()))
    top_apps = updates["screen_time_today"].attributes["top_apps"]
    assert top_apps.count(",") == 4
    assert top_apps.startswith("App 8 (80 min), App 7 (70 min)")
    assert updates["screen_time_today"].attributes["app_count"] == 8


def _filtered_payload() -> dict:
    """The app left WhatsApp out (app 1.23.0): apps filtered, the real total kept."""
    payload = _screen_time_payload()
    payload["app_filter"] = "blocklist"
    today = payload["screen_time"][1]
    today["apps"] = [app for app in today["apps"] if app["package"] != "com.whatsapp"]
    today["filtered_screen_time_minutes"] = 83
    payload["screen_time"][0]["filtered_screen_time_minutes"] = 95
    return payload


def test_screen_time_follows_the_app_filter() -> None:
    updates = _by_key(parse_payload(_filtered_payload(), tz=_amsterdam()))
    assert updates["screen_time_today"].value == pytest.approx(83 / 60, abs=1e-4)
    assert updates["screen_time_today"].attributes["all_apps_minutes"] == 143
    assert updates["screen_time_today"].attributes["app_count"] == 2
    assert updates["screen_time_yesterday"].value == pytest.approx(95 / 60, abs=1e-4)
    assert updates["screen_time_top_app"].value == "Chrome"


def test_screen_time_without_a_filter_has_no_all_apps_attribute() -> None:
    updates = _by_key(parse_payload(_screen_time_payload(), tz=_amsterdam()))
    assert "all_apps_minutes" not in updates["screen_time_today"].attributes


def test_a_filter_that_leaves_no_app_of_today_names_none() -> None:
    """The last top app would otherwise stay, and it may be the one just left out."""
    payload = _filtered_payload()
    payload["app_filter"] = "allowlist"
    payload["screen_time"][1]["apps"] = []
    payload["screen_time"][1]["filtered_screen_time_minutes"] = 0
    updates = _by_key(parse_payload(payload, tz=_amsterdam()))
    assert updates["screen_time_today"].value == 0
    assert updates["screen_time_top_app"].value == "none"
    assert updates["screen_time_top_app"].attributes == {"date": "2026-09-15"}


def test_a_filtered_figure_that_is_not_a_number_skips_the_day() -> None:
    payload = _filtered_payload()
    payload["screen_time"][1]["filtered_screen_time_minutes"] = "83"
    updates = _by_key(parse_payload(payload, tz=_amsterdam()))
    assert "screen_time_today" not in updates


def test_screen_time_app_table() -> None:
    """Every app of the window, with today's minutes and the week's."""
    update = _by_key(parse_payload(_screen_time_payload(), tz=_amsterdam()))[KEY_SCREEN_TIME_APPS]

    assert update.value == "2026-09-15"
    assert update.measured_at == datetime(2026, 9, 15, 0, 0, tzinfo=_amsterdam())
    assert update.attributes == {
        "date": "2026-09-15",
        "apps": {
            "com.spotify.music": {"name": "Spotify", "minutes": 22, "week_minutes": 117},
            "com.android.chrome": {"name": "Chrome", "minutes": 61, "week_minutes": 61},
            "com.whatsapp": {"name": "WhatsApp", "minutes": 44, "week_minutes": 44},
        },
    }


def test_an_app_of_an_earlier_day_only_reads_zero_today() -> None:
    payload = _screen_time_payload()
    payload["screen_time"][1]["apps"].pop()  # Spotify, which 2026-09-14 still has.
    table = _by_key(parse_payload(payload, tz=_amsterdam()))[KEY_SCREEN_TIME_APPS]
    assert table.attributes["apps"]["com.spotify.music"] == {
        "name": "Spotify",
        "minutes": 0,
        "week_minutes": 95,
    }


def test_the_app_table_takes_the_newest_label() -> None:
    payload = _screen_time_payload()
    payload["screen_time"][1]["apps"][2]["name"] = "Spotify: Music and Podcasts"
    table = _by_key(parse_payload(payload, tz=_amsterdam()))[KEY_SCREEN_TIME_APPS]
    assert table.attributes["apps"]["com.spotify.music"]["name"] == "Spotify: Music and Podcasts"


@pytest.mark.parametrize(
    ("package", "label"),
    [
        # The cases of the Android app's own test of fallbackAppName.
        ("org.wakingup.android", "wakingup"),
        ("com.google.android.apps.nexuslauncher", "nexuslauncher"),
        ("com.example", "example"),
        ("com.android.app", "com.android.app"),
        # What the app sent before 1.13.2: the last segment as it is.
        ("org.wakingup.android", "android"),
    ],
)
def test_fallback_labels_are_recognised(package: str, label: str) -> None:
    assert is_fallback_label(package, label)


@pytest.mark.parametrize(
    ("package", "label"),
    [
        ("com.google.android.youtube", "YouTube"),
        ("org.wakingup.android", "Waking Up"),
        ("com.whatsapp", "WhatsApp"),
    ],
)
def test_real_labels_are_not_fallbacks(package: str, label: str) -> None:
    assert not is_fallback_label(package, label)


def test_the_app_table_keeps_a_real_label_over_the_stand_in() -> None:
    """Uninstalled today, the app's days come under a name made from its package."""
    payload = _screen_time_payload()
    payload["screen_time"][1]["apps"][2]["name"] = "music"
    table = _by_key(parse_payload(payload, tz=_amsterdam()))[KEY_SCREEN_TIME_APPS]
    assert table.attributes["apps"]["com.spotify.music"]["name"] == "Spotify"

    # With no real label in the window, the stand-in is still better than nothing.
    payload["screen_time"][0]["apps"][0]["name"] = "music"
    table = _by_key(parse_payload(payload, tz=_amsterdam()))[KEY_SCREEN_TIME_APPS]
    assert table.attributes["apps"]["com.spotify.music"]["name"] == "music"


def test_the_stand_in_of_an_app_before_1_13_2_is_the_one_of_today() -> None:
    """Before 1.13.2 the stand-in was the last segment, "android" for two apps here;
    the table names them as the app does now, so they get sensors that differ."""
    payload = _screen_time_payload()
    payload["app_version"] = "1.12.2"
    payload["screen_time"][1]["apps"] += [
        {"package": "org.wakingup.android", "name": "android", "minutes": 12},
        {"package": "com.instagram.android", "name": "android", "minutes": 9},
        {"package": "com.android.app", "name": "app", "minutes": 7},
    ]
    table = _by_key(parse_payload(payload, tz=_amsterdam()))[KEY_SCREEN_TIME_APPS]
    apps = table.attributes["apps"]
    assert apps["org.wakingup.android"]["name"] == "wakingup"
    assert apps["com.instagram.android"]["name"] == "instagram"
    # Nothing but generic segments: the package itself, as the app does.
    assert apps["com.android.app"]["name"] == "com.android.app"

    # A real label in the window still wins over it.
    payload["screen_time"][0]["apps"].append(
        {"package": "org.wakingup.android", "name": "Waking Up", "minutes": 20}
    )
    table = _by_key(parse_payload(payload, tz=_amsterdam()))[KEY_SCREEN_TIME_APPS]
    apps = table.attributes["apps"]
    assert apps["org.wakingup.android"]["name"] == "Waking Up"


def test_the_app_table_has_no_filtered_app_and_no_app_without_a_package() -> None:
    payload = _filtered_payload()
    payload["screen_time"][1]["apps"].append({"name": "Mystery", "minutes": 30})
    table = _by_key(parse_payload(payload, tz=_amsterdam()))[KEY_SCREEN_TIME_APPS]
    assert set(table.attributes["apps"]) == {"com.spotify.music", "com.android.chrome"}


@pytest.mark.parametrize("minutes", [math.inf, -math.inf, math.nan])
def test_minutes_that_are_not_finite_skip_the_app_and_nothing_else(minutes: float) -> None:
    """json.loads takes NaN and Infinity, and int() of them raises. The app table reads
    every day of the window, so one such row on any day cost the whole payload."""
    payload = _screen_time_payload()
    payload["screen_time"].insert(
        0,
        {
            "date": "2026-09-10",
            "total_screen_time_minutes": 30,
            "apps": [{"package": "com.example.odd", "name": "Odd", "minutes": minutes}],
        },
    )
    payload["screen_time"][2]["apps"][0]["minutes"] = minutes  # Chrome, today.
    updates = _by_key(parse_payload(json.loads(json.dumps(payload)), tz=_amsterdam()))
    assert set(updates[KEY_SCREEN_TIME_APPS].attributes["apps"]) == {
        "com.spotify.music",
        "com.whatsapp",
    }
    assert updates["screen_time_top_app"].value == "WhatsApp"
    assert updates["screen_time_today"].attributes["app_count"] == 2


def test_a_day_without_apps_still_sends_an_empty_app_table() -> None:
    """So every app that has a sensor reads 0 for that day rather than keeping its value."""
    payload = _filtered_payload()
    payload["screen_time"] = [
        {
            "date": "2026-09-16",
            "total_screen_time_minutes": 20,
            "filtered_screen_time_minutes": 0,
            "apps": [],
        }
    ]
    table = _by_key(parse_payload(payload, tz=_amsterdam()))[KEY_SCREEN_TIME_APPS]
    assert table.attributes == {"date": "2026-09-16", "apps": {}}


def test_a_test_ping_sends_no_app_table() -> None:
    updates = parse_payload(
        {"test": True, "timestamp": "2026-09-15T16:55:02Z", "source": "screen_time"},
        tz=_amsterdam(),
    )
    assert KEY_SCREEN_TIME_APPS not in _by_key(updates)


# --- State values ----------------------------------------------------------


def _float32(value: float) -> float:
    """What a reading stored as a 32-bit float reads back as."""
    return struct.unpack("f", struct.pack("f", value))[0]


def test_a_float32_weight_reads_as_the_weight() -> None:
    """The weight of app issue #165: the app that wrote it stored 126.2 kg as a float."""
    assert round(_float32(126.2), 12) == 126.199996948242
    assert state_value("weight", 126.199996948242) == 126.2


@pytest.mark.parametrize("value", [0.35, 1.83, 36.6, 78.45, 126.2, 1680.5])
@pytest.mark.parametrize(
    "key", [key for key, spec in SENSOR_SPECS.items() if spec.precision is not None]
)
def test_every_numeric_sensor_drops_a_float32_tail(key: str, value: float) -> None:
    """Every value with no more decimals than the state keeps comes back exactly."""
    assert state_value(key, _float32(value)) == value


@pytest.mark.parametrize(
    ("key", "value"),
    [
        # Real decimals within the precision plus two stay as they are.
        ("weight", 78.405),
        ("blood_glucose", 5.4321),
        ("hydration", 0.3333),
        ("skin_temperature_delta", -0.2525),
        ("height", 1.8345),
        ("heart_rate_variability", 48.125),
    ],
)
def test_real_decimals_are_kept(key: str, value: float) -> None:
    assert state_value(key, value) == value


def test_only_floats_are_rounded() -> None:
    """Integers stay integers, and a text or a timestamp is not a number to round."""
    assert state_value("steps_today", 8421) == 8421
    assert isinstance(state_value("steps_today", 8421), int)
    assert isinstance(state_value("heart_rate", 61), int)
    # A bucket's average heart rate is a float, and keeps two decimals.
    assert state_value("heart_rate", 61.333333) == 61.33
    # Sleep is seconds over 3600, so it is a float too, and keeps five decimals.
    assert state_value("sleep_duration", 27010 / 3600) == 7.50278
    assert state_value("screen_time_top_app", "YouTube") == "YouTube"
    synced = datetime(2026, 9, 15, 18, 0, tzinfo=UTC)
    assert state_value(KEY_LAST_HEALTH_SYNC, synced) is synced
    # A key without a spec is passed through.
    assert state_value("not_a_sensor", 1.23456789) == 1.23456789


# --- The table itself ------------------------------------------------------


def test_every_emitted_key_has_a_spec() -> None:
    """Whatever the parser can emit, sensor.py must be able to present."""
    payloads = [
        _screen_time_payload(),
        {
            "timestamp": "2026-09-15T16:55:02Z",
            "source": "health_connect",
            "daily_totals": [
                {
                    "date": "2026-09-15",
                    "steps": 1,
                    "distance_meters": 1.0,
                    "active_calories": 1.0,
                    "total_calories": 1.0,
                    "floors_climbed": 1.0,
                    "elevation_gained_meters": 1.0,
                    "wheelchair_pushes": 1,
                    "time_in_daylight_minutes": 1.0,
                }
            ],
        },
        {
            "timestamp": "2026-09-15T16:55:02Z",
            "source": "healthkit_ios",
            "activity_rings": [
                {
                    "date": "2026-09-15",
                    "move_kcal": 1.0,
                    "move_minutes": 1.0,
                    "exercise_minutes": 1.0,
                    "stand_hours": 1.0,
                }
            ],
        },
    ]
    time = "2026-09-15T10:00:00Z"
    payloads.append(
        {
            "timestamp": "2026-09-15T16:55:02Z",
            "source": "health_connect",
            "heart_rate": [{"bpm": 60, "time": time}],
            "resting_heart_rate": [{"bpm": 50, "time": time}],
            "heart_rate_variability": [{"heart_rate_variability_millis": 40.0, "time": time}],
            "speed": [{"meters_per_second": 3.0, "time": time}],
            "sleep": [{"session_end_time": time, "duration_seconds": 100}],
            "weight": [{"kilograms": 70.0, "time": time}],
            "blood_pressure": [{"systolic": 120.0, "diastolic": 80.0, "time": time}],
            "blood_glucose": [{"mmol_per_liter": 5.0, "time": time}],
            "oxygen_saturation": [{"percentage": 98.0, "time": time}],
            "body_temperature": [{"celsius": 36.6, "time": time}],
            "skin_temperature": [{"delta_celsius": 0.1, "time": time}],
            "basal_body_temperature": [{"celsius": 36.5, "time": time}],
            "respiratory_rate": [{"rate": 14.0, "time": time}],
            "hydration": [{"liters": 0.2, "end_time": time}],
            "body_fat": [{"percentage": 20.0, "time": time}],
            "lean_body_mass": [{"kilograms": 60.0, "time": time}],
            "bone_mass": [{"kilograms": 3.0, "time": time}],
            "body_water_mass": [{"kilograms": 40.0, "time": time}],
            "basal_metabolic_rate": [{"kilocalories_per_day": 1600.0, "time": time}],
            "vo2_max": [{"vo2_ml_per_min_per_kg": 40.0, "time": time}],
            "height": [{"meters": 1.8, "time": time}],
            "power": [{"watts": 200.0, "time": time}],
            "cycling_pedaling_cadence": [{"rpm": 85.0, "time": time}],
            "steps_cadence": [{"steps_per_minute": 160.0, "time": time}],
            "walking_speed": [{"meters_per_second": 1.3, "end_time": time}],
            "walking_step_length": [{"meters": 0.7, "end_time": time}],
            "walking_asymmetry": [{"percentage": 2.0, "end_time": time}],
            "walking_double_support": [{"percentage": 28.0, "end_time": time}],
            "walking_steadiness": [{"percentage": 80.0, "end_time": time}],
            "sleeping_wrist_temperature": [{"celsius": 35.4, "end_time": time}],
            "breathing_disturbances": [{"count": 4.2, "end_time": time}],
            "body_mass_index": [{"kilograms_per_square_meter": 23.4, "time": time}],
            "waist_circumference": [{"meters": 0.84, "time": time}],
        }
    )

    emitted: set[str] = set()
    for payload in payloads:
        for update in parse_payload(payload, tz=_amsterdam()):
            # The app table is no sensor itself: the per-app sensors read from it.
            if update.key == KEY_SCREEN_TIME_APPS:
                continue
            emitted.add(update.key)
            assert update.key in SENSOR_SPECS, f"no spec for {update.key}"

    # The exercise sensors are made by workouts.py, from the exercise records and from the
    # sessions the ledger keeps, and not by parse_payload.
    now = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)
    last = last_workout_update(
        [{"type": "56", "end_time": "2026-09-15T10:00:00Z", "duration_seconds": 600}],
        tz=_amsterdam(),
    )
    for update in [last, *day_updates([], now=now, tz=_amsterdam())]:
        emitted.add(update.key)
        assert update.key in SENSOR_SPECS, f"no spec for {update.key}"

    # The last-night sensors come from the ledger's nights (sleep.py).
    emitted |= set(LAST_NIGHT_KEYS)
    # And what was eaten today from the ledger's meals (nutrition.py).
    emitted |= set(NUTRITION_SENSORS)

    # And the other way round: a spec nothing can emit is dead weight.
    assert set(SENSOR_SPECS) == emitted, set(SENSOR_SPECS) ^ emitted


def test_text_sensor_has_no_numeric_trappings() -> None:
    """Home Assistant refuses a non-numeric state on a sensor with a unit or class."""
    spec = SENSOR_SPECS["screen_time_top_app"]
    assert spec.unit is None
    assert spec.device_class is None
    assert spec.state_class is None


def test_timestamp_sensors_are_diagnostic() -> None:
    for key in (KEY_LAST_HEALTH_SYNC, KEY_LAST_SCREEN_TIME_SYNC):
        spec = SENSOR_SPECS[key]
        assert spec.diagnostic is True
        assert spec.device_class == "timestamp"
        assert spec.state_class is None
        assert spec.unit is None


def test_not_a_payload_is_harmless() -> None:
    """An empty object yields only the diagnostic sensor, and never raises."""
    updates = parse_payload({}, tz=_amsterdam())
    assert [u.key for u in updates] == [KEY_LAST_HEALTH_SYNC]
