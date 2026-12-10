"""Puntos de venta del 2 de diciembre de 2026. Quien trae todo en 0 queda sin registro; RESA va sin empleado."""

from datetime import date
from decimal import Decimal

from django.db import migrations

FECHA = date(2026, 12, 2)
CAMPOS = ['contratos', 'cabinas', 'puntos_contrato', 'ad', 'puntos_ad', 'etapa4', 'puntos_e4']
DATOS = {
    'felipe': ['1', '1', '3.15', '0', '0', '0', '0'],
    'angelina': ['1', '2', '3.08', '0', '0', '0', '0'],
    'adriana': ['1', '2', '1.58', '0', '0', '0', '0'],
    'paco': ['1', '2', '1.58', '0', '0', '0', '0'],
    'iliana': ['1', '2', '4.07', '0', '0', '0', '0'],
    'leonardo': ['1', '1', '0.81', '0', '0', '0', '0'],
    'eduardo': ['0', '0', '0', '0', '0', '1', '0.79'],
    'cano': ['1', '2', '0.59', '1', '0.01', '0', '0'],
    'angel': ['0', '0', '0', '0', '0', '1', '3.99'],
    'denis': ['1', '1', '0.78', '2', '0.22', '0', '0'],
    'sergio': ['0', '0', '0', '1', '0.14', '0', '0'],
    'alexis': ['1', '1', '0.92', '0', '0', '0', '0'],
    'armando': ['1', '1', '0.22', '0', '0', '0', '0'],
}
RESA = ['0', '0', '0', '1', '0.5', '0', '0']


def _valores(vals):
    return {c: (Decimal(v) if c.startswith("puntos") else int(v)) for c, v in zip(CAMPOS, vals)}


def cargar(apps, schema_editor):
    Empleado = apps.get_model("asistencia", "Empleado")
    Reg = apps.get_model("asistencia", "RegistroPuntos")
    Reg.objects.filter(fecha=FECHA).exclude(empleado__nombre__in=list(DATOS)).exclude(empleado__isnull=True).delete()
    cargados = 0
    for nombre, vals in DATOS.items():
        e = Empleado.objects.filter(nombre__iexact=nombre).first()
        if e:
            Reg.objects.update_or_create(empleado=e, fecha=FECHA, defaults=_valores(vals))
            cargados += 1
    if not cargados:
        return  # base nueva (sin la plantilla de agentes): no se carga RESA
    Reg.objects.filter(fecha=FECHA, empleado__isnull=True).delete()
    Reg.objects.create(empleado=None, fecha=FECHA, **_valores(RESA))


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0049_polo_cero_y_regla_vacaciones")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
