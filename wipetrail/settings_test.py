"""Settings used by the test suite."""

import os

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

os.environ.setdefault("DJANGO_SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("DATABASE_URL", "postgres://postgres@localhost:5432/wipetrail")
os.environ.setdefault("WIPETRAIL_PUBLIC_URL", "https://wipetrail.example.org")

from .settings import *  # noqa: F403
from .settings import WIPETRAIL

ALLOWED_HOSTS = ["*"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
_TEST_KEY = Ed25519PrivateKey.generate().private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
)
WIPETRAIL = {
    **WIPETRAIL,
    "ORG_NAME": "Triangle Tech Reuse",
    "ORG_ADDRESS": "100 Main St, Durham, NC",
    "SIGNING_KEY": _TEST_KEY.decode("ascii"),
    "SIGNING_KEY_FILE": "",
}
