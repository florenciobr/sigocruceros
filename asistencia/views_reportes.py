"""Reportes: diario, por periodo (detalle) y bonos. Todos exportables a Excel."""

from datetime import timedelta
from dataclasses import dataclass, field
from io import BytesIO

from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from .forms import PeriodoForm
from .models import Configuracion, Empleado
from .services.jornada import jornadas, resumen_bonos
from .utils import solo_rh, rh_o_contabilidad

DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]


def _hm(dt):
    return timezone.localtime(dt).strftime("%H:%M") if dt else ""


def _estado_txt(j):
    if j.dia_libre:
        return j.dia_libre.get_tipo_display()
    if not j.laborable:
        return "No laborable"
    if j.falta:
        return "FALTA"
    if j.pendiente:
        return "Sin entrada"
    return "Asistió"


def _fila_detalle(j):
    p = j.pausas
    return [
        j.fecha, DIAS[j.fecha.weekday()], j.empleado.numero, j.empleado.nombre, j.empleado.nombre_completo,
        j.horario.etiqueta_corta if j.horario else "", _estado_txt(j),
        _hm(j.entrada), j.minutos_tarde if j.retardo else "", "Sí" if j.retardo else "",
        "Sí" if j.retardo_grave else "",
        _hm(p["desc1"].inicio), _hm(p["desc1"].fin), p["desc1"].duracion_min if p["desc1"].tomada else "",
        p["desc1"].exceso_min or "",
        _hm(p["comida"].inicio), _hm(p["comida"].fin), p["comida"].duracion_min if p["comida"].tomada else "",
        p["comida"].exceso_min or "",
        _hm(p["desc2"].inicio), _hm(p["desc2"].fin), p["desc2"].duracion_min if p["desc2"].tomada else "",
        p["desc2"].exceso_min or "",
        _hm(j.salida), _hm(j.salida_programada) if j.salida else "",
        j.salida_antes_min or "", j.salida_despues_min or "", round(j.minutos_trabajados / 60, 2) if j.minutos_trabajados is not None else "",
        "; ".join(j.incidencias),
    ]


ENC_DETALLE = [
    "Fecha", "Día", "ID", "Nombre interno", "Nombre real", "Horario", "Estado",
    "Entrada", "Min. tarde", "Retardo", "Retardo >grave",
    "Desc.1 salió", "Desc.1 regresó", "Desc.1 min", "Desc.1 exceso",
    "Comida salió", "Comida regresó", "Comida min", "Comida exceso",
    "Desc.2 salió", "Desc.2 regresó", "Desc.2 min", "Desc.2 exceso",
    "Salida", "Salida programada", "Salió antes (min)", "Salió después (min)", "Horas netas", "Incidencias",
]


def _excel(nombre, hojas):
    """hojas: lista de (titulo, encabezados, filas)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    for titulo, enc, filas in hojas:
        ws = wb.create_sheet(titulo[:31])
        ws.append(enc)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="201D48")
            c.alignment = Alignment(wrap_text=True, vertical="center")
        for f in filas:
            ws.append(f)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for i, h in enumerate(enc, start=1):
            ancho = max([len(str(h))] + [len(str(f[i - 1])) for f in filas[:300] if i - 1 < len(f)])
            ws.column_dimensions[get_column_letter(i)].width = min(max(ancho + 2, 8), 60)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if hasattr(c.value, "year") and not hasattr(c.value, "hour"):
                    c.number_format = "DD/MM/YYYY"
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{nombre}.xlsx"'
    return resp


def _periodo(request):
    hoy = timezone.localdate()
    rapidos = PeriodoForm.periodos_rapidos(hoy)
    datos = request.GET.copy()
    if "desde" not in datos:
        datos["desde"], datos["hasta"] = rapidos[1][1].isoformat(), rapidos[1][2].isoformat()
    form = PeriodoForm(datos)
    return form, rapidos


def _empleados_periodo(form):
    c = form.cleaned_data
    if c.get("empleado"):
        return [c["empleado"]]
    # Activos + los que se dieron de baja dentro del periodo
    return list(
        Empleado.objects.filter(fecha_alta__lte=c["hasta"], checa_asistencia=True).exclude(fecha_baja__lt=c["desde"])
    )


@rh_o_contabilidad
def reporte_detalle(request):
    form, rapidos = _periodo(request)
    js = []
    if form.is_valid():
        c = form.cleaned_data
        js = [j for j in jornadas(_empleados_periodo(form), c["desde"], c["hasta"]) if j.laborable or j.entrada or j.dia_libre]
        if request.GET.get("solo_incidencias"):
            js = [j for j in js if j.incidencias]
        js.sort(key=lambda j: (j.fecha, j.empleado.clave_orden))
        if request.GET.get("excel"):
            return _excel(
                f"asistencia_{c['desde']}_{c['hasta']}",
                [("Detalle", ENC_DETALLE, [_fila_detalle(j) for j in js])],
            )
    return render(request, "asistencia/rh/reporte_detalle.html", {
        "form": form, "rapidos": rapidos, "jornadas": js, "query": request.GET.urlencode(),
    })


@solo_rh
def reporte_bonos(request):
    """Por defecto el mes actual. Arriba quienes pierden algún bono y abajo quienes conservan ambos."""
    hoy = timezone.localdate()
    r = {et: (d, h) for et, d, h in PeriodoForm.periodos_rapidos(hoy)}
    rapidos = [(et, *r[et]) for et in ("Mes actual", "Mes anterior", "Quincena actual", "Quincena anterior", "Esta semana")]
    datos = request.GET.copy()
    if "desde" not in datos:
        datos["desde"], datos["hasta"] = rapidos[0][1].isoformat(), rapidos[0][2].isoformat()
    form = PeriodoForm(datos)
    filas = todos = pierden = conservan = []
    solo = request.GET.get("solo") == "1"  # solo quienes pierden algún bono
    cfg = Configuracion.get()
    if form.is_valid():
        c = form.cleaned_data
        todos = resumen_bonos(_empleados_periodo(form), c["desde"], c["hasta"])
        pierden = [x for x in todos if x.pierde_puntualidad or x.pierde_despensa]
        conservan = [] if solo else [x for x in todos if not (x.pierde_puntualidad or x.pierde_despensa)]
        filas = pierden + conservan
        if request.GET.get("excel"):
            enc = [
                "ID", "No. Nomilínea", "Nombre interno", "Nombre real", "Faltas",
                f"Retardos más de {cfg.tolerancia_min} min", f"Retardos más de {cfg.retardo_grave_min} min",
                "Retardos en descansos", "Retardos en comida",
                "Bono puntualidad", "Motivo", "Bono despensa", "Motivo",
            ]
            datos = [
                [
                    r.empleado.numero, r.empleado.numero_nomina, r.empleado.nombre, r.empleado.nombre_completo,
                    r.faltas, r.retardos, r.retardos_graves, r.excesos_descanso, r.excesos_comida,
                    "PIERDE" if r.pierde_puntualidad else "Conserva", "; ".join(r.motivos_puntualidad),
                    "PIERDE" if r.pierde_despensa else "Conserva", "; ".join(r.motivos_despensa),
                ]
                for r in filas
            ]
            detalle = [
                [j.fecha, DIAS[j.fecha.weekday()], j.empleado.numero, j.empleado.nombre, j.empleado.nombre_completo, _hm(j.entrada_programada),
                 _hm(j.entrada), j.minutos_tarde, "Sí" if j.retardo_grave else ""]
                for j in jornadas([r.empleado for r in filas], c["desde"], c["hasta"]) if j.retardo
            ]
            return _excel(
                f"bonos_{c['desde']}_{c['hasta']}",
                [
                    ("Bonos", enc, datos),
                    ("Retardos", ["Fecha", "Día", "No. empleado", "Nombre interno", "Nombre real", "Hora programada", "Entrada", "Min. tarde", "Grave"], detalle),
                ],
            )
    return render(request, "asistencia/rh/reporte_bonos.html", {
        "form": form, "rapidos": rapidos, "filas": filas, "pierden": pierden, "conservan": conservan, "cfg": cfg,
        "query": request.GET.urlencode(),
        "total_empleados": len(todos),
        "pierden_p": sum(1 for r in todos if r.pierde_puntualidad),
        "pierden_d": sum(1 for r in todos if r.pierde_despensa),
        "filtro_etiqueta": "Solo quienes pierden algún bono", "solo": solo,
    })


TIPOS_RETARDO = {"AB": "Retardo", "ABC": "Súper retardo", "AUS": "Ausencia"}


@solo_rh
def reporte_retardos(request):
    """De cada trabajador: retardos, súper retardos y ausencias del periodo (por defecto, el mes actual).

    Salen de los códigos finales de Asistencia del mes: AB, ABC y AUS. Cada día cuenta en una sola columna.
    """
    from .services.asistencia_mensual import matriz
    from .services.incidencias import inicio_datos

    hoy = timezone.localdate()
    r = {et: (d, h) for et, d, h in PeriodoForm.periodos_rapidos(hoy)}
    rapidos = [(et, *r[et]) for et in ("Mes actual", "Mes anterior", "Quincena actual", "Quincena anterior", "Esta semana")]
    datos = request.GET.copy()
    if "desde" not in datos:
        datos["desde"], datos["hasta"] = rapidos[0][1].isoformat(), rapidos[0][2].isoformat()
    form = PeriodoForm(datos)
    solo = request.GET.get("solo") == "1"
    cfg = Configuracion.get()
    filas, total = [], {"retardos": 0, "super": 0, "ausencias": 0}
    if form.is_valid():
        c = form.cleaned_data
        inicio = inicio_datos()  # antes de la primera checada en SIGO no hay con qué contar ausencias
        for f in matriz(c["desde"], c["hasta"], _empleados_periodo(form)):
            dias = [{"fecha": x.fecha, "codigo": x.codigo, "tipo": TIPOS_RETARDO[x.codigo], "hora": x.hora, "nota": x.nota}
                    for x in f.celdas if x.codigo in TIPOS_RETARDO and not (inicio and x.fecha < inicio)]
            n = {k: sum(1 for d in dias if d["codigo"] == cod)
                 for k, cod in (("retardos", "AB"), ("super", "ABC"), ("ausencias", "AUS"))}
            for k in total:
                total[k] += n[k]
            if dias or not solo:
                filas.append({"empleado": f.empleado, "dias": dias, **n})
        if request.GET.get("excel"):
            persona = lambda e: [e.numero, e.numero_nomina, e.nombre, e.nombre_completo]  # noqa: E731
            enc = ["ID", "No. Nomilínea", "Nombre interno", "Nombre real"]
            return _excel(f"retardos_{c['desde']}_{c['hasta']}", [
                ("Resumen", enc + ["Retardos", "Súper retardos", "Ausencias"],
                 [persona(f["empleado"]) + [f["retardos"], f["super"], f["ausencias"]] for f in filas]
                 + [["", "", "", "TOTAL", total["retardos"], total["super"], total["ausencias"]]]),
                ("Días", enc + ["Fecha", "Día", "Tipo", "Entrada", "Nota"],
                 [persona(f["empleado"]) + [d["fecha"], DIAS[d["fecha"].weekday()], d["tipo"],
                                            "" if d["codigo"] == "AUS" else d["hora"], d["nota"]]
                  for f in filas for d in f["dias"]]),
            ])
    return render(request, "asistencia/rh/reporte_retardos.html", {
        "form": form, "rapidos": rapidos, "filas": filas, "total": total, "cfg": cfg, "solo": solo,
        "desde_min": cfg.tolerancia_min + 1, "query": request.GET.urlencode(),
        "filtro_etiqueta": "Solo quienes tienen retardos o ausencias",
    })


def _rapidos_historial(hoy):
    from datetime import timedelta

    base = PeriodoForm.periodos_rapidos(hoy)
    lunes = hoy - timedelta(days=hoy.weekday())
    return [("Hoy", hoy, hoy), ("Ayer", hoy - timedelta(days=1), hoy - timedelta(days=1)), base[0],
            ("Semana pasada", lunes - timedelta(days=7), lunes - timedelta(days=1))] + base[1:]


@solo_rh
def historial_empleado(request):
    """Historial de un empleado en el periodo que se elija: llegadas tarde, descansos tomados o no, salidas."""
    from .services.historial import historial

    hoy = timezone.localdate()
    rapidos = _rapidos_historial(hoy)
    datos = request.GET.copy()
    if "desde" not in datos:
        datos["desde"], datos["hasta"] = rapidos[5][1].isoformat(), rapidos[5][2].isoformat()  # mes actual
    form = PeriodoForm(datos, max_dias=370)
    form.fields["empleado"].empty_label = "— Elige un empleado —"
    h = None
    if form.is_valid() and form.cleaned_data.get("empleado"):
        c = form.cleaned_data
        h = historial(c["empleado"], c["desde"], c["hasta"], hoy)
        if request.GET.get("excel"):
            e, t = c["empleado"], h.t
            resumen = [
                ["Nombre interno", e.nombre], ["Nombre real", e.nombre_completo], ["ID", e.numero],
                ["No. Nomilínea", e.numero_nomina], ["Puesto", e.puesto],
                ["Periodo", f"{c['desde']:%d/%m/%Y} al {c['hasta']:%d/%m/%Y}"],
                ["Días laborables", t.dias_laborables], ["Asistencias", t.asistencias], ["Faltas", t.faltas],
                ["Retardos (AB)", t.retardos], ["Retardos mayores (ABC)", t.retardos_graves],
                ["Días que llegó tarde (cualquier minuto)", t.tarde_dias], ["Minutos tarde", t.tarde_min],
                ["Descanso 1 tomados", t.desc1_tomados], ["Descanso 1 no tomados", t.desc1_no],
                ["Descanso 2 tomados", t.desc2_tomados], ["Descanso 2 no tomados", t.desc2_no],
                ["Comida tomada", t.comida_tomada], ["Comida no registrada", t.comida_no],
                ["Veces que excedió descansos", t.desc_exceso_veces], ["Minutos excedidos en descansos", t.desc_min],
                ["Veces que excedió comida", t.comida_exceso_veces], ["Minutos excedidos en comida", t.comida_min],
                ["Total minutos excedidos", t.excedidos],
                ["Salidas antes de su hora", t.antes_dias], ["Minutos antes", t.antes_min],
                ["Salidas después de su hora", t.extra_dias], ["Minutos después", t.extra_min],
                ["Días sin registro de salida", t.sin_salida],
            ] + [[f"Días con código {k}", v] for k, v in sorted(t.dias_libres.items())]
            return _excel(
                f"historial_{e.nombre}_{c['desde']}_{c['hasta']}".replace(" ", "_"),
                [("Resumen", ["Concepto", "Valor"], resumen),
                 ("Detalle", ENC_DETALLE, [_fila_detalle(f["j"]) for f in h.filas])],
            )
    return render(request, "asistencia/rh/historial_empleado.html", {
        "form": form, "rapidos": rapidos, "h": h, "query": request.GET.urlencode(),
        "emp": h.empleado if h else None, "filas": h.filas if h else [], "t": h.t if h else None,
    })


# ------------------------------------------------------------------ Tiempos del mes


@dataclass
class ResumenTiempos:
    empleado: object
    dias: int = 0
    dias_tarde: int = 0
    tarde: int = 0           # minutos que llegó tarde (sin tolerancia)
    desc_mas: int = 0        # minutos de más en descansos
    desc_menos: int = 0      # minutos de menos en descansos
    desc_no: int = 0         # descansos que no tomó
    com_mas: int = 0
    com_menos: int = 0
    com_no: int = 0
    sal_antes: int = 0       # minutos que salió antes de su hora
    sal_despues: int = 0     # minutos que se quedó después de su hora
    sin_salida: int = 0
    # Conteos para los reportes por categoría
    a_tiempo: int = 0        # llegó dentro de la tolerancia (hasta el minuto 10)
    retardos: int = 0        # pasando la tolerancia (más de 10 min)
    tarde_tol: int = 0       # minutos después de la tolerancia (lo que pasa del minuto 10)
    graves: int = 0
    max_tarde: int = 0
    desc_tomados: int = 0
    desc_veces_mas: int = 0
    desc_veces_menos: int = 0
    desc_max: int = 0
    desc_min_total: int = 0
    com_tomadas: int = 0
    com_veces_mas: int = 0
    com_veces_menos: int = 0
    com_fuera: int = 0
    com_max: int = 0
    com_min_total: int = 0
    veces_antes: int = 0
    veces_despues: int = 0
    max_antes: int = 0
    detalle: list = field(default_factory=list)

    @property
    def desc_promedio(self):
        return round(self.desc_min_total / self.desc_tomados) if self.desc_tomados else 0

    @property
    def com_promedio(self):
        return round(self.com_min_total / self.com_tomadas) if self.com_tomadas else 0

    @property
    def excedido(self):
        """Tiempo que se le debe a la empresa: tarde + descansos y comida de más + salidas antes."""
        return self.tarde_tol + self.desc_mas + self.com_mas + self.sal_antes


def _dif_pausa(p):
    """(de más, de menos, no tomada) de una pausa terminada."""
    if not p.tomada:
        return 0, 0, 1
    if p.duracion_min is None or p.en_curso:
        return 0, 0, 0
    d = p.duracion_min - p.permitido_min
    return max(d, 0), max(-d, 0), 0


def tiempos_del_periodo(emps, desde, hasta):
    hoy = timezone.localdate()
    hasta = min(hasta, hoy - timedelta(days=1))  # el día de hoy aún no termina
    por = {e.id: ResumenTiempos(e) for e in emps if not e.solo_entrada_salida}
    tolerancia = Configuracion.get().tolerancia_min
    if hasta < desde:
        return []
    for j in jornadas([e for e in emps if e.id in por], desde, hasta):
        if not j.entrada or j.de_vacaciones or j.dia_libre:
            continue
        r = por[j.empleado.id]
        r.dias += 1
        fila = {"j": j, "tarde": j.minutos_tarde, "tarde_tol": max(0, j.minutos_tarde - tolerancia) if j.retardo else 0}
        if j.minutos_tarde:
            r.dias_tarde += 1
            r.tarde += j.minutos_tarde
            r.max_tarde = max(r.max_tarde, j.minutos_tarde)
        if j.retardo:
            r.retardos += 1
            r.tarde_tol += max(0, j.minutos_tarde - tolerancia)
        else:
            r.a_tiempo += 1
        r.graves += 1 if j.retardo_grave else 0
        for clave, pref in (("desc1", "desc"), ("desc2", "desc"), ("comida", "com")):
            p = j.pausas[clave]
            mas, menos, no = _dif_pausa(p)
            setattr(r, f"{pref}_mas", getattr(r, f"{pref}_mas") + mas)
            setattr(r, f"{pref}_menos", getattr(r, f"{pref}_menos") + menos)
            setattr(r, f"{pref}_no", getattr(r, f"{pref}_no") + no)
            setattr(r, f"{pref}_veces_mas", getattr(r, f"{pref}_veces_mas") + (1 if mas else 0))
            setattr(r, f"{pref}_veces_menos", getattr(r, f"{pref}_veces_menos") + (1 if menos else 0))
            if p.tomada and p.duracion_min is not None and not p.en_curso:
                if pref == "desc":
                    r.desc_tomados += 1
                    r.desc_min_total += p.duracion_min
                    r.desc_max = max(r.desc_max, p.duracion_min)
                else:
                    r.com_tomadas += 1
                    r.com_min_total += p.duracion_min
                    r.com_max = max(r.com_max, p.duracion_min)
            if pref == "com" and p.fuera_de_rango:
                r.com_fuera += 1
            fila[clave] = (mas, menos, no)
        if j.salida and j.salida_programada:
            dif = int((j.salida - j.salida_programada).total_seconds() // 60)
            if dif < 0:
                r.sal_antes += -dif
                r.veces_antes += 1
                r.max_antes = max(r.max_antes, -dif)
            else:
                r.sal_despues += dif
                r.veces_despues += 1 if dif else 0
            fila["salida"] = dif
        else:
            r.sin_salida += 1
            fila["salida"] = None
        r.detalle.append(fila)
    return [r for r in por.values() if r.dias]


def _hmin(m):
    if not m:
        return ""
    return f"{m // 60}:{m % 60:02d}"


def _periodo_mes(request):
    """Como _periodo, pero arranca en el mes actual (el día 1, en el mes anterior)."""
    hoy = timezone.localdate()
    rapidos = PeriodoForm.periodos_rapidos(hoy)
    datos = request.GET.copy()
    if "desde" not in datos:
        mes = rapidos[4] if hoy.day == 1 else rapidos[3]
        datos["desde"], datos["hasta"] = mes[1].isoformat(), mes[2].isoformat()
    return PeriodoForm(datos), rapidos, datos


SUMAS = ["dias", "dias_tarde", "tarde", "desc_mas", "desc_menos", "desc_no", "com_mas", "com_menos", "com_no",
         "sal_antes", "sal_despues", "sin_salida", "a_tiempo", "retardos", "tarde_tol", "graves", "desc_tomados", "desc_veces_mas",
         "desc_veces_menos", "desc_min_total", "com_tomadas", "com_veces_mas", "com_veces_menos", "com_fuera",
         "com_min_total", "veces_antes", "veces_despues"]
MAXIMOS = ["max_tarde", "desc_max", "com_max", "max_antes"]


def _total(filas):
    t = ResumenTiempos(None)
    for r in filas:
        for k in SUMAS:
            setattr(t, k, getattr(t, k) + getattr(r, k))
        for k in MAXIMOS:
            setattr(t, k, max(getattr(t, k), getattr(r, k)))
    return t


@solo_rh
def reporte_tiempos(request):
    """Tiempos del mes: de todos (una fila por persona) o de UNA persona, día por día, con el total excedido."""
    form, rapidos, datos = _periodo_mes(request)
    emp, dias, total, lista, todos = None, [], None, [], []
    solo = request.GET.get("solo") == "1"  # solo quienes llegaron tarde (después del minuto 10)
    if form.is_valid():
        c = form.cleaned_data
        lista = list(Empleado.objects.filter(fecha_alta__lte=c["hasta"], checa_asistencia=True, solo_entrada_salida=False)
                     .exclude(fecha_baja__lt=c["desde"]))
        emp = c.get("empleado")
        if not emp:
            todos = tiempos_del_periodo(lista, c["desde"], c["hasta"])
            todos.sort(key=lambda r: r.empleado.clave_orden)
            if solo:
                todos = [r for r in todos if r.tarde_tol]
            total = _total(todos)
            if request.GET.get("excel"):
                enc = ["ID", "No. Nomilínea", "Nombre interno", "Nombre real", "Días trabajados", "Llegó tarde después del min 10 (h:mm)",
                       "Descansos de más", "Descansos de menos", "Descansos no tomados", "Comida de más", "Comida de menos",
                       "Comidas no tomadas", "Salió antes", "Salió después", "Días sin salida", "Tiempo excedido"]

                def fila_x(r, e=None):
                    base = [e.numero, e.numero_nomina, e.nombre, e.nombre_completo] if e else ["", "", "TOTAL", ""]
                    return base + [r.dias, _hmin(r.tarde_tol), _hmin(r.desc_mas), _hmin(r.desc_menos), r.desc_no,
                                   _hmin(r.com_mas), _hmin(r.com_menos), r.com_no, _hmin(r.sal_antes), _hmin(r.sal_despues),
                                   r.sin_salida, _hmin(r.excedido)]
                return _excel(f"tiempos_todos_{c['desde']}_{c['hasta']}",
                              [("Todos", enc, [fila_x(r, r.empleado) for r in todos] + [fila_x(total)])])
        if emp:
            res = tiempos_del_periodo([emp], c["desde"], c["hasta"])
            total = res[0] if res else ResumenTiempos(emp)
            dias = [f for f in total.detalle if f["tarde_tol"]] if solo else total.detalle
            if request.GET.get("excel"):
                det = []
                for f in dias:
                    j, sal = f["j"], f["salida"]
                    det.append([j.fecha, DIAS[j.fecha.weekday()], _hm(j.entrada_programada), _hm(j.entrada), _hmin(f["tarde_tol"]),
                                *[("No tomó" if f[k][2] else _hmin(f[k][0])) for k in ("desc1", "comida", "desc2")],
                                *[_hmin(f[k][1]) for k in ("desc1", "comida", "desc2")],
                                _hm(j.salida_programada), _hm(j.salida),
                                _hmin(-sal) if sal is not None and sal < 0 else "", _hmin(sal) if sal and sal > 0 else ""])
                det.append(["TOTAL", "", "", "", _hmin(total.tarde_tol), _hmin(total.desc_mas), _hmin(total.com_mas), "",
                            _hmin(total.desc_menos), _hmin(total.com_menos), "", "", "", _hmin(total.sal_antes),
                            _hmin(total.sal_despues)])
                return _excel(f"tiempos_{emp.nombre}_{c['desde']}_{c['hasta']}", [
                    (emp.nombre[:28], ["Fecha", "Día", "Entrada programada", "Entrada", "Llegó tarde (después del min 10)",
                                       "Descanso 1 de más", "Comida de más", "Descanso 2 de más",
                                       "Descanso 1 de menos", "Comida de menos", "Descanso 2 de menos",
                                       "Salida programada", "Salida", "Salió antes", "Salió después"], det),
                ])
    idx = next((i for i, e in enumerate(lista) if emp and e.pk == emp.pk), None)
    base = f"desde={datos.get('desde')}&hasta={datos.get('hasta')}" + ("&solo=1" if solo else "")
    return render(request, "asistencia/rh/reporte_tiempos.html", {
        "form": form, "rapidos": rapidos, "emp": emp, "dias": dias, "total": total, "cfg": Configuracion.get(), "lista": lista,
        "todos": todos, "solo": solo,
        "anterior": lista[idx - 1] if idx else None,
        "siguiente": lista[idx + 1] if idx is not None and idx + 1 < len(lista) else None,
        "base": base, "query": f"{base}&empleado={emp.pk}" if emp else base,
    })


@rh_o_contabilidad
def reporte_incidencias(request):
    from datetime import date

    from .services import incidencias as inc

    hoy = timezone.localdate()
    try:
        ref = date.fromisoformat(request.GET.get("fecha") or "")
    except ValueError:
        ref = hoy
    ref = min(ref, hoy)
    ver = request.GET.get("ver", "mes")
    datos = inc.calcular(ref, ver, hoy)
    solo = request.GET.get("todos") != "1"
    filas = [f for f in datos["filas"] if f.con_incidencias] if solo else datos["filas"]
    a, b = datos["periodos"][datos["ver"]]
    if datos["ver"] == "anio":
        ant, sig = date(ref.year - 1, 1, 1), date(ref.year + 1, 1, 1)
    else:
        ant, sig = a - timedelta(days=1), b + timedelta(days=1)
    detalle = sorted(((f.empleado, d) for f in datos["filas"] for d in f.detalle), key=lambda x: (x[1].fecha, x[0].nombre))
    if request.GET.get("excel"):
        enc = ["ID", "No. Nomilínea", "Nombre interno", "Nombre real",
               "Quincena: faltas", "Quincena: justificadas", "Mes: faltas", "Mes: justificadas",
               "Año: faltas", "Año: justificadas", *[f"Año: {v}" for v in inc.JUSTIFICADAS.values()],
               f"Faltas últimos {inc.VENTANA_DIAS} días"]
        filas_x = [[f.empleado.numero, f.empleado.numero_nomina, f.empleado.nombre, f.empleado.nombre_completo,
                    f.quincena.faltas, f.quincena.justificadas, f.mes.faltas, f.mes.justificadas,
                    f.anio.faltas, f.anio.justificadas, *[f.anio.por_codigo.get(c, 0) for c in inc.JUSTIFICADAS],
                    len(f.faltas_30)] for f in filas]
        det = [[d.fecha, DIAS[d.fecha.weekday()], e.numero, e.nombre, e.nombre_completo, d.codigo,
                inc.JUSTIFICADAS.get(d.codigo, "Falta sin justificar"), d.nota,
                ", ".join(x.nombre_archivo for x in d.documentos) or ("" if d.codigo == "AUS" else "SIN JUSTIFICANTE")]
               for e, d in detalle]
        return _excel(f"incidencias_{a}_{b}", [
            ("Resumen", enc, filas_x),
            ("Detalle", ["Fecha", "Día", "No. empleado", "Nombre interno", "Nombre real", "Código", "Tipo", "Nota", "Justificante"], det),
        ])
    return render(request, "asistencia/rh/reporte_incidencias.html", {
        **datos, "filas": filas, "solo": solo, "ref": ref, "hoy": hoy, "desde": a, "hasta": b, "ant": ant,
        "sig": sig if sig <= hoy else None, "detalle": detalle, "justificadas": inc.JUSTIFICADAS,
        "limite": inc.LIMITE_FALTAS, "ventana_dias": inc.VENTANA_DIAS, "query": request.GET.urlencode(),
        "puede_editar": request.user.is_staff,
    })
