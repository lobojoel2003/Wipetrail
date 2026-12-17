from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("search/", views.search, name="search"),
    path("donors/", views.donor_list, name="donor_list"),
    path("donors/new/", views.donor_create, name="donor_create"),
    path("donors/<int:pk>/", views.donor_detail, name="donor_detail"),
    path("donors/<int:pk>/edit/", views.donor_edit, name="donor_edit"),
    path("batches/", views.batch_list, name="batch_list"),
    path("batches/new/", views.batch_create, name="batch_create"),
    path("batches/<str:reference>/", views.batch_detail, name="batch_detail"),
    path("batches/<str:reference>/edit/", views.batch_edit, name="batch_edit"),
    path("batches/<str:reference>/add/", views.batch_add_device, name="batch_add_device"),
    path("batches/<str:reference>/close/", views.batch_close, name="batch_close"),
    path("batches/<str:reference>/reopen/", views.batch_reopen, name="batch_reopen"),
    path("batches/<str:reference>/devices.csv", views.batch_export, name="batch_export"),
    path("batches/<str:reference>/labels.pdf", views.batch_labels, name="batch_labels"),
    path("devices/", views.device_list, name="device_list"),
    path("devices/<int:pk>/", views.device_detail, name="device_detail"),
    path("devices/<int:pk>/edit/", views.device_edit, name="device_edit"),
    path("devices/<int:pk>/note/", views.device_note, name="device_note"),
    path("devices/<int:pk>/test/", views.device_test, name="device_test"),
    path("devices/<int:pk>/handoff/", views.device_handoff, name="device_handoff"),
    path("devices/<int:pk>/recycle/", views.device_recycle, name="device_recycle"),
    path("devices/<int:pk>/custody.json", views.device_custody_json, name="device_custody_json"),
    path("devices/<int:pk>/label.pdf", views.device_label, name="device_label"),
    path("towns/", views.town_list, name="town_list"),
]
