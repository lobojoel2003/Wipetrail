from django.conf import settings

from wipetrail.buildinfo import get_build_info


def wipetrail(request):
    user = getattr(request, "user", None)
    return {
        "build": get_build_info(),
        "org_name": settings.WIPETRAIL["ORG_NAME"],
        "is_coordinator": bool(user and user.is_authenticated and user.has_perm("core.coordinate")),
    }
