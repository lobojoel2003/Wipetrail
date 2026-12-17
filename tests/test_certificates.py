import json

import pytest
from django.db import connection
from pypdf import PdfReader

from wipetrail.certificates import services
from wipetrail.certificates.models import ATTACHMENT_NAME, Certificate
from wipetrail.core import services as core
from wipetrail.core.models import Batch, HardwareReport
from wipetrail.core.services import TransitionError

from .conftest import sanitize

pytestmark = pytest.mark.django_db


@pytest.fixture
def ready_batch(batch, technician, coordinator, town):
    for serial in ("AAA111", "BBB222", "CCC333"):
        device, _ = core.add_device(batch, serial, actor=technician, make="Dell", model="Latitude 5490")
        sanitize(device, technician)
    first = batch.devices.order_by("pk").first()
    report = HardwareReport.objects.create(device=first, source=HardwareReport.Source.TECHNICIAN)
    core.grade_device(first, report, "A", actor=technician)
    core.hand_off(first, town=town, actor=coordinator)
    core.close_intake(batch)
    return Batch.objects.get(pk=batch.pk)


def test_blockers_until_ready(batch, technician):
    assert services.certificate_blockers(batch)
    device, _ = core.add_device(batch, "ZZZ999", actor=technician)
    core.close_intake(batch)
    blockers = services.certificate_blockers(batch)
    assert any("not sanitized" in b for b in blockers)
    with pytest.raises(TransitionError):
        services.issue_certificate(batch)
    sanitize(device, technician)
    assert services.certificate_blockers(batch) == []


def test_issue_signs_and_lists_every_device(ready_batch, coordinator):
    cert = services.issue_certificate(ready_batch, actor=coordinator)
    assert cert.number.startswith("WTC-")
    assert cert.signature_ok()
    payload = cert.payload
    assert [d["serial"] for d in payload["devices"]] == ["AAA111", "BBB222", "CCC333"]
    assert payload["summary"]["devices"] == 3
    assert payload["summary"]["drives"] == 3
    assert payload["summary"]["handed_off"] == 1
    assert payload["summary"]["towns"][0]["name"] == "Durham, NC"
    assert payload["devices"][0]["sanitization"][0]["method"] == "PRNG Stream"
    assert payload["devices"][0]["sanitization"][0]["category"] == "Clear"
    assert payload["issued_by"] == "Avery Johnson"
    assert payload["verify_url"] == f"https://wipetrail.example.org/verify/{cert.number}/"
    ready_batch.refresh_from_db()
    assert ready_batch.status == Batch.Status.CERTIFIED
    for device in ready_batch.devices.all():
        assert device.events.last().data["certificate"] == cert.number


def test_pdf_embeds_the_signed_manifest(ready_batch, coordinator):
    import io

    cert = services.issue_certificate(ready_batch, actor=coordinator)
    reader = PdfReader(io.BytesIO(bytes(cert.pdf)))
    text = "".join(page.extract_text() for page in reader.pages)
    assert "Certificate of Data Sanitization" in text
    assert "AAA111" in text and "CCC333" in text
    assert cert.number in reader.metadata.title
    manifest = json.loads(reader.attachments[ATTACHMENT_NAME][0])
    assert manifest["payload"]["number"] == cert.number
    assert services.verify_manifest(manifest).ok


def test_verify_uploaded_pdf_and_json(ready_batch, coordinator):
    cert = services.issue_certificate(ready_batch, actor=coordinator)
    assert services.verify_document(bytes(cert.pdf)).ok
    assert services.verify_document(json.dumps(cert.manifest()).encode()).ok


def test_tampered_manifest_fails(ready_batch, coordinator):
    cert = services.issue_certificate(ready_batch, actor=coordinator)
    manifest = cert.manifest()
    manifest["payload"]["devices"][0]["serial"] = "FORGED"
    result = services.verify_manifest(manifest)
    assert not result.ok
    assert not result.signature_valid
    assert any("SHA-256" in p for p in result.problems)


def test_foreign_key_is_not_trusted(ready_batch, coordinator):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from wipetrail.certificates.signing import SigningKey, canonical_json

    cert = services.issue_certificate(ready_batch, actor=coordinator)
    rogue = SigningKey(Ed25519PrivateKey.generate())
    manifest = cert.manifest()
    data = canonical_json(manifest["payload"])
    manifest["signature"] = {
        "algorithm": "Ed25519",
        "key_id": rogue.key_id,
        "public_key": rogue.public_pem,
        "value": rogue.sign(data),
    }
    result = services.verify_manifest(manifest)
    assert result.signature_valid
    assert not result.key_known
    assert not result.ok


def test_stored_record_tampering_is_detected(ready_batch, coordinator):
    cert = services.issue_certificate(ready_batch, actor=coordinator)
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE certificates_certificate "
            "SET payload_json = replace(payload_json, 'AAA111', 'XXX111') WHERE id = %s",
            [cert.pk],
        )
    cert.refresh_from_db()
    assert not cert.signature_ok()


def test_reissue_supersedes(ready_batch, coordinator):
    first = services.issue_certificate(ready_batch, actor=coordinator)
    second = services.issue_certificate(Batch.objects.get(pk=ready_batch.pk), actor=coordinator)
    first.refresh_from_db()
    assert first.status == Certificate.Status.SUPERSEDED
    assert first.superseded_by == second
    result = services.verify_document(bytes(first.pdf))
    assert result.signature_valid and not result.ok
    assert any("superseded" in p for p in result.problems)


def test_revoke(ready_batch, coordinator):
    cert = services.issue_certificate(ready_batch, actor=coordinator)
    with pytest.raises(TransitionError):
        services.revoke_certificate(cert, reason=" ")
    services.revoke_certificate(cert, reason="Issued to the wrong donor")
    assert not services.verify_document(bytes(cert.pdf)).ok


def test_verify_command(ready_batch, coordinator, tmp_path, capsys):
    from django.core.management import call_command

    cert = services.issue_certificate(ready_batch, actor=coordinator)
    path = tmp_path / "cert.pdf"
    path.write_bytes(bytes(cert.pdf))
    call_command("wipetrail_verify", str(path))
    assert "genuine" in capsys.readouterr().out
    bogus = tmp_path / "bogus.json"
    bogus.write_text("{}")
    with pytest.raises(SystemExit):
        call_command("wipetrail_verify", str(bogus))


def test_public_pages(client, ready_batch, coordinator):
    cert = services.issue_certificate(ready_batch, actor=coordinator)
    page = client.get(f"/verify/{cert.number}/")
    assert page.status_code == 200
    assert b"Valid certificate" in page.content
    assert b"AAA111" not in page.content  # serials only for holders of the certificate
    checked = client.post(f"/verify/{cert.number}/", {"serial": "aaa111"})
    assert b"is listed on this certificate" in checked.content
    missing = client.post(f"/verify/{cert.number}/", {"serial": "nope"})
    assert b"not on this certificate" in missing.content
    from django.core.files.uploadedfile import SimpleUploadedFile

    upload = client.post("/verify/", {"document": SimpleUploadedFile("c.pdf", bytes(cert.pdf), "application/pdf")})
    assert b"Genuine and current" in upload.content
    keys = client.get("/verify/keys/?format=json").json()
    assert cert.key_id in keys["keys"]
    assert client.get("/verify/WTC-0000-9999/").status_code == 404


def test_only_coordinators_issue(tech_client, ready_batch):
    response = tech_client.post(f"/batches/{ready_batch.reference}/certify/")
    assert response.status_code == 403


def test_coordinator_issues_from_the_web(coord_client, ready_batch):
    response = coord_client.post(f"/batches/{ready_batch.reference}/certify/")
    cert = Certificate.objects.get()
    assert response.url == cert.get_absolute_url()
    assert coord_client.get(cert.get_absolute_url()).status_code == 200
    pdf = coord_client.get(f"/certificates/{cert.number}/pdf/")
    assert pdf["Content-Type"] == "application/pdf"
    manifest = coord_client.get(f"/certificates/{cert.number}/manifest.json").json()
    assert services.verify_manifest(manifest).ok
