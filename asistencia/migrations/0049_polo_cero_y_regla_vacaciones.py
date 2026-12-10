"""Polo acaba de entrar: saldo 0. Regla de días por antigüedad: <6 meses 0, 6 meses 6, 1 año 12, 2 años 14, 3 años 16…"""
from datetime import date

from django.db import migrations

CORTE = date(2026, 12, 2)
LFT = "1:12\n2:14\n3:16\n4:18\n5:20\n6-10:22\n11-15:24\n16-20:26\n21-25:28\n26-30:30\n31-35:32"


def aplicar(apps, schema_editor):
    Configuracion = apps.get_model("asistencia", "Configuracion")
    Configuracion.objects.update(vacaciones_en_dos_partes=True, vacaciones_tabla=LFT)
    Empleado = apps.get_model("asistencia", "Empleado")
    Solicitud = apps.get_model("asistencia", "SolicitudVacaciones")
    Ajuste = apps.get_model("asistencia", "AjusteVacaciones")
    for emp in Empleado.objects.filter(nombre__iexact="polo"):
        registradas = sum(s.dias for s in Solicitud.objects.filter(
            empleado_id=emp.pk, estado__in=["APROBADA", "PENDIENTE"], hasta__gte=CORTE))
        antes = emp.vac_quedan_corte if emp.vac_quedan_corte is not None else 0
        nuevo = registradas  # le quedan 0 contando lo ya registrado
        emp.vac_quedan_corte, emp.vac_usados_corte, emp.vac_corte = nuevo, 0, CORTE
        emp.save(update_fields=["vac_quedan_corte", "vac_usados_corte", "vac_corte"])
        Ajuste.objects.create(empleado_id=emp.pk, fecha=CORTE, antes=antes, despues=nuevo,
                              motivo="Acaba de entrar: sin días hasta cumplir 6 meses")


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0048_saldos_vacaciones_2_dic")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
