"""1 de diciembre: quienes en el reporte tienen todo en 0 (y RESA) quedan en 0, como dice el Excel."""

from datetime import date

from django.db import migrations

FECHA = date(2026, 12, 1)
EN_CERO = ["emir", "alejandra", "augusto", "cano", "yazmin", "angel", "alexis", "liz"]


def ceros(apps, schema_editor):
    Reg = apps.get_model("asistencia", "RegistroPuntos")
    Reg.objects.filter(fecha=FECHA, empleado__nombre__in=EN_CERO).delete()
    Reg.objects.filter(fecha=FECHA, empleado__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0039_puntos_1_dic")]
    operations = [migrations.RunPython(ceros, migrations.RunPython.noop)]
