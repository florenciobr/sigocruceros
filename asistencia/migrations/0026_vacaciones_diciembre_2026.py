"""Vacaciones aprobadas de diciembre 2026 (planeación de vacaciones de RH, celdas en verde).

No se toman: el 25 (festivo obligatorio), los días en rojo (no aprobados) ni los domingos. Cada día verde cuenta
como 1 día de vacaciones y se resta del saldo. Los días seguidos forman un periodo.
"""

from datetime import date, timedelta

from django.db import migrations
from django.utils import timezone

MARCA = "Plan de vacaciones diciembre 2026"
DIAS = {
    "david c": [7, 23, 24, 28, 29],
    "felipe": [4, 5, 26, 28, 29, 30, 31],
    "paco": [26, 28, 29, 30, 31],
    "adriana": [16, 17, 18, 21, 22, 23, 24, 26],
    "iliana": [21, 31],
    "leonardo": [10, 11, 14, 15, 16],
    "aragon": [31],
    "alejandra": [16, 21, 22, 23, 24],
    "selena": [3, 4, 5, 7, 8, 9],
    "eduardo": [28, 29, 30, 31],
    "augusto": [30, 31],
    "sergio": [21],
    "cano": [28, 29, 30, 31],
    "yazmin": [1, 2, 3, 4, 5, 7, 8],
    "angel": [24, 26],
    "estefania": [21, 22, 30, 31],
    "denis": [21, 22, 23],
    "alexis": [19, 21, 22, 23, 24, 26],
    "jessica": [18, 19, 21, 22, 23, 24],
    "celia": [23, 24, 26],
}
PUENTE = set()  # cada periodo es de días seguidos: domingos y el 25 nunca quedan dentro


def bloques(dias):
    out, actual = [], []
    for d in sorted(dias):
        if actual and any(x not in PUENTE for x in range(actual[-1] + 1, d)):
            out.append(actual)
            actual = []
        actual.append(d)
    if actual:
        out.append(actual)
    return out


def registrar(apps, schema_editor):
    Empleado = apps.get_model("asistencia", "Empleado")
    Sol = apps.get_model("asistencia", "SolicitudVacaciones")
    DiaLibre = apps.get_model("asistencia", "DiaLibre")
    User = apps.get_model("auth", "User")
    admin = User.objects.filter(username__iexact="f.balderas@cruiseline.eu").first()
    for nombre, dias in DIAS.items():
        e = Empleado.objects.filter(nombre__iexact=nombre).first()
        if not e:
            continue
        # Días ya cubiertos por vacaciones registradas (p. ej. una «V» puesta en Asistencia) no se duplican
        libres = []
        for d in dias:
            f = date(2026, 12, d)
            if not Sol.objects.filter(empleado=e, estado__in=["APROBADA", "PENDIENTE"], desde__lte=f, hasta__gte=f).exists():
                libres.append(d)
        for b in bloques(libres):
            s = Sol.objects.create(
                empleado=e, desde=date(2026, 12, b[0]), hasta=date(2026, 12, b[-1]), dias=len(b), estado="APROBADA",
                comentario=MARCA, respuesta="Aprobadas en la planeación de vacaciones de RH",
                creado_por=admin, resuelto_por=admin, resuelto_en=timezone.now(),
            )
            for d in b:
                DiaLibre.objects.update_or_create(empleado=e, fecha=date(2026, 12, d), defaults={
                    "tipo": "VACACIONES", "nota": f"Solicitud #{s.pk}", "creado_por": admin})


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0025_v_asistencia_a_vacaciones")]
    operations = [migrations.RunPython(registrar, migrations.RunPython.noop)]
