"""Wipe stations, uploaded wipe sessions and per-drive erasure records."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from django.conf import settings
from django.db import models
from django.urls import reverse

from wipetrail.core.models import Device, now

TOKEN_PREFIX = "wts_"  # noqa: S105 - a public prefix, not a secret


class Station(models.Model):
    """A wipe bench or USB stick. Agents authenticate with the station's token."""

    name = models.CharField(max_length=100, unique=True)
    token_prefix = models.CharField(max_length=16, db_index=True, editable=False)
    token_hash = models.CharField(max_length=64, editable=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def set_new_token(self) -> str:
        """Generate a token, store only its hash, and return it (shown once)."""
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        self.token_prefix = token[: len(TOKEN_PREFIX) + 8]
        self.token_hash = self._digest(token)
        return token

    @classmethod
    def create_with_token(cls, name: str) -> tuple[Station, str]:
        station = cls(name=name)
        token = station.set_new_token()
        station.save()
        return station, token

    @classmethod
    def authenticate(cls, token: str) -> Station | None:
        if not token or not token.startswith(TOKEN_PREFIX):
            return None
        digest = cls._digest(token)
        for station in cls.objects.filter(token_prefix=token[: len(TOKEN_PREFIX) + 8], is_active=True):
            if hmac.compare_digest(station.token_hash, digest):
                return station
        return None


class WipeSession(models.Model):
    """One nwipe log, as uploaded by an agent or by a technician."""

    class Source(models.TextChoices):
        AGENT = "agent", "Wipetrail agent"
        UPLOAD = "upload", "Manual upload"

    source = models.CharField(max_length=16, choices=Source.choices)
    station = models.ForeignKey(Station, on_delete=models.SET_NULL, null=True, blank=True, related_name="sessions")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    device = models.ForeignKey(Device, on_delete=models.SET_NULL, null=True, blank=True, related_name="wipe_sessions")
    received_at = models.DateTimeField(default=now)
    system_serial = models.CharField(max_length=100, blank=True)
    system_vendor = models.CharField(max_length=100, blank=True)
    system_product = models.CharField(max_length=150, blank=True)
    agent_version = models.CharField(max_length=32, blank=True)
    log_name = models.CharField(max_length=200, blank=True)
    log_text = models.TextField()
    log_sha256 = models.CharField(max_length=64, db_index=True)
    nwipe_version = models.CharField(max_length=32, blank=True)
    warnings = models.JSONField(default=list, blank=True)
    hardware = models.JSONField(default=dict, blank=True)
    matched_at = models.DateTimeField(null=True, blank=True)
    dismissed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self) -> str:
        return f"Wipe session {self.pk} ({self.system_serial or 'unknown serial'})"

    def get_absolute_url(self) -> str:
        return reverse("erasure:session_detail", args=[self.pk])

    @property
    def station_name(self) -> str:
        if self.station:
            return self.station.name
        return "Manual upload" if self.source == self.Source.UPLOAD else ""


class DriveWipe(models.Model):
    """The sanitization record for one storage device."""

    class Result(models.TextChoices):
        PASSED = "passed", "Erased and verified"
        UNVERIFIED = "unverified", "Erased, not verified"
        FAILED = "failed", "Failed"
        ABORTED = "aborted", "Aborted"
        CHECK_ONLY = "check_only", "Verification only"

    class Category(models.TextChoices):
        """NIST SP 800-88 sanitization categories."""

        CLEAR = "clear", "Clear"
        PURGE = "purge", "Purge"
        DESTROY = "destroy", "Destroy"
        NOT_APPLICABLE = "none", "No storage"

    session = models.ForeignKey(
        WipeSession, on_delete=models.CASCADE, null=True, blank=True, related_name="drive_wipes"
    )
    device = models.ForeignKey(Device, on_delete=models.SET_NULL, null=True, blank=True, related_name="drive_wipes")
    device_path = models.CharField(max_length=64, blank=True)
    drive_model = models.CharField(max_length=150, blank=True)
    drive_serial = models.CharField(max_length=100, blank=True)
    drive_size = models.CharField(max_length=32, blank=True)
    bus = models.CharField(max_length=16, blank=True)
    method = models.CharField(max_length=100)
    category = models.CharField(max_length=8, choices=Category.choices, default=Category.CLEAR)
    tool = models.CharField(max_length=64, blank=True, help_text="e.g. nwipe 0.36")
    rounds = models.PositiveSmallIntegerField(null=True, blank=True)
    verification = models.CharField(max_length=32, blank=True)
    blanking = models.BooleanField(null=True, blank=True)
    result = models.CharField(max_length=16, choices=Result.choices)
    status_text = models.CharField(max_length=32, blank=True)
    pass_errors = models.PositiveIntegerField(null=True, blank=True)
    verify_errors = models.PositiveIntegerField(null=True, blank=True)
    sync_errors = models.PositiveIntegerField(null=True, blank=True)
    throughput = models.CharField(max_length=32, blank=True)
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField()
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    witness = models.CharField(max_length=150, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-finished_at", "device_path"]

    def __str__(self) -> str:
        return f"{self.drive_serial or self.device_path or 'storage'} · {self.method} · {self.result}"

    @property
    def drive_key(self) -> str:
        """Identifies the physical drive across repeated wipes."""
        if self.category == self.Category.NOT_APPLICABLE:
            return "none"
        return (self.drive_serial or self.device_path or f"wipe-{self.pk}").upper()

    @property
    def counts_as_sanitized(self) -> bool:
        if self.result == self.Result.PASSED:
            return True
        return self.result == self.Result.UNVERIFIED and not settings.WIPETRAIL.get("REQUIRE_VERIFICATION", True)

    @property
    def duration_label(self) -> str:
        if self.duration_seconds is None:
            return ""
        h, rem = divmod(self.duration_seconds, 3600)
        m, s = divmod(rem, 60)
        return f"{h}:{m:02d}:{s:02d}"
