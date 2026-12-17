from django.urls import path

from . import views

app_name = "pwa"

urlpatterns = [
    path("scan/", views.scan, name="scan"),
    path("offline/", views.offline, name="offline"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("sw.js", views.service_worker, name="service_worker"),
]
