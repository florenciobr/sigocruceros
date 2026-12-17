from django.apps import AppConfig


class AsistenciaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "asistencia"

    def ready(self):
        from . import checks  # noqa: F401  (registra las revisiones de despliegue)
        from .bitacora import conectar

        conectar()
