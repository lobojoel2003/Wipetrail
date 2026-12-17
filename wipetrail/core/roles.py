"""The two working roles. Kept in sync on every ``migrate`` so new models'
permissions reach existing installations."""

from __future__ import annotations

TECHNICIAN = "Technician"
COORDINATOR = "Coordinator"

# What coordinators may do in /admin/ (with staff status), besides the
# "coordinate" permission that unlocks donors, stations and certificates in the app.
COORDINATOR_PERMISSIONS = {
    ("core", "coordinate"),
    ("core", "view_donor"),
    ("core", "add_donor"),
    ("core", "change_donor"),
    ("core", "view_town"),
    ("core", "add_town"),
    ("core", "change_town"),
    ("core", "view_batch"),
    ("core", "change_batch"),
    ("core", "view_device"),
    ("core", "change_device"),
    ("core", "view_handoff"),
    ("core", "view_hardwarereport"),
    ("core", "view_custodyevent"),
    ("erasure", "view_station"),
    ("erasure", "change_station"),
    ("erasure", "view_wipesession"),
    ("erasure", "view_drivewipe"),
    ("certificates", "view_certificate"),
}


def ensure_roles(**kwargs) -> None:
    from django.contrib.auth.models import Group, Permission

    Group.objects.get_or_create(name=TECHNICIAN)
    coordinators, _ = Group.objects.get_or_create(name=COORDINATOR)
    apps = {app for app, _ in COORDINATOR_PERMISSIONS}
    codenames = {code for _, code in COORDINATOR_PERMISSIONS}
    perms = [
        p
        for p in Permission.objects.filter(content_type__app_label__in=apps, codename__in=codenames).select_related(
            "content_type"
        )
        if (p.content_type.app_label, p.codename) in COORDINATOR_PERMISSIONS
    ]
    coordinators.permissions.add(*perms)
