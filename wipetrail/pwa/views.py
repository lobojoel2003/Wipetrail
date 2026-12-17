"""The installable scanner: intake by barcode, lookups and handoff helpers.

The scanner page talks to these JSON endpoints with the user's session and
CSRF token. Scans made while offline are queued on the phone and replayed
when the connection returns.
"""

from __future__ import annotations

import json
import math

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.staticfiles import finders
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from wipetrail.buildinfo import get_build_info
from wipetrail.core import services
from wipetrail.core.models import Batch, Device, Town, normalize_serial
from wipetrail.erasure.api import device_json


@login_required
def scan(request):
    batches = Batch.objects.filter(status=Batch.Status.OPEN).select_related("donor").order_by("-pickup_date")
    selected = request.GET.get("batch", "")
    return render(request, "pwa/scan.html", {"batches": batches, "selected": selected})


def offline(request):
    return render(request, "pwa/offline.html")


@require_GET
def manifest(request):
    data = {
        "name": f"Wipetrail · {settings.WIPETRAIL['ORG_NAME']}",
        "short_name": "Wipetrail",
        "description": "Scan donated devices into Wipetrail.",
        "id": "/scan/",
        "start_url": "/scan/?source=pwa",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#f4f8f8",
        "theme_color": "#0f766e",
        "categories": ["business", "productivity", "utilities"],
        "icons": [
            {"src": static("wipetrail/icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("wipetrail/icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
            {
                "src": static("wipetrail/icons/icon-maskable-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
            {"src": static("wipetrail/img/logo.svg"), "sizes": "any", "type": "image/svg+xml"},
        ],
        "shortcuts": [
            {"name": "Scan intake", "url": "/scan/?mode=intake"},
            {"name": "Look up a device", "url": "/scan/?mode=lookup"},
        ],
    }
    return HttpResponse(json.dumps(data, indent=2), content_type="application/manifest+json")


@require_GET
@never_cache
def service_worker(request):
    path = finders.find("wipetrail/js/sw.js")
    with open(path, encoding="utf-8") as fh:
        body = fh.read()
    build = get_build_info()
    shell = [
        static("wipetrail/css/app.css"),
        static("wipetrail/js/app.js"),
        static("wipetrail/js/scan.js"),
        static("wipetrail/img/logo.svg"),
        static("wipetrail/icons/icon-192.png"),
        reverse("pwa:offline"),
    ]
    body = body.replace(
        "__CACHE_VERSION__", f"{build.version}-{build.build_number or 'dev'}-{build.short_commit or 'local'}"
    )
    body = body.replace("__SHELL__", json.dumps(shell))
    response = HttpResponse(body, content_type="application/javascript; charset=utf-8")
    response["Service-Worker-Allowed"] = "/"
    return response


def _json_body(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@login_required
@require_POST
def api_intake(request):
    data = _json_body(request)
    batch = Batch.objects.filter(reference=str(data.get("batch", "")).strip()).select_related("donor").first()
    if batch is None:
        return JsonResponse({"ok": False, "error": "Pick an open batch first."}, status=404)
    try:
        device, result = services.add_device(
            batch,
            str(data.get("serial", "")),
            actor=request.user,
            make=str(data.get("make", ""))[:100],
            model=str(data.get("model", ""))[:150],
            kind=data.get("kind") if data.get("kind") in Device.Kind.values else Device.Kind.LAPTOP,
        )
    except services.TransitionError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=409)
    elsewhere = (
        Device.objects.filter(serial_number=device.serial_number).exclude(batch=batch).select_related("batch").first()
    )
    return JsonResponse(
        {
            "ok": True,
            "result": result,
            "device": device_json(request, device),
            "batch_count": batch.devices.count(),
            "warning": f"Also seen in {elsewhere.batch.reference}" if elsewhere else "",
        },
        status=201 if result == services.IntakeResult.ADDED else 200,
    )


@login_required
@require_GET
def api_lookup(request):
    serial = normalize_serial(request.GET.get("serial", ""))
    devices = list(
        Device.objects.filter(serial_number=serial).select_related("batch", "batch__donor").order_by("-created_at")[:5]
    )
    return JsonResponse({"serial": serial, "devices": [device_json(request, d) for d in devices]})


@login_required
@require_GET
def api_batch_devices(request, reference: str):
    batch = Batch.objects.filter(reference=reference).first()
    if batch is None:
        return JsonResponse({"error": "not found"}, status=404)
    devices = batch.devices.order_by("-created_at")[:200]
    return JsonResponse(
        {
            "batch": batch.reference,
            "donor": batch.donor.name,
            "open": batch.is_open,
            "count": batch.devices.count(),
            "expected": batch.expected_devices,
            "devices": [
                {"serial": d.serial_number, "status": d.get_status_display(), "url": d.get_absolute_url()}
                for d in devices
            ],
        }
    )


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


@login_required
@require_GET
def api_nearest_town(request):
    try:
        lat, lon = float(request.GET["lat"]), float(request.GET["lon"])
    except (KeyError, ValueError):
        return JsonResponse({"error": "Pass lat and lon."}, status=400)
    # Coarse bounding box first, exact distance second.
    box = 1.0
    candidates = Town.objects.filter(
        latitude__range=(lat - box, lat + box),
        longitude__range=(
            lon - box / max(math.cos(math.radians(lat)), 0.1),
            lon + box / max(math.cos(math.radians(lat)), 0.1),
        ),
    )
    best, best_km = None, None
    for town in candidates:
        km = haversine_km(lat, lon, town.latitude, town.longitude)
        if best_km is None or km < best_km:
            best, best_km = town, km
    limit = settings.WIPETRAIL["NEAREST_TOWN_MAX_KM"]
    if best is None or best_km > limit:
        return JsonResponse({"town": None, "latitude": round(lat, 4), "longitude": round(lon, 4)})
    return JsonResponse(
        {
            "town": {"label": best.label, "name": best.name, "region": best.region, "country": best.country},
            "distance_km": round(best_km, 1),
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
        }
    )
