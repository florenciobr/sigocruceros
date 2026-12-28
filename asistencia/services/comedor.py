"""Comedor: menú del día, pedidos de los empleados y descuento por quincena."""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from ..models import Configuracion, Empleado, MenuDia, PedidoComida


class ErrorComedor(Exception):
    pass


def es_dia_comedor(fecha: date) -> bool:
    """El comedor funciona de lunes a viernes, salvo los días de descanso obligatorio."""
    from .festivos import es_obligatorio

    return fecha.weekday() < 5 and not es_obligatorio(fecha)


def limite(fecha: date, cfg: Configuracion | None = None) -> datetime:
    """Hora límite para pedir/cancelar la comida de `fecha`: N días hábiles antes a la hora configurada.

    Con 1 día: la del martes se pide el lunes antes de las 13:00 y la del lunes, el viernes.
    """
    cfg = cfg or Configuracion.get()
    dia, n = fecha, cfg.comida_dias_anticipacion
    while n > 0:
        dia -= timedelta(days=1)
        if es_dia_comedor(dia):  # cuenta días hábiles: sin fines de semana ni descansos obligatorios
            n -= 1
    return timezone.make_aware(datetime.combine(dia, cfg.comida_hora_limite))


def abierto(fecha: date, ahora: datetime | None = None, cfg: Configuracion | None = None) -> bool:
    return (ahora or timezone.now()) < limite(fecha, cfg)


def quincena(d: date) -> tuple[date, date]:
    if d.day <= 15:
        return d.replace(day=1), d.replace(day=15)
    return d.replace(day=16), d.replace(day=calendar.monthrange(d.year, d.month)[1])


def quincena_anterior(d: date) -> tuple[date, date]:
    ini, _ = quincena(d)
    return quincena(ini - timedelta(days=1))


NOTA_MINIMO = "No se juntó el mínimo"


def aplica_minimo(fecha: date, cfg: Configuracion | None = None) -> bool:
    cfg = cfg or Configuracion.get()
    return bool(cfg.comida_minimo) and (cfg.comida_minimo_desde is None or fecha >= cfg.comida_minimo_desde)


def conteos(fechas) -> dict:
    """{fecha: comidas activas} (cuentan también las extra)."""
    from django.db.models import Count

    filas = (PedidoComida.objects.filter(fecha__in=list(fechas), estado=PedidoComida.ACTIVO)
             .values("fecha").annotate(n=Count("id")))
    return {f["fecha"]: f["n"] for f in filas}


@dataclass
class Minimo:
    """Cómo va un día respecto al mínimo del comedor."""

    fecha: date
    pedidas: int
    minimo: int  # 0 = no aplica
    abierto: bool
    cancelado: bool = False  # ya cerró sin juntar el mínimo

    @property
    def aplica(self):
        return self.minimo > 0

    @property
    def alcanzado(self):
        return not self.aplica or self.pedidas >= self.minimo

    @property
    def faltan(self):
        return max(0, self.minimo - self.pedidas)


def minimos(fechas, ahora=None, cfg: Configuracion | None = None) -> dict:
    cfg = cfg or Configuracion.get()
    fechas = list(fechas)
    n = conteos(fechas)
    sin = set(PedidoComida.objects.filter(fecha__in=fechas, estado=PedidoComida.CANCELADO,
                                          nota__startswith=NOTA_MINIMO).values_list("fecha", flat=True))
    return {f: Minimo(f, n.get(f, 0), cfg.comida_minimo if aplica_minimo(f, cfg) else 0, abierto(f, ahora, cfg),
                      cancelado=f in sin and not n.get(f)) for f in fechas}


def cerrar_sin_minimo(ahora=None, cfg: Configuracion | None = None) -> list[tuple[date, int]]:
    """Al llegar la hora límite de cada día se revisa UNA vez el mínimo: si no se juntó, se cancelan sus pedidos
    (no se pide ni se descuenta). Lo que el administrador, Contabilidad o Dirección registren después ya no se toca.

    Lo llama el programador cada minuto y también las pantallas del comedor.
    """
    from ..models import RevisionMinimoComida
    from .festivos import nombre as festivo

    cfg = cfg or Configuracion.get()
    ahora = ahora or timezone.now()
    hoy = timezone.localdate(ahora)
    # Pedidos que quedaron en un día de descanso obligatorio: no hay comedor, se cancelan sin descontar
    for f in set(PedidoComida.objects.filter(estado=PedidoComida.ACTIVO, fecha__gte=hoy,
                                             fecha__lte=hoy + timedelta(days=60)).values_list("fecha", flat=True)):
        motivo = festivo(f, cfg)
        if motivo:
            PedidoComida.objects.filter(fecha=f, estado=PedidoComida.ACTIVO).update(
                estado=PedidoComida.CANCELADO, cancelado_en=ahora,
                nota=f"Descanso obligatorio ({motivo}): no hay comedor y no se descuenta")
    if not cfg.comida_minimo:
        return []
    qs = PedidoComida.objects.filter(estado=PedidoComida.ACTIVO, fecha__lte=hoy + timedelta(days=21))
    if cfg.comida_minimo_desde:
        qs = qs.filter(fecha__gte=cfg.comida_minimo_desde)
    revisados = set(RevisionMinimoComida.objects.values_list("fecha", flat=True))
    hechos = []
    for f, n in conteos(set(qs.values_list("fecha", flat=True)) - revisados).items():
        if abierto(f, ahora, cfg):
            continue
        cancelar_dia = n < cfg.comida_minimo
        _, nuevo = RevisionMinimoComida.objects.get_or_create(fecha=f, defaults={"pedidas": n, "cancelado": cancelar_dia})
        if not nuevo or not cancelar_dia:
            continue
        nota = f"{NOTA_MINIMO} de {cfg.comida_minimo} comidas (solo {n}): no se pidió y no se descuenta"
        PedidoComida.objects.filter(fecha=f, estado=PedidoComida.ACTIVO).update(
            estado=PedidoComida.CANCELADO, cancelado_en=ahora, nota=nota)
        hechos.append((f, n))
    return hechos


def reactivar_dia(fecha: date, usuario) -> int:
    """Vuelve a activar los pedidos que se cancelaron solos por no juntar el mínimo (decisión del administrador)."""
    from ..models import RevisionMinimoComida

    n = 0
    for p in PedidoComida.objects.filter(fecha=fecha, estado=PedidoComida.CANCELADO, nota__startswith=NOTA_MINIMO):
        if not p.extra and PedidoComida.objects.filter(empleado=p.empleado, fecha=fecha, estado=PedidoComida.ACTIVO,
                                                       extra=False).exists():
            continue  # ya se le volvió a pedir
        p.estado, p.cancelado_en, p.cancelado_por, p.nota = PedidoComida.ACTIVO, None, None, ""
        p.save(update_fields=["estado", "cancelado_en", "cancelado_por", "nota"])
        n += 1
    RevisionMinimoComida.objects.update_or_create(fecha=fecha, defaults={"cancelado": False, "reactivado_por": usuario})
    return n


def pedido_activo(empleado, fecha):
    return PedidoComida.objects.filter(empleado=empleado, fecha=fecha, estado=PedidoComida.ACTIVO, extra=False).first()


def _validar_eleccion(menu: MenuDia, platillo: str, g1: str, g2: str):
    platillo, g1, g2 = (platillo or "").strip(), (g1 or "").strip(), (g2 or "").strip()
    if not platillo and len(menu.platillos) == 1:
        platillo = menu.platillos[0]
    if platillo not in menu.platillos:
        raise ErrorComedor("Elige uno de los platillos del menú.")
    for g in (g1, g2):
        if g and g not in menu.guarniciones:
            raise ErrorComedor("Elige guarniciones del menú.")
    return platillo, g1, g2


@transaction.atomic
def pedir(empleado: Empleado, fecha: date, usuario, platillo="", guarnicion1="", guarnicion2="",
          ahora=None, por_rh=False, extra=False, nota="") -> PedidoComida:
    """Crea el pedido del día o, si ya existe (y no es extra), cambia la elección."""
    cfg = Configuracion.get()
    if not empleado.activo:
        raise ErrorComedor("El empleado está dado de baja.")
    if not es_dia_comedor(fecha):
        from .festivos import nombre

        f = nombre(fecha)
        raise ErrorComedor(f"El {fecha:%d/%m} es día de descanso obligatorio ({f}): no hay comedor." if f
                           else "El comedor solo funciona de lunes a viernes.")
    menu = MenuDia.objects.filter(fecha=fecha).first()
    if not menu:
        raise ErrorComedor("Todavía no hay menú para ese día.")
    if not por_rh and not abierto(fecha, ahora, cfg):
        raise ErrorComedor(f"Ya cerró el pedido de ese día (límite {limite(fecha, cfg):%d/%m %H:%M}).")
    if extra and not por_rh:
        raise ErrorComedor("Una segunda comida solo la puede registrar un administrador.")
    platillo, guarnicion1, guarnicion2 = _validar_eleccion(menu, platillo, guarnicion1, guarnicion2)
    if not extra:
        actual = PedidoComida.objects.select_for_update().filter(
            empleado=empleado, fecha=fecha, estado=PedidoComida.ACTIVO, extra=False
        ).first()
        if actual:
            actual.platillo, actual.guarnicion1, actual.guarnicion2 = platillo, guarnicion1, guarnicion2
            if nota:
                actual.nota = nota[:200]
            actual.save(update_fields=["platillo", "guarnicion1", "guarnicion2", "nota"])
            return actual
    try:
        with transaction.atomic():
            return PedidoComida.objects.create(
                empleado=empleado, fecha=fecha, precio=cfg.comida_precio_extra if extra else cfg.comida_precio,
                extra=extra, nota=nota[:200],
                platillo=platillo, guarnicion1=guarnicion1, guarnicion2=guarnicion2, creado_por=usuario,
            )
    except IntegrityError:
        raise ErrorComedor("Ya tiene comida pedida ese día.") from None


@transaction.atomic
def editar(pedido: PedidoComida, platillo="", guarnicion1="", guarnicion2="", nota="") -> PedidoComida:
    """Un administrador corrige un pedido activo (normal o extra), también fuera de horario. No cambia el precio.

    Lo que ya tenía el pedido se acepta aunque después se haya cambiado el menú.
    """
    pedido = PedidoComida.objects.select_for_update().get(pk=pedido.pk)
    if pedido.estado != PedidoComida.ACTIVO:
        raise ErrorComedor("Ese pedido está cancelado; regístralo de nuevo.")
    platillos, guarniciones = opciones(pedido, MenuDia.objects.filter(fecha=pedido.fecha).first())
    platillo, g1, g2 = (platillo or "").strip(), (guarnicion1 or "").strip(), (guarnicion2 or "").strip()
    if platillo not in platillos:
        raise ErrorComedor("Elige uno de los platillos del menú.")
    if any(g and g not in guarniciones for g in (g1, g2)):
        raise ErrorComedor("Elige guarniciones del menú.")
    pedido.platillo, pedido.guarnicion1, pedido.guarnicion2 = platillo, g1, g2
    pedido.nota = (nota or "").strip()[:200]
    pedido.save(update_fields=["platillo", "guarnicion1", "guarnicion2", "nota"])
    return pedido


def opciones(pedido: PedidoComida, menu: MenuDia | None) -> tuple[list, list]:
    """Platillos y guarniciones que se pueden elegir al editar: los del menú más lo que ya tenía el pedido."""
    platillos = list(menu.platillos) if menu else []
    guarniciones = list(menu.guarniciones) if menu else []
    if pedido.platillo and pedido.platillo not in platillos:
        platillos.append(pedido.platillo)
    for g in (pedido.guarnicion1, pedido.guarnicion2):
        if g and g not in guarniciones:
            guarniciones.append(g)
    return platillos, guarniciones


@transaction.atomic
def agregar_comidas(empleado: Empleado, fecha: date, cantidad: int, usuario, platillo="", guarnicion1="",
                    guarnicion2="", ahora=None, nota="") -> list[PedidoComida]:
    """Registro de un administrador: anota `cantidad` comidas. Si el empleado aún no tiene su comida del día,
    la primera es la subsidiada y las demás son extra."""
    if not 1 <= cantidad <= 10:
        raise ErrorComedor("La cantidad debe ser de 1 a 10.")
    creados = []
    for _ in range(cantidad):
        tiene = pedido_activo(empleado, fecha) is not None
        creados.append(pedir(empleado, fecha, usuario, platillo, guarnicion1, guarnicion2, ahora=ahora,
                             por_rh=True, extra=tiene, nota=nota))
    return creados


@transaction.atomic
def cancelar(pedido: PedidoComida, usuario, ahora=None, por_rh=False) -> PedidoComida:
    pedido = PedidoComida.objects.select_for_update().get(pk=pedido.pk)
    if pedido.estado != PedidoComida.ACTIVO:
        raise ErrorComedor("Ese pedido ya estaba cancelado.")
    if not por_rh and not abierto(pedido.fecha, ahora):
        raise ErrorComedor("Ya pasó la hora límite; no se puede cancelar.")
    pedido.estado = PedidoComida.CANCELADO
    pedido.cancelado_en = timezone.now()
    pedido.cancelado_por = usuario
    pedido.save()
    return pedido


@dataclass
class LineaNomina:
    empleado: Empleado
    comidas: int = 0
    extras: int = 0
    total: Decimal = Decimal("0")
    total_subsidiadas: Decimal = Decimal("0")
    total_extras: Decimal = Decimal("0")
    fechas: list = field(default_factory=list)

    @property
    def subsidiadas(self):
        return self.comidas - self.extras


def resumen_nomina(desde: date, hasta: date, empleado=None, pago_aparte=False) -> list[LineaNomina]:
    """Descuentos de nómina por empleado. pago_aparte=True: quienes pagan su comida por separado (p. ej. dirección)."""
    qs = PedidoComida.objects.filter(estado=PedidoComida.ACTIVO, fecha__range=(desde, hasta)).select_related("empleado")
    qs = qs.filter(empleado__comida_pago_aparte=pago_aparte)
    if empleado:
        qs = qs.filter(empleado=empleado)
    por = defaultdict(lambda: None)
    for p in qs.order_by("fecha"):
        l = por[p.empleado_id] or LineaNomina(p.empleado)
        por[p.empleado_id] = l
        l.comidas += 1
        l.total += p.precio
        if p.extra:
            l.extras += 1
            l.total_extras += p.precio
        else:
            l.total_subsidiadas += p.precio
        l.fechas.append(p.fecha)
    return sorted(por.values(), key=lambda l: l.empleado.clave_orden)


def semana(lunes: date, cfg: Configuracion | None = None) -> list[date]:
    """Días del comedor: lunes a viernes."""
    return [lunes + timedelta(days=i) for i in range(5)]


# ------------------------------------------------------------------ reporte para el comedor

def rango_periodo(tipo: str, ref: date) -> tuple[date, date]:
    from ..models import lunes_de

    if tipo == "semana":
        ini = lunes_de(ref)
        return ini, ini + timedelta(days=6)
    if tipo == "quincena":
        return quincena(ref)
    if tipo == "mes":
        return ref.replace(day=1), ref.replace(day=calendar.monthrange(ref.year, ref.month)[1])
    return ref, ref


@dataclass
class ReporteComedor:
    desde: date
    hasta: date
    dias: list  # fechas incluidas
    menus: dict  # fecha -> MenuDia
    filas: list  # [(etiqueta, empleado, {fecha: PedidoComida|None})]
    conteos: dict  # fecha -> {"total": n, "platillos": {nombre: n}, "guarniciones": {nombre: n}}

    def semanas(self):
        from ..models import lunes_de

        grupos = {}
        for d in self.dias:
            grupos.setdefault(lunes_de(d), []).append(d)
        return list(grupos.items())


def reporte(desde: date, hasta: date) -> ReporteComedor:
    menus = {m.fecha: m for m in MenuDia.objects.filter(fecha__range=(desde, hasta))}
    pedidos = list(
        PedidoComida.objects.filter(estado=PedidoComida.ACTIVO, fecha__range=(desde, hasta)).select_related("empleado")
    )
    con_pedido = {p.fecha for p in pedidos}
    dias, d = [], desde
    while d <= hasta:
        if d in menus or d in con_pedido:
            dias.append(d)
        d += timedelta(days=1)
    ids_con_pedido = {p.empleado_id for p in pedidos}
    empleados = list(
        Empleado.objects.filter(models_q_activos(desde, hasta) | models_q_ids(ids_con_pedido)).distinct()
    )
    normales, extras = defaultdict(dict), defaultdict(lambda: defaultdict(list))
    for p in sorted(pedidos, key=lambda x: x.creado):
        if p.extra:
            extras[p.empleado_id][p.fecha].append(p)
        else:
            normales[p.empleado_id][p.fecha] = p
    filas = []
    for e in empleados:
        filas.append((e.nombre, e, normales.get(e.id, {})))
        n_extra = max((len(v) for v in extras.get(e.id, {}).values()), default=0)
        for i in range(n_extra):
            filas.append((f"{e.nombre} (extra)", e, {f: lst[i] for f, lst in extras[e.id].items() if len(lst) > i}))
    conteos = {}
    for d in dias:
        c = {"total": 0, "platillos": defaultdict(int), "guarniciones": defaultdict(int)}
        for p in pedidos:
            if p.fecha != d:
                continue
            c["total"] += 1
            if p.platillo:
                c["platillos"][p.platillo] += 1
            for g in (p.guarnicion1, p.guarnicion2):
                if g:
                    c["guarniciones"][g] += 1
        c["platillos"], c["guarniciones"] = dict(c["platillos"]), dict(c["guarniciones"])
        conteos[d] = c
    return ReporteComedor(desde, hasta, dias, menus, filas, conteos)


def models_q_activos(desde, hasta):
    from django.db.models import Q

    return Q(activo=True, fecha_alta__lte=hasta)


def models_q_ids(ids):
    from django.db.models import Q

    return Q(id__in=ids)


DIAS_ES = ["LUNES", "MARTES", "MIÉRCOLES", "JUEVES", "VIERNES", "SÁBADO", "DOMINGO"]
MESES_ES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]


def fecha_corta(d: date) -> str:
    return f"{d.day}-{MESES_ES[d.month - 1]}-{d.year}"


def excel_reporte(rep: ReporteComedor) -> bytes:
    """Una hoja por semana: empleados en filas; por cada día, Plato / Guarnición 1 / Guarnición 2."""
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    azul, gris, nombre_fill = "201D48", "D9D9D9", "E0EBED"
    fino = Side(style="thin", color="8EA9C1")
    borde = Border(left=fino, right=fino, top=fino, bottom=fino)
    centro = Alignment(horizontal="center", vertical="center", wrap_text=True)
    wb = Workbook()
    wb.remove(wb.active)
    if not rep.dias:
        ws = wb.create_sheet("Comedor")
        ws["A1"] = "Sin menú ni pedidos en el periodo."
    for lunes, dias in rep.semanas():
        titulo = fecha_corta(dias[0]) if len(rep.dias) == 1 else f"Semana {lunes:%d-%m-%Y}"
        ws = wb.create_sheet(titulo[:31])
        ws.column_dimensions["A"].width = 20
        ws.cell(row=3, column=1, value="NOMBRE")
        for j, d in enumerate(dias):
            c0 = 2 + j * 3
            ws.merge_cells(start_row=1, start_column=c0, end_row=1, end_column=c0 + 2)
            ws.merge_cells(start_row=2, start_column=c0, end_row=2, end_column=c0 + 2)
            ws.cell(row=1, column=c0, value=DIAS_ES[d.weekday()])
            ws.cell(row=2, column=c0, value=fecha_corta(d))
            for k, t in enumerate(("PLATO", "GUARNICIÓN 1", "GUARNICIÓN 2")):
                ws.cell(row=3, column=c0 + k, value=t)
                ws.column_dimensions[get_column_letter(c0 + k)].width = 15
        ultima_col = 1 + 3 * len(dias)
        for r in (1, 2):
            for c in range(1, ultima_col + 1):
                cel = ws.cell(row=r, column=c)
                cel.fill = PatternFill("solid", fgColor=azul)
                cel.font = Font(bold=True, color="FFFFFF", size=12 if r == 1 else 10)
                cel.alignment = centro
        for c in range(1, ultima_col + 1):
            cel = ws.cell(row=3, column=c)
            cel.fill = PatternFill("solid", fgColor=gris)
            cel.font = Font(bold=True)
            cel.alignment = centro
            cel.border = borde
        fila = 4
        for etiqueta, emp, por_dia in rep.filas:
            if "(extra)" in etiqueta and not any(d in por_dia for d in dias):
                continue
            c = ws.cell(row=fila, column=1, value=etiqueta)
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor=nombre_fill)
            c.border = borde
            for j, d in enumerate(dias):
                p = por_dia.get(d)
                vals = (p.platillo, p.guarnicion1, p.guarnicion2) if p else ("", "", "")
                for k, v in enumerate(vals):
                    cel = ws.cell(row=fila, column=2 + j * 3 + k, value=v)
                    cel.alignment = centro
                    cel.border = borde
            fila += 1
        # Totales por día
        fila += 1
        ws.cell(row=fila, column=1, value="TOTAL COMIDAS").font = Font(bold=True)
        for j, d in enumerate(dias):
            ws.cell(row=fila, column=2 + j * 3, value=rep.conteos[d]["total"]).font = Font(bold=True)
        fila += 1
        inicio_resumen = fila
        for j, d in enumerate(dias):
            r = inicio_resumen
            for nombre, n in rep.conteos[d]["platillos"].items():
                ws.cell(row=r, column=2 + j * 3, value=f"{nombre}: {n}")
                r += 1
            r2 = inicio_resumen
            for nombre, n in rep.conteos[d]["guarniciones"].items():
                ws.cell(row=r2, column=3 + j * 3, value=f"{nombre}: {n}")
                r2 += 1
        ws.cell(row=inicio_resumen, column=1, value="Platillos / guarniciones").font = Font(italic=True)
        ws.freeze_panes = "B4"
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToHeight = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def mis_pedidos(empleado: Empleado, desde: date, hasta: date):
    pedidos = list(
        PedidoComida.objects.filter(empleado=empleado, estado=PedidoComida.ACTIVO, fecha__range=(desde, hasta))
        .order_by("fecha", "extra", "creado")
    )
    total = sum((p.precio for p in pedidos), start=Decimal("0"))
    return pedidos, total


def pdf_comedor(rep: ReporteComedor) -> bytes:
    """Pedido para el comedor en PDF: una hoja carta por día, solo quienes pidieron comida."""
    import io

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from django.utils.html import escape

    azul, gris, nombre_fill, linea = (colors.HexColor(c) for c in ("#201D48", "#D9D9D9", "#E0EBED", "#8EA9C1"))
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=11)
    centro = ParagraphStyle("c", parent=base, alignment=TA_CENTER)
    nombre = ParagraphStyle("n", parent=base, fontName="Helvetica-Bold")
    blanco = ParagraphStyle("w", parent=centro, fontName="Helvetica-Bold", textColor=colors.white, fontSize=11, leading=13)
    blanco_chico = ParagraphStyle("w2", parent=blanco, fontSize=8, leading=10)
    enc = ParagraphStyle("h", parent=centro, fontName="Helvetica-Bold", fontSize=8, leading=10)
    italica = ParagraphStyle("i", parent=base, fontName="Helvetica-Oblique")

    cfg = Configuracion.get()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch,
                            topMargin=0.6 * inch, bottomMargin=0.6 * inch,
                            title=f"Comidas {fecha_corta(rep.desde)}", author="SIGO Laboral")
    ancho = letter[0] - 1.2 * inch
    cols = [1.55 * inch, ancho - 1.55 * inch - 2.5 * inch, 1.25 * inch, 1.25 * inch]
    historia = []
    dias = [d for d in rep.dias if rep.conteos[d]["total"]] or rep.dias[:1]
    if not dias:
        historia.append(Paragraph("Sin pedidos de comida en el periodo.", base))
    for n_dia, d in enumerate(dias):
        if n_dia:
            historia.append(PageBreak())
        filas = [
            [Paragraph(DIAS_ES[d.weekday()], blanco), "", "", ""],
            [Paragraph(fecha_corta(d), blanco_chico), "", "", ""],
            [Paragraph(t, enc) for t in ("NOMBRE", "PLATO", "GUARNICIÓN 1", "GUARNICIÓN 2")],
        ]
        for etiqueta, emp, por_dia in rep.filas:
            p = por_dia.get(d)
            if not p:
                continue
            filas.append([Paragraph(escape(etiqueta), nombre)]
                         + [Paragraph(escape(v or ""), centro) for v in (p.platillo, p.guarnicion1, p.guarnicion2)])
        t = Table(filas, colWidths=cols, repeatRows=3)
        estilo = [
            ("SPAN", (0, 0), (-1, 0)), ("SPAN", (0, 1), (-1, 1)),
            ("BACKGROUND", (0, 0), (-1, 1), azul),
            ("TOPPADDING", (0, 0), (-1, 1), 2), ("BOTTOMPADDING", (0, 0), (-1, 1), 2),
            ("BACKGROUND", (0, 2), (-1, 2), gris),
            ("GRID", (0, 2), (-1, -1), 0.5, linea),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 3), (-1, -1), 7), ("BOTTOMPADDING", (0, 3), (-1, -1), 7),
        ]
        if len(filas) > 3:
            estilo.append(("BACKGROUND", (0, 3), (0, -1), nombre_fill))
        t.setStyle(TableStyle(estilo))
        historia += [t, Spacer(1, 12)]
        c = rep.conteos[d]
        if aplica_minimo(d, cfg) and c["total"] < cfg.comida_minimo:
            historia += [Paragraph(f"<b>Aún no se junta el mínimo de {cfg.comida_minimo} comidas (van {c['total']}).</b> "
                                   "Si no se completa a la hora límite, este día no se pide.",
                                   ParagraphStyle("aviso", parent=base, textColor=colors.HexColor("#B42318"))),
                         Spacer(1, 8)]
        platos = [Paragraph(escape(f"{k}: {v}"), base) for k, v in c["platillos"].items()]
        guarn = [Paragraph(escape(f"{k}: {v}"), base) for k, v in c["guarniciones"].items()]
        resumen = [[Paragraph("<b>TOTAL COMIDAS</b>", base), Paragraph(f"<b>{c['total']}</b>", base), ""]]
        for i in range(max(len(platos), len(guarn), 1)):
            resumen.append([Paragraph("Platillos / guarniciones", italica) if i == 0 else "",
                            platos[i] if i < len(platos) else "", guarn[i] if i < len(guarn) else ""])
        r = Table(resumen, colWidths=[1.55 * inch, cols[1] + 0.25 * inch, ancho - cols[1] - 1.8 * inch])
        r.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, -1), 0),
                               ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
        historia.append(r)
    doc.build(historia)
    return buf.getvalue()
