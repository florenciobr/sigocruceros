"""Planeación mensual: el Excel de RH con el turno de cada agente por día."""

import calendar
from datetime import date, timedelta

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from .models import CodigoDia, DiaLibre, Empleado, Horario, Importacion, PlanDia
from .services import planeacion as pl
from .services import planning_auto as auto
from .services.jornada import ResolutorHorarios
from .utils import entero, solo_empleado, solo_rh

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]
DIAS = ["L", "M", "M", "J", "V", "S", "D"]

# Colores como en el Excel de RH
# Colores del planning en pantalla (opción B) (el Excel que se descarga conserva los originales)
COLORES = {"R": "FFA726", "V": "7CC94A", "AUS": "E02020", "SUSP": "A8A8A8", "OH": "E02020", "I": "7FB2E5",
           "ABPP": "D9D2E9", "ABP": "D9D2E9"}
CORTO = "CFE0FA"  # jueves o viernes con una hora menos


def turno_txt(h, d):
    """Número de turno que se muestra en el planning, según su hora real de entrada.

    9:00 → 1 · 10:00 → 3 · 11:00 en adelante (p. ej. 12:00) → 2 · sábado y domingo trabajado → siempre 3.
    """
    if d.weekday() >= 5:
        return "3"
    if h.entrada.hour < 10:
        return "1"
    if h.entrada.hour < 11:
        return "3"
    return "2"


def mes_visible_agente(hoy):
    """Último mes que ve un agente: el actual; el siguiente, desde una semana antes de que termine el mes."""
    fin = hoy.replace(day=calendar.monthrange(hoy.year, hoy.month)[1])
    if hoy >= fin - timedelta(days=7):
        return fin + timedelta(days=1)
    return hoy.replace(day=1)


def _mes(request):
    hoy = timezone.localdate()
    try:
        a, m = (int(x) for x in (request.GET.get("mes") or request.POST.get("mes") or "").split("-"))
        return date(a, m, 1)
    except ValueError:
        return hoy.replace(day=1)


def cuadricula(ini, fin, empleados, auto_txt=False):
    """Celdas de la planeación (empleados × días). auto_txt: en días sin planeación muestra el turno automático."""
    dias = [ini + timedelta(days=i) for i in range((fin - ini).days + 1)]
    planes = {(p.empleado_id, p.fecha): p for p in PlanDia.objects.filter(fecha__range=(ini, fin)).select_related("horario")}
    res = ResolutorHorarios(empleados, ini, fin)
    manuales = {(c.empleado_id, c.fecha): c.codigo for c in CodigoDia.objects.filter(fecha__range=(ini, fin))}
    vacaciones = set(DiaLibre.objects.filter(fecha__range=(ini, fin), tipo=DiaLibre.VACACIONES)
                     .values_list("empleado_id", "fecha"))
    filas = []
    for e in empleados:
        celdas = []
        for d in dias:
            p = planes.get((e.id, d))
            # Desde el día de su baja (y antes de su ingreso) ya no aparece ni cuenta en los totales
            de_baja = bool(e.fecha_baja and d >= e.fecha_baja)
            activo = e.activo_en(d) and not de_baja
            h = None
            if not activo:
                celdas.append({"d": d, "txt": "", "fondo": "EEEEEE", "tip": "Baja" if de_baja else "Aún no ingresaba",
                               "horario": None, "corto": False, "codigo": "", "manual": False, "valor": ""})
                continue
            if p:
                txt, fondo = p.etiqueta, COLORES.get(p.codigo, "")
                h = res.horario(e, d) if not p.codigo else None
                tip = (f"{h.entrada:%H:%M}–{h.salida:%H:%M}" if h else p.get_codigo_display())
                if p.horario_id and e.tipo_horario == Empleado.FIJO and h and h.id != p.horario_id:
                    tip += " (horario fijo)"
                if h:
                    txt = turno_txt(h, d)
                cb = res.cambio(e, d)
                if cb:
                    txt = turno_txt(cb.horario, d)
                    tip = f"Cambió horario{' con ' + cb.con.nombre if cb.con else ''}: {cb.horario.etiqueta_corta}"
            elif activo:
                h = res.horario(e, d) if res.es_laborable(e, d) else None
                txt, fondo, tip = "", "", ("Automático: " + (f"{h.entrada:%H:%M}" if h else "descanso"))
                if auto_txt:
                    txt = turno_txt(h, d) if h else "D"
                    fondo = "" if h else COLORES["R"]
                    tip = f"{h.entrada:%H:%M}–{h.salida:%H:%M}" if h else "Descanso"
            else:
                txt, fondo, tip = "", "EEEEEE", "No trabajaba"
            codigo_celda = p.codigo if p else ("" if h or not activo else "R")
            # Lo puesto a mano en Asistencia (o vacaciones registradas) manda sobre la planeación
            m = manuales.get((e.id, d)) or ("V" if (e.id, d) in vacaciones else None)
            if m and m not in ("LAB", "A", "AB", "ABC", "RW", "OHW"):
                codigo_celda = m
                txt = {"V": "VAC", "R": "D"}.get(m, m)
                fondo = COLORES.get(m, "D9D9D9")
                tip = {"V": "Vacaciones", "R": "Descanso"}.get(m, f"Código {m}") + " (registrado en Asistencia)"
                h = None
            corto = bool(h and h.corto_de_id)
            if corto:
                fondo, tip = CORTO, tip + " · 1 hora menos porque trabaja el sábado"
            celdas.append({"d": d, "txt": txt, "fondo": fondo, "tip": tip, "horario": h, "corto": corto,
                           "codigo": codigo_celda,
                           "manual": p is not None and p.origen == "MANUAL",
                           "valor": (f"h:{p.horario_id}" if p and p.horario_id else (p.codigo if p else ""))})
        filas.append((e, celdas))
    return dias, filas, planes


@solo_rh
def planeacion(request):
    ini = _mes(request)
    fin = ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])
    volver = f"{reverse('planeacion')}?mes={ini:%Y-%m}"

    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "archivo":
            f = request.FILES.get("archivo")
            if not f:
                messages.error(request, "Elige el archivo.")
                return redirect(volver)
            imp = Importacion.objects.create(
                tipo=Importacion.PLANEACION, nombre_archivo=f.name, contenido=f.read(), subido_por=request.user
            )
            return redirect("planeacion_revisar", imp.pk)
        if accion == "celda":
            emp = get_object_or_404(Empleado, pk=request.POST.get("empleado"))
            f = date.fromisoformat(request.POST.get("fecha"))
            valor = request.POST.get("valor", "")
            if valor == "":
                PlanDia.objects.filter(empleado=emp, fecha=f).delete()
                messages.success(request, f"{emp.nombre} · {f:%d/%m}: sin planeación (horario automático).")
            else:
                h = Horario.objects.filter(pk=valor[2:]).first() if valor.startswith("h:") else None
                PlanDia.objects.update_or_create(
                    empleado=emp, fecha=f,
                    defaults={"horario": h, "codigo": "" if h else valor, "valor": "", "origen": "MANUAL",
                              "aus_automatico": False, "codigo_previo": "", "creado_por_aus": False},
                )
                messages.success(request, f"{emp.nombre} · {f:%d/%m}: planeación actualizada.")
            if f.weekday() == 5 and auto.ajustar_semanas([emp], [f]):
                messages.info(request, f"También se ajustó el horario de {emp.nombre} del jueves y viernes de esa semana.")
            return redirect(volver)

    empleados = list(Empleado.objects.filter(activo=True, fecha_alta__lte=fin, checa_asistencia=True, solo_entrada_salida=False).exclude(fecha_baja__lte=timezone.localdate()).exclude(fecha_baja__lt=ini)
                     .select_related("supervisora"))
    dias, filas, planes = cuadricula(ini, fin, empleados)
    # Los totales cuentan solo agentes (no supervisoras, administrativos, contador ni IT); el orden no cambia
    conteo = {}  # cuántos AGENTES hay en cada turno por día, según lo que muestra la cuadrícula
    for _e, celdas in (f for f in filas if f[0].es_agente):
        for c in celdas:
            if c["horario"] and c["txt"]:
                conteo.setdefault(c["d"], {}).setdefault(c["txt"], 0)
                conteo[c["d"]][c["txt"]] += 1
    turnos = list(Horario.objects.filter(activo=True).exclude(clave_plan="").order_by("clave_plan"))
    totales = [(t, [conteo.get(d, {}).get(t.clave_plan, 0) for d in dias]) for t in turnos if not t.corto_de_id]
    total_dia = [sum(conteo.get(d, {}).values()) for d in dias]
    anterior = (ini.replace(day=1) - timedelta(days=1)).replace(day=1)
    siguiente = fin + timedelta(days=1)
    mes_generar = ini if ini > timezone.localdate() else auto.fin_de_mes(timezone.localdate()) + timedelta(days=1)
    return render(request, "asistencia/rh/planeacion.html", {
        "mes_generar": mes_generar, "mes_generar_txt": MESES[mes_generar.month - 1],
        "ini": ini, "titulo": f"{MESES[ini.month - 1].capitalize()} {ini.year}", "dias": dias, "dsem": DIAS, "total_dia": total_dia,
        "filas": filas, "turnos": turnos, "totales": totales, "anterior": anterior, "siguiente": siguiente,
        "hay_plan": bool(planes), "secuencia": any(p.origen == auto.ORIGEN for p in planes.values()) and not any(p.origen == auto.GENERADO for p in planes.values()), "opciones": [c for c in PlanDia.CODIGOS if c[0]],
        "importaciones": Importacion.objects.filter(tipo=Importacion.PLANEACION)[:5],
    })


@solo_rh
def planeacion_generar(request):
    """Genera el planning de un mes en pasos: planning base (todos trabajan los sábados, sin guardar) → quiénes
    descansan 2 y 1 sábados → cuáles → se guarda."""
    hoy = timezone.localdate()
    actual = hoy.replace(day=1)
    siguiente = auto.fin_de_mes(hoy) + timedelta(days=1)
    ini = _mes(request) if (request.GET.get("mes") or request.POST.get("mes")) else siguiente
    if ini < actual:
        ini = siguiente
    personas, nunca, sabados = auto.personas_generador(ini)
    ids = {x.empleado.id for x in personas}
    datos = request.POST if request.method == "POST" else request.GET
    invertir = {i for i in map(entero, datos.getlist("inv")) if i in ids}
    titulo = f"{MESES[ini.month - 1]} {ini.year}"
    ctx = {"ini": ini, "titulo": titulo, "invertir": sorted(invertir), "personas": personas, "nunca": nunca, "sabados": sabados,
           "meses": [(m, MESES[m.month - 1]) for m in dict.fromkeys((actual, siguiente, ini))
                     if any(hoy < s <= auto.fin_de_mes(m) for s in auto.sabados_de(m))]}
    paso = request.POST.get("paso")
    if request.method == "POST" and sabados and paso in ("sabados", "generar"):
        cuantos = {i: 1 for i in map(entero, request.POST.getlist("uno")) if i in ids}
        cuantos |= {i: 2 for i in map(entero, request.POST.getlist("dos")) if i in ids}
        if paso == "generar":
            validos = {s.isoformat(): s for s in sabados}
            elegidos = {i: {validos[v] for v in request.POST.getlist(f"s{i}") if v in validos} for i in cuantos}
            auto.generar(ini, elegidos, invertir)
            n = [len(v) for v in elegidos.values()]
            messages.success(request, f"Planning de {titulo} generado: {sum(x >= 2 for x in n)} descansan 2 sábados, {n.count(1)} "
                                      f"descansan 1 y {len(personas) - sum(x > 0 for x in n)} trabajan todos.")
            return redirect(f"{reverse('planeacion')}?mes={ini:%Y-%m}")
        propuesta = auto.repartir(personas, sabados, cuantos)
        filas = []
        for x in personas:
            n = cuantos.get(x.empleado.id)
            if n:
                filas.append({"e": x.empleado, "n": n, "celdas": [
                    {"s": s, "vac": s in x.vacaciones, "fijo": s in x.fijos, "on": s in propuesta.get(x.empleado.id, ()),
                     "previo": s in x.previos} for s in sabados]})
        ctx |= {"filas": filas, "cuantos": cuantos, "paso2": True,
                "trabajarian": [(x.empleado, sorted(x.previos)) for x in personas if x.previos and x.empleado.id not in cuantos],
                "base": [(s, sum(s not in x.vacaciones and s not in x.fijos for x in personas)) for s in sabados]}
    elif paso == "quienes":
        ctx["paso1"] = True
    elif sabados:
        # Planning base, con la última semana y media anterior para comprobar la secuencia
        desde = min(ini, auto.lunes_de(ini) - timedelta(days=7))
        fin = auto.fin_de_mes(ini)
        empleados = sorted(auto.empleados_del_mes(ini, fin), key=lambda e: e.clave_orden)
        dias, filas, _ = auto.borrador(ini, invertir, lambda: cuadricula(desde, fin, empleados))
        rotan = {x.empleado.id for x in personas if x.empleado.tipo_horario != Empleado.FIJO}
        ctx |= {"dias": dias, "dsem": DIAS, "base_filas": [
            {"e": e, "celdas": celdas, "inv": e.id in invertir, "rota": e.id in rotan,
             "query": "&".join([f"mes={ini:%Y-%m}"] + [f"inv={i}" for i in sorted(invertir ^ {e.id})])} for e, celdas in filas]}
    return render(request, "asistencia/rh/planeacion_generar.html", ctx)


@solo_rh
def planeacion_plantilla(request):
    """Excel para llenar la planeación del mes, ya con los nombres, las fechas y lo que esté cargado."""
    from django.http import HttpResponse

    ini = _mes(request)
    fin = ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])
    contenido = pl.plantilla(ini, fin)
    resp = HttpResponse(contenido, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="planeacion-{ini:%Y-%m}.xlsx"'
    return resp


@solo_rh
def planeacion_revisar(request, pk):
    imp = get_object_or_404(Importacion, pk=pk, tipo=Importacion.PLANEACION)
    hoja = request.POST.get("hoja") or request.GET.get("hoja")
    an = pl.analizar(bytes(imp.contenido), hoja)
    empleados = list(Empleado.objects.filter(activo=True))
    if request.method == "POST" and request.POST.get("accion") == "aplicar" and not an.errores:
        incluir = set(request.POST.getlist("incluir"))
        asignar = {}
        for col in an.sin_empleado:
            v = request.POST.get(f"asignar_{col.clave}")
            if v:
                asignar[col.clave] = next((e for e in empleados if str(e.pk) == v), None)
        n_emp, n_dias = pl.aplicar(an, incluir, {k: v for k, v in asignar.items() if v})
        imp.estado, imp.importados = Importacion.APLICADA, n_dias
        imp.fecha_min, imp.fecha_max = an.desde, an.hasta
        imp.save()
        messages.success(request, f"Planeación de «{an.hoja}» cargada: {n_emp} empleados, {n_dias} días.")
        return redirect(f"{reverse('planeacion')}?mes={an.desde:%Y-%m}")
    return render(request, "asistencia/rh/planeacion_revisar.html", {
        "imp": imp, "an": an, "empleados": empleados,
    })


DIAS_L = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


@solo_empleado
def planning(request):
    """Vista del agente: su planeación por semana y la de todos los compañeros (solo consulta)."""
    yo = request.user.empleado
    ini = _mes(request)
    hoy = timezone.localdate()
    tope = mes_visible_agente(hoy)
    if ini > tope and not request.user.is_staff:
        messages.info(request, "El planning del mes siguiente se publica una semana antes de que termine el mes.")
        return redirect(f"{reverse('planning')}?mes={tope:%Y-%m}")
    fin = ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])
    con_plan = set(PlanDia.objects.filter(fecha__range=(ini, fin)).values_list("empleado_id", flat=True))
    empleados = [
        e for e in Empleado.objects.filter(activo=True, fecha_alta__lte=fin, checa_asistencia=True, solo_entrada_salida=False).exclude(fecha_baja__lte=timezone.localdate()).exclude(fecha_baja__lt=ini)
        .select_related("supervisora")
        if e.id in con_plan or e.id == yo.id or (not con_plan and e.captura_puntos)
    ]
    dias, filas, _ = cuadricula(ini, fin, empleados, auto_txt=True)
    mis = next((c for e, c in filas if e.id == yo.id), [])
    # Resumen por semana (lunes a domingo) de lo mío
    semanas = []
    for c in mis:
        if c["d"].weekday() == 0 or not semanas:
            semanas.append({"desde": c["d"], "hasta": c["d"], "entradas": {}, "descansos": [], "otros": [], "fines": [], "cortos": []})
        s = semanas[-1]
        s["hasta"] = c["d"]
        dia_txt = f"{DIAS_L[c['d'].weekday()]} {c['d'].day}"
        if c["horario"] and c["codigo"] == "":
            if c["corto"]:
                s["cortos"].append(f"{dia_txt} ({c['horario'].entrada:%H:%M} a {c['horario'].salida:%H:%M})")
            elif c["d"].weekday() < 5:
                k = f"{c['horario'].entrada:%H:%M}"
                s["entradas"][k] = s["entradas"].get(k, 0) + 1
            else:
                s["fines"].append(f"{dia_txt} ({c['horario'].entrada:%H:%M})")
        elif c["codigo"] == "R":
            s["descansos"].append(dia_txt)
        elif c["codigo"]:
            s["otros"].append(f"{ {'OH': 'Festivo', 'V': 'Vacaciones', 'SUSP': 'Suspensión', 'AUS': 'Ausencia', 'I': 'Incapacidad'}.get(c['codigo'], c['txt'])} {dia_txt}")
    for s in semanas:
        s["entra"] = max(s["entradas"], key=s["entradas"].get) if s["entradas"] else ""
        s["mixta"] = len(s["entradas"]) > 1
        s["actual"] = s["desde"] <= timezone.localdate() <= s["hasta"]
    hoy = timezone.localdate()
    turnos = list(Horario.objects.filter(activo=True, corto_de=None).exclude(clave_plan="").order_by("clave_plan"))
    return render(request, "asistencia/portal/planning.html", {
        "ini": ini, "titulo": f"{MESES[ini.month - 1].capitalize()} {ini.year}", "dias": dias, "dsem": DIAS,
        "filas": filas, "yo": yo, "semanas": semanas, "turnos": turnos, "hoy": hoy, "hay_plan": bool(con_plan),
        "anterior": (ini - timedelta(days=1)).replace(day=1),
        "siguiente": fin + timedelta(days=1) if (fin + timedelta(days=1) <= tope or request.user.is_staff) else None,
    })
