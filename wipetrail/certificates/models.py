"""Issued certificates. Immutable once issued: a correction is a new
certificate that supersedes the old one."""

from __future__ import annotations

import hashlib
import json

from django.conf import settings
from django.db import models
from django.urls import reverse

from wipetrail.core.models import Batch

from .signing import ALGORITHM, verify_signature

MANIFEST_SCHEMA = "wipetrail.certificate-manifest/v1"
ATTACHMENT_NAME = "wipetrail-certificate.json"


class Certificate(models.Model):
    class Status(models.TextChoices):
        VALID = "valid", "Valid"
        SUPERSEDED = "superseded", "Superseded"
        REVOKED = "revoked", "Revoked"

    number = models.CharField(max_length=40, unique=True)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="certificates")
    issued_at = models.DateTimeField()
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.VALID)
    superseded_by = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="supersedes"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=300, blank=True)
    payload_json = models.TextField(help_text="The exact canonical JSON that was signed.")
    payload_sha256 = models.CharField(max_length=64)
    signature = models.TextField()
    key_id = models.CharField(max_length=32)
    public_key_pem = models.TextField()
    pdf = models.BinaryField()
    pdf_sha256 = models.CharField(max_length=64, db_index=True)

    class Meta:
        ordering = ["-issued_at"]

    def __str__(self) -> str:
        return self.number

    def get_absolute_url(self) -> str:
        return reverse("certificates:detail", args=[self.number])

    @property
    def payload(self) -> dict:
        return json.loads(self.payload_json)

    @property
    def verify_url(self) -> str:
        return settings.WIPETRAIL["PUBLIC_URL"] + reverse("certificates:verify_number", args=[self.number])

    @property
    def is_valid(self) -> bool:
        return self.status == self.Status.VALID

    def signature_ok(self) -> bool:
        data = self.payload_json.encode("utf-8")
        return hashlib.sha256(data).hexdigest() == self.payload_sha256 and verify_signature(
            self.public_key_pem, data, self.signature
        )

    def manifest(self) -> dict:
        return build_manifest(self.payload_json, self.signature, self.key_id, self.public_key_pem)

    def covers_serial(self, serial: str) -> bool:
        from wipetrail.core.models import normalize_serial

        wanted = normalize_serial(serial)
        return any(d["serial"] == wanted for d in self.payload["devices"])


def build_manifest(payload_json: str, signature: str, key_id: str, public_key_pem: str) -> dict:
    return {
        "schema": MANIFEST_SCHEMA,
        "payload": json.loads(payload_json),
        "payload_sha256": hashlib.sha256(payload_json.encode("utf-8")).hexdigest(),
        "signature": {
            "algorithm": ALGORITHM,
            "key_id": key_id,
            "public_key": public_key_pem,
            "value": signature,
        },
    }
