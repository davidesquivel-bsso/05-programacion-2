from django.apps import AppConfig


class TallerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "taller"

    def ready(self):
        from . import signals  # noqa: F401  (registra la sincronización con Google Calendar)
