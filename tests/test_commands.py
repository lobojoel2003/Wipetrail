import pytest
from django.core.management import CommandError, call_command

from wipetrail.certificates import signing
from wipetrail.certificates.models import Certificate
from wipetrail.core.models import Device, Town, verify_chain
from wipetrail.erasure.models import Station, WipeSession


@pytest.mark.django_db
def test_demo_builds_a_complete_story(capsys):
    call_command("wipetrail_demo", "--password", "demo-pass-123")
    out = capsys.readouterr().out
    assert "Certificate WTC-" in out
    cert = Certificate.objects.get()
    assert cert.signature_ok()
    assert cert.payload["summary"]["devices"] == 24
    assert cert.payload["summary"]["towns"]
    statuses = set(Device.objects.values_list("status", flat=True))
    assert statuses >= {"received", "erasing", "erasure_failed", "erased", "graded", "handed_off", "recycled"}
    assert all(verify_chain(d).ok for d in Device.objects.all())
    assert WipeSession.objects.filter(device__isnull=True).count() == 1
    with pytest.raises(CommandError):
        call_command("wipetrail_demo")


def test_keygen_writes_a_private_file(tmp_path, capsys):
    path = tmp_path / "keys" / "signing.pem"
    call_command("wipetrail_keygen", str(path))
    assert path.stat().st_mode & 0o777 == 0o600
    key = signing._load_pem(path.read_bytes(), "test")
    assert key.key_id in capsys.readouterr().out
    with pytest.raises(CommandError):
        call_command("wipetrail_keygen", str(path))
    call_command("wipetrail_keygen", str(path), "--force")


def test_keygen_to_stdout(capsys):
    call_command("wipetrail_keygen")
    assert "BEGIN PRIVATE KEY" in capsys.readouterr().out


@pytest.mark.django_db
def test_station_command(capsys):
    call_command("wipetrail_station", "create", "Bench 7")
    token = capsys.readouterr().out.strip()
    assert Station.authenticate(token).name == "Bench 7"
    with pytest.raises(CommandError):
        call_command("wipetrail_station", "create", "Bench 7")
    call_command("wipetrail_station", "list")
    assert "Bench 7" in capsys.readouterr().out
    call_command("wipetrail_station", "rotate", "Bench 7")
    new_token = capsys.readouterr().out.strip()
    assert Station.authenticate(token) is None
    assert Station.authenticate(new_token) is not None
    call_command("wipetrail_station", "disable", "Bench 7")
    assert Station.authenticate(new_token) is None
    with pytest.raises(CommandError):
        call_command("wipetrail_station", "rotate", "Nope")


@pytest.mark.django_db
def test_import_towns(tmp_path, capsys):
    csv = tmp_path / "towns.csv"
    csv.write_text(
        "name,region,country,latitude,longitude\n"
        "Durham,NC,US,35.994,-78.8986\n"
        "Leeds,England,gb,53.8,-1.55\n"
        "Nowhere,XX,US,not-a-number,0\n"
        "Bad,XX,US,95,0\n"
    )
    call_command("wipetrail_import_towns", str(csv))
    assert "2 created, 0 updated, 2 skipped" in capsys.readouterr().out
    assert Town.objects.get(name="Leeds").country == "GB"
    csv.write_text("name,region,latitude,longitude\nDurham,NC,36.0,-78.9\n")
    call_command("wipetrail_import_towns", str(csv), "--update")
    assert Town.objects.get(name="Durham").latitude == 36.0
    (tmp_path / "bad.csv").write_text("town,lat\n")
    with pytest.raises(CommandError):
        call_command("wipetrail_import_towns", str(tmp_path / "bad.csv"))


class TestSigningKeyLoading:
    def test_from_file(self, settings, tmp_path):
        path = tmp_path / "k.pem"
        path.write_bytes(signing.generate_private_key_pem())
        settings.WIPETRAIL = {**settings.WIPETRAIL, "SIGNING_KEY": "", "SIGNING_KEY_FILE": str(path)}
        assert signing.load_signing_key().key_id == signing._load_pem(path.read_bytes(), "x").key_id

    def test_escaped_newlines_in_environment(self, settings):
        pem = signing.generate_private_key_pem().decode().replace("\n", "\\n")
        settings.WIPETRAIL = {**settings.WIPETRAIL, "SIGNING_KEY": pem}
        assert signing.load_signing_key().key_id

    def test_production_requires_a_key(self, settings):
        settings.WIPETRAIL = {**settings.WIPETRAIL, "SIGNING_KEY": "", "SIGNING_KEY_FILE": ""}
        settings.DEBUG = False
        with pytest.raises(signing.SigningKeyError, match="wipetrail_keygen"):
            signing.load_signing_key()

    def test_development_key_is_generated(self, settings, tmp_path):
        path = tmp_path / "dev.pem"
        settings.WIPETRAIL = {
            **settings.WIPETRAIL,
            "SIGNING_KEY": "",
            "SIGNING_KEY_FILE": "",
            "DEV_SIGNING_KEY_PATH": path,
        }
        settings.DEBUG = True
        first = signing.load_signing_key().key_id
        signing.load_signing_key.cache_clear()
        assert signing.load_signing_key().key_id == first
        assert path.stat().st_mode & 0o777 == 0o600

    def test_wrong_key_types_are_rejected(self, settings, tmp_path):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        settings.WIPETRAIL = {**settings.WIPETRAIL, "SIGNING_KEY": pem.decode()}
        with pytest.raises(signing.SigningKeyError, match="not an Ed25519"):
            signing.load_signing_key()
        settings.WIPETRAIL = {**settings.WIPETRAIL, "SIGNING_KEY": "garbage"}
        with pytest.raises(signing.SigningKeyError):
            signing.load_signing_key()
        settings.WIPETRAIL = {
            **settings.WIPETRAIL,
            "SIGNING_KEY": "",
            "SIGNING_KEY_FILE": str(tmp_path / "missing.pem"),
        }
        with pytest.raises(signing.SigningKeyError, match="Could not open"):
            signing.load_signing_key()
