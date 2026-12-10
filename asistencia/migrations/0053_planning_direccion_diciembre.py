"""Planning de dirección general (1-dic-2026 al 3-ene-2027): turnos, descansos y vacaciones.

1 = 9:00-18:00 · 2 = 11:00-20:00 · 3 = 10:00-19:00 · R = descanso · OH = festivo (25-dic y 1-ene) · V = vacaciones.
- Los turnos y descansos se ponen igual que en el planning (también los días ya pasados).
- Las vacaciones (V) que falten se registran aprobadas; las que ya no están en el planning se quitan.
- El saldo de vacaciones capturado el 02/12 (lista de RH, que ya contemplaba estas vacaciones) se conserva:
  se compensa la base para que los días disponibles no cambien, y queda en el historial de ajustes.
- Eduardo conserva su horario fijo de 10:00. Empleados dados de baja no se tocan.
"""

from datetime import date, timedelta

from django.db import migrations
from django.utils import timezone

DESDE = date(2026, 12, 1)
MARCA = "Planning de dirección diciembre 2026"
PLAN = {
    'felipe': '1,1,1,V,V,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,V,R,V,V,V,V,OH,V,R',
    'angelina': '2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R',
    'emir': '2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R',
    'adriana': '1,1,1,1,R,R,1,1,1,1,1,3,R,1,1,V,V,V,V,R,V,V,V,V,OH,V,R,1,1,1,1,OH,R,R',
    'paco': '2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,V,R,V,V,V,V,OH,V,R',
    'iliana': '2,2,2,2,3,R,1,1,1,1,1,R,R,2,2,2,2,2,R,R,V,1,1,1,OH,3,R,2,2,2,V,OH,R,R',
    'leonardo': '1,1,1,1,3,R,2,2,2,V,V,V,R,V,V,V,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R',
    'aragon': '1,1,1,1,R,R,2,2,2,2,2,3,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,V,OH,V,R',
    'alejandra': '1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,V,1,1,3,R,V,V,V,V,OH,R,R,1,1,1,1,OH,3,R',
    'eduardo': '1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,V,V,V,V,OH,V,R',
    'augusto': '2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R',
    'cano': '2,2,2,1,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,V,R,V,V,V,V,OH,V,R',
    'yazmin': 'V,V,V,V,V,R,V,V,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R',
    'angel': '2,2,2,2,3,R,1,1,1,1,1,3,R,2,2,2,2,2,3,R,1,1,1,V,OH,V,R,2,2,2,2,OH,3,R',
    'estefania': '2,2,2,2,3,R,1,1,1,1,1,3,R,2,2,2,2,2,3,R,1,1,1,1,OH,3,R,2,2,2,2,OH,3,R',
    'denis': '1,1,1,2,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,V,V,V,2,OH,R,R,1,1,1,1,OH,3,R',
    'sergio': '1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,V,2,2,2,OH,R,R,1,1,1,1,OH,3,R',
    'alexis': '2,2,2,2,3,R,1,1,1,1,1,3,R,2,2,2,2,2,V,R,V,V,V,V,OH,V,R,2,2,2,2,OH,3,R',
    'jessica': '1,1,1,1,3,R,2,2,2,2,2,3,R,1,1,1,1,V,V,R,V,V,V,V,OH,3,R,1,1,1,1,OH,3,R',
    'armando': '2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R',
    'celia': '2,1,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,V,V,OH,V,R,2,2,2,2,OH,R,R',
    'liz': '2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R',
    'polo': '1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R',
    'raul': '2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R',
    'selena': '3,3,V,V,V,R,V,V,V,3,3,R,R,3,3,3,3,3,R,R,3,3,3,3,OH,R,R,3,3,3,3,OH,R,R',
    'nancy': '1,1,1,1,R,R,1,1,1,1,1,R,R,1,1,1,1,1,R,R,1,1,1,1,OH,R,R,1,1,1,1,OH,R,R',
    'david': '2,2,2,2,2,R,2,2,2,2,2,2,R,2,2,2,2,2,2,R,2,2,2,2,OH,2,R,2,2,2,2,OH,2,R',
    'david c': '1,1,1,1,R,R,V,1,1,1,1,R,R,1,1,1,1,1,R,R,1,1,V,V,OH,R,R,V,V,1,1,OH,R,R',
    'azucena': 'V,V,V,V,R,R,V,V,V,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,OH,3,R,2,2,2,2,OH,R,R',
    'natali': '1,1,1,1,3,R,2,2,2,2,2,R,R,1,1,1,1,1,3,R,2,2,2,2,OH,R,R,1,1,1,1,OH,3,R',
}


def _bloques(fechas):
    out, actual = [], []
    for f in sorted(fechas):
        if actual and (f - actual[-1]).days > 1:
            out.append(actual)
            actual = []
        actual.append(f)
    if actual:
        out.append(actual)
    return out


def aplicar(apps, schema_editor):
    Empleado = apps.get_model("asistencia", "Empleado")
    Horario = apps.get_model("asistencia", "Horario")
    PlanDia = apps.get_model("asistencia", "PlanDia")
    Sol = apps.get_model("asistencia", "SolicitudVacaciones")
    DiaLibre = apps.get_model("asistencia", "DiaLibre")
    Ajuste = apps.get_model("asistencia", "AjusteVacaciones")
    User = apps.get_model("auth", "User")
    admin = User.objects.filter(username__iexact="f.balderas@cruiseline.eu").first()
    turnos = {h.clave_plan: h for h in Horario.objects.exclude(clave_plan="")}
    if not turnos:
        return
    for nombre, valores in PLAN.items():
        e = Empleado.objects.filter(nombre__iexact=nombre, activo=True).first()
        if not e:
            continue
        valores = valores.split(",")
        hasta = DESDE + timedelta(days=len(valores) - 1)
        corte = e.vac_corte
        cuenta = 0  # días que cambian en el saldo (+ agregados, - quitados) desde la fecha de corte

        # 1) Planeación: turnos y descansos
        for i, v in enumerate(valores):
            f = DESDE + timedelta(days=i)
            if v == "V":
                pd = PlanDia.objects.filter(empleado=e, fecha=f).first()
                if not pd or not pd.horario_id:  # vacaciones en un día que estaba de descanso: queda como laborable
                    clave = "3" if f.weekday() == 5 else "1"
                    PlanDia.objects.update_or_create(empleado=e, fecha=f, defaults={
                        "horario": turnos.get(clave), "codigo": "", "valor": clave, "origen": "EXCEL"})
            elif v in turnos:
                PlanDia.objects.update_or_create(empleado=e, fecha=f, defaults={
                    "horario": turnos[v], "codigo": "", "valor": v, "origen": "EXCEL"})
            else:
                PlanDia.objects.update_or_create(empleado=e, fecha=f, defaults={
                    "horario": None, "codigo": v, "valor": "", "origen": "EXCEL"})

        # 2) Vacaciones que ya no están en el planning
        quieren = {DESDE + timedelta(days=i) for i, v in enumerate(valores) if v == "V"}
        for dl in DiaLibre.objects.filter(empleado=e, tipo="VACACIONES", fecha__range=(DESDE, hasta)).exclude(fecha__in=quieren):
            f = dl.fecha
            sol = Sol.objects.filter(empleado=e, estado="APROBADA", desde__lte=f, hasta__gte=f).first()
            dl.delete()
            if not sol:
                continue
            restantes = sorted(DiaLibre.objects.filter(
                empleado=e, tipo="VACACIONES", fecha__range=(sol.desde, sol.hasta)).values_list("fecha", flat=True))
            if corte and sol.hasta >= corte:
                cuenta -= 1
            if restantes:
                sol.desde, sol.hasta, sol.dias = restantes[0], restantes[-1], len(restantes)
            else:
                sol.estado = "CANCELADA"
                sol.respuesta = (MARCA + ": ya no está en el planning")[:300]
            sol.save()

        # 3) Vacaciones del planning que faltan
        faltan = [f for f in quieren if not DiaLibre.objects.filter(empleado=e, fecha=f, tipo="VACACIONES").exists()
                  and not Sol.objects.filter(empleado=e, estado__in=["APROBADA", "PENDIENTE"], desde__lte=f, hasta__gte=f).exists()]
        for b in _bloques(faltan):
            s = Sol.objects.create(
                empleado=e, desde=b[0], hasta=b[-1], dias=len(b), estado="APROBADA", comentario=MARCA,
                respuesta="Aprobadas en el planning de dirección general", creado_por=admin, resuelto_por=admin,
                resuelto_en=timezone.now(),
            )
            for f in b:
                DiaLibre.objects.update_or_create(empleado=e, fecha=f, defaults={
                    "tipo": "VACACIONES", "nota": f"Solicitud #{s.pk}", "creado_por": admin})
            if corte and b[-1] >= corte:
                cuenta += len(b)

        # 4) Conservar el saldo de la lista del 02/12
        if cuenta and corte and e.vac_quedan_corte is not None:
            antes = e.vac_quedan_corte
            e.vac_quedan_corte = antes + cuenta
            e.save(update_fields=["vac_quedan_corte"])
            Ajuste.objects.create(
                empleado_id=e.pk, fecha=timezone.localdate(), antes=antes, despues=e.vac_quedan_corte, usuario=admin,
                motivo=f"Planning de dirección: {'+' if cuenta > 0 else ''}{cuenta} día(s) de vacaciones registrados; "
                       "sus días disponibles no cambian (se conserva la lista del 02/12)",
            )


class Migration(migrations.Migration):
    dependencies = [("asistencia", "0052_rondin_recordatorio_1225")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
