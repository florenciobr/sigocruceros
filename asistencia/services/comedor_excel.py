"""Excel semanal de comidas con el formato de la hoja «COMIDAS» que usa el comedor.

Una hoja por semana (lunes a viernes):
- Fila 1: franja oscura alta con el menú de cada día (platillos y guarniciones).
- Fila 2: mes y año. Fila 3: día de la semana. Fila 4: fecha.
- Fila 5: PLATO · GUARNICION 1 · GUARNICION 2 por día (azul claro).
- Una fila por empleado con lo que pidió cada día; el nombre lleva el color de su equipo
  (el de su supervisora en la planeación) o gris oscuro si no tiene equipo.
- Cada celda tiene lista desplegable con las opciones del menú de ese día, para usarla también como plantilla.
- Al final, las comidas extra autorizadas y una hoja «Resumen» con cuántos platillos y guarniciones pedir.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from ..models import Configuracion, Empleado, MenuDia, PedidoComida
from . import comedor as com

DIAS = ["LUNES", "MARTES", "MIÉRCOLES", "JUEVES", "VIERNES"]
OSCURO = "44546A"       # gris pizarra de la hoja original (franja, títulos, nombres sin equipo)
ENCABEZADO = "8EA9DB"   # azul claro de PLATO / GUARNICION
ANCHOS = {"A": 13}
ANCHO_PLATO, ANCHO_GUARNICION = 22, 15

_fino = Side(style="thin", color="000000")
_medio = Side(style="medium", color="000000")
BORDE = Border(left=_fino, right=_fino, top=_fino, bottom=_fino)
CENTRO = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _relleno(hex6: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex6.lstrip("#").upper())


def _texto_sobre(hex6: str) -> str:
    """Blanco o negro según lo oscuro del fondo."""
    h = hex6.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "FFFFFF" if (0.299 * r + 0.587 * g + 0.114 * b) < 140 else "000000"


def _color_nombre(e: Empleado) -> str:
    if e.es_supervisora and e.color_equipo:
        return e.color_equipo
    if e.supervisora_id and e.supervisora and e.supervisora.color_equipo:
        return e.supervisora.color_equipo
    return OSCURO


def _lista(opciones: list[str]) -> str | None:
    """Fórmula de lista desplegable (Excel limita la lista a 255 caracteres y no admite comas dentro)."""
    limpias = [o.replace(",", " ").replace('"', "'").strip() for o in opciones if o and o.strip()]
    if not limpias:
        return None
    texto = ",".join(limpias)
    return f'"{texto[:250]}"'


def libro_semana(lunes: date) -> tuple[bytes, str]:
    cfg = Configuracion.get()
    dias = com.semana(lunes, cfg)
    menus = {m.fecha: m for m in MenuDia.objects.filter(fecha__in=dias)}
    pedidos = (PedidoComida.objects.filter(fecha__in=dias, estado=PedidoComida.ACTIVO)
               .select_related("empleado").order_by("extra", "creado"))
    normal: dict[tuple[int, date], PedidoComida] = {}
    extras: list[PedidoComida] = []
    for p in pedidos:
        if p.extra:
            extras.append(p)
        else:
            normal.setdefault((p.empleado_id, p.fecha), p)

    con_pedido = {p.empleado_id for p in pedidos}
    empleados = [e for e in Empleado.objects.select_related("supervisora").order_by(
        "orden", "fecha_alta", "nombre") if e.activo or e.pk in con_pedido]
    empleados.sort(key=lambda e: (e.orden is None, e.orden or 0, e.fecha_alta, e.nombre))

    wb = Workbook()
    ws = wb.active
    ws.title = f"{dias[0]:%d}-{dias[-1]:%d}{_mes(dias[-1]).upper()}"[:31]

    # Anchos y altos
    for col, ancho in ANCHOS.items():
        ws.column_dimensions[col].width = ancho
    for i in range(5):
        base = 2 + i * 3
        ws.column_dimensions[get_column_letter(base)].width = ANCHO_PLATO
        for j in (1, 2):
            ws.column_dimensions[get_column_letter(base + j)].width = ANCHO_GUARNICION
    ws.row_dimensions[1].height = 120
    ws.row_dimensions[2].height = 22

    oscuro, blanco = _relleno(OSCURO), Font(name="Calibri", color="FFFFFF")
    # Columna A (filas 1-5): título
    ws.merge_cells("A1:A5")
    a1 = ws["A1"]
    a1.value = f"COMIDAS\n\n{_rango(dias[0], dias[-1])}"
    a1.font = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
    a1.alignment = CENTRO

    # Fila 2: mes y año
    ws.merge_cells(start_row=2, start_column=2, end_row=2, end_column=16)
    ref = dias[len(dias) // 2]  # el mes de la mayoría de los días
    c = ws.cell(2, 2, f"{_mes(ref).capitalize()} {ref:%Y}")
    c.font = Font(name="Calibri", bold=True, size=20, color="FFFFFF")
    c.alignment = CENTRO

    for i, d in enumerate(dias):
        col = 2 + i * 3
        menu = menus.get(d)
        # Fila 1: menú del día en la franja oscura
        ws.merge_cells(start_row=1, start_column=col, end_row=1, end_column=col + 2)
        if menu:
            txt = "PLATILLOS\n" + "\n".join(menu.platillos)
            if menu.guarniciones:
                txt += "\n\nGUARNICIONES\n" + " · ".join(menu.guarniciones)
        else:
            txt = "Sin menú capturado"
        m1 = ws.cell(1, col, txt)
        m1.font = Font(name="Calibri", size=10, color="FFFFFF", bold=bool(menu))
        m1.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        # Fila 3: día · Fila 4: fecha
        ws.merge_cells(start_row=3, start_column=col, end_row=3, end_column=col + 2)
        ws.cell(3, col, DIAS[i]).font = Font(name="Calibri", bold=True, color="FFFFFF")
        ws.merge_cells(start_row=4, start_column=col, end_row=4, end_column=col + 2)
        f4 = ws.cell(4, col, d)
        f4.number_format = "[$-80A]d-mmm-yyyy;@"
        f4.font = blanco
        for fila in (3, 4):
            ws.cell(fila, col).alignment = CENTRO
        # Fila 5: encabezados
        for j, t in enumerate(("PLATO", "GUARNICION 1", "GUARNICION 2")):
            h = ws.cell(5, col + j, t)
            h.fill = _relleno(ENCABEZADO)
            h.font = Font(name="Calibri", color="FFFFFF", bold=True, size=10)
            h.alignment = CENTRO

    # Franja oscura y bordes del encabezado
    for fila in range(1, 5):
        for col in range(1, 17):
            celda = ws.cell(fila, col)
            celda.fill = oscuro
            celda.border = BORDE
    for col in range(1, 17):
        ws.cell(5, col).border = BORDE
    ws.cell(5, 1).fill = oscuro

    # Filas de empleados
    fila = 6
    fuente_nombre = Font(name="Trebuchet MS", bold=True, size=10)
    for e in empleados:
        _fila_persona(ws, fila, e.nombre, _color_nombre(e), fuente_nombre,
                      [normal.get((e.pk, d)) for d in dias])
        fila += 1
    primera = 6
    # Extras al final, con su propia fila
    for p in extras:
        idx = dias.index(p.fecha)
        celdas = [None] * len(dias)
        celdas[idx] = p
        _fila_persona(ws, fila, f"{p.empleado.nombre} (extra)", _color_nombre(p.empleado), fuente_nombre, celdas)
        fila += 1
    # Una fila libre para anotar a mano (como en la hoja original)
    _fila_persona(ws, fila, "", "FFFFFF", fuente_nombre, [None] * len(dias))
    fin = fila

    # Listas desplegables con el menú de cada día
    for i, d in enumerate(dias):
        menu = menus.get(d)
        if not menu:
            continue
        col = 2 + i * 3
        for opciones, columnas in ((menu.platillos, [col]), (menu.guarniciones, [col + 1, col + 2])):
            formula = _lista(opciones)
            if not formula:
                continue
            dv = DataValidation(type="list", formula1=formula, allow_blank=True)
            dv.error, dv.errorTitle = "Elige una opción del menú de ese día.", "Opción no válida"
            dv.errorStyle = "warning"
            for cc in columnas:
                letra = get_column_letter(cc)
                dv.add(f"{letra}{primera}:{letra}{fin}")
            ws.add_data_validation(dv)

    ws.freeze_panes = "B6"
    ws.print_title_rows = "3:5"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.3

    _hoja_resumen(wb, dias, menus, normal, extras)

    buf = BytesIO()
    wb.save(buf)
    nombre = f"comidas-{dias[0]:%Y-%m-%d}"
    return buf.getvalue(), nombre


def _fila_persona(ws, fila: int, nombre: str, color: str, fuente: Font, pedidos: list) -> None:
    a = ws.cell(fila, 1, nombre)
    a.number_format = "@"
    a.fill = _relleno(color)
    a.font = Font(name=fuente.name, bold=True, size=10, color=_texto_sobre(color))
    a.alignment = Alignment(vertical="center")
    a.border = Border(left=_medio, right=_fino, top=_fino, bottom=_fino)
    for i, p in enumerate(pedidos):
        col = 2 + i * 3
        valores = (p.platillo, p.guarnicion1, p.guarnicion2) if p else ("", "", "")
        for j, v in enumerate(valores):
            c = ws.cell(fila, col + j, v or None)
            c.border = BORDE
            c.font = Font(name="Calibri", size=10)
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _hoja_resumen(wb, dias, menus, normal, extras) -> None:
    ws = wb.create_sheet("Resumen")
    ws["A1"] = "Comidas por día · para el comedor"
    ws["A1"].font = Font(bold=True, size=14, color=OSCURO)
    ws.append([])
    ws.append(["Día", "Fecha", "Comidas", "Platillos", "Guarniciones"])
    for c in ws[3]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = _relleno(OSCURO)
        c.alignment = CENTRO
    todos = list(normal.values()) + extras
    for i, d in enumerate(dias):
        del_dia = [p for p in todos if p.fecha == d]
        plat = Counter(p.platillo for p in del_dia if p.platillo)
        guar = Counter(g for p in del_dia for g in (p.guarnicion1, p.guarnicion2) if g)
        ws.append([
            DIAS[i].capitalize(), d, len(del_dia),
            "\n".join(f"{k}: {v}" for k, v in plat.most_common()) or ("—" if menus.get(d) else "Sin menú"),
            "\n".join(f"{k}: {v}" for k, v in guar.most_common()) or "—",
        ])
        r = ws.max_row
        ws.cell(r, 2).number_format = "DD/MM/YYYY"
        for col in range(1, 6):
            ws.cell(r, col).alignment = Alignment(vertical="top", wrap_text=True)
            ws.cell(r, col).border = BORDE
    total = ws.max_row + 1
    ws.cell(total, 1, "Total de la semana").font = Font(bold=True)
    ws.cell(total, 3, f"=SUM(C4:C{total - 1})").font = Font(bold=True)
    for col, ancho in zip("ABCDE", (14, 12, 10, 34, 34)):
        ws.column_dimensions[col].width = ancho


_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre"]


def _mes(d: date) -> str:
    return _MESES[d.month - 1]


def _rango(a: date, b: date) -> str:
    if a.month == b.month:
        return f"{a.day}–{b.day} {_mes(b)}"
    return f"{a.day} {_mes(a)[:3]} – {b.day} {_mes(b)[:3]}"
