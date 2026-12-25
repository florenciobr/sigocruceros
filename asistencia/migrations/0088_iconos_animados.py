from django.db import migrations


def usar_animados(apps, schema_editor):
    """La instancia pasa a la familia «Animados» (PulsoIcon). Se puede volver a otra en Mi negocio."""
    apps.get_model("asistencia", "Configuracion").objects.update(familia_iconos="pulso")


def volver(apps, schema_editor):
    """La versión anterior no conoce «pulso»: regresa a los clásicos."""
    apps.get_model("asistencia", "Configuracion").objects.filter(familia_iconos="pulso").update(familia_iconos="cruceros")


class Migration(migrations.Migration):

    dependencies = [
        ("asistencia", "0087_horario_alterno"),
    ]

    operations = [
        migrations.RunPython(usar_animados, volver),
    ]
