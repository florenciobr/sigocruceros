"""Las «V» puestas a mano en Asistencia desde el 1-dic-2026 se registran como vacaciones aprobadas
(restan del saldo y salen en el calendario). Las de noviembre no: ya estaban consideradas en el saldo capturado."""

from datetime import date

from django.db import migrations
from django.utils import timezone

MARCA = "Registrado en Asistencia"


def sincronizar(apps, schema_editor):
    CodigoDia = apps.get_model("asistencia", "CodigoDia")
    Sol = apps.get_model("asistencia", "SolicitudVacaciones")
    DiaLibre = apps.get_model("asistencia", "DiaLibre")
    for c in CodigoDia.objects.filter(codigo="V", fecha__gte=date(2026, 12, 1)):
        if Sol.objects.filter(empleado_id=c.empleado_id, estado__in=["APROBADA", "PENDIENTE"],
                              desde__lte=c.fecha, hasta__gte=c.fecha).exists():
            continue
        s = Sol.objects.create(empleado_id=c.empleado_id, desde=c.fecha, hasta=c.fecha, dias=1, estado="APROBADA",
                               comentario=MARCA, respuesta=MARCA, creado_por_id=c.actualizado_por_id,
                               resuelto_por_id=c.actualizado_por_id, resuelto_en=timezone.now())
        DiaLibre.objects.update_or_create(empleado_id=c.empleado_id, fecha=c.fecha, defaults={
            "tipo": "VACACIONES", "nota": f"Solicitud #{s.pk}", "creado_por_id": c.actualizado_por_id})


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0024_meta_global")]
    operations = [migrations.RunPython(sincronizar, migrations.RunPython.noop)]
