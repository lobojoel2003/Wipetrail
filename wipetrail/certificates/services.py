"""Issuing and verifying certificates."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from wipetrail.buildinfo import get_build_info
from wipetrail.core.models import Batch, CustodyEvent, Device, Sequence, verify_chain
from wipetrail.core.services import TransitionError, actor_label, record_event
from wipetrail.erasure.models import DriveWipe
from wipetrail.erasure.services import drive_states

from .models import ATTACHMENT_NAME, MANIFEST_SCHEMA, Certificate, build_manifest
from .signing import SigningKeyError, canonical_json, key_id_for, load_signing_key, verify_signature

PAYLOAD_SCHEMA = "wipetrail.certificate/v1"


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def certificate_blockers(batch: Batch) -> list[str]:
    """Reasons the batch cannot be certified yet (empty when it can)."""
    problems = []
    if batch.status == Batch.Status.OPEN:
        problems.append("Close intake first, so the certificate lists every device in the pickup.")
    devices = list(batch.devices.all())
    if not devices:
        problems.append("The batch has no devices.")
    pending = [d.serial_number for d in devices if not d.is_sanitized]
    if pending:
        shown = ", ".join(pending[:5]) + (f" and {len(pending) - 5} more" if len(pending) > 5 else "")
        problems.append(f"{len(pending)} device(s) are not sanitized yet: {shown}.")
    broken = [d.serial_number for d in devices if not verify_chain(d).ok]
    if broken:
        problems.append(f"The custody chain is broken for {', '.join(broken)}. Investigate before certifying.")
    return problems


def _wipe_entry(wipe: DriveWipe) -> dict:
    station = ""
    if wipe.session_id:
        station = wipe.session.station_name
    return {
        "drive_serial": wipe.drive_serial,
        "drive_model": wipe.drive_model,
        "drive_size": wipe.drive_size,
        "method": wipe.method,
        "category": wipe.get_category_display(),
        "verification": wipe.verification,
        "rounds": wipe.rounds,
        "result": wipe.get_result_display(),
        "tool": wipe.tool,
        "station": station,
        "witness": wipe.witness,
        "completed_at": _iso(wipe.finished_at),
    }


def build_payload(batch: Batch, *, number: str, issued_at: datetime, issued_by: str) -> dict:
    org = settings.WIPETRAIL
    devices = (
        batch.devices.select_related("handoff__town")
        .prefetch_related("drive_wipes__session__station")
        .order_by("created_at", "pk")
    )
    entries = []
    methods: Counter[str] = Counter()
    categories: Counter[str] = Counter()
    towns: dict[str, dict] = {}
    outcomes: Counter[str] = Counter()
    drives = 0
    for device in devices:
        sanitization = []
        for state in drive_states(device):
            wipe = state.sanitized_by or state.latest
            sanitization.append(_wipe_entry(wipe))
            if wipe.category != DriveWipe.Category.NOT_APPLICABLE:
                drives += 1
                methods[wipe.method] += 1
                categories[wipe.get_category_display()] += 1
        chain = verify_chain(device)
        handoff = getattr(device, "handoff", None) if device.status == Device.Status.HANDED_OFF else None
        outcome = device.status if device.status in Device.TERMINAL_STATUSES else "refurbishing"
        outcomes[outcome] += 1
        town = ""
        if handoff:
            town = handoff.town.label
            entry = towns.setdefault(
                town,
                {
                    "name": town,
                    "country": handoff.town.country,
                    "latitude": round(handoff.town.latitude, 4),
                    "longitude": round(handoff.town.longitude, 4),
                    "devices": 0,
                },
            )
            entry["devices"] += 1
        entries.append(
            {
                "serial": device.serial_number,
                "asset_tag": device.asset_tag,
                "kind": device.kind,
                "make": device.make,
                "model": device.model,
                "sanitized_at": _iso(device.sanitized_at),
                "sanitization": sanitization,
                "custody": {"events": chain.length, "head": chain.head},
                "outcome": outcome,
                "grade": device.grade,
                "town": town,
            }
        )
    build = get_build_info()
    return {
        "schema": PAYLOAD_SCHEMA,
        "number": number,
        "issued_at": _iso(issued_at),
        "issued_by": issued_by,
        "issuer": {
            "name": org["ORG_NAME"],
            "address": org.get("ORG_ADDRESS", ""),
            "email": org.get("ORG_EMAIL", ""),
            "website": org.get("ORG_WEBSITE", ""),
        },
        "donor": {"name": batch.donor.name, "address": batch.donor.address},
        "batch": {
            "reference": batch.reference,
            "pickup_date": batch.pickup_date.isoformat(),
            "pickup_site": batch.pickup_site,
        },
        "devices": entries,
        "summary": {
            "devices": len(entries),
            "drives": drives,
            "methods": dict(sorted(methods.items())),
            "categories": dict(sorted(categories.items())),
            "handed_off": outcomes[Device.Status.HANDED_OFF],
            "recycled": outcomes[Device.Status.RECYCLED],
            "refurbishing": outcomes["refurbishing"],
            "towns": sorted(towns.values(), key=lambda t: (-t["devices"], t["name"])),
        },
        "verify_url": org["PUBLIC_URL"] + f"/verify/{number}/",
        "software": {"name": "Wipetrail", "version": build.version, "build": build.label},
    }


def _attach_manifest(pdf_bytes: bytes, manifest: dict, number: str, key_id: str) -> bytes:
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_bytes)))
    writer.add_attachment(ATTACHMENT_NAME, json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8"))
    writer.add_metadata(
        {
            "/Title": f"Certificate of Data Sanitization {number}",
            "/Author": manifest["payload"]["issuer"]["name"],
            "/Subject": f"Data sanitization certificate for {manifest['payload']['donor']['name']}",
            "/Keywords": f"wipetrail {number} ed25519 {key_id}",
            "/Creator": f"Wipetrail {get_build_info().label}",
        }
    )
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def issue_certificate(batch: Batch, *, actor=None) -> Certificate:
    from .pdf import render_certificate_pdf

    blockers = certificate_blockers(batch)
    if blockers:
        raise TransitionError(" ".join(blockers))
    key = load_signing_key()
    prefix = settings.WIPETRAIL["CERTIFICATE_PREFIX"]
    with transaction.atomic():
        batch = Batch.objects.select_for_update().get(pk=batch.pk)
        issued_at = timezone.now()
        year = timezone.localdate(issued_at).year
        number = f"{prefix}-{year}-{Sequence.next_value(f'certificate-{year}'):04d}"
        payload = build_payload(batch, number=number, issued_at=issued_at, issued_by=actor_label(actor))
        payload_bytes = canonical_json(payload)
        payload_json = payload_bytes.decode("utf-8")
        signature = key.sign(payload_bytes)
        manifest = build_manifest(payload_json, signature, key.key_id, key.public_pem)
        pdf = render_certificate_pdf(payload, signature=signature, key_id=key.key_id)
        pdf = _attach_manifest(pdf, manifest, number, key.key_id)
        certificate = Certificate.objects.create(
            number=number,
            batch=batch,
            issued_at=issued_at,
            issued_by=actor if getattr(actor, "is_authenticated", False) else None,
            payload_json=payload_json,
            payload_sha256=hashlib.sha256(payload_bytes).hexdigest(),
            signature=signature,
            key_id=key.key_id,
            public_key_pem=key.public_pem,
            pdf=pdf,
            pdf_sha256=hashlib.sha256(pdf).hexdigest(),
        )
        batch.certificates.filter(status=Certificate.Status.VALID).exclude(pk=certificate.pk).update(
            status=Certificate.Status.SUPERSEDED, superseded_by=certificate
        )
        batch.status = Batch.Status.CERTIFIED
        batch.save(update_fields=["status"])
        for device in batch.devices.all():
            record_event(
                device,
                CustodyEvent.Kind.CERTIFIED,
                f"Listed on certificate {number}",
                actor=actor,
                data={"certificate": number, "payload_sha256": certificate.payload_sha256},
            )
    return certificate


def revoke_certificate(certificate: Certificate, *, reason: str, actor=None) -> Certificate:
    if certificate.status == Certificate.Status.REVOKED:
        raise TransitionError("This certificate is already revoked.")
    if not reason.strip():
        raise TransitionError("Give a reason for revoking the certificate.")
    certificate.status = Certificate.Status.REVOKED
    certificate.revoked_at = timezone.now()
    certificate.revoked_reason = reason.strip()[:300]
    certificate.save(update_fields=["status", "revoked_at", "revoked_reason"])
    return certificate


# --- Verification -----------------------------------------------------------------------


@dataclass
class Verification:
    signature_valid: bool = False
    key_id: str = ""
    key_known: bool = False
    certificate: Certificate | None = None
    matches_record: bool = False
    payload: dict = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return (
            self.signature_valid
            and self.key_known
            and self.certificate is not None
            and self.matches_record
            and self.certificate.status == Certificate.Status.VALID
        )

    @property
    def number(self) -> str:
        return self.payload.get("number", "")


def known_key_ids() -> set[str]:
    ids = set(Certificate.objects.values_list("key_id", flat=True).distinct())
    # Verification must keep working on a server with no signing key configured.
    with contextlib.suppress(SigningKeyError):
        ids.add(load_signing_key().key_id)
    return ids


def verify_manifest(manifest: dict) -> Verification:
    result = Verification()
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        result.problems.append("This is not a Wipetrail certificate manifest.")
        return result
    payload = manifest.get("payload")
    signature = manifest.get("signature") or {}
    if not isinstance(payload, dict) or not isinstance(signature, dict):
        result.problems.append("The manifest is incomplete.")
        return result
    result.payload = payload
    result.key_id = str(signature.get("key_id", ""))
    data = canonical_json(payload)
    digest = hashlib.sha256(data).hexdigest()
    if manifest.get("payload_sha256") != digest:
        result.problems.append("The payload does not match its recorded SHA-256 hash.")
    result.signature_valid = verify_signature(
        str(signature.get("public_key", "")), data, str(signature.get("value", ""))
    )
    if not result.signature_valid:
        result.problems.append("The digital signature does not match the certificate contents.")
    try:
        public = serialization.load_pem_public_key(str(signature.get("public_key", "")).encode("ascii"))
        embedded_id = key_id_for(public) if isinstance(public, Ed25519PublicKey) else ""
    except (ValueError, TypeError, UnicodeEncodeError):
        embedded_id = ""
    if embedded_id != result.key_id:
        result.problems.append("The key id does not belong to the embedded public key.")
    result.key_known = result.key_id in known_key_ids() and embedded_id == result.key_id
    if not result.key_known:
        result.problems.append("The certificate was not signed with a key this Wipetrail server has used.")
    certificate = Certificate.objects.filter(number=payload.get("number", "")).first()
    result.certificate = certificate
    if certificate is None:
        result.problems.append("No certificate with this number was issued here.")
    else:
        result.matches_record = certificate.payload_sha256 == digest
        if not result.matches_record:
            result.problems.append("The contents differ from the certificate on record.")
        if certificate.status == Certificate.Status.SUPERSEDED:
            replacement = certificate.superseded_by.number if certificate.superseded_by else "a newer certificate"
            result.problems.append(f"This certificate was superseded by {replacement}.")
        elif certificate.status == Certificate.Status.REVOKED:
            result.problems.append(f"This certificate was revoked: {certificate.revoked_reason}")
    return result


def extract_manifest_from_pdf(pdf_bytes: bytes) -> dict | None:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        attachments = reader.attachments
    except (PdfReadError, ValueError, KeyError, TypeError):
        return None
    for content in attachments.get(ATTACHMENT_NAME, []):
        try:
            return json.loads(content)
        except ValueError:
            return None
    return None


def verify_document(data: bytes) -> Verification:
    """Verify an uploaded certificate PDF or JSON manifest."""
    if data[:5] == b"%PDF-":
        manifest = extract_manifest_from_pdf(data)
        if manifest is None:
            result = Verification()
            result.problems.append("This PDF has no embedded Wipetrail manifest.")
            return result
    else:
        try:
            manifest = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            result = Verification()
            result.problems.append("Upload a certificate PDF or its JSON manifest.")
            return result
    return verify_manifest(manifest)
