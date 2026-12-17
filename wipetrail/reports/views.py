from __future__ import annotations

from datetime import date

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils.text import slugify

from wipetrail.core.models import Donor
from wipetrail.geo.maps import render_svg

from .impact import compute_impact
from .pdf import render_impact_pdf


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


@login_required
def impact(request):
    donor = None
    if donor_id := request.GET.get("donor"):
        donor = Donor.objects.filter(pk=donor_id).first()
    start, end = _date(request.GET.get("start")), _date(request.GET.get("end"))
    data = compute_impact(donor, start, end)
    biggest_month = max((m["devices"] for m in data.months), default=0)
    biggest_grade = max(data.grades.values(), default=0)
    return render(
        request,
        "reports/impact.html",
        {
            "impact": data,
            "map_svg": render_svg(data.points, 760, 430, title="Towns that received computers"),
            "donors": Donor.objects.order_by("name"),
            "selected_donor": donor,
            "start": start,
            "end": end,
            "biggest_month": biggest_month or 1,
            "biggest_grade": biggest_grade or 1,
        },
    )


@login_required
def impact_pdf(request):
    donor = None
    if donor_id := request.GET.get("donor"):
        donor = get_object_or_404(Donor, pk=donor_id)
    data = compute_impact(donor, _date(request.GET.get("start")), _date(request.GET.get("end")))
    response = HttpResponse(render_impact_pdf(data), content_type="application/pdf")
    name = slugify(donor.name) if donor else "all-donors"
    response["Content-Disposition"] = f'inline; filename="impact-{name}.pdf"'
    return response


@login_required
def map_svg(request):
    donor = None
    if donor_id := request.GET.get("donor"):
        donor = Donor.objects.filter(pk=donor_id).first()
    data = compute_impact(donor)
    return HttpResponse(render_svg(data.points, 760, 430), content_type="image/svg+xml")
