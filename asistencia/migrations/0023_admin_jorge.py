"""Administrador Jorge Ramírez (director general): no checa asistencia, no tiene ficha de empleado."""

from django.db import migrations

EMAIL = "jorgeramirez@cruiseline.eu"


def crear(apps, schema_editor):
    from django.contrib.auth.hashers import make_password

    User = apps.get_model("auth", "User")
    u, nuevo = User.objects.get_or_create(username=EMAIL, defaults={
        "email": EMAIL, "first_name": "Jorge", "last_name": "Ramírez", "is_staff": True, "is_active": True,
        "password": make_password(None),  # sin contraseña: se le envía un acceso desde Configuración
    })
    if not nuevo and not u.is_staff:
        u.is_staff = True
        u.save(update_fields=["is_staff"])


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0022_metas_puntos")]
    operations = [migrations.RunPython(crear, migrations.RunPython.noop)]
