from django.urls import path

from . import views

app_name = "certificates"

urlpatterns = [
    path("certificates/", views.certificate_list, name="list"),
    path("certificates/<str:number>/", views.certificate_detail, name="detail"),
    path("certificates/<str:number>/pdf/", views.certificate_pdf, name="pdf"),
    path("certificates/<str:number>/manifest.json", views.certificate_json, name="json"),
    path("certificates/<str:number>/revoke/", views.revoke, name="revoke"),
    path("batches/<str:reference>/certify/", views.issue, name="issue"),
    path("verify/", views.verify, name="verify"),
    path("verify/keys/", views.public_key, name="public_key"),
    path("verify/<str:number>/", views.verify_number, name="verify_number"),
]
