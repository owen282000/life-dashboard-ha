"""Test the webhook handler: what it accepts, refuses and dispatches.

The status codes matter as much as the parsing. The app treats 401 and 400 as
permanent and logs them without retrying, while a 5xx or a timeout goes into its
outbox and comes back later. Answering wrongly here either loses data silently or
makes the phone retry forever.
"""

import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime
from http import HTTPStatus
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.setup import async_setup_component
from homeassistant.util.aiohttp import MockRequest, MockStreamReader, serialize_response
from pytest_homeassistant.common import MockConfigEntry

from custom_components.life_dashboard import signal_update
from custom_components.life_dashboard.const import (
    CONF_CLOUDHOOK_URL,
    CONF_SECRET,
    CONF_URL_CHOICE,
    CONF_WEBHOOK_ID,
    DOMAIN,
    URL_CHOICE_CLOUD,
    URL_CHOICE_INTERNAL,
)
from custom_components.life_dashboard.payload import (
    KEY_LAST_HEALTH_SYNC,
    SIGNATURE_HEADER,
    signature_for,
)
from custom_components.life_dashboard.statistics import HistoryWriter

from .phone import check_answer

WEBHOOK_ID = "a" * 64
SECRET = "b" * 64
URL = f"/api/webhook/{WEBHOOK_ID}"


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """A config entry, not yet set up."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Owen's Pixel",
        unique_id=WEBHOOK_ID,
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
    """A config entry that is set up, so its webhook is registered."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
async def early_client(hass: HomeAssistant, hass_client_no_auth, entry):
    """A client from before the integration is set up: the web server is there first."""
    assert await async_setup_component(hass, webhook.DOMAIN, {})
    return await hass_client_no_auth()


@pytest.fixture
def updates(hass: HomeAssistant, loaded: MockConfigEntry) -> list:
    """Everything the handler dispatches during a test."""
    seen: list = []

    @callback
    def _collect(update) -> None:
        seen.append(update)

    async_dispatcher_connect(hass, signal_update(loaded.entry_id), _collect)
    return seen


async def _post(client, payload, *, secret: str | None = SECRET, raw: bytes | None = None):
    """POST a payload the way the app does, signed unless secret is None."""
    body = raw if raw is not None else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if secret is not None:
        headers[SIGNATURE_HEADER] = signature_for(secret, body)
    return await client.post(URL, data=body, headers=headers)


#: When _health() was made, for a test that needs a fresh request.
SENT = "2026-09-15T16:55:02Z"


def _health(**extra) -> dict:
    payload = {
        "timestamp": SENT,
        "app_version": "1.15.0",
        "source": "health_connect",
    }
    payload.update(extra)
    return payload


# --- Through Home Assistant Cloud ---------------------------------------------


def _cloud_request(payload, *, secret: str = SECRET) -> MockRequest:
    """A POST as a cloudhook hands it over: a MockRequest, which has no read()."""
    body = json.dumps(payload).encode()
    return MockRequest(
        content=body,
        method="POST",
        mock_source="cloud",
        headers={"Content-Type": "application/json", SIGNATURE_HEADER: signature_for(secret, body)},
    )


async def test_a_cloudhook_payload_is_accepted(hass: HomeAssistant, loaded, updates) -> None:
    """Issue #35: this raised before the try, and Home Assistant answered a silent 200."""
    response = await webhook.async_handle_webhook(
        hass,
        WEBHOOK_ID,
        _cloud_request(
            _health(
                steps=[
                    {
                        "count": 100,
                        "start_time": "2026-09-15T08:00:00Z",
                        "end_time": "2026-09-15T09:00:00Z",
                    }
                ]
            )
        ),
    )
    await hass.async_block_till_done()
    assert response.status == HTTPStatus.OK
    assert response.body
    assert updates


async def test_a_cloudhook_payload_with_the_wrong_secret_is_refused(
    hass: HomeAssistant, loaded
) -> None:
    response = await webhook.async_handle_webhook(
        hass, WEBHOOK_ID, _cloud_request(_health(), secret="wrong")
    )
    assert response.status == HTTPStatus.UNAUTHORIZED


async def _through_the_cloud(hass: HomeAssistant, payload: dict) -> tuple[dict, str]:
    """A POST and its answer as Home Assistant Cloud carries them, and the request's signature.

    What async_webhook_message in Home Assistant's cloud client does with the answer:
    it serializes the response and passes on the status, the body as text and the
    Content-Type. No other header reaches the phone, X-Signature included.
    """
    request = _cloud_request(payload)
    response = await webhook.async_handle_webhook(hass, WEBHOOK_ID, request)
    await hass.async_block_till_done()
    serialized = serialize_response(response)
    relayed = {
        "body": serialized.get("body"),
        "status": serialized["status"],
        "headers": {"Content-Type": response.content_type},
    }
    return relayed, request.headers[SIGNATURE_HEADER]


def _phone_reads(relayed: dict, request_signature: str):
    """The phone's decision on what the cloud handed it."""
    assert relayed["status"] == HTTPStatus.OK
    assert relayed["headers"] == {"Content-Type": "application/json"}
    return check_answer(
        SECRET,
        request_signature=request_signature,
        body=relayed["body"].encode("utf-8"),
        headers=relayed["headers"],
        now=datetime.now(UTC),
    )


async def test_the_phone_can_verify_an_answer_through_the_cloud(
    hass: HomeAssistant, loaded, freezer
) -> None:
    """Issue #39: the header is gone, so the signature travels in the body when asked for."""
    freezer.move_to(SENT)  # an answer with readings is only for a fresh request
    relayed, request_signature = await _through_the_cloud(
        hass,
        _health(
            app_version="1.32.0",
            writeback={"protocol": 1, "types": ["weight"], "history": False, "answer": "body"},
        ),
    )
    verdict = _phone_reads(relayed, request_signature)
    assert verdict.accept
    assert verdict.answer["life_dashboard"]["signed_body"] == 1
    assert verdict.answer["writeback"]["in_reply_to"] == request_signature
    assert verdict.answer["writeback"]["pending"] == []


async def test_a_test_ping_through_the_cloud_can_be_verified(hass: HomeAssistant, loaded) -> None:
    """The app's pairing test asks too, so a green Test means Receive can work."""
    relayed, request_signature = await _through_the_cloud(
        hass,
        {
            "test": True,
            "timestamp": "2026-09-15T16:55:02Z",
            "source": "health_connect",
            "writeback": {"answer": "body"},
        },
    )
    verdict = _phone_reads(relayed, request_signature)
    assert verdict.accept
    assert "pending" not in verdict.answer["writeback"]


async def test_an_answer_nobody_asked_to_sign_in_the_body_stays_unverifiable_through_the_cloud(
    hass: HomeAssistant, loaded
) -> None:
    """No fallback: without the signature the phone takes nothing.

    The announcement in it does name signed_body, so the phone knows the integration is
    new enough and the fault is elsewhere.
    """
    relayed, request_signature = await _through_the_cloud(
        hass, _health(writeback={"protocol": 1, "types": ["weight"]})
    )
    verdict = _phone_reads(relayed, request_signature)
    assert not verdict.accept
    assert verdict.reason == "unsigned"
    assert not verdict.update_integration


async def test_a_changed_answer_through_the_cloud_is_refused(
    hass: HomeAssistant, loaded, freezer
) -> None:
    freezer.move_to(SENT)  # an answer with readings is only for a fresh request
    relayed, request_signature = await _through_the_cloud(
        hass, _health(writeback={"protocol": 1, "types": ["weight"], "answer": "body"})
    )
    relayed["body"] = relayed["body"].replace("pending", "pendinG")
    assert _phone_reads(relayed, request_signature).reason == "signature"


async def test_a_body_that_cannot_be_read_is_not_a_silent_200(hass: HomeAssistant, loaded) -> None:
    """Whatever goes wrong while reading, the app must not take it as delivered."""
    request = _cloud_request(_health())
    with patch.object(MockStreamReader, "read", side_effect=OSError("gone")):
        response = await webhook.async_handle_webhook(hass, WEBHOOK_ID, request)
    assert response.status == HTTPStatus.BAD_REQUEST


# --- What gets refused -----------------------------------------------------


async def test_unsigned_is_refused(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    """No header means the user never pasted the secret."""
    client = await hass_client_no_auth()
    response = await _post(client, _health(), secret=None)
    assert response.status == HTTPStatus.UNAUTHORIZED


async def test_wrong_secret_is_refused(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    """A mismatch is permanent for the app, which is what we want: fail loudly."""
    client = await hass_client_no_auth()
    response = await _post(client, _health(), secret="c" * 64)
    assert response.status == HTTPStatus.UNAUTHORIZED


async def test_tampered_body_is_refused(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    """The signature covers the body, so a changed byte invalidates it."""
    client = await hass_client_no_auth()
    body = json.dumps(_health()).encode()
    headers = {
        "Content-Type": "application/json",
        SIGNATURE_HEADER: signature_for(SECRET, body),
    }
    response = await client.post(URL, data=body + b" ", headers=headers)
    assert response.status == HTTPStatus.UNAUTHORIZED


async def test_not_json_is_refused(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    client = await hass_client_no_auth()
    response = await _post(client, None, raw=b"this is not json")
    assert response.status == HTTPStatus.BAD_REQUEST


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(b'{"source": "health_connect", "steps": NaN}', id="nan"),
        pytest.param(b'{"source": "health_connect", "steps": -Infinity}', id="infinity"),
        pytest.param(b'{"source": "health_connect", "steps": 1e400}', id="beyond-a-double"),
        pytest.param(
            b'{"source": "health_connect", "x": 1' + b"0" * 400 + b"}", id="huge-whole-number"
        ),
        pytest.param(b'{"source": "health_\\ud800connect"}', id="lone-surrogate"),
        pytest.param(b'{"source": "health_connect", "source": "screen_time"}', id="name-twice"),
        pytest.param(b'{"a": {"b": 1, "b": 2}}', id="name-twice-nested"),
        pytest.param(b'{"a": ' + b"[" * 64 + b"]" * 64 + b"}", id="nested-65-levels"),
        pytest.param(b"[" * 10_000 + b"]" * 10_000, id="nested-10000-levels"),
        pytest.param('{"source": "health_connect"}'.encode("utf-16"), id="utf-16"),
        pytest.param(b'{"source": "health_\xffconnect"}', id="invalid-utf-8"),
    ],
)
async def test_a_body_outside_strict_json_is_refused(
    hass: HomeAssistant, hass_client_no_auth, loaded, raw: bytes
) -> None:
    """Protocol R29, R39: every such body gets a 400, never a 500 or a stored NaN."""
    client = await hass_client_no_auth()
    response = await _post(client, None, raw=raw)
    assert response.status == HTTPStatus.BAD_REQUEST


async def test_a_byte_order_mark_is_skipped(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    client = await hass_client_no_auth()
    body = json.dumps(
        {"test": True, "timestamp": "2026-09-15T16:55:02Z", "source": "health_connect"}
    ).encode()
    response = await _post(client, None, raw=b"\xef\xbb\xbf" + body)
    assert response.status == HTTPStatus.OK


async def test_json_array_is_refused(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    """Valid JSON, but not a payload."""
    client = await hass_client_no_auth()
    response = await _post(client, None, raw=b'["not", "an", "object"]')
    assert response.status == HTTPStatus.BAD_REQUEST


async def test_a_parser_failure_is_not_a_success(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """A bug in our own parsing must not read as a delivered payload."""
    client = await hass_client_no_auth()
    with patch(
        "custom_components.life_dashboard.parse_payload",
        side_effect=RuntimeError("boom"),
    ):
        response = await _post(client, _health())
    assert response.status == HTTPStatus.BAD_REQUEST


async def test_get_is_not_allowed(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    """The app only ever POSTs."""
    client = await hass_client_no_auth()
    response = await client.get(URL)
    assert response.status == HTTPStatus.METHOD_NOT_ALLOWED


# --- What gets accepted ----------------------------------------------------


async def test_test_ping_is_accepted(hass: HomeAssistant, hass_client_no_auth, updates) -> None:
    """A green Test in the app has to mean something in Home Assistant."""
    client = await hass_client_no_auth()
    response = await _post(
        client,
        {
            "test": True,
            "message": "Test ping from Life Dashboard Companion",
            "timestamp": "2026-09-15T16:55:02Z",
            "source": "health_connect",
        },
    )
    assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()
    assert [u.key for u in updates] == [KEY_LAST_HEALTH_SYNC]


async def test_health_payload_dispatches(
    hass: HomeAssistant, hass_client_no_auth, loaded, updates
) -> None:
    client = await hass_client_no_auth()
    response = await _post(
        client,
        _health(
            daily_totals=[{"date": "2026-09-15", "steps": 4212}],
            heart_rate=[{"bpm": 61, "time": "2026-09-15T12:00:00Z"}],
        ),
    )
    assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()

    keys = {u.key for u in updates}
    assert keys == {"steps_today", "heart_rate", KEY_LAST_HEALTH_SYNC}
    assert loaded.runtime_data.latest["heart_rate"].value == 61
    assert loaded.runtime_data.app_version == "1.15.0"


async def test_an_iphone_payload_is_taken_and_answered(
    hass: HomeAssistant, hass_client_no_auth, loaded, updates
) -> None:
    """The bytes the iOS app sends, and what it gets back.

    Swift's JSONSerialization with sorted keys writes compact JSON, escapes every / as
    \\/ and leaves other characters raw. The signature covers exactly those bytes, so
    nothing here may re-serialize before checking it.
    """
    payload = {
        "timestamp": "2026-09-15T16:55:02Z",
        "app_version": "1.4.0",
        "source": "healthkit_ios",
        "daily_totals": [
            {"date": "2026-09-14", "steps": 8100},
            {"date": "2026-09-15", "steps": 4212, "distance_meters": 3150.25},
        ],
        "heart_rate": [
            {
                "bpm": 61,
                "time": "2026-09-15T12:00:00Z",
                "source": "Owen\u2019s Apple Watch / iPhone",
            }
        ],
        "blood_pressure": [{"systolic": 124.0, "time": "2026-09-15T10:00:00Z", "uuid": "bp-1"}],
        "sleep": [
            {
                "uuid": "0F1E2D3C-4B5A-5968-8776-A5B4C3D2E1F0",
                "session_end_time": "2026-09-15T05:30:00Z",
                "duration_seconds": 27000,
                "stages": [],
            }
        ],
    }
    body = (
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        .replace("/", "\\/")
        .encode()
    )
    assert b"\\/" in body
    request_signature = signature_for(SECRET, body)

    client = await hass_client_no_auth()
    response = await client.post(
        URL,
        data=body,
        headers={"Content-Type": "application/json", SIGNATURE_HEADER: request_signature},
    )
    assert response.status == HTTPStatus.OK
    raw = await response.read()
    await hass.async_block_till_done()

    assert response.headers[SIGNATURE_HEADER] == _reference_signature(SECRET, raw)
    answer = json.loads(raw)
    assert answer["writeback"]["in_reply_to"] == request_signature
    assert "pending" not in answer["writeback"]

    by_key = {u.key: u for u in updates}
    assert by_key["steps_today"].value == 4212
    assert by_key["distance_today"].value == 3150.25 / 1000
    assert by_key["blood_pressure_systolic"].value == 124.0
    assert "blood_pressure_diastolic" not in by_key
    assert by_key["sleep_duration"].value == 7.5
    assert by_key[KEY_LAST_HEALTH_SYNC].attributes["source"] == "healthkit_ios"
    assert loaded.runtime_data.app_version == "1.4.0"


# --- The answer ------------------------------------------------------------


def _reference_signature(secret: str, body: bytes) -> str:
    """The answer signature as the app computes it, written out independently."""
    key = hmac.new(secret.encode(), b"life-dashboard-response-v1", hashlib.sha256).digest()
    return "sha256=" + hmac.new(key, body, hashlib.sha256).hexdigest()


def _manifest_version() -> str:
    with open("custom_components/life_dashboard/manifest.json") as handle:
        return json.load(handle)["version"]


async def test_an_old_app_gets_the_announcement(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """A request without a writeback block is answered with who we are, nothing more.

    The app before 1.20 never reads the body; a newer one learns from it that this
    integration can send measurements, and only then asks for them.
    """
    client = await hass_client_no_auth()
    response = await _post(
        client, _health(heart_rate=[{"bpm": 61, "time": "2026-09-15T12:00:00Z"}])
    )
    assert response.status == HTTPStatus.OK
    assert response.content_type == "application/json"

    answer = await response.json()
    assert answer["life_dashboard"] == {
        "version": _manifest_version(),
        "writeback": 1,
        "signed_body": 1,
    }
    assert answer["writeback"]["configured"] == []
    assert "pending" not in answer["writeback"]
    assert "more" not in answer["writeback"]


async def test_the_answer_is_signed_with_the_derived_key(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """Signed over the exact bytes sent, bound to the request it answers, and dated."""
    client = await hass_client_no_auth()
    body = json.dumps(_health()).encode()
    request_signature = signature_for(SECRET, body)
    before = datetime.now(UTC).replace(microsecond=0)
    response = await client.post(
        URL,
        data=body,
        headers={"Content-Type": "application/json", SIGNATURE_HEADER: request_signature},
    )
    raw = await response.read()

    assert response.headers[SIGNATURE_HEADER] == _reference_signature(SECRET, raw)
    # Not the request key: the phone verifies with the derived one only.
    assert response.headers[SIGNATURE_HEADER] != signature_for(SECRET, raw)

    answer = json.loads(raw)
    assert answer["writeback"]["in_reply_to"] == request_signature
    issued = datetime.strptime(answer["writeback"]["issued_at"], "%Y-%m-%dT%H:%M:%SZ")
    assert before <= issued.replace(tzinfo=UTC) <= datetime.now(UTC)


async def test_a_test_ping_announces_too(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    """The green Test in the app is also when it learns what it can receive."""
    client = await hass_client_no_auth()
    response = await _post(
        client, {"test": True, "timestamp": "2026-09-15T16:55:02Z", "source": "health_connect"}
    )
    assert response.status == HTTPStatus.OK
    answer = await response.json()
    assert answer["life_dashboard"]["writeback"] == 1
    assert answer["writeback"]["in_reply_to"].startswith("sha256=")


async def test_the_signed_body_is_only_for_a_request_that_asks(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """Without writeback.answer the answer is byte for byte what it was: no envelope."""
    client = await hass_client_no_auth()
    for payload in (
        _health(),
        _health(writeback={"protocol": 1, "types": ["weight"], "history": False}),
        _health(writeback={"protocol": 1, "answer": "header"}),
        _health(writeback="body"),
        {"test": True, "timestamp": "2026-09-15T16:55:02Z", "source": "health_connect"},
    ):
        response = await _post(client, payload)
        assert response.status == HTTPStatus.OK
        raw = await response.read()
        answer = json.loads(raw)
        assert "life_dashboard_signed" not in answer
        assert set(answer) == {"life_dashboard", "writeback"}
        assert response.headers[SIGNATURE_HEADER] == _reference_signature(SECRET, raw)


async def test_a_request_that_asks_gets_the_signature_in_the_body(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """The answer as text with its signature, and the header over the body as sent."""
    client = await hass_client_no_auth()
    body = json.dumps(_health(writeback={"protocol": 1, "answer": "body"})).encode()
    request_signature = signature_for(SECRET, body)
    response = await client.post(
        URL,
        data=body,
        headers={"Content-Type": "application/json", SIGNATURE_HEADER: request_signature},
    )
    assert response.status == HTTPStatus.OK
    assert response.content_type == "application/json"
    raw = await response.read()
    assert raw.isascii()
    assert response.headers[SIGNATURE_HEADER] == _reference_signature(SECRET, raw)

    envelope = json.loads(raw)
    assert set(envelope) == {"life_dashboard_signed", "answer", "signature"}
    assert envelope["life_dashboard_signed"] == 1
    text = envelope["answer"]
    assert envelope["signature"] == _reference_signature(SECRET, text.encode())
    # Compact JSON, as the plain answer is sent.
    answer = json.loads(text)
    assert text == json.dumps(answer, separators=(",", ":"))
    assert answer["life_dashboard"]["signed_body"] == 1
    assert answer["writeback"]["in_reply_to"] == request_signature
    assert "pending" not in answer["writeback"]


async def test_a_test_ping_that_asks_gets_it_too(
    hass: HomeAssistant, hass_client_no_auth, loaded, updates
) -> None:
    """Also from the Screen Time tab, whose payloads never get readings."""
    client = await hass_client_no_auth()
    for source in ("health_connect", "screen_time"):
        response = await _post(
            client,
            {
                "test": True,
                "timestamp": "2026-09-15T16:55:02Z",
                "source": source,
                "writeback": {"answer": "body"},
            },
        )
        assert response.status == HTTPStatus.OK
        envelope = await response.json()
        assert envelope["signature"] == _reference_signature(SECRET, envelope["answer"].encode())
        assert "pending" not in json.loads(envelope["answer"])["writeback"]
    await hass.async_block_till_done()
    # A ping is still a ping: it moves the last sync and nothing else.
    assert {u.key for u in updates} == {KEY_LAST_HEALTH_SYNC, "last_screen_time_sync"}


async def test_refusals_carry_no_body(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    client = await hass_client_no_auth()
    unsigned = await _post(client, _health(), secret=None)
    assert unsigned.status == HTTPStatus.UNAUTHORIZED
    assert await unsigned.read() == b""
    assert SIGNATURE_HEADER not in unsigned.headers
    broken = await _post(client, None, raw=b"not json")
    assert broken.status == HTTPStatus.BAD_REQUEST
    assert await broken.read() == b""


async def test_a_heartbeat_moves_no_sensor(
    hass: HomeAssistant, hass_client_no_auth, loaded, updates
) -> None:
    """The minimal body the app posts when it only wants to collect readings."""
    client = await hass_client_no_auth()
    response = await _post(
        client,
        {
            "timestamp": "2026-09-27T06:35:00Z",
            "app_version": "1.20.0",
            "source": "health_connect",
            "writeback": {"protocol": 1, "types": ["weight"], "history": False},
        },
    )
    assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()
    assert updates == []
    assert (await response.json())["writeback"]["configured"] == []


async def test_a_history_failure_is_not_a_success(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """Everything after the signature shares one try: a bug anywhere is a 400."""
    client = await hass_client_no_auth()
    with patch(
        "custom_components.life_dashboard.statistics.HistoryWriter.async_apply",
        side_effect=RuntimeError("boom"),
    ):
        response = await _post(client, _health())
    assert response.status == HTTPStatus.BAD_REQUEST


# --- The backfill ----------------------------------------------------------


async def test_a_backfill_leaves_the_last_sync_alone(
    hass: HomeAssistant, hass_client_no_auth, loaded, updates
) -> None:
    """Every chunk of a backfill used to move the last sync, a logbook line per POST."""
    client = await hass_client_no_auth()
    await _post(client, _health(heart_rate=[{"bpm": 61, "time": "2026-09-15T12:00:00Z"}]))
    await hass.async_block_till_done()
    entity_id = "sensor.owen_s_pixel_last_health_sync"
    before = hass.states.get(entity_id)
    assert before.state == "2026-09-15T16:55:02+00:00"
    updates.clear()

    for minute in range(3):
        response = await _post(
            client,
            _health(
                timestamp=f"2026-09-15T17:0{minute}:00Z",
                backfill=True,
                window_start="2026-03-01T00:00:00Z",
                window_end="2026-03-04T00:00:00Z",
                daily_totals=[{"date": "2026-03-02", "steps": 9000 + minute}],
                heart_rate=[{"bpm": 80, "time": "2026-03-02T09:00:00Z"}],
            ),
        )
        assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()

    assert KEY_LAST_HEALTH_SYNC not in {u.key for u in updates}
    after = hass.states.get(entity_id)
    assert after.state == before.state
    assert after.last_updated == before.last_updated
    assert loaded.runtime_data.latest[KEY_LAST_HEALTH_SYNC].measured_at == datetime(
        2026, 9, 15, 16, 55, 2, tzinfo=UTC
    )

    # The chunks still reach the history, the last one winning for its day.
    assert loaded.runtime_data.history.ledger.days["steps"]["2026-03-02"] == 9002.0

    # The next regular sync moves it again.
    await _post(client, _health(timestamp="2026-09-15T17:10:00Z"))
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "2026-09-15T17:10:00+00:00"


# --- The ordering rule -----------------------------------------------------


async def test_an_older_batch_is_ignored(
    hass: HomeAssistant, hass_client_no_auth, loaded, updates
) -> None:
    """Backfill re-sends history with its original timestamps."""
    client = await hass_client_no_auth()
    await _post(client, _health(heart_rate=[{"bpm": 61, "time": "2026-09-15T12:00:00Z"}]))
    await hass.async_block_till_done()
    updates.clear()

    response = await _post(
        client,
        _health(backfill=True, heart_rate=[{"bpm": 80, "time": "2026-09-01T09:00:00Z"}]),
    )
    assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()

    # The old value is neither dispatched nor remembered.
    assert "heart_rate" not in {u.key for u in updates}
    assert loaded.runtime_data.latest["heart_rate"].value == 61


async def test_a_newer_batch_wins(
    hass: HomeAssistant, hass_client_no_auth, loaded, updates
) -> None:
    client = await hass_client_no_auth()
    await _post(client, _health(heart_rate=[{"bpm": 61, "time": "2026-09-15T12:00:00Z"}]))
    await hass.async_block_till_done()
    updates.clear()

    await _post(client, _health(heart_rate=[{"bpm": 58, "time": "2026-09-15T13:00:00Z"}]))
    await hass.async_block_till_done()

    assert loaded.runtime_data.latest["heart_rate"].value == 58
    assert "heart_rate" in {u.key for u in updates}


async def test_redelivery_is_harmless(
    hass: HomeAssistant, hass_client_no_auth, loaded, updates
) -> None:
    """The app re-POSTs a batch from its outbox after a failed delivery."""
    client = await hass_client_no_auth()
    payload = _health(heart_rate=[{"bpm": 61, "time": "2026-09-15T12:00:00Z"}])

    for _ in range(3):
        response = await _post(client, payload)
        assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()

    assert loaded.runtime_data.latest["heart_rate"].value == 61
    # Equal timestamps are accepted, so the value is simply rewritten each time.
    assert len([u for u in updates if u.key == "heart_rate"]) == 3


async def test_a_sync_in_several_passes(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    """A backlog makes the app POST up to eight times per sync."""
    client = await hass_client_no_auth()
    for hour in range(8, 16):
        response = await _post(
            client,
            _health(heart_rate=[{"bpm": 60 + hour, "time": f"2026-09-15T{hour:02d}:00:00Z"}]),
        )
        assert response.status == HTTPStatus.OK
    await hass.async_block_till_done()

    assert loaded.runtime_data.latest["heart_rate"].value == 75


# --- Lifecycle -------------------------------------------------------------


async def test_an_unloaded_phone_is_told_to_try_again(
    hass: HomeAssistant, hass_client_no_auth, loaded, updates
) -> None:
    """Home Assistant answers an unknown webhook with an empty 200, and the app would drop
    what it sent."""
    client = await hass_client_no_auth()
    assert (await _post(client, _health())).status == HTTPStatus.OK

    assert await hass.config_entries.async_unload(loaded.entry_id)
    await hass.async_block_till_done()
    assert loaded.state is ConfigEntryState.NOT_LOADED

    updates.clear()
    response = await _post(client, _health())
    assert response.status == HTTPStatus.SERVICE_UNAVAILABLE
    assert updates == []


@pytest.mark.parametrize("reload", [False, True])
async def test_a_payload_while_the_phone_loads_waits(
    hass: HomeAssistant, early_client, entry, reload: bool
) -> None:
    """At the start of Home Assistant and in a reload: 503 until the entry is loaded."""
    if reload:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    loading, go_on = asyncio.Event(), asyncio.Event()
    load = HistoryWriter.async_load

    async def slow(self) -> None:
        loading.set()
        await go_on.wait()
        await load(self)

    with patch.object(HistoryWriter, "async_load", slow):
        start = hass.async_create_task(
            hass.config_entries.async_reload(entry.entry_id)
            if reload
            else async_setup_component(hass, DOMAIN, {})
        )
        await loading.wait()
        assert (await _post(early_client, _health())).status == HTTPStatus.SERVICE_UNAVAILABLE
        go_on.set()
        await start
    await hass.async_block_till_done()
    response = await _post(early_client, _health())
    assert response.status == HTTPStatus.OK
    assert await response.read()


async def test_a_phone_that_fails_to_load_is_told_to_try_again(
    hass: HomeAssistant, early_client, entry
) -> None:
    with patch.object(HistoryWriter, "async_load", side_effect=RuntimeError):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert (await _post(early_client, _health())).status == HTTPStatus.SERVICE_UNAVAILABLE


async def test_a_disabled_or_removed_phone_is_not_told_to_try_again(
    hass: HomeAssistant, hass_client_no_auth, loaded
) -> None:
    """Nobody is coming back for it, so it gets Home Assistant's own empty 200."""
    client = await hass_client_no_auth()
    await hass.config_entries.async_set_disabled_by(loaded.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    response = await _post(client, _health())
    assert (response.status, await response.read()) == (HTTPStatus.OK, b"")

    await hass.config_entries.async_set_disabled_by(loaded.entry_id, None)
    await hass.async_block_till_done()
    assert await (await _post(client, _health())).read()

    await hass.config_entries.async_remove(loaded.entry_id)
    await hass.async_block_till_done()
    response = await _post(client, _health())
    assert (response.status, await response.read()) == (HTTPStatus.OK, b"")
    assert WEBHOOK_ID not in hass.data[webhook.DOMAIN]


async def test_an_unload_while_the_history_is_prepared_keeps_the_webhook_held(
    hass: HomeAssistant, early_client, entry
) -> None:
    """The preparation can end after the unload, and must not open the webhook then."""
    preparing, go_on = asyncio.Event(), asyncio.Event()

    async def slow(self) -> None:
        preparing.set()
        await go_on.wait()

    with (
        patch.object(HistoryWriter, "available", True),
        patch.object(HistoryWriter, "needs_unit_migration", True),
        patch.object(HistoryWriter, "async_migrate_units", slow),
        patch.object(HistoryWriter, "async_settle_nights", AsyncMock()),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await preparing.wait()
        assert (await _post(early_client, _health())).status == HTTPStatus.SERVICE_UNAVAILABLE
        unload = hass.async_create_task(hass.config_entries.async_unload(entry.entry_id))
        await asyncio.sleep(0)
        go_on.set()
        assert await unload
        await hass.async_block_till_done()
    assert (await _post(early_client, _health())).status == HTTPStatus.SERVICE_UNAVAILABLE


async def test_reload_does_not_clash_with_itself(hass: HomeAssistant, loaded) -> None:
    """Registering a webhook id twice raises, so a reload has to unregister first."""
    await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    assert loaded.state is ConfigEntryState.LOADED


async def test_a_reload_keeps_its_place(hass: HomeAssistant, hass_client_no_auth, loaded) -> None:
    """A reload gets a fresh memory, and the entities put the values back.

    That is what stops an old batch arriving straight after a reload from
    overwriting a newer reading.
    """
    client = await hass_client_no_auth()
    await _post(client, _health(heart_rate=[{"bpm": 61, "time": "2026-09-15T12:00:00Z"}]))
    await hass.async_block_till_done()
    assert loaded.runtime_data.latest["heart_rate"].value == 61

    await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()

    restored = loaded.runtime_data.latest["heart_rate"]
    assert restored.value == 61
    assert restored.measured_at.isoformat() == "2026-09-15T12:00:00+00:00"

    # And an older batch is still refused after the reload.
    await _post(
        client,
        _health(backfill=True, heart_rate=[{"bpm": 95, "time": "2026-09-01T10:00:00Z"}]),
    )
    await hass.async_block_till_done()
    assert loaded.runtime_data.latest["heart_rate"].value == 61


async def test_remove_entry_deletes_the_cloudhook(hass: HomeAssistant) -> None:
    """An entry that goes must not leave a public URL behind."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Owen's Pixel",
        unique_id=WEBHOOK_ID,
        data={
            CONF_WEBHOOK_ID: WEBHOOK_ID,
            CONF_SECRET: SECRET,
            CONF_URL_CHOICE: URL_CHOICE_CLOUD,
            CONF_CLOUDHOOK_URL: "https://hooks.nabu.casa/ABC123",
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    hass.config.components.add("cloud")
    delete = AsyncMock()
    with patch.dict(
        "sys.modules",
        {"homeassistant.components.cloud": _FakeCloud(delete)},
    ):
        assert await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()

    delete.assert_awaited_once_with(hass, WEBHOOK_ID)


class _FakeCloud:
    """Stand in for the cloud component, which needs binaries we do not have here."""

    class CloudNotAvailable(Exception):
        """As in the real component."""

    def __init__(self, delete: AsyncMock) -> None:
        self.async_delete_cloudhook = delete
