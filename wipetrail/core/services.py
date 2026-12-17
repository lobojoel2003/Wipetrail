"""Device lifecycle. Every state change goes through here so that it is
validated and written to the custody chain in the same transaction."""

from __future__ import annotations

from datetime import datetime

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import (
    GENESIS_HASH,
    Batch,
    CustodyEvent,
    Device,
    Donor,
    Handoff,
    HardwareReport,
    Sequence,
    Town,
    normalize_serial,
)

Status = Device.Status
Kind = CustodyEvent.Kind


class TransitionError(ValueError):
    """A lifecycle step that is not allowed from the device's current state."""


def actor_label(user) -> str:
    if user is None or not getattr(user, "is_authenticated", False):
        return ""
    return user.get_full_name() or user.get_username()


def record_event(
    device: Device,
    kind: str,
    summary: str,
    *,
    actor=None,
    station: str = "",
    data: dict | None = None,
    occurred_at: datetime | None = None,
) -> CustodyEvent:
    """Append an event to the device's custody chain."""
    with transaction.atomic():
        # Lock the device row so concurrent writers cannot fork the chain.
        Device.objects.select_for_update().only("pk").get(pk=device.pk)
        last = device.events.order_by("-seq").only("seq", "hash").first()
        return CustodyEvent.objects.create(
            device=device,
            seq=(last.seq + 1) if last else 1,
            kind=kind,
            occurred_at=occurred_at or timezone.now(),
            actor=actor if getattr(actor, "is_authenticated", False) else None,
            actor_name=actor_label(actor),
            station_name=station,
            summary=summary[:300],
            data=data or {},
            prev_hash=last.hash if last else GENESIS_HASH,
        )


# --- Batches --------------------------------------------------------------------


def create_batch(*, donor: Donor, actor=None, **fields) -> Batch:
    prefix = settings.WIPETRAIL["BATCH_PREFIX"]
    with transaction.atomic():
        pickup = fields.get("pickup_date") or timezone.localdate()
        year = pickup.year
        number = Sequence.next_value(f"batch-{year}")
        batch = Batch.objects.create(
            reference=f"{prefix}-{year}-{number:04d}",
            donor=donor,
            received_by=actor if getattr(actor, "is_authenticated", False) else None,
            **fields,
        )
    return batch


def close_intake(batch: Batch, actor=None) -> Batch:
    if batch.status != Batch.Status.OPEN:
        raise TransitionError("Intake for this batch is already closed.")
    if not batch.devices.exists():
        raise TransitionError("Scan at least one device before closing intake.")
    batch.status = Batch.Status.PROCESSING
    batch.intake_closed_at = timezone.now()
    batch.save(update_fields=["status", "intake_closed_at"])
    return batch


def reopen_intake(batch: Batch, actor=None) -> Batch:
    if batch.status != Batch.Status.PROCESSING:
        raise TransitionError("Only a batch in processing can be reopened for intake.")
    batch.status = Batch.Status.OPEN
    batch.intake_closed_at = None
    batch.save(update_fields=["status", "intake_closed_at"])
    return batch


class IntakeResult:
    ADDED = "added"
    DUPLICATE = "duplicate"


def add_device(
    batch: Batch,
    serial: str,
    *,
    actor=None,
    make: str = "",
    model: str = "",
    kind: str = Device.Kind.LAPTOP,
    asset_tag: str = "",
    received_at: datetime | None = None,
) -> tuple[Device, str]:
    """Add a scanned serial to a batch. Scanning the same serial twice is harmless."""
    serial = normalize_serial(serial)
    if not serial:
        raise TransitionError("The serial number is empty.")
    if len(serial) > 100:
        raise TransitionError("That does not look like a serial number (over 100 characters).")
    if batch.status != Batch.Status.OPEN:
        raise TransitionError(f"Intake for {batch.reference} is closed.")
    existing = batch.devices.filter(serial_number=serial).first()
    if existing:
        return existing, IntakeResult.DUPLICATE
    try:
        with transaction.atomic():
            device = Device.objects.create(
                batch=batch, serial_number=serial, make=make, model=model, kind=kind, asset_tag=asset_tag
            )
            elsewhere = (
                Device.objects.filter(serial_number=serial)
                .exclude(pk=device.pk)
                .select_related("batch")
                .order_by("-created_at")
                .first()
            )
            data = {"batch": batch.reference, "donor": batch.donor.name}
            if elsewhere:
                data["previously_seen_in"] = elsewhere.batch.reference
            record_event(
                device,
                Kind.INTAKE,
                f"Received from {batch.donor.name} in {batch.reference}",
                actor=actor,
                data=data,
                occurred_at=received_at,
            )
    except IntegrityError:
        return batch.devices.get(serial_number=serial), IntakeResult.DUPLICATE
    return device, IntakeResult.ADDED


def update_device_details(device: Device, *, actor=None, **changes) -> Device:
    editable = ("serial_number", "asset_tag", "kind", "make", "model", "notes")
    diff = {}
    for field, value in changes.items():
        if field not in editable:
            continue
        if field == "serial_number":
            value = normalize_serial(value)
        old = getattr(device, field)
        if old != value:
            diff[field] = {"from": old, "to": value}
            setattr(device, field, value)
    if not diff:
        return device
    with transaction.atomic():
        device.save()
        visible = {k: v for k, v in diff.items() if k != "notes"}
        if visible:
            fields = ", ".join(sorted(visible))
            record_event(device, Kind.EDITED, f"Edited {fields}", actor=actor, data=visible)
    return device


def add_note(device: Device, text: str, *, actor=None) -> CustodyEvent:
    text = text.strip()
    if not text:
        raise TransitionError("The note is empty.")
    return record_event(device, Kind.NOTE, text[:300], actor=actor, data={"text": text})


# --- Testing and grading --------------------------------------------------------


def grade_device(device: Device, report: HardwareReport, grade: str, *, actor=None) -> Device:
    if grade not in Device.Grade.values:
        raise TransitionError("Grade must be A, B or C.")
    if not device.is_sanitized:
        raise TransitionError("Erase the device before grading it, so no donor data reaches the bench.")
    if device.status not in (Status.ERASED, Status.GRADED):
        raise TransitionError(f"A device that is {device.get_status_display().lower()} cannot be graded.")
    with transaction.atomic():
        previous = device.grade
        device.grade = grade
        device.status = Status.GRADED
        device.save(update_fields=["grade", "status", "updated_at"])
        data = {"grade": grade, "suggested": report.suggested_grade, "report": report.pk}
        if previous:
            data["previous_grade"] = previous
        record_event(device, Kind.GRADED, f"Graded {grade}", actor=actor, data=data)
    return device


# --- Outcomes -------------------------------------------------------------------


def hand_off(
    device: Device,
    *,
    town: Town,
    actor=None,
    partner: str = "",
    recipient_reference: str = "",
    handed_off_at: datetime | None = None,
    notes: str = "",
) -> Handoff:
    if device.status != Status.GRADED:
        raise TransitionError("Only a tested and graded device can be handed off.")
    when = handed_off_at or timezone.now()
    with transaction.atomic():
        handoff = Handoff.objects.create(
            device=device,
            town=town,
            partner=partner,
            recipient_reference=recipient_reference,
            handed_off_at=when,
            handed_off_by=actor if getattr(actor, "is_authenticated", False) else None,
            notes=notes,
        )
        device.status = Status.HANDED_OFF
        device.save(update_fields=["status", "updated_at"])
        record_event(
            device,
            Kind.HANDED_OFF,
            f"Handed off in {town.label}" + (f" via {partner}" if partner else ""),
            actor=actor,
            occurred_at=when,
            data={"town": town.label, "country": town.country, "partner": partner},
        )
    return handoff


def recycle(device: Device, *, actor=None, recycler: str = "", reason: str = "") -> Device:
    if device.is_terminal:
        raise TransitionError(f"This device was already {device.get_status_display().lower()}.")
    if not device.is_sanitized:
        raise TransitionError(
            "Sanitize the storage first: erase it, record its physical destruction, or confirm none is present."
        )
    with transaction.atomic():
        device.status = Status.RECYCLED
        device.save(update_fields=["status", "updated_at"])
        record_event(
            device,
            Kind.RECYCLED,
            "Sent for recycling" + (f" with {recycler}" if recycler else ""),
            actor=actor,
            data={"recycler": recycler, "reason": reason},
        )
    return device
