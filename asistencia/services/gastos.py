"""Gastos: fondo por periodo (normalmente mensual), registro de gastos con comprobante e informes."""

import calendar
import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import Q, Sum
from django.utils.html import escape

from ..models import Gasto, PeriodoGasto

MESES = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE",
         "NOVIEMBRE", "DICIEMBRE"]
DIAS = ["LUNES", "MARTES", "MIÉRCOLES", "JUEVES", "VIERNES", "SÁBADO", "DOMINGO"]
MONTO_SUGERIDO = Decimal("4000.00")
MAX_BYTES = 10 * 1024 * 1024


class ErrorGasto(ValueError):
    pass


def nombre_mes(d: date) -> str:
    return f"{MESES[d.month - 1].capitalize()} {d.year}"


def rango_mes(d: date) -> tuple[date, date]:
    return d.replace(day=1), d.replace(day=calendar.monthrange(d.year, d.month)[1])


def monto(texto) -> Decimal:
    t = str(texto or "").strip().replace("$", "").replace(" ", "")
    if "," in t and "." in t:
        t = t.replace(",", "")
    else:
        t = t.replace(",", ".")
    try:
        v = Decimal(t).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise ErrorGasto("Escribe el monto como número, por ejemplo 405 o 405.50.") from None
    if v < 0:
        raise ErrorGasto("El monto no puede ser negativo.")
    return v


def periodo_de(d: date) -> PeriodoGasto | None:
    return PeriodoGasto.objects.filter(desde__lte=d, hasta__gte=d).order_by("-desde").first()


def periodo_actual(hoy: date) -> PeriodoGasto:
    """El periodo que cubre hoy; si no hay, crea el del mes con el monto del último periodo (o 4,000)."""
    p = periodo_de(hoy)
    if p:
        return p
    ultimo = PeriodoGasto.objects.order_by("-desde").first()
    desde, hasta = rango_mes(hoy)
    return PeriodoGasto.objects.create(nombre=nombre_mes(hoy), desde=desde, hasta=hasta,
                                       asignado=ultimo.asignado if ultimo else MONTO_SUGERIDO)


def gastado(desde: date, hasta: date) -> Decimal:
    return Gasto.objects.filter(fecha__range=(desde, hasta)).aggregate(s=Sum("monto"))["s"] or Decimal("0")


def asignado_en(desde: date, hasta: date) -> Decimal:
    q = PeriodoGasto.objects.filter(desde__lte=hasta, hasta__gte=desde)
    return q.aggregate(s=Sum("asignado"))["s"] or Decimal("0")


def preparar_comprobante(archivo) -> tuple[bytes, str]:
    """Imagen (JPG, PNG, WebP…) → JPEG de 1600 px como máximo y bien orientado. PDF se guarda tal cual."""
    if archivo.size > MAX_BYTES:
        raise ErrorGasto("El comprobante pesa más de 10 MB.")
    inicio = archivo.read(5)
    archivo.seek(0)
    if inicio == b"%PDF-":
        return archivo.read(), "application/pdf"
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        img = Image.open(archivo, formats=("JPEG", "PNG", "WEBP", "GIF", "BMP"))
        img.load()
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise ErrorGasto("No se reconoce el comprobante. Sube una foto (JPG o PNG) o un PDF.") from None
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        fondo = Image.new("RGB", img.size, "white")
        fondo.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[-1])
        img = fondo
    img.thumbnail((1600, 1600))
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=82)
    return out.getvalue(), "image/jpeg"


def dinero(v) -> str:
    return f"${Decimal(v or 0):,.2f}"


# ---------- Informe en tabla (semanas lunes a sábado, como la hoja de gastos) ----------

@dataclass
class Semana:
    dias: list  # fechas lunes..sábado (y domingo si hubo gasto)
    filas: list  # [(concepto, {fecha: monto})]
    totales: dict = field(default_factory=dict)
    total: Decimal = Decimal("0")


@dataclass
class Informe:
    desde: date
    hasta: date
    titulo: str
    inicio: Decimal
    gastado: Decimal
    saldo: Decimal
    semanas: list
    gastos: list


def titulo_rango(desde: date, hasta: date) -> str:
    if desde.day == 1 and (desde.year, desde.month) == (hasta.year, hasta.month) and hasta == rango_mes(desde)[1]:
        return f"{MESES[desde.month - 1]} {desde.year}"
    return f"DEL {desde:%d/%m/%Y} AL {hasta:%d/%m/%Y}"


def informe(desde: date, hasta: date, con_comprobantes: bool = False) -> Informe:
    qs = Gasto.objects.filter(fecha__range=(desde, hasta)).order_by("fecha", "creado")
    gastos = list(qs if con_comprobantes else qs.defer("comprobante"))
    inicio = asignado_en(desde, hasta)
    total = sum((g.monto for g in gastos), Decimal("0"))
    semanas = []
    lunes = desde - timedelta(days=desde.weekday())
    while lunes <= hasta:
        dias = [lunes + timedelta(days=i) for i in range(6)]
        domingo = lunes + timedelta(days=6)
        de_semana = [g for g in gastos if lunes <= g.fecha <= domingo]
        if any(g.fecha == domingo for g in de_semana):
            dias.append(domingo)
        por_concepto = {}
        for g in de_semana:
            clave = g.concepto.strip().upper()
            fila = por_concepto.setdefault(clave, (g.concepto.strip(), defaultdict(Decimal)))
            fila[1][g.fecha] += g.monto
        filas = [(c, dict(v)) for c, v in por_concepto.values()]
        if not any(desde <= d <= hasta for d in dias):  # p. ej. la semana que solo toca el domingo 1
            lunes += timedelta(days=7)
            continue
        s = Semana(dias=dias, filas=filas)
        s.totales = {d: sum((v.get(d, Decimal("0")) for _, v in filas), Decimal("0")) for d in dias}
        s.total = sum(s.totales.values(), Decimal("0"))
        semanas.append(s)
        lunes += timedelta(days=7)
    return Informe(desde, hasta, titulo_rango(desde, hasta), inicio, total, inicio - total, semanas, gastos)


NAVY, TEAL, GRIS, AZUL_TXT, LINEA = "#1B2A4A", "#1F5F7E", "#E7E9EE", "#1F6FBF", "#7FA7D6"


def pdf_informe(inf: Informe) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    c = {k: colors.HexColor(v) for k, v in {"navy": NAVY, "teal": TEAL, "gris": GRIS, "azul": AZUL_TXT,
                                             "linea": LINEA}.items()}
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=8.5, leading=10.5)
    der = ParagraphStyle("d", parent=base, alignment=TA_RIGHT)
    cen = ParagraphStyle("c", parent=base, alignment=TA_CENTER)
    buf = io.BytesIO()
    pag = landscape(letter)
    doc = SimpleDocTemplate(buf, pagesize=pag, leftMargin=0.5 * inch, rightMargin=0.5 * inch,
                            topMargin=0.5 * inch, bottomMargin=0.5 * inch,
                            title=f"Informe de gastos {inf.titulo.lower()}", author="SIGO Laboral")
    ancho = pag[0] - inch
    h = []
    t = Table([[Paragraph(f"INFORME DE GASTOS {inf.titulo}", ParagraphStyle(
        "t", parent=cen, fontName="Helvetica-Bold", fontSize=15, leading=18, textColor=colors.white))]],
        colWidths=[ancho])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), c["navy"]), ("TOPPADDING", (0, 0), (-1, -1), 7),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    h += [t, Spacer(1, 6)]
    etq = ParagraphStyle("e", parent=der, textColor=c["azul"])
    cifra = ParagraphStyle("n", parent=base, fontName="Helvetica-Bold", fontSize=10, leading=12,
                           textColor=colors.HexColor("#555A77"))
    res = Table([
        [Paragraph("Inicio", etq), Paragraph(dinero(inf.inicio), cifra), "", Paragraph("<b>Gastos</b>", cen)],
        [Paragraph("Saldo", etq), Paragraph(dinero(inf.saldo), cifra), "", Paragraph(dinero(inf.gastado), ParagraphStyle(
            "g", parent=cifra, alignment=TA_CENTER))],
    ], colWidths=[2.2 * inch, 1.4 * inch, 0.6 * inch, 1.3 * inch], hAlign="LEFT")
    res.setStyle(TableStyle([("BOX", (3, 0), (3, 0), 0.8, colors.black), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                             ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    h += [res, Spacer(1, 10)]
    blanco_b = ParagraphStyle("wb", parent=cen, fontName="Helvetica-Bold", textColor=colors.white, fontSize=8)
    fecha_st = ParagraphStyle("f", parent=cen, textColor=c["azul"], fontSize=8)
    tot_st = ParagraphStyle("tt", parent=der, fontName="Helvetica-Bold", textColor=colors.white)
    for s in inf.semanas:
        n = len(s.dias)
        w_con = 2.6 * inch
        w_tot = 1.0 * inch
        w_dia = (ancho - w_con - w_tot) / n
        filas = [
            [""] + [Paragraph(DIAS[d.weekday()], blanco_b) for d in s.dias] + [""],
            [Paragraph("<b>CONCEPTO</b>", ParagraphStyle("cc", parent=cen, textColor=c["azul"], fontSize=10))]
            + [Paragraph(f"{d:%d/%m/%Y}", fecha_st) for d in s.dias] + [""],
        ]
        cuerpo = s.filas + [("", {})] * max(0, 3 - len(s.filas))
        for concepto, valores in cuerpo:
            filas.append([Paragraph(escape(concepto), base)]
                         + [Paragraph(dinero(valores[d]) if d in valores else "", der) for d in s.dias] + [""])
        filas.append([Paragraph("<b>TOTAL</b>", ParagraphStyle("T", parent=base, textColor=colors.white))]
                     + [Paragraph(dinero(s.totales[d]), tot_st) for d in s.dias]
                     + [Paragraph(dinero(s.total), tot_st)])
        t = Table(filas, colWidths=[w_con] + [w_dia] * n + [w_tot])
        estilo = [
            ("BACKGROUND", (1, 0), (-1, 0), c["navy"]),
            ("BACKGROUND", (1, 1), (-1, 1), c["gris"]),
            ("BACKGROUND", (-1, 2), (-1, -2), c["gris"]),
            ("BACKGROUND", (0, -1), (-1, -1), c["teal"]),
            ("GRID", (0, 1), (-1, -2), 0.5, c["linea"]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        for j, d in enumerate(s.dias, start=1):
            if not inf.desde <= d <= inf.hasta:  # días fuera del rango del informe
                estilo.append(("TEXTCOLOR", (j, 0), (j, 1), colors.HexColor("#9AA0B4")))
        t.setStyle(TableStyle(estilo))
        h += [KeepTogether([t]), Spacer(1, 14)]
    doc.build(h)
    return buf.getvalue()


def excel_informe(inf: Informe) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "Gastos"[:31]
    hexa = lambda c: c.lstrip("#").upper()  # noqa: E731
    fill = lambda c: PatternFill("solid", fgColor=hexa(c))  # noqa: E731
    fino = Side(style="thin", color=hexa(LINEA))
    borde = Border(left=fino, right=fino, top=fino, bottom=fino)
    moneda = '"$"#,##0.00'
    max_dias = max((len(s.dias) for s in inf.semanas), default=6)
    ultima = 2 + max_dias
    ws.column_dimensions["A"].width = 34
    for col in range(2, ultima + 1):
        ws.column_dimensions[ws.cell(row=1, column=col).column_letter].width = 14
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ultima)
    c = ws.cell(row=1, column=1, value=f"INFORME DE GASTOS {inf.titulo}")
    c.fill, c.font, c.alignment = fill(NAVY), Font(bold=True, color="FFFFFF", size=16), Alignment(horizontal="center")
    for r, (et, v) in enumerate((("Inicio", inf.inicio), ("Saldo", inf.saldo)), start=2):
        ws.cell(row=r, column=1, value=et).alignment = Alignment(horizontal="right")
        ws.cell(row=r, column=1).font = Font(color=hexa(AZUL_TXT))
        x = ws.cell(row=r, column=2, value=float(v))
        x.number_format, x.font = moneda, Font(bold=True, color="555A77")
    g = ws.cell(row=2, column=4, value="Gastos")
    g.font, g.alignment, g.border = Font(bold=True), Alignment(horizontal="center"), Border(
        left=Side(style="thin"), right=Side(style="thin"), top=Side(style="thin"), bottom=Side(style="thin"))
    x = ws.cell(row=3, column=4, value=float(inf.gastado))
    x.number_format, x.font, x.alignment = moneda, Font(bold=True, color="555A77"), Alignment(horizontal="center")
    fila = 5
    for s in inf.semanas:
        tot_col = 2 + len(s.dias)
        for j, d in enumerate(s.dias, start=2):
            a = ws.cell(row=fila, column=j, value=DIAS[d.weekday()])
            a.fill, a.font, a.alignment = fill(NAVY), Font(color="FFFFFF", size=9), Alignment(horizontal="center")
            b = ws.cell(row=fila + 1, column=j, value=d)
            b.number_format, b.fill = "dd/mm/yyyy", fill(GRIS)
            b.font, b.alignment = Font(color=hexa(AZUL_TXT), size=9), Alignment(horizontal="center")
        ws.cell(row=fila, column=tot_col).fill = fill(NAVY)
        ws.cell(row=fila + 1, column=tot_col).fill = fill(GRIS)
        cc = ws.cell(row=fila + 1, column=1, value="CONCEPTO")
        cc.font, cc.alignment = Font(bold=True, color=hexa(AZUL_TXT), size=12), Alignment(horizontal="center")
        r = fila + 2
        cuerpo = s.filas + [("", {})] * max(0, 3 - len(s.filas))
        for concepto, valores in cuerpo:
            ws.cell(row=r, column=1, value=concepto).border = borde
            for j, d in enumerate(s.dias, start=2):
                k = ws.cell(row=r, column=j, value=float(valores[d]) if d in valores else None)
                k.number_format, k.border = moneda, borde
            ws.cell(row=r, column=tot_col).fill = fill(GRIS)
            ws.cell(row=r, column=tot_col).border = borde
            r += 1
        for col in range(1, tot_col + 1):
            k = ws.cell(row=r, column=col)
            k.fill, k.font = fill(TEAL), Font(bold=True, color="FFFFFF")
        ws.cell(row=r, column=1, value="TOTAL")
        for j, d in enumerate(s.dias, start=2):
            ws.cell(row=r, column=j, value=float(s.totales[d])).number_format = moneda
        ws.cell(row=r, column=tot_col, value=float(s.total)).number_format = moneda
        fila = r + 3
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------- Informe de comprobantes (concepto, fecha e imagen) ----------

def pdf_comprobantes(inf: Informe) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    base = ParagraphStyle("b", fontName="Helvetica", fontSize=10, leading=13)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch,
                            topMargin=0.6 * inch, bottomMargin=0.6 * inch,
                            title=f"Comprobantes de gastos {inf.titulo.lower()}", author="SIGO Laboral")
    ancho = letter[0] - 1.2 * inch
    t = Table([[Paragraph(f"COMPROBANTES DE GASTOS {inf.titulo}", ParagraphStyle(
        "t", parent=base, alignment=TA_CENTER, fontName="Helvetica-Bold", fontSize=14, leading=17,
        textColor=colors.white))]], colWidths=[ancho])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(NAVY)),
                           ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    h = [t, Spacer(1, 4), Paragraph(
        f"{len(inf.gastos)} gasto{'s' if len(inf.gastos) != 1 else ''} · total {dinero(inf.gastado)}",
        ParagraphStyle("s", parent=base, alignment=TA_CENTER, textColor=colors.HexColor("#555A77"))), Spacer(1, 10)]
    if not inf.gastos:
        h.append(Paragraph("Sin gastos en el periodo.", base))
    max_w, max_h = ancho - 12, 3.7 * inch
    for g in inf.gastos:
        cab = Table([[Paragraph(f"<b>{escape(g.concepto)}</b>", base),
                      Paragraph(f"{g.fecha:%d/%m/%Y}", base), Paragraph(f"<b>{dinero(g.monto)}</b>", base)]],
                    colWidths=[ancho - 2.6 * inch, 1.3 * inch, 1.3 * inch])
        cab.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(GRIS)),
                                 ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        bloque = [cab, Spacer(1, 6)]
        if g.comprobante and g.comprobante_tipo.startswith("image/"):
            datos = bytes(g.comprobante)
            iw, ih = ImageReader(io.BytesIO(datos)).getSize()
            k = min(max_w / iw, max_h / ih, 1.0 if iw > 400 else max_w / iw)
            img = Image(io.BytesIO(datos), width=iw * k, height=ih * k)
            img.hAlign = "CENTER"
            bloque.append(img)
        elif g.comprobante:
            bloque.append(Paragraph("<i>Comprobante en PDF: se consulta en SIGO → Gastos.</i>", base))
        else:
            bloque.append(Paragraph("<i>Sin comprobante.</i>", base))
        h += [KeepTogether(bloque), Spacer(1, 16)]
    doc.build(h)
    return buf.getvalue()


def q_periodo(p: PeriodoGasto):
    return Q(fecha__gte=p.desde, fecha__lte=p.hasta)
