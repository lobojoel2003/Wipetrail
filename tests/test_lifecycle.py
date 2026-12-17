import pytest

from wipetrail.core import grading, services
from wipetrail.core.models import Batch, Device, HardwareReport
from wipetrail.erasure import services as erasure
from wipetrail.erasure.models import DriveWipe, WipeSession

from .conftest import good_log, sanitize

pytestmark = pytest.mark.django_db


def report(device, user):
    return HardwareReport.objects.create(device=device, source=HardwareReport.Source.TECHNICIAN, created_by=user)


def test_batch_references_are_sequential_per_year(donor, coordinator):
    a = services.create_batch(donor=donor, actor=coordinator)
    b = services.create_batch(donor=donor, actor=coordinator)
    year = a.pickup_date.year
    assert a.reference == f"WT-{year}-0001"
    assert b.reference == f"WT-{year}-0002"


def test_serials_are_normalised_and_duplicates_are_harmless(batch, technician):
    first, result = services.add_device(batch, " 5cg 1234\txyz ", actor=technician)
    assert first.serial_number == "5CG1234XYZ"
    assert result == services.IntakeResult.ADDED
    again, result = services.add_device(batch, "5CG1234XYZ", actor=technician)
    assert again.pk == first.pk
    assert result == services.IntakeResult.DUPLICATE
    assert batch.devices.count() == 1


def test_intake_rejects_closed_batches_and_empty_serials(batch, technician):
    with pytest.raises(services.TransitionError):
        services.add_device(batch, "   ", actor=technician)
    services.add_device(batch, "ABC123", actor=technician)
    services.close_intake(batch)
    with pytest.raises(services.TransitionError):
        services.add_device(batch, "DEF456", actor=technician)
    services.reopen_intake(batch)
    services.add_device(batch, "DEF456", actor=technician)


def test_cannot_close_an_empty_batch(batch):
    with pytest.raises(services.TransitionError):
        services.close_intake(batch)


def test_same_serial_in_another_batch_is_noted(batch, donor, technician, coordinator):
    services.add_device(batch, "SAME1", actor=technician)
    other = services.create_batch(donor=donor, actor=coordinator)
    device, _ = services.add_device(other, "SAME1", actor=technician)
    assert device.events.first().data["previously_seen_in"] == batch.reference


def test_full_lifecycle(device, technician, coordinator, town):
    sanitize(device, technician)
    assert device.status == Device.Status.ERASED
    assert device.is_sanitized
    services.grade_device(device, report(device, technician), "B", actor=technician)
    assert device.status == Device.Status.GRADED
    services.hand_off(device, town=town, actor=coordinator, partner="Durham Public Schools")
    device.refresh_from_db()
    assert device.status == Device.Status.HANDED_OFF
    kinds = list(device.events.values_list("kind", flat=True))
    assert kinds == ["intake", "erasure_passed", "sanitized", "graded", "handed_off"]


def test_grading_requires_sanitized_storage(device, technician):
    with pytest.raises(services.TransitionError, match="Erase the device"):
        services.grade_device(device, report(device, technician), "A", actor=technician)


def test_handoff_requires_grading(device, technician, town):
    sanitize(device, technician)
    with pytest.raises(services.TransitionError):
        services.hand_off(device, town=town, actor=technician)


def test_recycling_requires_sanitization(device, technician):
    with pytest.raises(services.TransitionError, match="Sanitize"):
        services.recycle(device, actor=technician)
    erasure.record_manual_sanitization(device, method_key="shred", actor=technician, drive_serial="WX1", witness="Jo")
    device.refresh_from_db()
    services.recycle(device, actor=technician, recycler="E-Cycle")
    assert device.status == Device.Status.RECYCLED
    with pytest.raises(services.TransitionError):
        services.recycle(device, actor=technician)


def test_no_storage_attestation_sanitizes(device, technician):
    erasure.record_no_storage(device, actor=technician, note="Drive bay empty")
    device.refresh_from_db()
    assert device.is_sanitized
    assert device.status == Device.Status.ERASED
    with pytest.raises(services.TransitionError):
        erasure.record_no_storage(device, actor=technician)


def test_unverified_wipe_does_not_sanitize(device, technician):
    erasure.ingest_log(good_log(verify="off"), source=WipeSession.Source.UPLOAD, user=technician, device=device)
    device.refresh_from_db()
    assert not device.is_sanitized
    assert device.drive_wipes.get().result == DriveWipe.Result.UNVERIFIED
    assert device.status == Device.Status.ERASURE_FAILED


def test_unverified_wipe_counts_when_policy_allows(device, technician, settings):
    settings.WIPETRAIL = {**settings.WIPETRAIL, "REQUIRE_VERIFICATION": False}
    erasure.ingest_log(good_log(verify="off"), source=WipeSession.Source.UPLOAD, user=technician, device=device)
    device.refresh_from_db()
    assert device.is_sanitized


def test_failed_then_successful_wipe(device, technician):
    erasure.ingest_log(
        good_log("DRIVE1", status="-FAILED-"), source=WipeSession.Source.UPLOAD, user=technician, device=device
    )
    device.refresh_from_db()
    assert device.status == Device.Status.ERASURE_FAILED
    erasure.ingest_log(
        good_log("DRIVE1").replace("2026/12/01 09", "2026/12/02 09"),
        source=WipeSession.Source.UPLOAD,
        user=technician,
        device=device,
    )
    device.refresh_from_db()
    assert device.status == Device.Status.ERASED
    assert device.is_sanitized


def test_new_unerased_drive_revokes_sanitization(device, technician):
    sanitize(device, technician)
    erasure.ingest_log(
        good_log("SECOND-DRIVE", status="-FAILED-"), source=WipeSession.Source.UPLOAD, user=technician, device=device
    )
    device.refresh_from_db()
    assert not device.is_sanitized
    assert device.status == Device.Status.ERASURE_FAILED


def test_batch_progress(batch, technician):
    a, _ = services.add_device(batch, "A1", actor=technician)
    services.add_device(batch, "B2", actor=technician)
    sanitize(a, technician)
    progress = Batch.objects.get(pk=batch.pk).progress()
    assert progress.total == 2
    assert progress.sanitized == 1
    assert progress.sanitized_pct == 50
    assert not progress.all_sanitized


class TestGrading:
    checks = dict.fromkeys(grading.CHECKS, grading.PASS)

    def suggest(self, **kw):
        base = {"ram_mb": 16000, "battery_health_pct": 90, "cosmetic": 1, "checks": dict(self.checks)}
        base.update(kw)
        return grading.suggest_grade(grading.Measurements(**base))

    def test_like_new_is_a(self):
        assert self.suggest().grade == "A"

    def test_worn_battery_is_b(self):
        s = self.suggest(battery_health_pct=62)
        assert s.grade == "B"
        assert "battery" in s.reasons[0]

    def test_small_memory_is_c(self):
        assert self.suggest(ram_mb=3000).grade == "C"

    def test_desktop_battery_ignored(self):
        assert self.suggest(has_battery=False, battery_health_pct=None).grade == "A"

    def test_one_minor_failure_is_b(self):
        checks = dict(self.checks, webcam=grading.FAIL)
        assert self.suggest(checks=checks).grade == "B"

    def test_essential_failure_fails(self):
        s = self.suggest(checks=dict(self.checks, screen=grading.FAIL))
        assert s.is_fail
        assert "Screen" in s.reasons[0]

    def test_failing_smart_fails(self):
        assert self.suggest(smart_ok=False).is_fail

    def test_too_little_memory_fails(self):
        assert self.suggest(ram_mb=1024).is_fail

    def test_unknown_values_do_not_penalise(self):
        assert grading.suggest_grade(grading.Measurements()).grade == "A"
