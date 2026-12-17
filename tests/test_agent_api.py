import json

import pytest

from wipetrail.core.models import CustodyEvent, Device
from wipetrail.erasure.models import DriveWipe, Station, WipeSession

from .conftest import good_log

pytestmark = pytest.mark.django_db

HARDWARE = {
    "cpu": "Intel(R) Core(TM) i5-8350U CPU @ 1.70GHz",
    "ram_mb": 8192,
    "batteries": [{"name": "BAT0", "health_pct": 83.5, "cycles": 211}],
    "disks": [{"name": "nvme0n1", "smart": "PASSED"}],
}


def post(client, path, token, payload, content_type="application/json"):
    body = json.dumps(payload) if content_type == "application/json" else payload
    return client.post(path, body, content_type=content_type, HTTP_AUTHORIZATION=f"Bearer {token}")


def test_requires_a_valid_token(client, station):
    response = client.post("/api/v1/agent/hello", "{}", content_type="application/json")
    assert response.status_code == 401
    assert response["WWW-Authenticate"].startswith("Bearer")
    assert post(client, "/api/v1/agent/hello", "wts_not-a-real-token", {}).status_code == 401


def test_disabled_station_is_rejected(client, station):
    obj, token = station
    obj.is_active = False
    obj.save()
    assert post(client, "/api/v1/agent/hello", token, {}).status_code == 401


def test_tokens_are_stored_hashed(station):
    obj, token = station
    assert token.startswith("wts_")
    assert token not in obj.token_hash
    assert Station.authenticate(token) == obj


def test_hello_marks_device_erasing_and_records_hardware(client, station, device):
    obj, token = station
    response = post(client, "/api/v1/agent/hello", token, {"system_serial": "5cg1234xyz", "hardware": HARDWARE})
    assert response.status_code == 200
    data = response.json()
    assert data["matched"] is True
    assert data["device"]["serial"] == "5CG1234XYZ"
    device.refresh_from_db()
    assert device.status == Device.Status.ERASING
    report = device.hardware_reports.get()
    assert report.ram_mb == 8192
    assert report.battery_health_pct == 83.5
    assert report.smart_ok is True
    assert report.suggested_grade == "A"
    obj.refresh_from_db()
    assert obj.last_seen_at is not None
    # A second boot does not duplicate the hardware report.
    post(client, "/api/v1/agent/hello", token, {"system_serial": "5CG1234XYZ", "hardware": HARDWARE})
    assert device.hardware_reports.count() == 1


def test_hello_with_placeholder_serial(client, station):
    _, token = station
    data = post(client, "/api/v1/agent/hello", token, {"system_serial": "To Be Filled By O.E.M."}).json()
    assert data["matched"] is False
    assert "no usable serial" in data["message"]


def test_report_sanitizes_the_matching_device(client, station, device):
    _, token = station
    response = post(
        client,
        "/api/v1/agent/reports",
        token,
        {"system_serial": "5CG1234XYZ", "log": good_log(), "log_name": "nwipe_log.txt", "agent_version": "1.0.0"},
    )
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["matched"] and data["device"]["sanitized"]
    assert data["drives"][0]["serial"] == "S4ELNX0M123456"
    assert "Data sanitized" in data["message"]
    device.refresh_from_db()
    assert device.status == Device.Status.ERASED
    event = device.events.get(kind=CustodyEvent.Kind.ERASURE_PASSED)
    assert event.station_name == "Bench 1"
    assert event.data["method"] == "PRNG Stream"


def test_retried_upload_is_idempotent(client, station, device):
    _, token = station
    payload = {"system_serial": "5CG1234XYZ", "log": good_log()}
    first = post(client, "/api/v1/agent/reports", token, payload)
    second = post(client, "/api/v1/agent/reports", token, payload)
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["session"] == first.json()["session"]
    assert DriveWipe.objects.count() == 1


def test_longer_log_with_old_run_does_not_duplicate_records(client, station, device):
    _, token = station
    first = good_log()
    post(client, "/api/v1/agent/reports", token, {"system_serial": "5CG1234XYZ", "log": first})
    both = first + good_log().replace("2026/12/01 09", "2026/12/03 09")
    post(client, "/api/v1/agent/reports", token, {"system_serial": "5CG1234XYZ", "log": both})
    assert device.drive_wipes.count() == 2


def test_unmatched_report_waits_in_the_inbox(client, station, tech_client, device):
    _, token = station
    data = post(client, "/api/v1/agent/reports", token, {"system_serial": "UNKNOWN99", "log": good_log()}).json()
    assert data["matched"] is False
    session = WipeSession.objects.get(pk=data["session"])
    assert session.device is None
    inbox = tech_client.get("/erasure/inbox/")
    assert b"UNKNOWN99" in inbox.content
    response = tech_client.post(f"/erasure/sessions/{session.pk}/", {"serial": "5cg1234xyz"})
    assert response.status_code == 302
    device.refresh_from_db()
    assert device.is_sanitized


def test_plain_text_upload(client, station, device):
    _, token = station
    response = client.post(
        "/api/v1/agent/reports?system_serial=5CG1234XYZ",
        good_log(),
        content_type="text/plain",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    assert response.status_code == 201
    assert response.json()["device"]["sanitized"] is True


def test_rejects_garbage(client, station):
    _, token = station
    assert post(client, "/api/v1/agent/reports", token, {"log": ""}).status_code == 400
    assert post(client, "/api/v1/agent/reports", token, {"log": "not a log at all"}).status_code == 422
    response = client.post(
        "/api/v1/agent/reports", "{broken", content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {token}"
    )
    assert response.status_code == 400
    assert post(client, "/api/v1/agent/reports", token, "x", content_type="application/xml").status_code == 400


def test_get_is_not_allowed(client, station):
    _, token = station
    assert client.get("/api/v1/agent/reports", HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 405


def test_failed_wipe_marks_device(client, station, device):
    _, token = station
    data = post(
        client, "/api/v1/agent/reports", token, {"system_serial": "5CG1234XYZ", "log": good_log(status="-FAILED-")}
    ).json()
    assert data["drives"][0]["result"] == "failed"
    device.refresh_from_db()
    assert device.status == Device.Status.ERASURE_FAILED
