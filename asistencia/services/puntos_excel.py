"""Importar puntos de venta desde Excel, con el formato del reporte diario:

    1-Dec | FELIPE | ANGELINA | … | RESA | TOTAL
    CONTRATOS | 1 | 0 | …
    CABINAS | …
    PUNTOS/CONTRATO | … · AD | … · PUNTOS AD | … · ETAPA 4 | … · PUNTOS E4 | …

Puede haber varios días (bloques) en la misma hoja o en varias hojas. La columna TOTAL solo se usa para revisar.
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import openpyxl

from ..models import Empleado, RegistroPuntos
from . import puntos as pt

FILAS = {
    "CONTRATOS": "contratos", "CONTRATO": "contratos", "CABINAS": "cabinas", "CABINA": "cabinas",
    "PUNTOS/CONTRATO": "puntos_contrato", "PUNTOS CONTRATO": "puntos_contrato", "PUNTOS/CONTRATOS": "puntos_contrato",
    "AD": "ad", "PUNTOS AD": "puntos_ad", "PUNTOS/AD": "puntos_ad",
    "ETAPA 4": "etapa4", "ETAPA4": "etapa4", "E4": "etapa4", "PUNTOS E4": "puntos_e4", "PUNTOS/E4": "puntos_e4",
    "PUNTOS ETAPA 4": "puntos_e4",
}
MESES = {"JAN": 1, "ENE": 1, "FEB": 2, "MAR": 3, "APR": 4, "ABR": 4, "MAY": 5, "JUN": 6, "JUL": 7, "AUG": 8,
         "AGO": 8, "SEP": 9, "SET": 9, "OCT": 10, "NOV": 11, "DEC": 12, "DIC": 12}


def _norm(v) -> str:
    s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().upper()


def leer_fecha(v, anio: int) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    m = re.match(r"^(\d{1,2})[\s\-/\.]*([A-Z]{3})", _norm(v))
    if m and m.group(2) in MESES:
        try:
            return date(anio, MESES[m.group(2)], int(m.group(1)))
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})[/\-](\d{1,2})(?:[/\-](\d{2,4}))?$", _norm(v))
    if m:
        a = int(m.group(3)) if m.group(3) else anio
        try:
            return date(a + 2000 if a < 100 else a, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


@dataclass
class Fila:
    fecha: date
    nombre: str
    empleado: Empleado | None  # None con es_resa=True → columna RESA
    es_resa: bool
    valores: dict


@dataclass
class Analisis:
    filas: list[Fila] = field(default_factory=list)
    desconocidos: set = field(default_factory=set)
    avisos: list[str] = field(default_factory=list)

    @property
    def fechas(self):
        return sorted({f.fecha for f in self.filas})


def _buscar_empleado(nombre: str, empleados) -> Empleado | None:
    n = _norm(nombre)
    for e in empleados:
        if _norm(e.nombre) == n or (e.alias_planeacion and _norm(e.alias_planeacion) == n):
            return e
    return None


def _hojas(contenido: bytes) -> list[list[list]]:
    """Filas de cada hoja. Acepta Excel (.xlsx/.xlsm), CSV (coma o punto y coma) o texto pegado desde Excel (tabs)."""
    if contenido[:2] == b"PK":  # los .xlsx son un ZIP
        wb = openpyxl.load_workbook(io.BytesIO(contenido), data_only=True)
        return [[list(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets]
    import csv

    for cod in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            texto = contenido.decode(cod)
            break
        except UnicodeDecodeError:
            continue
    muestra = texto[:5000]
    sep = max(("\t", ";", ","), key=muestra.count)  # pegado desde Excel = tabuladores
    return [[list(r) for r in csv.reader(io.StringIO(texto), delimiter=sep)]]


def analizar(contenido: bytes, anio: int) -> Analisis:
    empleados = list(Empleado.objects.all())
    an = Analisis()
    for filas in _hojas(contenido):
        for i, r in enumerate(filas):
            # Encabezado: primera celda con fecha y la fila siguiente empieza con CONTRATOS (u otro concepto)
            if not r or i + 1 >= len(filas):
                continue
            fecha = leer_fecha(r[0], anio)
            if not fecha or _norm(filas[i + 1][0] if filas[i + 1] else "") not in FILAS:
                continue
            columnas = {}  # índice → (nombre, empleado, es_resa)
            total_col = None
            for j, v in enumerate(r[1:], start=1):
                nombre = _norm(v)
                if not nombre:
                    continue
                if nombre == "TOTAL":
                    total_col = j
                elif nombre == "RESA":
                    columnas[j] = ("RESA", None, True)
                else:
                    e = _buscar_empleado(nombre, empleados)
                    if e is None:
                        an.desconocidos.add(str(v).strip())
                    columnas[j] = (str(v).strip(), e, False)
            datos = {j: {} for j in columnas}
            k = i + 1
            while k < len(filas) and filas[k] and _norm(filas[k][0]) in FILAS:
                campo = FILAS[_norm(filas[k][0])]
                suma = Decimal("0")
                for j in columnas:
                    v = filas[k][j] if j < len(filas[k]) else None
                    txt = "" if v is None else str(v)
                    datos[j][campo] = txt
                    try:
                        suma += Decimal(txt.replace(",", ".") or "0")
                    except Exception:  # noqa: BLE001
                        pass
                if total_col is not None and total_col < len(filas[k]) and filas[k][total_col] not in (None, ""):
                    try:
                        t = Decimal(str(filas[k][total_col]))
                        if abs(t - suma) > Decimal("0.02"):
                            an.avisos.append(f"{fecha:%d/%m}: {pt.ETIQUETAS[campo]} suma {suma} pero el TOTAL dice {t}.")
                    except Exception:  # noqa: BLE001
                        pass
                k += 1
            for j, (nombre, e, es_resa) in columnas.items():
                if not any(str(v).strip() for v in datos[j].values()):
                    continue  # columna vacía ese día (p. ej. días aún por venir en la plantilla): no se toca
                if e is not None or es_resa:
                    an.filas.append(Fila(fecha, nombre, e, es_resa, datos[j]))
    if not an.filas:
        an.avisos.append("No encontré bloques de puntos: la primera celda debe tener la fecha (p. ej. 1-Dec) "
                         "y abajo los conceptos CONTRATOS, CABINAS, PUNTOS/CONTRATO, AD, PUNTOS AD, ETAPA 4, PUNTOS E4.")
    return an


def _en_ceros(valores: dict) -> bool:
    for v in valores.values():
        t = str(v or "").strip().replace(",", ".")
        if not t:
            continue
        try:
            if Decimal(t) != 0:
                return False
        except Exception:  # noqa: BLE001 - un texto raro lo valida guardar()
            return False
    return True


def aplicar(an: Analisis, user, hoy: date) -> tuple[int, list[str]]:
    """Todo o nada: si alguna fila falla, no se guarda ninguna."""
    from django.db import transaction

    cambios, errores = 0, []
    try:
        with transaction.atomic():
            for f in an.filas:
                if _en_ceros(f.valores) and not RegistroPuntos.objects.filter(empleado=f.empleado, fecha=f.fecha).exists():
                    continue  # días por venir o antes de su ingreso, todo en 0: no hay nada que guardar
                try:
                    if pt.guardar(user, f.empleado, f.fecha, f.valores, hoy):
                        cambios += 1
                except pt.ErrorPuntos as ex:
                    errores.append(f"{f.fecha:%d/%m} {f.nombre}: {ex}")
            if errores:
                raise pt.ErrorPuntos("rollback")
    except pt.ErrorPuntos:
        return 0, errores + ["No se guardó nada: corrige esas filas y vuelve a subir el archivo."]
    return cambios, errores


CONCEPTOS = ["CONTRATOS", "CABINAS", "PUNTOS/CONTRATO", "AD", "PUNTOS AD", "ETAPA 4", "PUNTOS E4"]


def plantilla(mes: date) -> bytes:
    """Excel del mes con un bloque por día (fecha, agentes, RESA y TOTAL) listo para llenar e importar.

    Trae lo que ya esté capturado; los días sin datos quedan en blanco y al importar no se tocan.
    """
    import calendar

    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from ..models import RegistroPuntos

    ini = mes.replace(day=1)
    fin = ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])
    agentes = sorted(pt.agentes(ini, fin), key=lambda e: e.clave_orden)
    regs = {(r.empleado_id, r.fecha): r for r in RegistroPuntos.objects.filter(fecha__range=(ini, fin))}
    campos = pt.CAMPOS
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"Puntos {ini:%m-%Y}"
    azul, gris = PatternFill("solid", fgColor="201D48"), PatternFill("solid", fgColor="EEF2F6")
    resa_f, total_f = PatternFill("solid", fgColor="FFF2CC"), PatternFill("solid", fgColor="E2EFDA")
    linea = Side(style="thin", color="C9D2D8")
    borde = Border(left=linea, right=linea, top=linea, bottom=linea)
    ncol = len(agentes) + 3  # concepto + agentes + RESA + TOTAL
    fila = 1
    d = ini
    while d <= fin:
        ws.cell(fila, 1, d).number_format = "d-mmm"
        nombres = [e.nombre.upper() for e in agentes] + ["RESA", "TOTAL"]
        for j, n in enumerate(nombres, start=2):
            ws.cell(fila, j, n)
        for j in range(1, ncol + 1):
            c = ws.cell(fila, j)
            c.font, c.fill, c.alignment, c.border = Font(bold=True, color="FFFFFF"), azul, Alignment(horizontal="center"), borde
        for k, (campo, concepto) in enumerate(zip(campos, CONCEPTOS), start=1):
            r = fila + k
            ws.cell(r, 1, concepto).font = Font(bold=True)
            ws.cell(r, 1).fill = gris
            for j, e in enumerate(agentes, start=2):
                reg = regs.get((e.id, d))
                v = getattr(reg, campo) if reg else None
                ws.cell(r, j, (float(v) if campo in pt.DECIMALES else v) if v else None)
            resa = regs.get((None, d))
            v = getattr(resa, campo) if resa else None
            ws.cell(r, ncol - 1, (float(v) if campo in pt.DECIMALES else v) if v else None).fill = resa_f
            ws.cell(r, ncol, f"=SUM({get_column_letter(2)}{r}:{get_column_letter(ncol - 1)}{r})").fill = total_f
            ws.cell(r, ncol).font = Font(bold=True)
            for j in range(1, ncol + 1):
                ws.cell(r, j).border = borde
                if j > 1 and campo in pt.DECIMALES:
                    ws.cell(r, j).number_format = "0.00"
        fila += len(campos) + 2  # un renglón en blanco entre días
        d = date.fromordinal(d.toordinal() + 1)
    ws.column_dimensions["A"].width = 17
    for j in range(2, ncol + 1):
        ws.column_dimensions[get_column_letter(j)].width = 12
    ws.freeze_panes = "B1"
    ins = wb.create_sheet("Instrucciones")
    for i, t in enumerate([
        "Cómo llenar la plantilla de puntos de venta",
        "1. Cada día es un bloque: la fecha arriba a la izquierda, los agentes, RESA y TOTAL.",
        "2. Llena los números de cada agente en su columna. No cambies los nombres ni la fecha.",
        "3. TOTAL se calcula solo (suma de agentes y RESA).",
        "4. Los días que dejes en blanco no se tocan al importar. Para poner un día en ceros, escribe 0.",
        "5. Súbela en Puntos de venta → Importar Excel; antes de guardar verás una vista previa.",
    ], start=1):
        ins.cell(i, 1, t).font = Font(bold=(i == 1), size=13 if i == 1 else 11)
    ins.column_dimensions["A"].width = 100
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
