from datetime import date, time

from django.db import migrations


def crear(apps, schema_editor):
    Horario = apps.get_model("asistencia", "Horario")
    Configuracion = apps.get_model("asistencia", "Configuracion")
    h9, _ = Horario.objects.get_or_create(
        nombre="Turno 9", defaults={"entrada": time(9), "salida": time(18), "comida_inicio": time(13)}
    )
    h11, _ = Horario.objects.get_or_create(
        nombre="Turno 11", defaults={"entrada": time(11), "salida": time(20), "comida_inicio": time(15)}
    )
    if not Configuracion.objects.filter(pk=1).exists():
        Configuracion.objects.create(
            pk=1, turno_rotacion_a=h9, turno_rotacion_b=h11, semana_referencia=date(2026, 11, 23)
        )


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0001_initial")]
    operations = [migrations.RunPython(crear, migrations.RunPython.noop)]
