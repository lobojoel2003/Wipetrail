from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from wipetrail.core import views as core_views
from wipetrail.erasure import api as agent_api
from wipetrail.pwa import views as pwa_views

admin.site.site_header = "Wipetrail administration"
admin.site.site_title = "Wipetrail"

api_patterns = [
    path("agent/hello", agent_api.hello, name="agent_hello"),
    path("agent/reports", agent_api.reports, name="agent_reports"),
    path("scan/intake", pwa_views.api_intake, name="scan_intake"),
    path("devices/lookup", pwa_views.api_lookup, name="device_lookup"),
    path("batches/<str:reference>/devices", pwa_views.api_batch_devices, name="batch_devices"),
    path("towns/nearest", pwa_views.api_nearest_town, name="nearest_town"),
    path("version", core_views.version, name="version"),
]

urlpatterns = [
    path("", include("wipetrail.core.urls")),
    path("erasure/", include("wipetrail.erasure.urls")),
    path("", include("wipetrail.certificates.urls")),
    path("reports/", include("wipetrail.reports.urls")),
    path("", include("wipetrail.pwa.urls")),
    path("api/v1/", include((api_patterns, "api"))),
    path("healthz", core_views.healthz, name="healthz"),
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(template_name="registration/login.html", redirect_authenticated_user=True),
        name="login",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
]
