from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from wipetrail.core.models import Device
from wipetrail.core.services import TransitionError

from . import nwipe, services
from .forms import AttachSessionForm, ManualSanitizationForm, StationForm, UploadLogForm
from .models import Station, WipeSession

coordinator_required = permission_required("core.coordinate", raise_exception=True)


@login_required
def inbox(request):
    sessions = (
        WipeSession.objects.filter(device__isnull=True, dismissed_at__isnull=True)
        .select_related("station")
        .prefetch_related("drive_wipes")
    )
    recent = WipeSession.objects.filter(device__isnull=False).select_related("station", "device")[:15]
    return render(request, "erasure/inbox.html", {"sessions": sessions, "recent": recent})


@login_required
def session_detail(request, pk: int):
    session = get_object_or_404(WipeSession.objects.select_related("station", "device", "device__batch"), pk=pk)
    form = AttachSessionForm(request.POST or None, initial={"serial": session.system_serial})
    if request.method == "POST" and form.is_valid():
        try:
            services.attach_session(session, form.device, actor=request.user)
        except TransitionError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Attached the wipe log to {form.device}.")
            return redirect(form.device)
    return render(
        request,
        "erasure/session_detail.html",
        {"session": session, "wipes": session.drive_wipes.order_by("device_path"), "form": form},
    )


@login_required
def session_log(request, pk: int):
    session = get_object_or_404(WipeSession, pk=pk)
    response = HttpResponse(session.log_text, content_type="text/plain; charset=utf-8")
    name = session.log_name or f"nwipe-session-{session.pk}.log"
    response["Content-Disposition"] = f'attachment; filename="{name.replace(chr(34), "")}"'
    return response


@login_required
@require_POST
def session_dismiss(request, pk: int):
    session = get_object_or_404(WipeSession, pk=pk, device__isnull=True)
    services.dismiss_session(session)
    messages.info(request, "Dismissed the wipe log. It stays on record.")
    return redirect("erasure:inbox")


@login_required
@require_POST
def device_upload_log(request, pk: int):
    device = get_object_or_404(Device, pk=pk)
    form = UploadLogForm(request.POST, request.FILES)
    if not form.is_valid():
        for error in form.non_field_errors():
            messages.error(request, error)
        return redirect(device)
    try:
        result = services.ingest_log(
            form.cleaned_data["text"],
            source=WipeSession.Source.UPLOAD,
            user=request.user,
            device=device,
            log_name=form.cleaned_data["name"],
        )
    except (nwipe.NwipeParseError, TransitionError) as exc:
        messages.error(request, str(exc))
        return redirect(device)
    wipes = result.session.drive_wipes.filter(device=device)
    passed = sum(1 for w in wipes if w.counts_as_sanitized)
    if result.created:
        messages.success(request, f"Read the log: {passed} of {wipes.count()} drive(s) erased and verified.")
    else:
        messages.info(request, "That log was already on record.")
    return redirect(device)


@login_required
@require_POST
def device_manual_sanitization(request, pk: int):
    device = get_object_or_404(Device, pk=pk)
    form = ManualSanitizationForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        try:
            services.record_manual_sanitization(
                device,
                method_key=data["method"],
                actor=request.user,
                drive_serial=data["drive_serial"],
                drive_model=data["drive_model"],
                witness=data["witness"],
                note=data["note"],
            )
            messages.success(request, "Recorded the sanitization.")
        except TransitionError as exc:
            messages.error(request, str(exc))
    else:
        for error in form.non_field_errors():
            messages.error(request, error)
    return redirect(device)


@login_required
@require_POST
def device_no_storage(request, pk: int):
    device = get_object_or_404(Device, pk=pk)
    try:
        services.record_no_storage(device, actor=request.user, note=request.POST.get("note", ""))
        messages.success(request, "Recorded that the device arrived without storage.")
    except TransitionError as exc:
        messages.error(request, str(exc))
    return redirect(device)


@login_required
@coordinator_required
def station_list(request):
    form = StationForm(request.POST or None)
    new_token = None
    if request.method == "POST" and form.is_valid():
        name = form.cleaned_data["name"].strip()
        if Station.objects.filter(name__iexact=name).exists():
            form.add_error("name", "A station with that name exists.")
        else:
            station, new_token = Station.create_with_token(name)
            messages.success(request, f"Created station {station}. Copy the token now: it is shown only once.")
            form = StationForm()
    return render(
        request,
        "erasure/station_list.html",
        {"stations": Station.objects.all(), "form": form, "new_token": new_token},
    )


@login_required
@coordinator_required
@require_POST
def station_rotate(request, pk: int):
    station = get_object_or_404(Station, pk=pk)
    token = station.set_new_token()
    station.is_active = True
    station.save()
    messages.success(request, f"New token for {station}. The old one stopped working.")
    return render(
        request,
        "erasure/station_list.html",
        {"stations": Station.objects.all(), "form": StationForm(), "new_token": token, "token_station": station},
    )


@login_required
@coordinator_required
@require_POST
def station_toggle(request, pk: int):
    station = get_object_or_404(Station, pk=pk)
    station.is_active = not station.is_active
    station.save(update_fields=["is_active"])
    messages.info(request, f"{station} {'enabled' if station.is_active else 'disabled'}.")
    return redirect("erasure:station_list")
