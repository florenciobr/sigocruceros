"""Puntos de venta: captura diaria del agente, vista del equipo para supervisoras y administración."""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from .services import puntos as pt
from .utils import entero, solo_empleado

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def _mes(request, hoy):
    try:
        a, m = (int(x) for x in (request.GET.get("mes") or request.POST.get("mes") or "").split("-"))
        return date(a, m, 1)
    except ValueError:
        return hoy.replace(day=1)


def _fin(ini):
    return ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])


def _nav(ini):
    return {"anterior": (ini - timedelta(days=1)).replace(day=1), "siguiente": _fin(ini) + timedelta(days=1),
            "titulo": f"{MESES[ini.month - 1].capitalize()} {ini.year}"}


def _guardar_lote(request, hoy, objetivos):
    """objetivos: lista de (prefijo, empleado|None, fecha). Lee campos «prefijo-campo» del POST."""
    cambios, errores = 0, []
    with transaction.atomic():
        for prefijo, emp, f in objetivos:
            datos = {c: request.POST[f"{prefijo}-{c}"] for c in pt.CAMPOS if f"{prefijo}-{c}" in request.POST}
            if not datos or not pt.puede_editar(request.user, emp, f, hoy):
                continue
            try:
                cambios += pt.guardar(request.user, emp, f, datos, hoy)
            except pt.ErrorPuntos as ex:
                errores.append(f"{f:%d/%m} · {emp.nombre if emp else 'RESA'}: {ex}")
        if errores:
            transaction.set_rollback(True)
    if errores:
        for e in errores[:6]:
            messages.error(request, e)
        messages.error(request, "No se guardó nada; corrige y vuelve a intentar.")
    elif cambios:
        messages.success(request, f"Guardado ({cambios} día{'s' if cambios != 1 else ''}).")
    else:
        messages.info(request, "No había cambios.")


@solo_empleado
def mis_puntos(request):
    yo = request.user.empleado
    if not yo.captura_puntos or yo.es_supervisora:
        messages.error(request, "Tu perfil no registra puntos de venta.")
        return redirect("inicio")
    from .models import Configuracion

    if not Configuracion.get().puntos_agentes:
        messages.info(request, "Puntos está deshabilitado por ahora.")
        return redirect("inicio")
    hoy = timezone.localdate()
    ini = _mes(request, hoy)
    fin = _fin(ini)
    volver = f"{reverse('mis_puntos')}?mes={ini:%Y-%m}"
    if request.method == "POST":
        objetivos = [(f"d{d:%Y%m%d}", yo, d) for d in (ini + timedelta(days=i) for i in range((fin - ini).days + 1))]
        _guardar_lote(request, hoy, objetivos)
        return redirect(volver)
    # Un solo cálculo: lo mío sale del mismo bloque que el TOTAL del equipo (todos los agentes + RESA)
    dias, equipo = pt.bloques(ini, fin)
    filas = [
        {"d": b.fecha, "mio": b.valores.get(yo.id, {}), "resa": b.resa, "total": b.total,
         "editable": pt.puede_editar(request.user, yo, b.fecha, hoy) and yo.activo_en(b.fecha),
         "hoy": b.fecha == hoy}
        for b in dias
    ]
    return render(request, "asistencia/portal/mis_puntos.html", {
        **_nav(ini), "ini": ini, "filas": filas, "campos": pt.RegistroPuntos.CAMPOS, "decimales": pt.DECIMALES,
        "mi_total": equipo.valores.get(yo.id, {}), "resa_total": equipo.resa, "equipo_total": equipo.total,
        "abierto": pt.mes_abierto(ini, hoy),
        "meta": pt.avance(ini, empleados=[yo])[0], "cambia_grupo": pt.mes_que_cambia(yo, ini),
        "global": pt.avance_global(ini),
    })


@login_required
def puntos_equipo(request):
    if not pt.ve_equipo(request.user):
        messages.error(request, "Esa sección es para supervisoras y administración.")
        return redirect("inicio")
    hoy = timezone.localdate()
    ini = _mes(request, hoy)
    fin = _fin(ini)
    if request.GET.get("excel"):
        r = HttpResponse(pt.excel(ini, fin), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = f'attachment; filename="puntos_{ini:%Y-%m}.xlsx"'
        return r
    try:
        dia = date.fromisoformat(request.GET.get("dia") or request.POST.get("dia") or "")
    except ValueError:
        dia = hoy if ini <= hoy <= fin else ini
    if not (ini <= dia <= fin):
        dia = ini
    vista = request.GET.get("vista") or "dia"
    volver = f"{reverse('puntos_equipo')}?mes={ini:%Y-%m}&dia={dia:%Y-%m-%d}&vista={vista}"

    if request.method == "POST" and request.POST.get("accion") == "metas":
        try:
            pt.guardar_metas(request.user, ini, request.POST.get("meta_anio"), request.POST.get("meta_semestre"), hoy,
                             request.POST.get("meta_global"))
            messages.success(request, f"Metas de {_nav(ini)['titulo'].lower()} guardadas.")
        except pt.ErrorPuntos as ex:
            messages.error(request, str(ex))
        return redirect(f"{reverse('puntos_equipo')}?mes={ini:%Y-%m}&vista=metas")
    if request.method == "POST":
        ags = pt.agentes(dia, dia)
        objetivos = [(f"e{a.id}", a, dia) for a in ags] + [("resa", None, dia)]
        _guardar_lote(request, hoy, objetivos)
        return redirect(volver)

    dias, periodo = pt.bloques(ini, fin)
    bloque = next((b for b in dias if b.fecha == dia), None)
    puede = {a.id: pt.puede_editar(request.user, a, dia, hoy) for a in bloque.agentes}
    metas = None
    if vista == "metas":
        meta_a, meta_s, propia = pt.metas_del_mes(ini)
        av = pt.avance(ini)
        orden = {pt.GRUPO_ANIO: 0, pt.GRUPO_SEMESTRE: 1, pt.GRUPO_NUEVO: 2}
        metas = {
            "anio": meta_a, "semestre": meta_s, "heredada": propia is None, "registro": propia,
            "puede": pt.puede_editar_metas(request.user, ini, hoy),
            "grupos": [(pt.GRUPOS[g], [a for a in av if a.grupo == g]) for g in sorted(orden, key=orden.get)],
            "cumplen": sum(1 for a in av if a.cumplida), "con_meta": sum(1 for a in av if a.meta),
        }
    return render(request, "asistencia/rh/puntos_equipo.html", {
        "metas": metas, "global": pt.avance_global(ini),
        **_nav(ini), "ini": ini, "fin": fin, "dia": dia, "vista": vista, "bloque": bloque, "periodo": periodo,
        "dias": dias, "puede": puede, "puede_resa": pt.puede_editar(request.user, None, dia, hoy),
        "decimales": pt.DECIMALES, "es_admin": request.user.is_staff, "puede_cierre": request.user.is_staff or pt.gestiona_puntos(request.user),
        "dia_ant": dia - timedelta(days=1) if dia > ini else None,
        "dia_sig": dia + timedelta(days=1) if dia < fin else None,
    })


@login_required
def cierre_diario(request):
    from .models import CierreDiario, Configuracion
    from .services import cierre as ci

    if not ci.puede(request.user):
        messages.error(request, "El cierre del día es para supervisoras y administración.")
        return redirect("inicio")
    hoy = timezone.localdate()
    try:
        fecha = date.fromisoformat(request.GET.get("fecha") or request.POST.get("fecha") or "")
    except ValueError:
        fecha = hoy
    guardado = CierreDiario.objects.filter(fecha=fecha).first()
    calc = ci.calculado(fecha)
    cierre = guardado or CierreDiario(fecha=fecha)
    cfg = Configuracion.get()
    destinos_txt = request.POST.get("destinatarios", cfg.cierre_destinatarios)
    if request.method == "POST" and request.POST.get("accion") == "auto":
        try:
            from datetime import time as _t

            cfg.cierre_auto_correos = "\n".join(ci.leer_correos(request.POST.get("auto_correos")))
            h, m = (int(x) for x in (request.POST.get("auto_hora") or "21:00").split(":")[:2])
            cfg.cierre_auto_hora = _t(h, m)
            cfg.save(update_fields=["cierre_auto_correos", "cierre_auto_hora"])
            messages.success(request, "Envío automático actualizado.")
        except (ci.ErrorCierre, ValueError) as ex:
            messages.error(request, str(ex) if isinstance(ex, ci.ErrorCierre) else "Hora no válida.")
        return redirect(f"{reverse('cierre_diario')}?fecha={fecha:%Y-%m-%d}")
    if request.method == "POST":
        try:
            ci.guardar(cierre, request.POST, request.user)
            if request.POST.get("accion") == "enviar":
                destinos = ci.leer_correos(destinos_txt)
                ci.enviar(cierre, destinos, request.user)
                messages.success(request, f"Cierre del {fecha:%d/%m/%Y} enviado a {', '.join(destinos)}.")
            else:
                messages.success(request, f"Cierre del {fecha:%d/%m/%Y} guardado.")
            return redirect(f"{reverse('cierre_diario')}?fecha={fecha:%Y-%m-%d}")
        except ci.ErrorCierre as ex:
            messages.error(request, str(ex))
        except Exception as ex:  # noqa: BLE001 — error del servidor de correo
            messages.error(request, f"Se guardó el cierre, pero no se pudo enviar el correo: {ex}")
    return render(request, "asistencia/rh/cierre_diario.html", {
        "c": cierre, "fecha": fecha, "hoy": hoy, "destinatarios": destinos_txt,
        "anterior": fecha - timedelta(days=1), "siguiente": fecha + timedelta(days=1),
        "campos": [(k, e, getattr(guardado or calc, k), k in CierreDiario.DECIMALES, getattr(calc, k))
                   for k, e in CierreDiario.CAMPOS],
        "guardado": guardado, "calc": calc,
        "difiere": bool(guardado and any(getattr(guardado, k) != getattr(calc, k) for k, _ in CierreDiario.CAMPOS)),
        "cfg": cfg, **_historial_cierres(fecha),
    })


def _historial_cierres(fecha):
    """Tabla del mes: una fila por día con lo último que se envió (y cuántas veces se envió)."""
    import calendar as _cal

    from .models import CierreEnvio

    ini = fecha.replace(day=1)
    fin = ini.replace(day=_cal.monthrange(ini.year, ini.month)[1])
    envios = list(CierreEnvio.objects.filter(fecha__range=(ini, fin)).select_related("enviado_por").order_by("fecha", "enviado_en"))
    por_dia = {}
    for e in envios:
        f = por_dia.setdefault(e.fecha, {"ultimo": None, "veces": 0, "envios": []})
        f["ultimo"], f["veces"] = e, f["veces"] + 1
        f["envios"].append(e)
    filas = [(d, por_dia[d]) for d in sorted(por_dia)]
    ult = [f["ultimo"] for _, f in filas if f["ultimo"].capturado]
    total = {k: sum((getattr(e, k) for e in ult), start=Decimal("0")) for k in ("bk", "reports_ad", "points_bk", "points_report_ad", "total_points")}
    return {"hist_filas": filas, "hist_total": total, "hist_mes": ini,
            "hist_ant": (ini - timedelta(days=1)), "hist_sig": fin + timedelta(days=1)}


@login_required
def importar_puntos(request):
    import base64

    from .services import puntos_excel as px

    if not (request.user.is_staff or pt.gestiona_puntos(request.user)):
        messages.error(request, "Importar puntos es para supervisoras y administración.")
        return redirect("inicio")
    hoy = timezone.localdate()
    anio = entero(request.POST.get("anio"), hoy.year)
    if not 2000 <= anio <= 2100:
        anio = hoy.year
    ctx = {"anio": anio, "hoy": hoy}
    if request.method == "POST" and request.POST.get("accion") == "guardar":
        contenido = base64.b64decode(request.session.pop("puntos_excel", "") or b"")
        if not contenido:
            messages.error(request, "Vuelve a subir el archivo.")
            return redirect("importar_puntos")
        an = px.analizar(contenido, anio)
        n, errores = px.aplicar(an, request.user, hoy)
        for e in errores[:10]:
            messages.error(request, e)
        messages.success(request, f"Importación lista: {n} registros guardados o actualizados.")
        f = an.fechas[0] if an.fechas else hoy
        return redirect(f"{reverse('puntos_equipo')}?mes={f:%Y-%m}&dia={f:%Y-%m-%d}")
    pegado = (request.POST.get("pegado") or "").strip() if request.method == "POST" else ""
    if request.method == "POST" and request.POST.get("accion") != "guardar" and not (request.FILES.get("archivo") or pegado):
        messages.error(request, "Elige un archivo o pega los datos.")
        return redirect("importar_puntos")
    if request.method == "POST" and (request.FILES.get("archivo") or pegado):
        contenido = request.FILES["archivo"].read() if request.FILES.get("archivo") else pegado.encode("utf-8")
        if len(contenido) > 5 * 1024 * 1024:
            messages.error(request, "El archivo pesa más de 5 MB.")
            return redirect("importar_puntos")
        try:
            an = px.analizar(contenido, anio)
        except Exception as ex:  # noqa: BLE001
            messages.error(request, f"No pude leer el archivo: {ex}")
            return redirect("importar_puntos")
        request.session["puntos_excel"] = base64.b64encode(contenido).decode()
        campos = pt.CAMPOS
        por_fecha = {}
        for f in an.filas:
            por_fecha.setdefault(f.fecha, []).append((f, [f.valores.get(c, "") for c in campos]))
        ctx.update({"an": an, "por_fecha": sorted(por_fecha.items()), "etiquetas": [pt.ETIQUETAS[c] for c in campos]})
    return render(request, "asistencia/rh/puntos_importar.html", ctx)


def plantilla_puntos(request):
    from django.http import HttpResponse

    from .services import puntos_excel as px

    if not (request.user.is_authenticated and (request.user.is_staff or pt.gestiona_puntos(request.user))):
        messages.error(request, "La plantilla de puntos es para supervisoras y administración.")
        return redirect("inicio")
    hoy = timezone.localdate()
    try:
        a, m = (int(x) for x in request.GET.get("mes", "").split("-"))
        mes = date(a, m, 1)
    except ValueError:
        mes = hoy.replace(day=1)
    r = HttpResponse(px.plantilla(mes), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    r["Content-Disposition"] = f'attachment; filename="plantilla_puntos_{mes:%Y-%m}.xlsx"'
    return r
