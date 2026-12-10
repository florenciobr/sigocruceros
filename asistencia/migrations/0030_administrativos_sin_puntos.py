"""David (Uitzil Basto) y Nancy son administrativos: no capturan puntos de venta."""

from django.db import migrations


def quitar(apps, schema_editor):
    E = apps.get_model("asistencia", "Empleado")
    E.objects.filter(nombre__iexact="david", nombre_completo__icontains="UITZIL").update(captura_puntos=False)
    E.objects.filter(nombre__iexact="nancy").update(captura_puntos=False)


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0029_cierre_automatico")]
    operations = [migrations.RunPython(quitar, migrations.RunPython.noop)]
