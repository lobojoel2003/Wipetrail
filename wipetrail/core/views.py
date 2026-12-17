from __future__ import annotations

import csv
import dataclasses
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from wipetrail.buildinfo import get_build_info
from wipetrail.erasure.models import WipeSession
from wipetrail.erasure.services import drive_states

from . import forms, grading, services
from .models import Batch, CustodyEvent, Device, Donor, HardwareReport, Town, normalize_serial, verify_chain

coordinator_required = permission_required("core.coordinate", raise_exception=True)


# --- Health and version -------------------------------------------------------------


@require_GET
def healthz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        database = "ok"
    except Exception:  # noqa: BLE001 - report, never raise, from a health check
        database = "unavailable"
    status = 200 if database == "ok" else 503
    return JsonResponse({"status": "ok" if status == 200 else "degraded", "database": database}, status=status)


@require_GET
def version(request):
    return JsonResponse(get_build_info().as_dict())


# --- Dashboard and search -----------------------------------------------------------


@login_required
def dashboard(request):
    counts = dict.fromkeys(Device.Status.values, 0)
    for row in Device.objects.values("status").annotate(n=Count("id")):
        counts[row["status"]] = row["n"]
    pipeline = [{"status": s, "label": label, "count": counts[s]} for s, label in Device.Status.choices]
    total = sum(counts.values())
    context = {
        "pipeline": pipeline,
        "total_devices": total,
        "families": counts[Device.Status.HANDED_OFF],
        "sanitized": Device.objects.filter(sanitized_at__isnull=False).count(),
        "open_batches": Batch.objects.exclude(status=Batch.Status.CERTIFIED).select_related("donor")[:8],
        "inbox_count": WipeSession.objects.filter(device__isnull=True, dismissed_at__isnull=True).count(),
        "events": CustodyEvent.objects.select_related("device", "device__batch").order_by("-occurred_at", "-pk")[:12],
        "towns": Town.objects.filter(handoffs__isnull=False).distinct().count(),
    }
    return render(request, "core/dashboard.html", context)


@login_required
def search(request):
    query = request.GET.get("q", "").strip()
    if not query:
        return redirect("core:device_list")
    batch = Batch.objects.filter(reference__iexact=query).first()
    if batch:
        return redirect(batch)
    devices = Device.objects.filter(serial_number=normalize_serial(query))
    if devices.count() == 1:
        return redirect(devices.first())
    return redirect(f"{reverse('core:device_list')}?{urlencode({'q': query})}")


# --- Donors -------------------------------------------------------------------------


@login_required
def donor_list(request):
    donors = Donor.objects.annotate(
        batch_count=Count("batches", distinct=True),
        device_count=Count("batches__devices", distinct=True),
    ).order_by("name")
    return render(request, "core/donor_list.html", {"donors": donors})


@login_required
@coordinator_required
def donor_create(request):
    form = forms.DonorForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        donor = form.save()
        messages.success(request, f"Added donor {donor}.")
        return redirect(donor)
    return render(request, "core/form.html", {"form": form, "title": "New donor", "back": reverse("core:donor_list")})


@login_required
def donor_detail(request, pk: int):
    donor = get_object_or_404(Donor, pk=pk)
    batches = donor.batches.annotate(device_count=Count("devices")).order_by("-pickup_date", "-created_at")
    devices = Device.objects.filter(batch__donor=donor)
    stats = {
        "devices": devices.count(),
        "sanitized": devices.filter(sanitized_at__isnull=False).count(),
        "handed_off": devices.filter(status=Device.Status.HANDED_OFF).count(),
        "towns": Town.objects.filter(handoffs__device__batch__donor=donor).distinct().count(),
    }
    return render(request, "core/donor_detail.html", {"donor": donor, "batches": batches, "stats": stats})


@login_required
@coordinator_required
def donor_edit(request, pk: int):
    donor = get_object_or_404(Donor, pk=pk)
    form = forms.DonorForm(request.POST or None, instance=donor)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Donor updated.")
        return redirect(donor)
    return render(request, "core/form.html", {"form": form, "title": f"Edit {donor}", "back": donor.get_absolute_url()})


# --- Batches ------------------------------------------------------------------------


@login_required
def batch_list(request):
    status = request.GET.get("status", "")
    batches = (
        Batch.objects.select_related("donor")
        .annotate(
            device_count=Count("devices", distinct=True),
            sanitized_count=Count("devices", filter=Q(devices__sanitized_at__isnull=False), distinct=True),
        )
        .order_by("-pickup_date", "-created_at")
    )
    if status in Batch.Status.values:
        batches = batches.filter(status=status)
    page = Paginator(batches, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "core/batch_list.html",
        {"page": page, "status": status, "statuses": Batch.Status.choices},
    )


@login_required
def batch_create(request):
    initial = {}
    if donor_id := request.GET.get("donor"):
        initial["donor"] = donor_id
    form = forms.BatchForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        donor = data.pop("donor")
        batch = services.create_batch(donor=donor, actor=request.user, **data)
        messages.success(request, f"Created {batch.reference}. Scan devices to add them.")
        return redirect(batch)
    return render(
        request, "core/form.html", {"form": form, "title": "New pickup batch", "back": reverse("core:batch_list")}
    )


@login_required
def batch_detail(request, reference: str):
    batch = get_object_or_404(Batch.objects.select_related("donor", "received_by"), reference=reference)
    devices = batch.devices.select_related("handoff__town").order_by("created_at")
    status = request.GET.get("status", "")
    if status in Device.Status.values:
        devices = devices.filter(status=status)
    from wipetrail.certificates.services import certificate_blockers

    progress = batch.progress()
    segments = [
        {"status": value, "label": label, "count": progress.counts[value], "pct": progress.pct(progress.counts[value])}
        for value, label in Device.Status.choices
        if progress.counts[value]
    ]
    context = {
        "batch": batch,
        "devices": devices,
        "progress": progress,
        "segments": segments,
        "add_form": forms.AddDeviceForm(),
        "certificates": batch.certificates.order_by("-issued_at"),
        "blockers": certificate_blockers(batch),
        "status": status,
        "statuses": Device.Status.choices,
    }
    return render(request, "core/batch_detail.html", context)


@login_required
def batch_edit(request, reference: str):
    batch = get_object_or_404(Batch, reference=reference)
    form = forms.BatchForm(request.POST or None, instance=batch)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Batch updated.")
        return redirect(batch)
    return render(
        request, "core/form.html", {"form": form, "title": f"Edit {batch.reference}", "back": batch.get_absolute_url()}
    )


@login_required
@require_POST
def batch_add_device(request, reference: str):
    batch = get_object_or_404(Batch, reference=reference)
    form = forms.AddDeviceForm(request.POST)
    if form.is_valid():
        try:
            device, result = services.add_device(batch, actor=request.user, **form.cleaned_data)
        except services.TransitionError as exc:
            messages.error(request, str(exc))
        else:
            if result == services.IntakeResult.DUPLICATE:
                messages.info(request, f"{device} is already in this batch.")
            else:
                messages.success(request, f"Added {device}.")
    else:
        messages.error(request, "Enter a serial number.")
    return redirect(batch)


@login_required
@require_POST
def batch_close(request, reference: str):
    batch = get_object_or_404(Batch, reference=reference)
    try:
        services.close_intake(batch, actor=request.user)
        messages.success(request, f"Intake closed for {batch.reference}: {batch.devices.count()} devices.")
    except services.TransitionError as exc:
        messages.error(request, str(exc))
    return redirect(batch)


@login_required
@require_POST
def batch_reopen(request, reference: str):
    batch = get_object_or_404(Batch, reference=reference)
    try:
        services.reopen_intake(batch, actor=request.user)
        messages.success(request, f"Intake reopened for {batch.reference}.")
    except services.TransitionError as exc:
        messages.error(request, str(exc))
    return redirect(batch)


@login_required
def batch_export(request, reference: str):
    batch = get_object_or_404(Batch, reference=reference)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{batch.reference}-devices.csv"'
    writer = csv.writer(response)
    writer.writerow(["serial", "asset_tag", "kind", "make", "model", "status", "grade", "sanitized_at", "town"])
    for device in batch.devices.select_related("handoff__town"):
        handoff = getattr(device, "handoff", None) if device.status == Device.Status.HANDED_OFF else None
        writer.writerow(
            [
                device.serial_number,
                device.asset_tag,
                device.kind,
                device.make,
                device.model,
                device.status,
                device.grade,
                device.sanitized_at.isoformat() if device.sanitized_at else "",
                handoff.town.label if handoff else "",
            ]
        )
    return response


@login_required
def batch_labels(request, reference: str):
    from .labels import render_labels

    batch = get_object_or_404(Batch, reference=reference)
    devices = list(batch.devices.order_by("created_at"))
    pdf = render_labels(devices, request.build_absolute_uri("/"))
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{batch.reference}-labels.pdf"'
    return response


# --- Devices ------------------------------------------------------------------------


@login_required
def device_list(request):
    devices = Device.objects.select_related("batch", "batch__donor").order_by("-updated_at")
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if query:
        serial = normalize_serial(query)
        devices = devices.filter(
            Q(serial_number__icontains=serial)
            | Q(asset_tag__icontains=query)
            | Q(model__icontains=query)
            | Q(make__icontains=query)
        )
    if status in Device.Status.values:
        devices = devices.filter(status=status)
    page = Paginator(devices, 50).get_page(request.GET.get("page"))
    return render(
        request,
        "core/device_list.html",
        {"page": page, "query": query, "status": status, "statuses": Device.Status.choices},
    )


def _device(pk: int) -> Device:
    return get_object_or_404(Device.objects.select_related("batch", "batch__donor"), pk=pk)


@login_required
def device_detail(request, pk: int):
    device = _device(pk)
    events = list(device.events.select_related("actor").order_by("seq"))
    chain = verify_chain(device)
    handoff = getattr(device, "handoff", None) if device.status == Device.Status.HANDED_OFF else None
    latest_report = device.hardware_reports.first()
    from wipetrail.erasure.forms import ManualSanitizationForm, UploadLogForm

    context = {
        "device": device,
        "events": events,
        "chain": chain,
        "drives": drive_states(device),
        "sessions": device.wipe_sessions.select_related("station").order_by("-received_at"),
        "reports": device.hardware_reports.all()[:5],
        "latest_report": latest_report,
        "handoff": handoff,
        "note_form": forms.NoteForm(),
        "upload_form": UploadLogForm(),
        "manual_form": ManualSanitizationForm(),
        "recycle_form": forms.RecycleForm(),
    }
    return render(request, "core/device_detail.html", context)


@login_required
def device_edit(request, pk: int):
    device = _device(pk)
    form = forms.DeviceForm(request.POST or None, instance=device)
    if request.method == "POST" and form.is_valid():
        changes = {f: form.cleaned_data[f] for f in form.changed_data}
        device.refresh_from_db()
        services.update_device_details(device, actor=request.user, **changes)
        messages.success(request, "Device updated.")
        return redirect(device)
    return render(
        request, "core/form.html", {"form": form, "title": f"Edit {device}", "back": device.get_absolute_url()}
    )


@login_required
@require_POST
def device_note(request, pk: int):
    device = _device(pk)
    form = forms.NoteForm(request.POST)
    if form.is_valid():
        try:
            services.add_note(device, form.cleaned_data["text"], actor=request.user)
            messages.success(request, "Note added to the custody log.")
        except services.TransitionError as exc:
            messages.error(request, str(exc))
    return redirect(device)


@login_required
def device_test(request, pk: int):
    device = _device(pk)
    agent_report = device.hardware_reports.filter(source=HardwareReport.Source.AGENT).first()
    initial = {}
    if agent_report:
        initial = {
            "ram_mb": agent_report.ram_mb,
            "battery_health_pct": agent_report.battery_health_pct,
            "has_battery": agent_report.battery_health_pct is not None or bool(agent_report.raw.get("batteries")),
        }
    form = forms.HardwareTestForm(request.POST or None, initial=initial)
    suggestion = None
    if request.method == "POST" and form.is_valid():
        measurements = form.measurements()
        if agent_report is not None and agent_report.smart_ok is not None:
            measurements = dataclasses.replace(measurements, smart_ok=agent_report.smart_ok)
        suggestion = grading.suggest_grade(measurements)
        grade = form.cleaned_data["grade"] or ("" if suggestion.is_fail else suggestion.grade)
        report = HardwareReport.objects.create(
            device=device,
            source=HardwareReport.Source.TECHNICIAN,
            created_by=request.user,
            cpu=agent_report.cpu if agent_report else "",
            ram_mb=measurements.ram_mb,
            battery_health_pct=measurements.battery_health_pct if measurements.has_battery else None,
            battery_cycles=agent_report.battery_cycles if agent_report else None,
            storage=agent_report.storage if agent_report else [],
            smart_ok=measurements.smart_ok,
            checks=form.checks(),
            cosmetic=measurements.cosmetic,
            suggested_grade=suggestion.grade,
            reasons=suggestion.reasons,
            raw={"notes": form.cleaned_data.get("notes", "")},
        )
        if not grade:
            services.record_event(
                device,
                CustodyEvent.Kind.HARDWARE_REPORT,
                "Failed the hardware test: " + "; ".join(suggestion.reasons),
                actor=request.user,
                data={"report": report.pk, "suggested_grade": suggestion.grade},
            )
            messages.warning(request, "The device failed testing. Repair it and test again, or recycle it.")
            return redirect(device)
        try:
            services.grade_device(device, report, grade, actor=request.user)
        except services.TransitionError as exc:
            messages.error(request, str(exc))
            return redirect(device)
        messages.success(request, f"Graded {grade}.")
        return redirect(device)
    return render(
        request,
        "core/device_test.html",
        {"device": device, "form": form, "agent_report": agent_report, "suggestion": suggestion},
    )


@login_required
def device_handoff(request, pk: int):
    device = _device(pk)
    form = forms.HandoffForm(
        request.POST or None, initial={"handed_off_at": timezone.localtime().strftime("%Y-%m-%dT%H:%M")}
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.hand_off(
                device,
                town=data["town_obj"],
                actor=request.user,
                partner=data["partner"],
                recipient_reference=data["recipient_reference"],
                handed_off_at=data["handed_off_at"],
                notes=data["notes"],
            )
        except services.TransitionError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{device} handed off in {data['town_obj']}.")
            return redirect(device)
    towns = Town.objects.order_by("name")
    return render(request, "core/device_handoff.html", {"device": device, "form": form, "towns": towns})


@login_required
@require_POST
def device_recycle(request, pk: int):
    device = _device(pk)
    form = forms.RecycleForm(request.POST)
    if form.is_valid():
        try:
            services.recycle(device, actor=request.user, **form.cleaned_data)
            messages.success(request, f"{device} marked as recycled.")
        except services.TransitionError as exc:
            messages.error(request, str(exc))
    return redirect(device)


@login_required
def device_custody_json(request, pk: int):
    device = _device(pk)
    chain = verify_chain(device)
    events = [
        {
            "seq": e.seq,
            "kind": e.kind,
            "occurred_at": e.occurred_at.isoformat(),
            "actor": e.actor_name,
            "station": e.station_name,
            "summary": e.summary,
            "data": e.data,
            "prev_hash": e.prev_hash,
            "hash": e.hash,
        }
        for e in device.events.order_by("seq")
    ]
    return JsonResponse(
        {
            "device": device.serial_number,
            "batch": device.batch.reference,
            "chain": {"intact": chain.ok, "length": chain.length, "head": chain.head, "problem": chain.problem},
            "events": events,
        },
        json_dumps_params={"indent": 2},
    )


@login_required
def device_label(request, pk: int):
    from .labels import render_labels

    device = _device(pk)
    pdf = render_labels([device], request.build_absolute_uri("/"))
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{device.serial_number}-label.pdf"'
    return response


# --- Towns --------------------------------------------------------------------------


@login_required
def town_list(request):
    towns = Town.objects.annotate(devices=Count("handoffs")).order_by("-devices", "name")
    form = forms.TownForm(request.POST or None, initial={"country": "US"})
    if request.method == "POST":
        if not request.user.has_perm("core.coordinate"):
            messages.error(request, "Only coordinators can add towns here. Add new towns while recording a handoff.")
        elif form.is_valid():
            town = form.save()
            messages.success(request, f"Added {town}.")
            return redirect("core:town_list")
    return render(request, "core/town_list.html", {"towns": towns, "form": form})
