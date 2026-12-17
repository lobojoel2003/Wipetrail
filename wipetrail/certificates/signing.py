"""Ed25519 signing for certificates.

Each certificate's canonical JSON payload is signed with the organization's
Ed25519 key. The signature, key id and public key travel with the PDF (as an
embedded attachment) and the JSON manifest, so a donor can verify a
certificate offline, years later, without trusting the Wipetrail server.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.signals import setting_changed
from django.dispatch import receiver

log = logging.getLogger(__name__)

ALGORITHM = "Ed25519"


class SigningKeyError(ImproperlyConfigured):
    pass


def canonical_json(value) -> bytes:
    """The exact bytes that get signed: sorted keys, no whitespace, UTF-8."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def key_id_for(public_key: Ed25519PublicKey) -> str:
    raw = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    digest = hashlib.sha256(raw).hexdigest().upper()
    return "-".join(digest[i : i + 4] for i in range(0, 16, 4))


def public_pem(public_key: Ed25519PublicKey) -> str:
    return public_key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode(
        "ascii"
    )


def generate_private_key_pem() -> bytes:
    return Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


@dataclass(frozen=True)
class SigningKey:
    private_key: Ed25519PrivateKey

    @property
    def public_key(self) -> Ed25519PublicKey:
        return self.private_key.public_key()

    @property
    def key_id(self) -> str:
        return key_id_for(self.public_key)

    @property
    def public_pem(self) -> str:
        return public_pem(self.public_key)

    def sign(self, data: bytes) -> str:
        return base64.b64encode(self.private_key.sign(data)).decode("ascii")


def _load_pem(data: bytes, source: str) -> SigningKey:
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except (ValueError, TypeError) as exc:
        raise SigningKeyError(f"Could not read the signing key from {source}: {exc}") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise SigningKeyError(f"The signing key in {source} is not an Ed25519 key.")
    return SigningKey(key)


@lru_cache(maxsize=1)
def load_signing_key() -> SigningKey:
    conf = settings.WIPETRAIL
    if conf.get("SIGNING_KEY"):
        pem = conf["SIGNING_KEY"].replace("\\n", "\n").encode("ascii")
        return _load_pem(pem, "WIPETRAIL_SIGNING_KEY")
    if conf.get("SIGNING_KEY_FILE"):
        path = Path(conf["SIGNING_KEY_FILE"])
        try:
            return _load_pem(path.read_bytes(), str(path))
        except OSError as exc:
            raise SigningKeyError(f"Could not open the signing key file {path}: {exc}") from exc
    if settings.DEBUG:
        path = Path(conf["DEV_SIGNING_KEY_PATH"])
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(generate_private_key_pem())
            os.chmod(path, 0o600)
            log.warning("Generated a development signing key at %s. Do not use it in production.", path)
        return _load_pem(path.read_bytes(), str(path))
    raise SigningKeyError(
        "No certificate signing key is configured. Run 'python manage.py wipetrail_keygen' and set "
        "WIPETRAIL_SIGNING_KEY_FILE to the file it writes."
    )


@receiver(setting_changed)
def _reset_key_cache(setting, **kwargs):
    if setting in ("WIPETRAIL", "DEBUG"):
        load_signing_key.cache_clear()


def verify_signature(public_key_pem: str, data: bytes, signature_b64: str) -> bool:
    try:
        key = serialization.load_pem_public_key(public_key_pem.encode("ascii"))
        if not isinstance(key, Ed25519PublicKey):
            return False
        key.verify(base64.b64decode(signature_b64, validate=True), data)
    except (InvalidSignature, ValueError, TypeError):
        return False
    return True
