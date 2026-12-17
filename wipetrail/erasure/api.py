"""HTTP API for the Wipetrail agent running on the ShredOS stick.

Agents authenticate with a station token (``Authorization: Bearer wts_...``).
Both endpoints accept JSON; ``reports`` also accepts a raw ``text/plain``
nwipe log with metadata in the query string, so that even a one-line
``curl --data-binary @nwipe.log`` works.
"""

from __future__ import annotations

import json
from functools import wraps

from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from wipetrail.buildinfo import get_build_info
from wipetrail.core.models import Device
from wipetrail.core.services import TransitionError

from . import nwipe, services
from .models import Station, WipeSession

API_VERSION = 1


class BadPayloadError(ValueError):
    pass


def client_ip(request) -> str | None:
    return request.META.get("REMOTE_ADDR") or None


def _token(request) -> str:
    auth = request.headers.get("Authorization", "")
    if auth[:7].lower() == "bearer ":
        return auth[7:].strip()
    return request.headers.get("X-Wipetrail-Token", "").strip()


def station_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        station = Station.authenticate(_token(request))
        if station is None:
            response = JsonResponse(
                {"error": "invalid_token", "detail": "Send a valid station token as 'Authorization: Bearer wts_...'."},
                status=401,
            )
            response["WWW-Authenticate"] = 'Bearer realm="wipetrail"'
            return response
        Station.objects.filter(pk=station.pk).update(last_seen_at=timezone.now(), last_ip=client_ip(request))
        request.station = station
        return view(request, *args, **kwargs)

    return wrapper


def _payload(request) -> dict:
    ctype = request.content_type or ""
    if ctype == "application/json":
        try:
            data = json.loads(request.body or b"{}")
        except ValueError as exc:
            raise BadPayloadError(f"Body is not valid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise BadPayloadError("JSON body must be an object.")
        return data
    if ctype in ("text/plain", "application/octet-stream"):
        data = request.GET.dict()
        data["log"] = request.body.decode("utf-8", "replace")
        return data
    if ctype in ("multipart/form-data", "application/x-www-form-urlencoded"):
        data = request.POST.dict()
        if upload := request.FILES.get("log"):
            data["log"] = upload.read().decode("utf-8", "replace")
            data.setdefault("log_name", upload.name)
        if isinstance(data.get("hardware"), str):
            try:
                data["hardware"] = json.loads(data["hardware"])
            except ValueError as exc:
                raise BadPayloadError("'hardware' is not valid JSON.") from exc
        return data
    raise BadPayloadError(f"Unsupported content type '{ctype}'. Send application/json or text/plain.")


def _text(data: dict, key: str) -> str:
    value = data.get(key, "")
    return value.strip() if isinstance(value, str) else str(value)


def _hardware(data: dict) -> dict:
    value = data.get("hardware") or {}
    return value if isinstance(value, dict) else {}


def device_json(request, device: Device | None) -> dict | None:
    if device is None:
        return None
    return {
        "id": device.pk,
        "serial": device.serial_number,
        "batch": device.batch.reference,
        "donor": device.batch.donor.name,
        "make": device.make,
        "model": device.model,
        "status": device.status,
        "status_label": device.get_status_display(),
        "sanitized": device.is_sanitized,
        "grade": device.grade,
        "url": request.build_absolute_uri(device.get_absolute_url()),
    }


@csrf_exempt
@require_POST
@station_required
def hello(request):
    """Check-in when a machine boots the wipe stick: marks it as being erased
    and stores the hardware facts used for grading."""
    try:
        data = _payload(request)
    except BadPayloadError as exc:
        return JsonResponse({"error": "bad_request", "detail": str(exc)}, status=400)
    serial = _text(data, "system_serial")
    device = services.agent_checkin(request.station, system_serial=serial, hardware=_hardware(data))
    if device and device.is_sanitized:
        message = (
            f"{device.serial_number} ({device.batch.reference}) is already sanitized. "
            "Wiping it again is harmless; the new log is added to its record."
        )
    elif device:
        message = f"{device.serial_number} is in {device.batch.reference} ({device.batch.donor.name}). Ready to wipe."
    elif services.is_placeholder_serial(serial):
        message = "This machine reports no usable serial number. Upload the log and attach it from the inbox."
    else:
        message = f"No open device has serial {serial}. Scan it into a batch, or attach the log from the inbox later."
    return JsonResponse(
        {
            "ok": True,
            "api_version": API_VERSION,
            "server_version": get_build_info().version,
            "server_time": timezone.now().isoformat(),
            "station": request.station.name,
            "matched": device is not None,
            "device": device_json(request, device),
            "message": message,
        }
    )


@csrf_exempt
@require_POST
@station_required
def reports(request):
    """Receive a finished nwipe log."""
    try:
        data = _payload(request)
    except BadPayloadError as exc:
        return JsonResponse({"error": "bad_request", "detail": str(exc)}, status=400)
    log_text = data.get("log")
    if not isinstance(log_text, str) or not log_text.strip():
        return JsonResponse({"error": "bad_request", "detail": "Include the nwipe log as 'log'."}, status=400)
    try:
        result = services.ingest_log(
            log_text,
            source=WipeSession.Source.AGENT,
            station=request.station,
            system_serial=_text(data, "system_serial"),
            system_vendor=_text(data, "system_vendor"),
            system_product=_text(data, "system_product"),
            hardware=_hardware(data),
            log_name=_text(data, "log_name"),
            agent_version=_text(data, "agent_version"),
        )
    except nwipe.NwipeParseError as exc:
        return JsonResponse({"error": "unparseable_log", "detail": str(exc)}, status=422)
    except TransitionError as exc:
        return JsonResponse({"error": "conflict", "detail": str(exc)}, status=409)

    session = result.session
    device = result.device
    if device is not None:
        device.refresh_from_db()
    wipes = list(session.drive_wipes.all().order_by("device_path"))
    passed = sum(1 for w in wipes if w.counts_as_sanitized)
    if device is None:
        message = (
            f"Log saved ({len(wipes)} drive{'s' if len(wipes) != 1 else ''}), but no open device matches serial "
            f"'{session.system_serial or 'unknown'}'. Attach it from the erasure inbox."
        )
    elif device.is_sanitized:
        message = f"{device.serial_number}: {passed} of {len(wipes)} drive(s) erased and verified. Data sanitized."
    else:
        message = (
            f"{device.serial_number}: {passed} of {len(wipes)} drive(s) erased and verified. "
            "Not sanitized yet: check the device page."
        )
    return JsonResponse(
        {
            "ok": True,
            "created": result.created,
            "session": session.pk,
            "session_url": request.build_absolute_uri(reverse("erasure:session_detail", args=[session.pk])),
            "matched": device is not None,
            "device": device_json(request, device),
            "drives": [
                {
                    "device_path": w.device_path,
                    "serial": w.drive_serial,
                    "model": w.drive_model,
                    "method": w.method,
                    "verification": w.verification,
                    "result": w.result,
                    "sanitized": w.counts_as_sanitized,
                }
                for w in wipes
            ],
            "message": message,
        },
        status=201 if result.created else 200,
    )
