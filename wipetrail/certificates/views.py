from __future__ import annotations

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from wipetrail.core.models import Batch
from wipetrail.core.services import TransitionError

from . import services
from .models import Certificate
from .signing import SigningKeyError, load_signing_key

coordinator_required = permission_required("core.coordinate", raise_exception=True)


class VerifyUploadForm(forms.Form):
    document = forms.FileField(label="Certificate PDF or JSON manifest")


class SerialCheckForm(forms.Form):
    serial = forms.CharField(max_length=100, label="Serial number")


class RevokeForm(forms.Form):
    reason = forms.CharField(max_length=300)


@login_required
def certificate_list(request):
    certificates = Certificate.objects.select_related("batch", "batch__donor", "issued_by").defer("pdf")
    return render(request, "certificates/list.html", {"certificates": certificates})


@login_required
def certificate_detail(request, number: str):
    certificate = get_object_or_404(
        Certificate.objects.select_related("batch", "batch__donor").defer("pdf"), number=number
    )
    return render(
        request,
        "certificates/detail.html",
        {
            "certificate": certificate,
            "payload": certificate.payload,
            "signature_ok": certificate.signature_ok(),
            "revoke_form": RevokeForm(),
        },
    )


@login_required
def certificate_pdf(request, number: str):
    certificate = get_object_or_404(Certificate, number=number)
    response = HttpResponse(bytes(certificate.pdf), content_type="application/pdf")
    disposition = "attachment" if request.GET.get("download") else "inline"
    response["Content-Disposition"] = f'{disposition}; filename="{certificate.number}.pdf"'
    return response


@login_required
def certificate_json(request, number: str):
    certificate = get_object_or_404(Certificate.objects.defer("pdf"), number=number)
    response = JsonResponse(certificate.manifest(), json_dumps_params={"indent": 2, "ensure_ascii": False})
    response["Content-Disposition"] = f'attachment; filename="{certificate.number}.json"'
    return response


@login_required
@coordinator_required
@require_POST
def issue(request, reference: str):
    batch = get_object_or_404(Batch, reference=reference)
    try:
        certificate = services.issue_certificate(batch, actor=request.user)
    except (TransitionError, SigningKeyError) as exc:
        messages.error(request, str(exc))
        return redirect(batch)
    messages.success(request, f"Issued certificate {certificate.number}.")
    return redirect(certificate)


@login_required
@coordinator_required
@require_POST
def revoke(request, number: str):
    certificate = get_object_or_404(Certificate.objects.defer("pdf"), number=number)
    form = RevokeForm(request.POST)
    if form.is_valid():
        try:
            services.revoke_certificate(certificate, reason=form.cleaned_data["reason"], actor=request.user)
            messages.warning(request, f"Revoked {certificate.number}.")
        except TransitionError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Give a reason for revoking the certificate.")
    return redirect(certificate)


# --- Public verification ---------------------------------------------------------------


def verify(request):
    """Public: anyone holding a certificate can check it here."""
    number = request.GET.get("number", "").strip()
    if number:
        return redirect("certificates:verify_number", number=number.upper())
    form = VerifyUploadForm(request.POST or None, request.FILES or None)
    result = None
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["document"]
        if upload.size > 20 * 1024 * 1024:
            form.add_error("document", "That file is too large to be a Wipetrail certificate.")
        else:
            result = services.verify_document(upload.read())
    return render(request, "certificates/verify.html", {"form": form, "result": result})


def verify_number(request, number: str):
    certificate = (
        Certificate.objects.select_related("batch", "batch__donor", "superseded_by")
        .defer("pdf")
        .filter(number=number)
        .first()
    )
    if certificate is None:
        raise Http404("No certificate with that number.")
    form = SerialCheckForm(request.POST or None)
    serial_result = None
    if request.method == "POST" and form.is_valid():
        serial_result = certificate.covers_serial(form.cleaned_data["serial"])
    payload = certificate.payload
    return render(
        request,
        "certificates/verify_number.html",
        {
            "certificate": certificate,
            "payload": payload,
            "summary": payload["summary"],
            "signature_ok": certificate.signature_ok(),
            "form": form,
            "serial_result": serial_result,
        },
    )


def public_key(request):
    """Public: the current signing key, for offline verification."""
    keys = {}
    for key_id, pem in Certificate.objects.values_list("key_id", "public_key_pem").distinct():
        keys[key_id] = pem
    try:
        current = load_signing_key()
        keys[current.key_id] = current.public_pem
        current_id = current.key_id
    except SigningKeyError:
        current_id = None
    if request.GET.get("format") == "json" or "application/json" in request.headers.get("Accept", ""):
        return JsonResponse({"algorithm": "Ed25519", "current": current_id, "keys": keys})
    lines = [f"# Wipetrail certificate signing keys (Ed25519)\n# current: {current_id or 'none configured'}\n"]
    for key_id, pem in keys.items():
        lines.append(f"\n# key id {key_id}\n{pem}")
    return HttpResponse("".join(lines), content_type="text/plain; charset=utf-8")
