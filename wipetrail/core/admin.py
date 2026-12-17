from django.contrib import admin

from . import services
from .models import Batch, CustodyEvent, Device, Donor, Handoff, HardwareReport, Town


class ViewOnlyAdmin(admin.ModelAdmin):
    """Records that only change through the app, so the custody log sees every change."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Donor)
class DonorAdmin(admin.ModelAdmin):
    list_display = ["name", "contact_name", "contact_email", "created_at"]
    search_fields = ["name", "contact_name", "contact_email"]


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ["reference", "donor", "pickup_date", "status"]
    list_filter = ["status", "pickup_date"]
    search_fields = ["reference", "donor__name", "pickup_site"]
    readonly_fields = ["reference", "status", "created_at", "intake_closed_at"]

    def has_add_permission(self, request):
        # Batches get their reference from the "New pickup" page.
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ["serial_number", "batch", "make", "model", "status", "grade", "sanitized_at"]
    list_filter = ["status", "grade", "kind"]
    search_fields = ["serial_number", "asset_tag", "model"]
    fields = [
        "batch",
        "serial_number",
        "asset_tag",
        "kind",
        "make",
        "model",
        "notes",
        "status",
        "grade",
        "sanitized_at",
    ]
    readonly_fields = ["batch", "status", "grade", "sanitized_at", "created_at", "updated_at"]

    def has_add_permission(self, request):
        # Devices enter through intake scanning, which starts their custody chain.
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        """Route edits through the service layer so they land in the custody log."""
        original = Device.objects.get(pk=obj.pk)
        changes = {field: form.cleaned_data[field] for field in form.changed_data}
        services.update_device_details(original, actor=request.user, **changes)


@admin.register(Town)
class TownAdmin(admin.ModelAdmin):
    list_display = ["name", "region", "country", "latitude", "longitude"]
    search_fields = ["name", "region"]
    list_filter = ["country"]


@admin.register(Handoff)
class HandoffAdmin(ViewOnlyAdmin):
    list_display = ["device", "town", "partner", "handed_off_at"]
    search_fields = ["device__serial_number", "partner", "recipient_reference"]


@admin.register(HardwareReport)
class HardwareReportAdmin(ViewOnlyAdmin):
    list_display = ["device", "source", "created_at", "ram_mb", "battery_health_pct", "suggested_grade"]
    list_filter = ["source", "suggested_grade"]


@admin.register(CustodyEvent)
class CustodyEventAdmin(ViewOnlyAdmin):
    """Read-only: the custody log is append-only."""

    list_display = ["device", "seq", "kind", "occurred_at", "actor_name", "station_name", "summary"]
    list_filter = ["kind"]
    search_fields = ["serial_number", "summary", "hash"]
