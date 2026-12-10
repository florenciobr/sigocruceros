from django.db import migrations
from django.utils import timezone


def poner_corte(apps, schema_editor):
    Empleado = apps.get_model("asistencia", "Empleado")
    hoy = timezone.localdate()
    Empleado.objects.filter(vac_corte__isnull=True, fecha_alta__lt=hoy).update(vac_corte=hoy)


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0004_vacaciones_por_periodo")]
    operations = [migrations.RunPython(poner_corte, migrations.RunPython.noop)]
