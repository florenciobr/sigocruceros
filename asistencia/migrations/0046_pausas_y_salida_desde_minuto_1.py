"""Descansos, comida y salida anticipada cuentan desde el minuto 1 (sin tolerancia)."""

from django.db import migrations


def sin_tolerancia(apps, schema_editor):
    apps.get_model("asistencia", "Configuracion").objects.update(tolerancia_pausa_min=0, tolerancia_salida_min=0)


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0045_aceptacion_documentos")]
    operations = [migrations.RunPython(sin_tolerancia, migrations.RunPython.noop)]
