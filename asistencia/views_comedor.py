"""Comedor: portal del empleado y pantallas de administración."""

from datetime import date, timedelta
from io import BytesIO

from django.contrib import messages
from django.db.models import F
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Configuracion, Empleado, MenuDia, PedidoComida, lunes_de
from .services import comedor as com
from .services.festivos import nombre as festivo_de
from .utils import entero, objeto_o_404, rh_o_contabilidad, solo_empleado


CAMPOS_MENU = ["platillo_1", "platillo_2", "platillo_3", "guarnicion_1", "guarnicion_2", "guarnicion_3"]


def _fecha(s, default):
    try:
        return date.fromisoformat(s) if s else default
    except ValueError:
        return default


# ------------------------------------------------------------------ Empleado

@solo_empleado
def mi_comida(request):
    emp = request.empleado
    cfg = Configuracion.get()
    hoy = timezone.localdate()
    ahora = timezone.now()
    com.cerrar_sin_minimo(ahora, cfg)
    fin = lunes_de(hoy) + timedelta(days=13)
    menus = [m for m in MenuDia.objects.filter(fecha__gte=hoy, fecha__lte=fin) if com.es_dia_comedor(m.fecha)]
    minimos = com.minimos([m.fecha for m in menus], ahora, cfg)
    sin_minimo = {p.fecha: p for p in PedidoComida.objects.filter(
        empleado=emp, estado=PedidoComida.CANCELADO, nota__startswith=com.NOTA_MINIMO, fecha__gte=hoy, fecha__lte=fin)}
    mios = {
        p.fecha: p for p in PedidoComida.objects.filter(
            empleado=emp, estado=PedidoComida.ACTIVO, extra=False, fecha__gte=hoy, fecha__lte=fin
        )
    }
    extras = {}
    for p in PedidoComida.objects.filter(empleado=emp, estado=PedidoComida.ACTIVO, extra=True, fecha__gte=hoy, fecha__lte=fin):
        extras[p.fecha] = extras.get(p.fecha, 0) + 1
    dias = [{
        "menu": m, "pedido": mios.get(m.fecha), "extras": extras.get(m.fecha, 0),
        "abierto": com.abierto(m.fecha, ahora, cfg), "limite": com.limite(m.fecha, cfg), "hoy": m.fecha == hoy,
        "minimo": minimos[m.fecha], "sin_minimo": sin_minimo.get(m.fecha),
    } for m in menus]
    q_ini, q_fin = com.quincena(hoy)
    linea = (com.resumen_nomina(q_ini, q_fin, emp, pago_aparte=emp.comida_pago_aparte) or [None])[0]
    # Mis pedidos por periodo (por defecto, la quincena)
    tipo = request.GET.get("ver", "quincena")
    if tipo not in ("dia", "semana", "quincena", "mes"):
        tipo = "quincena"
    ref = _fecha(request.GET.get("fecha"), hoy)
    p_desde, p_hasta = com.rango_periodo(tipo, ref)
    pedidos, total = com.mis_pedidos(emp, p_desde, p_hasta)
    if tipo == "dia":
        ant, sig = ref - timedelta(days=1), ref + timedelta(days=1)
    elif tipo == "semana":
        ant, sig = ref - timedelta(days=7), ref + timedelta(days=7)
    else:
        ant, sig = p_desde - timedelta(days=1), p_hasta + timedelta(days=1)
    return render(request, "asistencia/portal/mi_comida.html", {
        "dias": dias, "cfg": cfg, "q_ini": q_ini, "q_fin": q_fin, "linea": linea,
        "ver": tipo, "ref": ref, "p_desde": p_desde, "p_hasta": p_hasta, "pedidos": pedidos, "total": total,
        "subsidiadas": sum(1 for p in pedidos if not p.extra), "extras": sum(1 for p in pedidos if p.extra),
        "ant": ant, "sig": sig,
    })


@require_POST
@solo_empleado
def pedir_comida(request):
    f = _fecha(request.POST.get("fecha"), None)
    try:
        if not f:
            raise com.ErrorComedor("Fecha inválida.")
        ya = com.pedido_activo(request.empleado, f)
        p = com.pedir(
            request.empleado, f, request.user, request.POST.get("platillo", ""),
            request.POST.get("guarnicion1", ""), request.POST.get("guarnicion2", ""),
        )
        if ya:
            messages.success(request, f"Cambiaste tu comida del {f:%d/%m/%Y}: {p.platillo}.")
        else:
            messages.success(
                request,
                f"Comida pedida para el {f:%d/%m/%Y}: {p.platillo}. Se descontarán ${Configuracion.get().comida_precio} de tu nómina.",
            )
    except com.ErrorComedor as e:
        messages.error(request, str(e))
    return redirect("mi_comida")


@require_POST
@solo_empleado
def cancelar_mi_comida(request, pk):
    p = get_object_or_404(PedidoComida, pk=pk, empleado=request.empleado, extra=False)
    try:
        com.cancelar(p, request.user)
        messages.success(request, f"Pedido del {p.fecha:%d/%m/%Y} cancelado.")
    except com.ErrorComedor as e:
        messages.error(request, str(e))
    return redirect("mi_comida")


# ------------------------------------------------------------------ Administración

@rh_o_contabilidad
def menu_semanal(request):
    hoy = timezone.localdate()
    defecto = lunes_de(hoy) + (timedelta(days=7) if hoy.weekday() >= 3 else timedelta(0))
    lunes = lunes_de(_fecha(request.GET.get("semana") or request.POST.get("semana"), defecto))
    cfg = Configuracion.get()
    dias = com.semana(lunes, cfg)
    existentes = {m.fecha: m for m in MenuDia.objects.filter(fecha__in=dias)}
    if request.method == "POST":
        guardados = borrados = 0
        from .services.festivos import nombre as festivo

        for d in dias:
            if festivo(d):
                continue  # descanso obligatorio: no hay comedor
            k = d.isoformat()
            vals = {c: request.POST.get(f"{c}_{k}", "").strip()[:150] for c in CAMPOS_MENU}
            platillos = [v for v in (vals["platillo_1"], vals["platillo_2"], vals["platillo_3"]) if v]
            guarns = [v for v in (vals["guarnicion_1"], vals["guarnicion_2"], vals["guarnicion_3"]) if v]
            m = existentes.get(d)
            if platillos:
                datos = {"platillo_1": "", "platillo_2": "", "platillo_3": "", "guarnicion_1": "", "guarnicion_2": "", "guarnicion_3": ""}
                for i, v in enumerate(platillos, 1):
                    datos[f"platillo_{i}"] = v
                for i, v in enumerate(guarns, 1):
                    datos[f"guarnicion_{i}"] = v
                MenuDia.objects.update_or_create(fecha=d, defaults={**datos, "actualizado_por": request.user})
                guardados += 1
            elif m:
                if PedidoComida.objects.filter(fecha=d, estado=PedidoComida.ACTIVO).exists():
                    messages.warning(request, f"No se quitó el menú del {d:%d/%m} porque ya tiene pedidos.")
                else:
                    m.delete()
                    borrados += 1
        messages.success(request, f"Menú guardado: {guardados} día(s)." + (f" Se quitaron {borrados}." if borrados else ""))
        return redirect(f"{reverse('menu_semanal')}?semana={lunes.isoformat()}")
    from .services.festivos import nombre as festivo

    filas = [{"fecha": d, "menu": existentes.get(d), "festivo": festivo(d)} for d in dias]
    conteos = {}
    for p in PedidoComida.objects.filter(fecha__in=dias, estado=PedidoComida.ACTIVO):
        conteos[p.fecha] = conteos.get(p.fecha, 0) + 1
    for f in filas:
        f["pedidos"] = conteos.get(f["fecha"], 0)
    return render(request, "asistencia/rh/comedor_menu.html", {
        "filas": filas, "lunes": lunes, "anterior": lunes - timedelta(days=7), "siguiente": lunes + timedelta(days=7),
        "es_esta": lunes == lunes_de(hoy),
    })


@rh_o_contabilidad
def pedidos_dia(request):
    hoy = timezone.localdate()
    f = _fecha(request.GET.get("fecha") or request.POST.get("fecha"), hoy)
    com.cerrar_sin_minimo()
    if request.method == "POST" and request.POST.get("accion") == "reactivar":
        n = com.reactivar_dia(f, request.user)
        messages.success(request, f"Se reactivaron {n} pedido(s) del {f:%d/%m}: este día sí se pide al comedor.")
        return redirect(f"{reverse('pedidos_dia')}?fecha={f.isoformat()}")
    if request.method == "POST":
        emp = objeto_o_404(Empleado, request.POST.get("empleado"))
        extra = bool(request.POST.get("extra"))
        try:
            com.pedir(
                emp, f, request.user, request.POST.get("platillo", ""), request.POST.get("guarnicion1", ""),
                request.POST.get("guarnicion2", ""), por_rh=True, extra=extra, nota=request.POST.get("nota", ""),
            )
            messages.success(request, f"Comida {'extra ' if extra else ''}registrada/actualizada para {emp.nombre}.")
        except com.ErrorComedor as e:
            messages.error(request, str(e))
        return redirect(f"{reverse('pedidos_dia')}?fecha={f.isoformat()}")
    menu = MenuDia.objects.filter(fecha=f).first()
    pedidos = list(PedidoComida.objects.filter(fecha=f).select_related("empleado", "creado_por", "cancelado_por"))
    activos = [p for p in pedidos if p.estado == PedidoComida.ACTIVO]
    if request.GET.get("excel"):
        return redirect(f"{reverse('reporte_comedor')}?tipo=dia&fecha={f.isoformat()}&excel=1")
    con_pedido = {p.empleado_id for p in activos if not p.extra}
    editar = next((p for p in activos if p.pk == entero(request.GET.get("editar"))), None)
    platillos, guarniciones = com.opciones(editar, menu) if editar else ([], [])
    return render(request, "asistencia/rh/comedor_pedidos.html", {
        "fecha": f, "menu": menu, "activos": activos, "cancelados": [p for p in pedidos if p.estado != PedidoComida.ACTIVO],
        "empleados": Empleado.objects.filter(activo=True), "con_pedido": con_pedido,
        "abierto": com.abierto(f), "limite": com.limite(f), "ayer": f - timedelta(days=1), "manana": f + timedelta(days=1),
        "es_hoy": f == hoy, "cfg": Configuracion.get(), "dia_comedor": com.es_dia_comedor(f),
        "festivo": festivo_de(f),
        "editar": editar, "ed_platillos": platillos, "ed_guarniciones": guarniciones,
        "minimo": com.minimos([f])[f],
        "cancelados_minimo": sum(1 for p in pedidos if p.estado != PedidoComida.ACTIVO and p.nota.startswith(com.NOTA_MINIMO)),
    })


@require_POST
@rh_o_contabilidad
def editar_comida_rh(request, pk):
    """Corrige un pedido ya hecho: otro platillo, agregar, cambiar o quitar guarniciones, o la nota."""
    p = get_object_or_404(PedidoComida, pk=pk)
    url = f"{reverse('pedidos_dia')}?fecha={p.fecha.isoformat()}"
    try:
        p = com.editar(p, request.POST.get("platillo", ""), request.POST.get("guarnicion1", ""),
                       request.POST.get("guarnicion2", ""), request.POST.get("nota", ""))
        detalle = ", ".join(x for x in (p.platillo, p.guarnicion1, p.guarnicion2) if x)
        messages.success(request, f"Pedido de {p.empleado.nombre} actualizado: {detalle}." + (
            "" if com.abierto(p.fecha) else " Si ya enviaste el PDF al comedor, descárgalo y envíalo de nuevo."))
    except com.ErrorComedor as e:
        messages.error(request, str(e))
    return redirect(url)


@require_POST
@rh_o_contabilidad
def cancelar_comida_rh(request, pk):
    p = get_object_or_404(PedidoComida, pk=pk)
    try:
        com.cancelar(p, request.user, por_rh=True)
        messages.success(request, f"Pedido de {p.empleado.nombre} cancelado.")
    except com.ErrorComedor as e:
        messages.error(request, str(e))
    return redirect(f"{reverse('pedidos_dia')}?fecha={p.fecha.isoformat()}")


@rh_o_contabilidad
def pedidos_semana(request):
    """Un empleado, una semana: ver el menú y anotar comidas por adelantado (incluidas extras)."""
    hoy = timezone.localdate()
    cfg = Configuracion.get()
    defecto = lunes_de(hoy) + (timedelta(days=7) if hoy.weekday() >= 4 else timedelta(0))
    lunes = lunes_de(_fecha(request.GET.get("semana") or request.POST.get("semana"), defecto))
    emp_id = request.GET.get("empleado") or request.POST.get("empleado")
    emp = Empleado.objects.filter(pk=entero(emp_id)).first() if entero(emp_id) else None
    url = f"{reverse('pedidos_semana')}?semana={lunes.isoformat()}" + (f"&empleado={emp.pk}" if emp else "")
    if request.method == "POST" and emp:
        f = _fecha(request.POST.get("fecha"), None)
        try:
            cant = int(request.POST.get("cantidad", "1"))
        except ValueError:
            cant = 0
        try:
            if not f:
                raise com.ErrorComedor("Fecha inválida.")
            nuevos = com.agregar_comidas(
                emp, f, cant, request.user, request.POST.get("platillo", ""), request.POST.get("guarnicion1", ""),
                request.POST.get("guarnicion2", ""), nota=request.POST.get("nota", ""),
            )
            total = sum(p.precio for p in nuevos)
            messages.success(request, f"{len(nuevos)} comida(s) anotada(s) a {emp.nombre} para el {f:%d/%m} (${total}).")
        except com.ErrorComedor as e:
            messages.error(request, str(e))
        return redirect(url)
    dias = []
    if emp:
        fechas = com.semana(lunes, cfg)
        menus = {m.fecha: m for m in MenuDia.objects.filter(fecha__in=fechas)}
        pedidos = PedidoComida.objects.filter(empleado=emp, fecha__in=fechas, estado=PedidoComida.ACTIVO).order_by("extra", "creado")
        por_dia = {}
        for p in pedidos:
            por_dia.setdefault(p.fecha, []).append(p)
        for d in fechas:
            lst = por_dia.get(d, [])
            dias.append({
                "fecha": d, "menu": menus.get(d), "pedidos": lst, "abierto": com.abierto(d, None, cfg),
                "limite": com.limite(d, cfg), "subtotal": sum(p.precio for p in lst),
                "tiene_normal": any(not p.extra for p in lst),
            })
    return render(request, "asistencia/rh/comedor_semana.html", {
        "emp": emp, "empleados": Empleado.objects.filter(activo=True), "lunes": lunes, "dias": dias, "cfg": cfg,
        "anterior": lunes - timedelta(days=7), "siguiente": lunes + timedelta(days=7),
        "total": sum(d["subtotal"] for d in dias), "comidas": sum(len(d["pedidos"]) for d in dias),
    })


@require_POST
@rh_o_contabilidad
def cancelar_comida_semana(request, pk):
    p = get_object_or_404(PedidoComida, pk=pk)
    try:
        com.cancelar(p, request.user, por_rh=True)
        messages.success(request, f"Comida del {p.fecha:%d/%m} cancelada.")
    except com.ErrorComedor as e:
        messages.error(request, str(e))
    return redirect(f"{reverse('pedidos_semana')}?semana={lunes_de(p.fecha).isoformat()}&empleado={p.empleado_id}")


@rh_o_contabilidad
def reporte_comedor(request):
    com.cerrar_sin_minimo()
    hoy = timezone.localdate()
    tipo = request.GET.get("tipo", "dia")
    if tipo not in ("dia", "semana", "quincena", "mes", "rango"):
        tipo = "dia"
    ref = _fecha(request.GET.get("fecha"), hoy)
    if tipo == "rango":
        desde = _fecha(request.GET.get("desde"), hoy)
        hasta = _fecha(request.GET.get("hasta"), desde)
        if hasta < desde:
            desde, hasta = hasta, desde
        if (hasta - desde).days > 62:
            hasta = desde + timedelta(days=62)
    else:
        desde, hasta = com.rango_periodo(tipo, ref)
    rep = com.reporte(desde, hasta)
    if request.GET.get("pdf"):
        nombre = f"comidas_{desde.isoformat()}" + (f"_al_{hasta.isoformat()}" if hasta != desde else "")
        resp = HttpResponse(com.pdf_comedor(rep), content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="{nombre}.pdf"'
        return resp
    if request.GET.get("excel"):
        nombre = f"comedor_{desde.isoformat()}" + (f"_al_{hasta.isoformat()}" if hasta != desde else "")
        resp = HttpResponse(com.excel_reporte(rep), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = f'attachment; filename="{nombre}.xlsx"'
        return resp
    # Navegación anterior / siguiente
    if tipo == "dia":
        ant, sig = ref - timedelta(days=1), ref + timedelta(days=1)
    elif tipo == "semana":
        ant, sig = ref - timedelta(days=7), ref + timedelta(days=7)
    elif tipo == "quincena":
        ant, sig = desde - timedelta(days=1), hasta + timedelta(days=1)
    elif tipo == "mes":
        ant, sig = desde - timedelta(days=1), hasta + timedelta(days=1)
    else:
        ant = sig = None
    semanas = []
    for lunes, dias in rep.semanas():
        filas = []
        for etiqueta, emp, por_dia in rep.filas:
            if "(extra)" in etiqueta and not any(d in por_dia for d in dias):
                continue
            filas.append({"etiqueta": etiqueta, "extra": "(extra)" in etiqueta,
                          "celdas": [por_dia.get(d) for d in dias]})
        semanas.append({"lunes": lunes, "dias": dias, "filas": filas,
                        "conteos": [rep.conteos[d] for d in dias], "menus": [rep.menus.get(d) for d in dias]})
    return render(request, "asistencia/rh/comedor_reporte.html", {
        "tipo": tipo, "ref": ref, "desde": desde, "hasta": hasta, "semanas": semanas, "ant": ant, "sig": sig,
        "total": sum(c["total"] for c in rep.conteos.values()), "query": request.GET.urlencode(),
    })


@rh_o_contabilidad
def comedor_nomina(request):
    com.cerrar_sin_minimo()
    hoy = timezone.localdate()
    q_ini, q_fin = com.quincena(hoy)
    desde = _fecha(request.GET.get("desde"), q_ini)
    hasta = _fecha(request.GET.get("hasta"), q_fin)
    if hasta < desde:
        desde, hasta = hasta, desde
    lineas = com.resumen_nomina(desde, hasta)
    total = sum((l.total for l in lineas), start=0)
    if request.GET.get("excel"):
        detalle = [
            [p.fecha, p.empleado.numero_nomina, p.empleado.numero, p.empleado.nombre_completo, "Extra" if p.extra else "Normal", float(p.precio)]
            for p in PedidoComida.objects.filter(estado=PedidoComida.ACTIVO, fecha__range=(desde, hasta),
                                                 empleado__comida_pago_aparte=False).select_related("empleado").order_by("fecha", F("empleado__orden").asc(nulls_last=True), "empleado__fecha_alta")
        ]
        return _excel(f"comedor_nomina_{desde}_{hasta}", [
            ("Descuentos", ["No. trabajador (Nomilínea)", "ID", "Nombre real", "Nombre interno", "Comidas subsidiadas",
                            "Importe subsidiadas", "Comidas extra", "Importe extras", "Total a descontar"], [
                [l.empleado.numero_nomina, l.empleado.numero, l.empleado.nombre_completo, l.empleado.nombre,
                 l.subsidiadas, float(l.total_subsidiadas), l.extras, float(l.total_extras), float(l.total)]
                for l in lineas
            ] + [["", "", "", "TOTAL", sum(l.subsidiadas for l in lineas), float(sum((l.total_subsidiadas for l in lineas), start=0)),
                  sum(l.extras for l in lineas), float(sum((l.total_extras for l in lineas), start=0)), float(total)]]),
            ("Detalle", ["Fecha", "No. trabajador (Nomilínea)", "ID", "Nombre real", "Tipo", "Importe"], detalle),
        ], dinero=True)
    a_ini, a_fin = com.quincena_anterior(hoy)
    return render(request, "asistencia/rh/comedor_nomina.html", {
        "lineas": lineas, "desde": desde, "hasta": hasta, "total": total,
        "rapidos": [("Quincena actual", q_ini, q_fin), ("Quincena anterior", a_ini, a_fin)],
        "sin_nomina": [l for l in lineas if not l.empleado.numero_nomina],
        "aparte": com.resumen_nomina(desde, hasta, pago_aparte=True),
    })


@rh_o_contabilidad
def comidas_semana_excel(request):
    """Descarga la semana de comidas con el formato de la hoja «COMIDAS» del comedor."""
    from .services.comedor_excel import libro_semana

    hoy = timezone.localdate()
    defecto = lunes_de(hoy) + (timedelta(days=7) if hoy.weekday() >= 4 else timedelta(0))
    lunes = lunes_de(_fecha(request.GET.get("semana"), defecto))
    contenido, nombre = libro_semana(lunes)
    resp = HttpResponse(contenido, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{nombre}.xlsx"'
    return resp


def _excel(nombre, hojas, dinero=False):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    for titulo, enc, filas in hojas:
        ws = wb.create_sheet(titulo[:31])
        ws.append(enc)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="201D48")
        for f in filas:
            ws.append(f)
        for i, h in enumerate(enc, start=1):
            ancho = max([len(str(h))] + [len(str(f[i - 1])) for f in filas if i - 1 < len(f)])
            ws.column_dimensions[get_column_letter(i)].width = min(max(ancho + 2, 9), 45)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if hasattr(c.value, "year"):
                    c.number_format = "DD/MM/YYYY"
                elif dinero and isinstance(c.value, float):
                    c.number_format = '"$"#,##0.00'
            if row and row[3].value == "TOTAL":
                for c in row:
                    c.font = Font(bold=True)
        ws.freeze_panes = "A2"
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{nombre}.xlsx"'
    return resp
