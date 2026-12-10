"""Planeación de diciembre 2026 (archivo final PLANNING CANCÚN, hoja DICIEMBRE2026), del 1-dic-2026 al 3-ene-2027.

Incluye las columnas nuevas: Selena, Nancy, David, Carlos D. (David C), Azucena y Natali.
Valores: 1/2/3 = turno (clave del horario) · R = descanso · OH = festivo.
Eduardo siempre entra a las 10:00 (en el Excel cambia de turno solo por ser del equipo de Natali): horario fijo.
"""

from datetime import date, timedelta

from django.db import migrations

DESDE = date(2026, 12, 1)
PLAN = {
    'felipe': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
    'angelina': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'emir': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'adriana': "1,1,1,1,R,R,1,1,1,1,1,3,R,1,1,1,1,1,R,R,1,1,1,1,OH,3,R,1,1,1,1,OH,R,R",
    'paco': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'iliana': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'leonardo': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
    'aragon': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
    'alejandra': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
    'eduardo': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
    'augusto': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'cano': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'yazmin': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
    'angel': "2,2,2,2,3,R,1,1,1,1,1,3,R,2,2,2,2,2,3,R,1,1,1,1,OH,3,R,2,2,2,2,OH,3,R",
    'estefania': "2,2,2,2,3,R,1,1,1,1,1,3,R,2,2,2,2,2,3,R,1,1,1,1,OH,3,R,2,2,2,2,OH,3,R",
    'denis': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
    'sergio': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
    'alexis': "2,2,2,2,3,R,1,1,1,1,1,3,R,2,2,2,2,2,3,R,1,1,1,1,OH,3,R,2,2,2,2,OH,3,R",
    'jessica': "1,1,1,1,3,R,2,2,2,2,2,3,R,1,1,1,1,1,3,R,2,2,2,2,OH,3,R,1,1,1,1,OH,3,R",
    'armando': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'celia': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'liz': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'polo': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
    'raul': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'selena': "3,3,3,3,3,R,3,3,3,3,3,R,R,3,3,3,3,3,R,R,3,3,3,3,OH,R,R,3,3,3,3,OH,R,R",
    'nancy': "1,1,1,1,R,R,1,1,1,1,1,R,R,1,1,1,1,1,R,R,1,1,1,1,OH,R,R,1,1,1,1,OH,R,R",
    'david': "2,2,2,2,2,R,2,2,2,2,2,2,R,2,2,2,2,2,2,R,2,2,2,2,OH,2,R,2,2,2,2,OH,2,R",
    'david c': "1,1,1,1,R,R,1,1,1,1,1,R,R,1,1,1,1,1,R,R,1,1,1,1,OH,R,R,1,1,1,1,OH,R,R",
    'azucena': "2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R",
    'natali': "1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R",
}


def cargar(apps, schema_editor):
    Empleado = apps.get_model("asistencia", "Empleado")
    Horario = apps.get_model("asistencia", "Horario")
    PlanDia = apps.get_model("asistencia", "PlanDia")
    turnos = {h.clave_plan: h for h in Horario.objects.exclude(clave_plan="")}
    for nombre, valores in PLAN.items():
        e = Empleado.objects.filter(nombre__iexact=nombre).first()
        if not e:
            continue
        valores = valores.split(",")
        hasta = DESDE + timedelta(days=len(valores) - 1)
        PlanDia.objects.filter(empleado=e, fecha__range=(DESDE, hasta)).delete()
        filas = []
        for i, v in enumerate(valores):
            f = DESDE + timedelta(days=i)
            if v in turnos:
                filas.append(PlanDia(empleado=e, fecha=f, horario=turnos[v], codigo="", valor=v))
            elif v in ("R", "OH"):
                filas.append(PlanDia(empleado=e, fecha=f, horario=None, codigo=v, valor=""))
        PlanDia.objects.bulk_create(filas)
    # Eduardo: horario fijo de 10:00 (para retardos), aunque en la planeación cambie de turno
    ed = Empleado.objects.filter(nombre__iexact="eduardo").first()
    diez = Horario.objects.filter(entrada="10:00", clave_plan="3").first() or Horario.objects.filter(entrada="10:00").first()
    if ed and diez and not (ed.tipo_horario == "FIJO" and ed.horario_fijo_id and ed.horario_fijo.entrada.hour == 10):
        ed.tipo_horario = "FIJO"
        ed.horario_fijo = diez
        ed.save(update_fields=["tipo_horario", "horario_fijo"])


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0031_solo_entrada_salida")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
