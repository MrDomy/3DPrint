from django.apps import AppConfig
from django.db import transaction
from django.db.models.signals import post_delete


class ModelsAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "models_app"
    verbose_name = "3D-модели"

    def ready(self):
        def delete_file(sender, instance, **kwargs):
            file_field = getattr(instance, "file", None)
            file_name = getattr(file_field, "name", "")
            if not file_field or not file_name:
                return
            from .models import ModelVersion, PrintModel

            if (
                PrintModel.objects.filter(file=file_name).exists()
                or ModelVersion.objects.filter(file=file_name).exists()
            ):
                return
            transaction.on_commit(lambda: file_field.delete(save=False))

        post_delete.connect(delete_file, sender="models_app.PrintModel")
        post_delete.connect(delete_file, sender="models_app.ModelVersion")
