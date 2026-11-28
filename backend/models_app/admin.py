from django.contrib import admin

from common.admin import AdminRoleMixin, ReadOnlyAdminMixin

from .models import ModelVersion, PrintModel, ValidationResultRecord


@admin.register(PrintModel)
class PrintModelAdmin(AdminRoleMixin, admin.ModelAdmin):
    list_display = ("original_name", "owner", "format", "size", "status", "volume_cm3", "created_at")
    list_filter = ("format", "status")
    search_fields = ("original_name", "owner__email")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ModelVersion)
class ModelVersionAdmin(AdminRoleMixin, admin.ModelAdmin):
    list_display = (
        "print_model",
        "order",
        "version",
        "file_name",
        "format",
        "size_bytes",
        "volume_cm3",
        "is_current",
        "created_at",
    )
    list_filter = ("format", "is_current")
    search_fields = ("file_name", "storage_key")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ValidationResultRecord)
class ValidationResultRecordAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ("model_version", "verdict", "needs_support", "created_at")
    list_filter = ("verdict", "needs_support")
    readonly_fields = ("id", "created_at", "updated_at")
