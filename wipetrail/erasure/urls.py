from django.urls import path

from . import views

app_name = "erasure"

urlpatterns = [
    path("inbox/", views.inbox, name="inbox"),
    path("sessions/<int:pk>/", views.session_detail, name="session_detail"),
    path("sessions/<int:pk>/log/", views.session_log, name="session_log"),
    path("sessions/<int:pk>/dismiss/", views.session_dismiss, name="session_dismiss"),
    path("devices/<int:pk>/upload/", views.device_upload_log, name="device_upload_log"),
    path("devices/<int:pk>/sanitized/", views.device_manual_sanitization, name="device_manual_sanitization"),
    path("devices/<int:pk>/no-storage/", views.device_no_storage, name="device_no_storage"),
    path("stations/", views.station_list, name="station_list"),
    path("stations/<int:pk>/rotate/", views.station_rotate, name="station_rotate"),
    path("stations/<int:pk>/toggle/", views.station_toggle, name="station_toggle"),
]
