"""Custody records: donors, pickup batches, devices, towns, handoffs and the
append-only, hash-chained custody log that ties them together."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

GENESIS_HASH = "0" * 64


def now() -> datetime:
    """Model default that always reads the current clock (patchable in tests and demos)."""
    return timezone.now()


def normalize_serial(value: str) -> str:
    """Serial numbers are compared case-insensitively, without surrounding or
    internal whitespace (barcode scanners and stickers disagree on spacing)."""
    return "".join((value or "").split()).upper()


class Sequence(models.Model):
    """Gap-free counters for human-readable references (batches, certificates)."""

    name = models.CharField(max_length=64, unique=True)
    value = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"{self.name}={self.value}"

    @classmethod
    def next_value(cls, name: str) -> int:
        """Increment and return the counter. Must run inside a transaction."""
        seq, _ = cls.objects.select_for_update().get_or_create(name=name)
        seq.value += 1
        seq.save(update_fields=["value"])
        return seq.value


class Donor(models.Model):
    name = models.CharField(max_length=200, unique=True)
    contact_name = models.CharField(max_length=200, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=50, blank=True)
    address = models.TextField(blank=True, help_text="Postal address printed on certificates.")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def get_absolute_url(self) -> str:
        return reverse("core:donor_detail", args=[self.pk])


class Town(models.Model):
    """Where devices end up. Wipetrail stores towns, never family addresses."""

    name = models.CharField(max_length=120)
    region = models.CharField(max_length=80, blank=True, help_text="State, province or county.")
    country = models.CharField(max_length=2, default="US", help_text="ISO 3166-1 alpha-2 code.")
    latitude = models.FloatField()
    longitude = models.FloatField()

    class Meta:
        ordering = ["name", "region"]
        constraints = [
            models.UniqueConstraint(fields=["name", "region", "country"], name="unique_town"),
        ]

    def __str__(self) -> str:
        return f"{self.name}, {self.region}" if self.region else self.name

    @property
    def label(self) -> str:
        return str(self)


class Batch(models.Model):
    """One pickup from one donor. Scanning a serial adds a device to it."""

    class Status(models.TextChoices):
        OPEN = "open", "Receiving"
        PROCESSING = "processing", "Processing"
        CERTIFIED = "certified", "Certified"

    reference = models.CharField(max_length=32, unique=True, editable=False)
    donor = models.ForeignKey(Donor, on_delete=models.PROTECT, related_name="batches")
    pickup_date = models.DateField(default=timezone.localdate)
    pickup_site = models.CharField(max_length=200, blank=True, help_text="Where the devices were collected.")
    expected_devices = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    intake_closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-pickup_date", "-created_at"]
        verbose_name_plural = "batches"
        permissions = [
            ("coordinate", "Can manage donors, certificates and wipe stations"),
        ]

    def __str__(self) -> str:
        return f"{self.reference} · {self.donor}"

    def get_absolute_url(self) -> str:
        return reverse("core:batch_detail", args=[self.reference])

    @property
    def is_open(self) -> bool:
        return self.status == self.Status.OPEN

    def status_counts(self) -> dict[str, int]:
        counts = dict.fromkeys(Device.Status.values, 0)
        for row in self.devices.values("status").annotate(n=models.Count("id")):
            counts[row["status"]] = row["n"]
        return counts

    def progress(self) -> BatchProgress:
        counts = self.status_counts()
        total = sum(counts.values())
        sanitized = self.devices.filter(sanitized_at__isnull=False).count()
        graded = counts[Device.Status.GRADED] + counts[Device.Status.HANDED_OFF]
        return BatchProgress(
            total=total,
            sanitized=sanitized,
            graded=graded,
            handed_off=counts[Device.Status.HANDED_OFF],
            recycled=counts[Device.Status.RECYCLED],
            failed=counts[Device.Status.ERASURE_FAILED],
            counts=counts,
        )


@dataclass(frozen=True)
class BatchProgress:
    total: int
    sanitized: int
    graded: int
    handed_off: int
    recycled: int
    failed: int
    counts: dict[str, int]

    @property
    def done(self) -> int:
        return self.handed_off + self.recycled

    def pct(self, value: int) -> int:
        return round(100 * value / self.total) if self.total else 0

    @property
    def sanitized_pct(self) -> int:
        return self.pct(self.sanitized)

    @property
    def done_pct(self) -> int:
        return self.pct(self.done)

    @property
    def all_sanitized(self) -> bool:
        return self.total > 0 and self.sanitized == self.total


class Device(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        ERASING = "erasing", "Erasing"
        ERASURE_FAILED = "erasure_failed", "Erasure failed"
        ERASED = "erased", "Erased"
        GRADED = "graded", "Graded"
        HANDED_OFF = "handed_off", "Handed off"
        RECYCLED = "recycled", "Recycled"

    class Grade(models.TextChoices):
        A = "A", "A · like new"
        B = "B", "B · good"
        C = "C", "C · fair"

    class Kind(models.TextChoices):
        LAPTOP = "laptop", "Laptop"
        DESKTOP = "desktop", "Desktop"
        TABLET = "tablet", "Tablet"
        OTHER = "other", "Other"

    TERMINAL_STATUSES = (Status.HANDED_OFF, Status.RECYCLED)

    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="devices")
    serial_number = models.CharField(max_length=100)
    asset_tag = models.CharField(max_length=100, blank=True, help_text="The donor's own asset tag, if any.")
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.LAPTOP)
    make = models.CharField(max_length=100, blank=True)
    model = models.CharField(max_length=150, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RECEIVED)
    grade = models.CharField(max_length=1, choices=Grade.choices, blank=True)
    sanitized_at = models.DateTimeField(
        null=True, blank=True, help_text="When every storage device was verified erased, destroyed or absent."
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["batch", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["batch", "serial_number"], name="unique_serial_per_batch"),
        ]
        indexes = [
            models.Index(fields=["serial_number"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self) -> str:
        return self.serial_number

    def save(self, *args, **kwargs):
        self.serial_number = normalize_serial(self.serial_number)
        super().save(*args, **kwargs)

    def get_absolute_url(self) -> str:
        return reverse("core:device_detail", args=[self.pk])

    @property
    def is_sanitized(self) -> bool:
        return self.sanitized_at is not None

    @property
    def is_terminal(self) -> bool:
        return self.status in self.TERMINAL_STATUSES

    @property
    def display_name(self) -> str:
        name = " ".join(p for p in (self.make, self.model) if p)
        return name or self.get_kind_display()


class HardwareReport(models.Model):
    """A hardware test: facts the agent collected plus the technician's checks."""

    class Source(models.TextChoices):
        AGENT = "agent", "Wipetrail agent"
        TECHNICIAN = "technician", "Technician"

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="hardware_reports")
    source = models.CharField(max_length=16, choices=Source.choices)
    created_at = models.DateTimeField(default=now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    cpu = models.CharField(max_length=200, blank=True)
    ram_mb = models.PositiveIntegerField(null=True, blank=True)
    battery_health_pct = models.FloatField(null=True, blank=True)
    battery_cycles = models.PositiveIntegerField(null=True, blank=True)
    storage = models.JSONField(default=list, blank=True)
    smart_ok = models.BooleanField(null=True, blank=True)
    checks = models.JSONField(default=dict, blank=True)
    cosmetic = models.PositiveSmallIntegerField(null=True, blank=True)
    suggested_grade = models.CharField(max_length=8, blank=True)
    reasons = models.JSONField(default=list, blank=True)
    raw = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.device} {self.source} {self.created_at:%Y-%m-%d}"

    @property
    def ram_gb(self) -> float | None:
        return round(self.ram_mb / 1024, 1) if self.ram_mb else None


class Handoff(models.Model):
    device = models.OneToOneField(Device, on_delete=models.PROTECT, related_name="handoff")
    town = models.ForeignKey(Town, on_delete=models.PROTECT, related_name="handoffs")
    partner = models.CharField(
        max_length=200, blank=True, help_text="Partner organization, e.g. a school, library or housing program."
    )
    recipient_reference = models.CharField(
        max_length=100,
        blank=True,
        help_text="An anonymous reference from your intake system. Never a name or street address.",
    )
    handed_off_at = models.DateTimeField(default=now)
    handed_off_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-handed_off_at"]

    def __str__(self) -> str:
        return f"{self.device} → {self.town}"


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _utc_iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


class ImmutableRecordError(Exception):
    """Raised when code tries to change or delete a custody event."""


class CustodyEvent(models.Model):
    """One link in a device's custody chain.

    Each event stores the SHA-256 of its own canonical content plus the hash of
    the previous event for the same device, so any edit, deletion or
    re-ordering breaks the chain and is detected by :func:`verify_chain`.
    Certificates commit to each device's chain head.
    """

    class Kind(models.TextChoices):
        INTAKE = "intake", "Received at intake"
        ERASURE_STARTED = "erasure_started", "Erasure started"
        ERASURE_PASSED = "erasure_passed", "Drive erased"
        ERASURE_FAILED = "erasure_failed", "Erasure failed"
        STORAGE_DESTROYED = "storage_destroyed", "Storage destroyed"
        NO_STORAGE = "no_storage", "No storage present"
        SANITIZED = "sanitized", "Data sanitized"
        HARDWARE_REPORT = "hardware_report", "Hardware report"
        GRADED = "graded", "Tested and graded"
        HANDED_OFF = "handed_off", "Handed off"
        RECYCLED = "recycled", "Recycled"
        CERTIFIED = "certified", "Certificate issued"
        EDITED = "edited", "Details edited"
        NOTE = "note", "Note"

    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="events")
    serial_number = models.CharField(max_length=100, help_text="The device serial when the event was recorded.")
    seq = models.PositiveIntegerField()
    kind = models.CharField(max_length=24, choices=Kind.choices)
    occurred_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    actor_name = models.CharField(max_length=150, blank=True)
    station_name = models.CharField(max_length=100, blank=True)
    summary = models.CharField(max_length=300)
    data = models.JSONField(default=dict, blank=True)
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64, unique=True)

    class Meta:
        ordering = ["device", "seq"]
        constraints = [models.UniqueConstraint(fields=["device", "seq"], name="unique_event_seq")]
        indexes = [models.Index(fields=["-occurred_at"])]

    def __str__(self) -> str:
        return f"{self.device} #{self.seq} {self.kind}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ImmutableRecordError("Custody events are append-only and cannot be changed.")
        if self.occurred_at is None:
            self.occurred_at = timezone.now()
        if not self.serial_number:
            self.serial_number = self.device.serial_number
        # Round-trip through JSON so the hash covers exactly what the database stores.
        self.data = json.loads(_canonical(self.data or {}))
        self.hash = self.compute_hash()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableRecordError("Custody events are append-only and cannot be deleted.")

    def hash_material(self) -> dict:
        return {
            "v": 1,
            "device": self.serial_number,
            "seq": self.seq,
            "kind": self.kind,
            "occurred_at": _utc_iso(self.occurred_at),
            "actor": self.actor_name,
            "station": self.station_name,
            "summary": self.summary,
            "data": self.data,
            "prev": self.prev_hash,
        }

    def compute_hash(self) -> str:
        return hashlib.sha256(_canonical(self.hash_material())).hexdigest()


@dataclass(frozen=True)
class ChainVerification:
    ok: bool
    length: int
    head: str
    broken_seq: int | None = None
    problem: str = ""


def verify_chain(device: Device) -> ChainVerification:
    prev = GENESIS_HASH
    expected_seq = 1
    events = list(device.events.order_by("seq"))
    for event in events:
        if event.seq != expected_seq:
            return ChainVerification(False, len(events), prev, event.seq, f"event #{expected_seq} is missing")
        if event.prev_hash != prev:
            return ChainVerification(False, len(events), prev, event.seq, "link to the previous event is broken")
        if event.compute_hash() != event.hash:
            return ChainVerification(False, len(events), prev, event.seq, "event content was altered")
        prev = event.hash
        expected_seq += 1
    return ChainVerification(True, len(events), prev)
