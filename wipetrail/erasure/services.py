"""Turn nwipe logs and technician attestations into erasure records, match them
to devices, and decide when a device's data has been sanitized."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from wipetrail.core import grading
from wipetrail.core.models import CustodyEvent, Device, HardwareReport, normalize_serial
from wipetrail.core.services import TransitionError, record_event

from . import nwipe
from .models import DriveWipe, Station, WipeSession

Kind = CustodyEvent.Kind
Status = Device.Status

# Placeholder serials that firmware vendors ship when nobody filled them in.
PLACEHOLDER_SERIALS = {
    "",
    "0",
    "0000000000",
    "0123456789",
    "1234567890",
    "DEFAULTSTRING",
    "INVALID",
    "N/A",
    "NA",
    "NONE",
    "NOTAPPLICABLE",
    "NOTSPECIFIED",
    "SYSTEMSERIALNUMBER",
    "TOBEFILLEDBYO.E.M.",
    "UNKNOWN",
}

# Technician-recorded sanitization other than an nwipe overwrite.
MANUAL_METHODS = {
    "shred": ("Physical destruction: shredding", DriveWipe.Category.DESTROY),
    "crush": ("Physical destruction: crushing or drilling", DriveWipe.Category.DESTROY),
    "degauss": ("Degaussing (magnetic drives only)", DriveWipe.Category.PURGE),
    "firmware": ("Firmware sanitize (ATA Secure Erase or NVMe Sanitize)", DriveWipe.Category.PURGE),
}

_RESULTS = {
    nwipe.PASSED: DriveWipe.Result.PASSED,
    nwipe.FAILED: DriveWipe.Result.FAILED,
    nwipe.ABORTED: DriveWipe.Result.ABORTED,
}


def is_placeholder_serial(serial: str) -> bool:
    return normalize_serial(serial) in PLACEHOLDER_SERIALS


def match_device(system_serial: str) -> Device | None:
    """Find the one active device with this serial, or ``None`` if there is no
    unambiguous match (the upload then waits in the inbox)."""
    serial = normalize_serial(system_serial)
    if serial in PLACEHOLDER_SERIALS:
        return None
    candidates = list(Device.objects.filter(serial_number=serial).exclude(status__in=Device.TERMINAL_STATUSES)[:2])
    return candidates[0] if len(candidates) == 1 else None


def _aware(value: datetime | None) -> datetime | None:
    if value is None or timezone.is_aware(value):
        return value
    return timezone.make_aware(value, timezone.get_current_timezone())


def _result_for(drive: nwipe.DriveResult) -> str:
    if drive.verify_only:
        return DriveWipe.Result.CHECK_ONLY
    result = _RESULTS[drive.result]
    if result == DriveWipe.Result.PASSED and drive.verification == "none":
        return DriveWipe.Result.UNVERIFIED
    return result


# --- Hardware reports -------------------------------------------------------------


def measurements_from_agent(hardware: dict) -> grading.Measurements:
    batteries = [b for b in hardware.get("batteries") or [] if isinstance(b, dict)]
    healths = [float(b["health_pct"]) for b in batteries if b.get("health_pct") not in (None, "")]
    disks = [d for d in hardware.get("disks") or [] if isinstance(d, dict)]
    smart = [str(d.get("smart", "")).upper() for d in disks if d.get("smart")]
    smart_ok = None
    if smart:
        smart_ok = all(s == "PASSED" for s in smart)
    ram = hardware.get("ram_mb")
    return grading.Measurements(
        ram_mb=int(ram) if str(ram or "").isdigit() else None,
        battery_health_pct=min(healths) if healths else None,
        has_battery=bool(batteries),
        smart_ok=smart_ok,
    )


def record_agent_hardware(device: Device, hardware: dict, *, station: str = "") -> HardwareReport | None:
    if not hardware:
        return None
    latest = device.hardware_reports.filter(source=HardwareReport.Source.AGENT).first()
    if latest and latest.raw == hardware:
        return latest
    m = measurements_from_agent(hardware)
    suggestion = grading.suggest_grade(m)
    batteries = hardware.get("batteries") or []
    cycles = [b.get("cycles") for b in batteries if isinstance(b, dict) and str(b.get("cycles", "")).isdigit()]
    report = HardwareReport.objects.create(
        device=device,
        source=HardwareReport.Source.AGENT,
        cpu=str(hardware.get("cpu", ""))[:200],
        ram_mb=m.ram_mb,
        battery_health_pct=m.battery_health_pct,
        battery_cycles=max(int(c) for c in cycles) if cycles else None,
        storage=hardware.get("disks") or [],
        smart_ok=m.smart_ok,
        suggested_grade=suggestion.grade,
        reasons=suggestion.reasons,
        raw=hardware,
    )
    details = []
    if report.ram_gb:
        details.append(f"{report.ram_gb:g} GB RAM")
    if report.battery_health_pct is not None:
        details.append(f"battery {report.battery_health_pct:.0f}%")
    if report.smart_ok is not None:
        details.append("SMART ok" if report.smart_ok else "SMART failing")
    record_event(
        device,
        Kind.HARDWARE_REPORT,
        "Hardware measured" + (f": {', '.join(details)}" if details else ""),
        station=station,
        data={"report": report.pk, "suggested_grade": suggestion.grade},
    )
    return report


# --- Agent check-in ------------------------------------------------------------------


def agent_checkin(station: Station, *, system_serial: str, hardware: dict | None = None) -> Device | None:
    """Called when a machine boots the Wipetrail ShredOS stick."""
    device = match_device(system_serial)
    if device is None:
        return None
    with transaction.atomic():
        if device.status in (Status.RECEIVED, Status.ERASURE_FAILED):
            device.status = Status.ERASING
            device.save(update_fields=["status", "updated_at"])
            record_event(
                device,
                Kind.ERASURE_STARTED,
                f"Booted the wipe stick at {station.name}",
                station=station.name,
                data={"station": station.name},
            )
        record_agent_hardware(device, hardware or {}, station=station.name)
    return device


# --- Log ingestion -------------------------------------------------------------------


@dataclass
class IngestResult:
    session: WipeSession
    device: Device | None
    created: bool
    log: nwipe.NwipeLog | None = None

    @property
    def matched(self) -> bool:
        return self.device is not None


def ingest_log(
    text: str,
    *,
    source: str,
    station: Station | None = None,
    user=None,
    device: Device | None = None,
    system_serial: str = "",
    system_vendor: str = "",
    system_product: str = "",
    hardware: dict | None = None,
    log_name: str = "",
    agent_version: str = "",
) -> IngestResult:
    """Store an nwipe log, create a record per drive and attach it to a device.

    Uploading the same log twice (an agent retrying after a timeout) returns
    the original session instead of creating duplicates.
    """
    digest = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
    existing = WipeSession.objects.filter(log_sha256=digest, system_serial=system_serial[:100])
    if station is not None:
        existing = existing.filter(station=station)
    if found := existing.first():
        if device is not None and found.device_id is None:
            attach_session(found, device, actor=user)
            found.refresh_from_db()
        elif device is not None and found.device_id != device.pk:
            raise TransitionError(f"This exact log was already uploaded for {found.device}.")
        return IngestResult(found, found.device, created=False)

    log = nwipe.parse(text, tz=timezone.get_current_timezone())
    if not log.drives:
        raise nwipe.NwipeParseError(
            "The log has no drive status table yet. Upload it after nwipe finishes so the results are included."
        )

    with transaction.atomic():
        session = WipeSession.objects.create(
            source=source,
            station=station,
            uploaded_by=user if getattr(user, "is_authenticated", False) else None,
            system_serial=system_serial[:100],
            system_vendor=system_vendor[:100],
            system_product=system_product[:150],
            agent_version=agent_version[:32],
            log_name=log_name[:200],
            log_text=text,
            log_sha256=digest,
            nwipe_version=log.version,
            warnings=log.warnings[:50],
            hardware=hardware or {},
        )
        tool = f"nwipe {log.version}" if log.version else "nwipe"
        for drive in log.drives:
            DriveWipe.objects.create(
                session=session,
                device_path=drive.device,
                drive_model=drive.model[:150],
                drive_serial=drive.serial[:100],
                drive_size=drive.size[:32],
                bus=drive.bus[:16],
                method=drive.method[:100],
                category=DriveWipe.Category.CLEAR,
                tool=tool,
                rounds=drive.rounds,
                verification=drive.verification,
                blanking=drive.blanking,
                result=_result_for(drive),
                status_text=drive.status[:32],
                pass_errors=drive.pass_errors,
                verify_errors=drive.verify_errors,
                sync_errors=drive.sync_errors,
                throughput=drive.throughput[:32],
                duration_seconds=drive.duration_seconds,
                started_at=_aware(drive.started_at),
                finished_at=_aware(drive.finished_at) or session.received_at,
            )
        target = device or match_device(system_serial)
        if target is not None:
            attach_session(session, target, actor=user)
    return IngestResult(session, target, created=True, log=log)


def _wipe_summary(wipe: DriveWipe) -> str:
    drive = wipe.drive_serial or wipe.drive_model or wipe.device_path or "storage"
    if wipe.result == DriveWipe.Result.PASSED:
        return f"Drive {drive} erased with {wipe.method}, verified ({wipe.verification})"
    if wipe.result == DriveWipe.Result.UNVERIFIED:
        return f"Drive {drive} erased with {wipe.method} without a verification pass"
    if wipe.result == DriveWipe.Result.CHECK_ONLY:
        return f"Drive {drive} checked with {wipe.method} (no overwrite)"
    return f"Erasure of drive {drive} {wipe.get_result_display().lower()} ({wipe.status_text or wipe.method})"


def attach_session(session: WipeSession, device: Device, *, actor=None) -> None:
    """Link an uploaded session (and its drive records) to a device."""
    if session.device_id and session.device_id != device.pk:
        raise TransitionError("This wipe session already belongs to another device.")
    if device.is_terminal:
        raise TransitionError(f"{device} was already {device.get_status_display().lower()}.")
    station = session.station_name
    with transaction.atomic():
        session.device = device
        session.matched_at = timezone.now()
        session.dismissed_at = None
        session.save(update_fields=["device", "matched_at", "dismissed_at"])
        if session.hardware:
            record_agent_hardware(device, session.hardware, station=station)
        known = {(w.drive_key, w.finished_at, w.method) for w in device.drive_wipes.exclude(session=session)}
        for wipe in session.drive_wipes.order_by("finished_at", "device_path"):
            if (wipe.drive_key, wipe.finished_at, wipe.method) in known:
                # The same run arrived again inside a longer log: keep one record.
                wipe.delete()
                continue
            wipe.device = device
            wipe.save(update_fields=["device"])
            record_event(
                device,
                Kind.ERASURE_PASSED if wipe.counts_as_sanitized else Kind.ERASURE_FAILED,
                _wipe_summary(wipe),
                actor=actor,
                station=station,
                occurred_at=wipe.finished_at,
                data={
                    "drive_serial": wipe.drive_serial,
                    "drive_model": wipe.drive_model,
                    "method": wipe.method,
                    "verification": wipe.verification,
                    "result": wipe.result,
                    "tool": wipe.tool,
                    "session": session.pk,
                    "log_sha256": session.log_sha256,
                },
            )
        recompute_sanitization(device, actor=actor, station=station)


def dismiss_session(session: WipeSession) -> None:
    session.dismissed_at = timezone.now()
    session.save(update_fields=["dismissed_at"])


# --- Technician attestations --------------------------------------------------------------


def record_manual_sanitization(
    device: Device,
    *,
    method_key: str,
    actor,
    drive_serial: str = "",
    drive_model: str = "",
    witness: str = "",
    note: str = "",
) -> DriveWipe:
    if method_key not in MANUAL_METHODS:
        raise TransitionError("Unknown sanitization method.")
    if device.is_terminal:
        raise TransitionError(f"{device} was already {device.get_status_display().lower()}.")
    label, category = MANUAL_METHODS[method_key]
    with transaction.atomic():
        wipe = DriveWipe.objects.create(
            device=device,
            drive_serial=normalize_serial(drive_serial),
            drive_model=drive_model,
            method=label,
            category=category,
            tool="Technician attestation",
            result=DriveWipe.Result.PASSED,
            finished_at=timezone.now(),
            recorded_by=actor,
            witness=witness,
            note=note[:300],
        )
        drive = wipe.drive_serial or wipe.drive_model or "storage"
        record_event(
            device,
            Kind.STORAGE_DESTROYED if category == DriveWipe.Category.DESTROY else Kind.ERASURE_PASSED,
            f"Drive {drive}: {label}" + (f", witnessed by {witness}" if witness else ""),
            actor=actor,
            data={"drive_serial": wipe.drive_serial, "method": label, "category": category, "witness": witness},
        )
        recompute_sanitization(device, actor=actor)
    return wipe


def record_no_storage(device: Device, *, actor, note: str = "") -> DriveWipe:
    if device.is_terminal:
        raise TransitionError(f"{device} was already {device.get_status_display().lower()}.")
    if device.drive_wipes.filter(category=DriveWipe.Category.NOT_APPLICABLE).exists():
        raise TransitionError("It is already recorded that this device arrived without storage.")
    if device.drive_wipes.exists():
        raise TransitionError("Storage has already been recorded for this device.")
    with transaction.atomic():
        wipe = DriveWipe.objects.create(
            device=device,
            method="No storage present",
            category=DriveWipe.Category.NOT_APPLICABLE,
            tool="Technician attestation",
            result=DriveWipe.Result.PASSED,
            finished_at=timezone.now(),
            recorded_by=actor,
            note=note[:300],
        )
        record_event(
            device,
            Kind.NO_STORAGE,
            "Arrived without any storage installed",
            actor=actor,
            data={"note": note},
        )
        recompute_sanitization(device, actor=actor)
    return wipe


# --- Sanitization state -----------------------------------------------------------------


@dataclass(frozen=True)
class DriveState:
    key: str
    latest: DriveWipe
    sanitized_by: DriveWipe | None

    @property
    def sanitized(self) -> bool:
        return self.sanitized_by is not None


def drive_states(device: Device) -> list[DriveState]:
    """Every physical drive seen on the device, with the record that sanitized it."""
    latest: dict[str, DriveWipe] = {}
    sanitized: dict[str, DriveWipe] = {}
    for wipe in device.drive_wipes.order_by("finished_at", "pk"):
        latest[wipe.drive_key] = wipe
        if wipe.counts_as_sanitized:
            sanitized[wipe.drive_key] = wipe
    return [DriveState(key, wipe, sanitized.get(key)) for key, wipe in latest.items()]


def recompute_sanitization(device: Device, *, actor=None, station: str = "") -> bool:
    device.refresh_from_db()
    states = drive_states(device)
    drives = [s for s in states if s.key != "none"]
    # With no drives recorded, only a "no storage present" attestation sanitizes.
    sanitized = all(s.sanitized for s in drives) if drives else any(s.key == "none" for s in states)

    if sanitized and device.sanitized_at is None:
        device.sanitized_at = timezone.now()
        if device.status in (Status.RECEIVED, Status.ERASING, Status.ERASURE_FAILED):
            device.status = Status.ERASED
        device.save(update_fields=["sanitized_at", "status", "updated_at"])
        count = len(drives)
        record_event(
            device,
            Kind.SANITIZED,
            f"All storage sanitized ({count} drive{'s' if count != 1 else ''})" if count else "No storage to sanitize",
            actor=actor,
            station=station,
            data={"drives": [s.sanitized_by.drive_serial or s.key for s in drives if s.sanitized_by]},
        )
    elif not sanitized and drives:
        pending = [s.key for s in drives if not s.sanitized]
        if device.sanitized_at is not None and not device.is_terminal:
            # Storage that was never erased turned up after the device was cleared.
            device.sanitized_at = None
            device.status = Status.ERASURE_FAILED
            device.save(update_fields=["sanitized_at", "status", "updated_at"])
            record_event(
                device,
                Kind.ERASURE_FAILED,
                "Unerased storage found after sanitization: " + ", ".join(pending),
                actor=actor,
                station=station,
                data={"pending": pending},
            )
        elif device.status in (Status.RECEIVED, Status.ERASING):
            device.status = Status.ERASURE_FAILED
            device.save(update_fields=["status", "updated_at"])
    return sanitized
