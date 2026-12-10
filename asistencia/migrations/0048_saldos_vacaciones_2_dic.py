"""Saldos de vacaciones según la lista de RH al 02/12/2026.

Los «días disponibles» de la lista ya restan las vacaciones registradas (diciembre y enero), así que la base
capturada es: disponibles + días de las solicitudes aprobadas o en espera que terminan del 02/12 en adelante.
"""
from datetime import date

from django.db import migrations

CORTE = date(2026, 12, 2)
MOTIVO = "Saldo según lista de RH al 02/12/2026"
SALDOS = {
    "azucena": 0, "felipe": 0, "florencio": 15, "angelina": 0, "emir": 16, "adriana": 7, "paco": 8, "iliana": 14,
    "leonardo": 9, "aragon": 12, "david": 8, "alejandra": 9, "polo": 5, "selena": 6, "david c": -3, "eduardo": 6,
    "augusto": 6, "cano": 0, "natali": 12, "yazmin": 2, "angel": 1, "nancy": 12, "denis": 9, "sergio": -3,
    "alexis": -6, "jessica": -6, "armando": 0, "celia": -3, "liz": 0, "estefania": 0, "raul": 0,
}


def cargar(apps, schema_editor):
    Empleado = apps.get_model("asistencia", "Empleado")
    Solicitud = apps.get_model("asistencia", "SolicitudVacaciones")
    Ajuste = apps.get_model("asistencia", "AjusteVacaciones")
    for emp in Empleado.objects.all():
        clave = (emp.nombre or "").strip().lower()
        if clave not in SALDOS:
            continue
        disponibles = SALDOS[clave]
        registradas = sum(
            s.dias for s in Solicitud.objects.filter(
                empleado_id=emp.pk, estado__in=["APROBADA", "PENDIENTE"], hasta__gte=CORTE
            )
        )
        nuevo = disponibles + registradas
        try:  # saldo anterior, solo para el historial
            from asistencia.models import Empleado as E
            from asistencia.services.vacaciones import quedan_sin_solicitudes

            antes = quedan_sin_solicitudes(E.objects.get(pk=emp.pk), CORTE)
        except Exception:
            antes = emp.vac_quedan_corte if emp.vac_quedan_corte is not None else nuevo
        emp.vac_quedan_corte, emp.vac_usados_corte, emp.vac_corte = nuevo, 0, CORTE
        emp.save(update_fields=["vac_quedan_corte", "vac_usados_corte", "vac_corte"])
        Ajuste.objects.create(empleado_id=emp.pk, fecha=CORTE, antes=antes, despues=nuevo, motivo=MOTIVO)


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0047_vacaciones_adelanto_y_ajustes")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
