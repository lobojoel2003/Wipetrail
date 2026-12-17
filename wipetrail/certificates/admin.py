from django.contrib import admin

from .models import Certificate


@admin.register(Certificate)
class CertificateAdmin(admin.ModelAdmin):
    list_display = ["number", "batch", "issued_at", "status", "key_id"]
    list_filter = ["status"]
    search_fields = ["number", "batch__reference", "batch__donor__name"]
    exclude = ["pdf"]
    readonly_fields = [f.name for f in Certificate._meta.fields if f.name != "pdf"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
