"""Puntos de venta del 1 de diciembre de 2026 (reporte diario: contratos, cabinas, puntos/contrato, AD, puntos AD, etapa 4, puntos E4)."""

from datetime import date
from decimal import Decimal

from django.db import migrations

FECHA = date(2026, 12, 1)
CAMPOS = ['contratos', 'cabinas', 'puntos_contrato', 'ad', 'puntos_ad', 'etapa4', 'puntos_e4']
DATOS = {
    'felipe': ['1', '1', '3.35', '0', '0', '0', '0'],
    'angelina': ['0', '0', '0', '0', '0', '1', '1.02'],
    'adriana': ['1', '2', '1.46', '1', '0.11', '1', '0.13'],
    'paco': ['1', '1', '0.96', '0', '0', '0', '0'],
    'iliana': ['2', '2', '1.53', '0', '0', '0', '0'],
    'leonardo': ['1', '1', '0.52', '0', '0', '0', '0'],
    'aragon': ['1', '1', '0.55', '0', '0', '0', '0'],
    'eduardo': ['1', '1', '0.29', '0', '0', '0', '0'],
    'denis': ['1', '1', '0.55', '0', '0', '0', '0'],
    'sergio': ['4', '5', '4.67', '1', '0.1', '0', '0'],
    'jessica': ['0', '0', '0', '1', '0.12', '0', '0'],
    'armando': ['1', '1', '0.59', '0', '0', '0', '0'],
    'celia': ['1', '2', '2.91', '1', '0.24', '0', '0'],
    'raul': ['1', '1', '0.13', '0', '0', '0', '0'],
    'polo': ['1', '1', '2.12', '0', '0', '0', '0'],
}


def cargar(apps, schema_editor):
    Empleado = apps.get_model("asistencia", "Empleado")
    Reg = apps.get_model("asistencia", "RegistroPuntos")
    for nombre, vals in DATOS.items():
        e = Empleado.objects.filter(nombre__iexact=nombre).first()
        if not e:
            continue
        valores = {c: (Decimal(v) if c.startswith("puntos") else int(v)) for c, v in zip(CAMPOS, vals)}
        Reg.objects.update_or_create(empleado=e, fecha=FECHA, defaults=valores)


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0038_cambio_motivo")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
