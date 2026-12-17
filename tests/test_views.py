import json

import pytest

from wipetrail.core import services
from wipetrail.core.models import Device, Town
from wipetrail.erasure.models import Station

from .conftest import sanitize

pytestmark = pytest.mark.django_db


def test_health_and_version(client):
    assert client.get("/healthz").json() == {"status": "ok", "database": "ok"}
    version = client.get("/api/v1/version").json()
    assert version["version"]
    assert version["label"].startswith("v")


def test_login_required(client):
    for path in ("/", "/batches/", "/devices/", "/erasure/inbox/", "/certificates/", "/reports/", "/scan/"):
        response = client.get(path)
        assert response.status_code == 302, path
        assert response.url.startswith("/accounts/login/")


def test_security_headers(client):
    response = client.get("/accounts/login/")
    assert "default-src 'self'" in response["Content-Security-Policy"]
    assert "camera=(self)" in response["Permissions-Policy"]
    assert response["X-Frame-Options"] == "DENY"


def test_pages_render(tech_client, device, batch):
    for path in (
        "/",
        "/batches/",
        f"/batches/{batch.reference}/",
        "/devices/",
        f"/devices/{device.pk}/",
        f"/devices/{device.pk}/edit/",
        "/donors/",
        f"/donors/{batch.donor.pk}/",
        "/erasure/inbox/",
        "/certificates/",
        "/reports/",
        "/towns/",
        "/scan/",
        "/verify/",
    ):
        assert tech_client.get(path).status_code == 200, path


def test_create_batch_and_add_device(coord_client, donor):
    response = coord_client.post(
        "/batches/new/", {"donor": donor.pk, "pickup_date": "2026-12-01", "pickup_site": "Dock"}
    )
    assert response.status_code == 302
    reference = response.url.strip("/").split("/")[-1]
    response = coord_client.post(f"/batches/{reference}/add/", {"serial": "abc 123", "kind": "laptop"})
    assert response.status_code == 302
    assert Device.objects.get().serial_number == "ABC123"
    assert coord_client.post(f"/batches/{reference}/close/").status_code == 302


def test_donor_management_is_for_coordinators(tech_client, coord_client):
    assert tech_client.get("/donors/new/").status_code == 403
    response = coord_client.post("/donors/new/", {"name": "Acme Credit Union"})
    assert response.status_code == 302


def test_search(tech_client, device, batch):
    assert tech_client.get("/search/?q=5cg1234xyz").url == device.get_absolute_url()
    assert tech_client.get(f"/search/?q={batch.reference.lower()}").url == batch.get_absolute_url()
    assert "q=nothing" in tech_client.get("/search/?q=nothing").url


def test_scan_api(tech_client, batch):
    def scan(serial):
        return tech_client.post(
            "/api/v1/scan/intake",
            json.dumps({"batch": batch.reference, "serial": serial}),
            content_type="application/json",
        )

    first = scan("PF1ABCDE")
    assert first.status_code == 201
    assert first.json()["result"] == "added"
    again = scan("pf1abcde")
    assert again.status_code == 200
    assert again.json()["result"] == "duplicate"
    assert again.json()["batch_count"] == 1
    lookup = tech_client.get("/api/v1/devices/lookup?serial=PF1ABCDE").json()
    assert lookup["devices"][0]["batch"] == batch.reference
    listing = tech_client.get(f"/api/v1/batches/{batch.reference}/devices").json()
    assert listing["count"] == 1
    services.close_intake(batch)
    assert scan("NEW1").status_code == 409
    missing = tech_client.post(
        "/api/v1/scan/intake", json.dumps({"batch": "nope", "serial": "X"}), content_type="application/json"
    )
    assert missing.status_code == 404


def test_scan_api_enforces_csrf(client, technician, batch):
    from django.test import Client

    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(technician)
    response = csrf_client.post(
        "/api/v1/scan/intake", json.dumps({"batch": batch.reference, "serial": "X"}), content_type="application/json"
    )
    assert response.status_code == 403


def test_nearest_town(tech_client, town):
    near = tech_client.get("/api/v1/towns/nearest?lat=36.0&lon=-78.9").json()
    assert near["town"]["label"] == "Durham, NC"
    far = tech_client.get("/api/v1/towns/nearest?lat=40.7&lon=-74.0").json()
    assert far["town"] is None
    assert tech_client.get("/api/v1/towns/nearest").status_code == 400


def test_pwa_manifest_and_service_worker(client):
    manifest = client.get("/manifest.webmanifest")
    assert manifest["Content-Type"] == "application/manifest+json"
    data = json.loads(manifest.content)
    assert data["start_url"].startswith("/scan/")
    assert any(icon.get("purpose") == "maskable" for icon in data["icons"])
    sw = client.get("/sw.js")
    assert sw["Content-Type"].startswith("application/javascript")
    assert sw["Service-Worker-Allowed"] == "/"
    body = sw.content.decode()
    assert "__SHELL__" not in body and "__CACHE_VERSION__" not in body


def test_hardware_test_form_grades(tech_client, device, technician):
    sanitize(device, technician)
    data = {
        "cosmetic": "1",
        "ram_mb": "16384",
        "battery_health_pct": "91",
        "has_battery": "on",
        "grade": "",
        "notes": "",
    }
    for key in ("powers_on", "screen", "keyboard", "wifi", "touchpad", "webcam", "audio", "usb_ports", "charger"):
        data[f"check_{key}"] = "pass"
    response = tech_client.post(f"/devices/{device.pk}/test/", data)
    assert response.status_code == 302
    device.refresh_from_db()
    assert device.grade == "A"
    assert device.status == Device.Status.GRADED


def test_failed_hardware_test_does_not_grade(tech_client, device, technician):
    sanitize(device, technician)
    data = {"cosmetic": "2", "grade": ""}
    for key in ("powers_on", "screen", "keyboard", "wifi", "touchpad", "webcam", "audio", "usb_ports", "charger"):
        data[f"check_{key}"] = "fail" if key == "screen" else "pass"
    tech_client.post(f"/devices/{device.pk}/test/", data)
    device.refresh_from_db()
    assert device.status == Device.Status.ERASED
    assert not device.grade


def test_handoff_form_creates_new_town(tech_client, device, technician):
    sanitize(device, technician)
    from wipetrail.core.models import HardwareReport

    services.grade_device(
        device, HardwareReport.objects.create(device=device, source="technician"), "B", actor=technician
    )
    missing_coords = tech_client.post(f"/devices/{device.pk}/handoff/", {"town": "Hillsborough, NC"})
    assert b"latitude and longitude" in missing_coords.content
    response = tech_client.post(
        f"/devices/{device.pk}/handoff/",
        {"town": "Hillsborough, NC", "latitude": "36.0754", "longitude": "-79.0997", "partner": "Library"},
    )
    assert response.status_code == 302
    device.refresh_from_db()
    assert device.status == Device.Status.HANDED_OFF
    assert Town.objects.get(name="Hillsborough").region == "NC"


def test_manual_log_upload_and_attestations(tech_client, device, make_log):
    from django.core.files.uploadedfile import SimpleUploadedFile

    upload = SimpleUploadedFile("nwipe.log", make_log().encode())
    tech_client.post(f"/erasure/devices/{device.pk}/upload/", {"log_file": upload})
    device.refresh_from_db()
    assert device.is_sanitized
    page = tech_client.get(f"/devices/{device.pk}/")
    assert b"Erased and verified" in page.content
    assert b"Intact" in page.content


def test_custody_json_and_labels(tech_client, device, batch):
    data = tech_client.get(f"/devices/{device.pk}/custody.json").json()
    assert data["chain"]["intact"] is True
    assert data["events"][0]["kind"] == "intake"
    labels = tech_client.get(f"/batches/{batch.reference}/labels.pdf")
    assert labels.content.startswith(b"%PDF")
    csv = tech_client.get(f"/batches/{batch.reference}/devices.csv")
    assert b"5CG1234XYZ" in csv.content


def test_stations_page_shows_token_once(coord_client, tech_client):
    assert tech_client.get("/erasure/stations/").status_code == 403
    import re

    response = coord_client.post("/erasure/stations/", {"name": "Bench 9"})
    token = re.search(rb"wts_[A-Za-z0-9_-]{40,}", response.content).group(0)
    assert Station.authenticate(token.decode()).name == "Bench 9"
    assert token not in coord_client.get("/erasure/stations/").content


def test_impact_report(tech_client, donor):
    assert tech_client.get(f"/reports/?donor={donor.pk}").status_code == 200
    pdf = tech_client.get(f"/reports/impact.pdf?donor={donor.pk}")
    assert pdf.content.startswith(b"%PDF")
    svg = tech_client.get("/reports/map.svg")
    assert svg["Content-Type"] == "image/svg+xml"


def test_manual_sanitization_and_no_storage_views(tech_client, batch, technician):
    a, _ = services.add_device(batch, "DESTROY1", actor=technician)
    response = tech_client.post(
        f"/erasure/devices/{a.pk}/sanitized/",
        {"method": "shred", "drive_serial": "wx123", "witness": "Jordan Lee"},
    )
    assert response.status_code == 302
    a.refresh_from_db()
    assert a.is_sanitized
    wipe = a.drive_wipes.get()
    assert wipe.category == "destroy" and wipe.drive_serial == "WX123" and wipe.witness == "Jordan Lee"
    tech_client.post(f"/erasure/devices/{a.pk}/sanitized/", {"method": "shred"})  # no drive id: rejected
    assert a.drive_wipes.count() == 1
    b, _ = services.add_device(batch, "EMPTY1", actor=technician)
    tech_client.post(f"/erasure/devices/{b.pk}/no-storage/", {"note": "bay empty"})
    b.refresh_from_db()
    assert b.is_sanitized


def test_session_views(tech_client, station, make_log):
    import json as _json

    from wipetrail.erasure.models import WipeSession

    _, token = station
    tech_client.post(
        "/api/v1/agent/reports",
        _json.dumps({"system_serial": "ORPHAN", "log": make_log()}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    session = WipeSession.objects.get()
    page = tech_client.get(f"/erasure/sessions/{session.pk}/")
    assert b"Attach to a device" in page.content
    bad = tech_client.post(f"/erasure/sessions/{session.pk}/", {"serial": "NOPE"})
    assert b"No open device" in bad.content
    log = tech_client.get(f"/erasure/sessions/{session.pk}/log/")
    assert b"Total Throughput" in log.content
    tech_client.post(f"/erasure/sessions/{session.pk}/dismiss/")
    session.refresh_from_db()
    assert session.dismissed_at is not None
    assert b"ORPHAN" not in tech_client.get("/erasure/inbox/").content.split(b"Recently matched")[0]


def test_station_rotate_and_toggle(coord_client, station):
    obj, token = station
    response = coord_client.post(f"/erasure/stations/{obj.pk}/rotate/")
    assert b"wts_" in response.content
    assert Station.authenticate(token) is None
    coord_client.post(f"/erasure/stations/{obj.pk}/toggle/")
    obj.refresh_from_db()
    assert not obj.is_active


def test_device_edit_records_event(tech_client, device):
    response = tech_client.post(
        f"/devices/{device.pk}/edit/",
        {
            "serial_number": "5CG1234XYZ",
            "asset_tag": "NW-0042",
            "kind": "laptop",
            "make": "HP",
            "model": "EliteBook 840 G6",
            "notes": "",
        },
    )
    assert response.status_code == 302
    device.refresh_from_db()
    assert device.asset_tag == "NW-0042"
    assert device.events.last().summary == "Edited asset_tag"


def test_recycle_and_note_views(tech_client, device, technician):
    sanitize(device, technician)
    tech_client.post(f"/devices/{device.pk}/note/", {"text": "Hinge loose"})
    assert device.events.last().summary == "Hinge loose"
    tech_client.post(f"/devices/{device.pk}/recycle/", {"recycler": "E-Cycle", "reason": "Board dead"})
    device.refresh_from_db()
    assert device.status == Device.Status.RECYCLED


def test_certificate_revoke_view(coord_client, batch, technician):
    from wipetrail.certificates.models import Certificate
    from wipetrail.certificates.services import issue_certificate

    sanitize(services.add_device(batch, "REV1", actor=technician)[0], technician)
    services.close_intake(batch)
    cert = issue_certificate(batch)
    coord_client.post(f"/certificates/{cert.number}/revoke/", {"reason": "Wrong donor"})
    assert Certificate.objects.get().status == "revoked"
    assert b"Revoked" in coord_client.get(f"/verify/{cert.number}/").content


def test_town_list_add(coord_client):
    coord_client.post(
        "/towns/", {"name": "Cary", "region": "NC", "country": "US", "latitude": "35.79", "longitude": "-78.78"}
    )
    assert Town.objects.filter(name="Cary").exists()


def test_coordinator_admin_access_and_device_edits_are_logged(client, coordinator, device):
    coordinator.is_staff = True
    coordinator.save()
    client.force_login(coordinator)
    assert client.get("/admin/core/device/").status_code == 200
    assert client.get("/admin/core/custodyevent/").status_code == 200
    assert client.get("/admin/core/device/add/").status_code == 403
    assert client.get("/admin/auth/user/").status_code == 403
    response = client.post(
        f"/admin/core/device/{device.pk}/change/",
        {
            "serial_number": device.serial_number,
            "asset_tag": "TAG-9",
            "kind": "laptop",
            "make": "HP",
            "model": "X",
            "notes": "",
        },
    )
    assert response.status_code == 302, response.content[:500]
    event = device.events.last()
    assert event.kind == "edited"
    assert event.actor_name == "Avery Johnson"
    from wipetrail.core.models import verify_chain

    assert verify_chain(device).ok


def test_roles_are_kept_in_sync():
    from django.contrib.auth.models import Group

    from wipetrail.core.roles import COORDINATOR_PERMISSIONS, ensure_roles

    ensure_roles()
    perms = {(p.content_type.app_label, p.codename) for p in Group.objects.get(name="Coordinator").permissions.all()}
    assert perms == COORDINATOR_PERMISSIONS
