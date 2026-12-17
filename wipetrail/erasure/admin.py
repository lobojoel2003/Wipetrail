from django.contrib import admin

from .models import DriveWipe, Station, WipeSession


@admin.register(Station)
class StationAdmin(admin.ModelAdmin):
    list_display = ["name", "token_prefix", "is_active", "last_seen_at", "last_ip"]
    readonly_fields = ["token_prefix", "created_at", "last_seen_at", "last_ip"]
    fields = ["name", "is_active", "token_prefix", "created_at", "last_seen_at", "last_ip"]

    def has_add_permission(self, request):
        # Stations are created from the Stations page so the token can be shown once.
        return False


class DriveWipeInline(admin.TabularInline):
    model = DriveWipe
    extra = 0
    can_delete = False
    fields = ["device_path", "drive_serial", "method", "verification", "result", "finished_at"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(WipeSession)
class WipeSessionAdmin(admin.ModelAdmin):
    list_display = ["pk", "received_at", "station", "system_serial", "device", "nwipe_version"]
    list_filter = ["source", "station"]
    search_fields = ["system_serial", "log_sha256"]
    readonly_fields = [f.name for f in WipeSession._meta.fields]
    inlines = [DriveWipeInline]

    def has_add_permission(self, request):
        return False


@admin.register(DriveWipe)
class DriveWipeAdmin(admin.ModelAdmin):
    list_display = ["drive_serial", "device", "method", "category", "result", "finished_at"]
    list_filter = ["result", "category"]
    search_fields = ["drive_serial", "device__serial_number"]
    readonly_fields = [f.name for f in DriveWipe._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
