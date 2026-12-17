from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("", views.impact, name="impact"),
    path("impact.pdf", views.impact_pdf, name="impact_pdf"),
    path("map.svg", views.map_svg, name="map_svg"),
]
