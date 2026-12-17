"""Impact figures: where devices went and what shape they were in."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date

from django.conf import settings
from django.db.models import Count, Q
from django.db.models.functions import TruncMonth

from wipetrail.core.models import Device, Donor, Handoff, Town
from wipetrail.geo.maps import MapPoint


@dataclass
class Impact:
    donor: Donor | None
    start: date | None
    end: date | None
    devices: int
    sanitized: int
    handed_off: int
    recycled: int
    in_progress: int
    drives: int
    towns: list[dict]
    grades: dict[str, int]
    months: list[dict]
    partners: list[dict]

    @property
    def kg_diverted(self) -> float:
        return round((self.handed_off) * settings.WIPETRAIL["AVERAGE_DEVICE_KG"], 1)

    @property
    def points(self) -> list[MapPoint]:
        return [MapPoint(t["label"], t["latitude"], t["longitude"], t["devices"]) for t in self.towns]

    @property
    def reuse_rate(self) -> int:
        done = self.handed_off + self.recycled
        return round(100 * self.handed_off / done) if done else 0


def compute_impact(donor: Donor | None = None, start: date | None = None, end: date | None = None) -> Impact:
    from wipetrail.erasure.models import DriveWipe

    devices = Device.objects.all()
    if donor is not None:
        devices = devices.filter(batch__donor=donor)
    if start:
        devices = devices.filter(batch__pickup_date__gte=start)
    if end:
        devices = devices.filter(batch__pickup_date__lte=end)

    status_counts = dict(devices.values_list("status").annotate(n=Count("id")))
    handoffs = Handoff.objects.filter(device__in=devices)
    town_rows = (
        Town.objects.filter(handoffs__in=handoffs)
        .annotate(devices=Count("handoffs", filter=Q(handoffs__in=handoffs)))
        .order_by("-devices", "name")
    )
    towns = [
        {
            "label": t.label,
            "country": t.country,
            "latitude": t.latitude,
            "longitude": t.longitude,
            "devices": t.devices,
        }
        for t in town_rows
    ]
    grades = OrderedDict((g, 0) for g in Device.Grade.values)
    for grade, n in devices.exclude(grade="").values_list("grade").annotate(n=Count("id")):
        grades[grade] = n
    months = [
        {"month": row["month"], "devices": row["n"]}
        for row in handoffs.annotate(month=TruncMonth("handed_off_at"))
        .values("month")
        .annotate(n=Count("id"))
        .order_by("month")
    ]
    partners = [
        {"partner": row["partner"] or "Direct", "devices": row["n"]}
        for row in handoffs.values("partner").annotate(n=Count("id")).order_by("-n", "partner")
    ]
    handed_off = status_counts.get(Device.Status.HANDED_OFF, 0)
    recycled = status_counts.get(Device.Status.RECYCLED, 0)
    total = sum(status_counts.values())
    drives = (
        DriveWipe.objects.filter(device__in=devices)
        .exclude(category=DriveWipe.Category.NOT_APPLICABLE)
        .filter(result=DriveWipe.Result.PASSED)
        .values("device", "drive_serial")
        .distinct()
        .count()
    )
    return Impact(
        donor=donor,
        start=start,
        end=end,
        devices=total,
        sanitized=devices.filter(sanitized_at__isnull=False).count(),
        handed_off=handed_off,
        recycled=recycled,
        in_progress=total - handed_off - recycled,
        drives=drives,
        towns=towns,
        grades=dict(grades),
        months=months,
        partners=partners,
    )
