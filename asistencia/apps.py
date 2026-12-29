from django.apps import AppConfig


class AsistenciaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "asistencia"

    def ready(self):
        from . import checks  # noqa: F401  (registra las revisiones de despliegue)
        from .bitacora import conectar

        conectar()

        from django.contrib.auth.signals import user_logged_out

        from .services.conexiones import al_salir

        user_logged_out.connect(al_salir, dispatch_uid="conexion-salir")
