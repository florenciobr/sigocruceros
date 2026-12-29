"""Planeación mensual (Excel de RH): qué turno tiene cada agente cada día.

Formato que se lee (una hoja por mes, p. ej. «NOVIEMBRE2026»):
- Una fila con «NOMBRE …» en la columna A y el nombre interno de cada agente en las columnas siguientes.
- Debajo, una fila por día con la fecha en la columna A.
- Celdas: 1, 2, 3… = turno (clave del horario) · amarillo = descanso · VAC · AUS · SUSP ·
  fila en rojo sin valor = festivo · INC = incapacidad · REC… = descanso que se recupera.
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime

from django.db import transaction
from django.utils import timezone

from ..models import Empleado, Horario, PlanDia

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]

AMARILLOS = {"FFFFC000", "FFFFFF00", "FFFFD966", "FFFFE699", "FFFFEB9C"}
ROJOS = {"FFFF0000", "FFC00000"}

TEXTO_A_CODIGO = {
    "VAC": "V", "VACACIONES": "V", "V": "V",
    "AUS": "AUS", "FALTA": "AUS",
    "SUSP": "SUSP", "SUS": "SUSP",
    "INC": "I", "I": "I", "INCAPACIDAD": "I",
    "D": "R", "DESC": "R", "DESCANSO": "R", "R": "R",
    "OH": "OH", "FEST": "OH", "FESTIVO": "OH",
    "ABPP": "ABPP", "ABP": "ABP", "PERM": "ABPP",
}


def _norm(t) -> str:
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _nombre_base(t) -> str:
    """«AZUCENA 13» → «azucena»; «CARLOS D.» → «carlos d»."""
    return re.sub(r"(\s+\d+)+$", "", _norm(t))


def _color(c) -> str:
    try:
        if c.fill is None or not c.fill.fill_type:
            return ""
        f = c.fill.fgColor
        return f.rgb if f is not None and f.type == "rgb" and isinstance(f.rgb, str) else ""
    except Exception:  # noqa: BLE001
        return ""


def _colores_tema(wb) -> list[str]:
    """Colores del tema de Excel en el orden en que los usan las celdas (0=lt1, 1=dk1, 2=lt2, 3=dk2, 4..9=accent1..6)."""
    from defusedxml import ElementTree as ET

    try:
        raiz = ET.fromstring(wb.loaded_theme)
    except Exception:  # noqa: BLE001
        return []
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    esquema = raiz.find(f".//{ns}clrScheme")
    if esquema is None:
        return []
    def color(nombre):
        n = esquema.find(f"{ns}{nombre}")
        if n is None or not len(n):
            return ""
        h = n[0]
        return (h.get("val") if h.tag.endswith("srgbClr") else h.get("lastClr")) or ""
    orden = ["lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6"]
    return [color(n).upper() for n in orden]


def _rgb_relleno(c, tema) -> str:
    """RRGGBB del relleno de la celda (directo o del tema sin tinte), o ''."""
    try:
        if not c.fill or not c.fill.fill_type:
            return ""
        f = c.fill.fgColor
        if f.type == "rgb" and isinstance(f.rgb, str):
            return f.rgb[-6:].upper()
        if f.type == "theme" and not f.tint and f.theme is not None and f.theme < len(tema):
            return tema[f.theme]
    except Exception:  # noqa: BLE001
        pass
    return ""


def familia_color(hexa: str) -> str:
    """Agrupa un color en «amarillo» o «azul» (los dos equipos); '' si no es ninguno."""
    hexa = (hexa or "").lstrip("#")[-6:]
    if len(hexa) != 6:
        return ""
    try:
        r, g, b = (int(hexa[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return ""
    if r > 200 and g > 170 and b < 130:
        return "amarillo"
    if b > 170 and r < 120 and g > 90:
        return "azul"
    return ""


def _fecha(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return None


@dataclass
class Celda:
    fecha: date
    valor: str
    codigo: str = ""
    horario: Horario | None = None
    aviso: str = ""


@dataclass
class Columna:
    indice: int
    nombre: str
    empleado: Empleado | None = None
    por_alias: bool = False
    celdas: list = field(default_factory=list)
    color: str = ""  # color del nombre en el Excel (equipo)
    supervisora: Empleado | None = None

    @property
    def clave(self):
        return f"col{self.indice}"

    @property
    def con_datos(self):
        # Columnas de exempleados que solo traen descansos/festivos (amarillo/rojo) no cuentan
        return any(c.horario or c.codigo not in ("", "R", "OH") for c in self.celdas)

    def resumen(self):
        r = {}
        for c in self.celdas:
            k = (c.horario.clave_plan or c.horario.nombre) if c.horario and not c.codigo else (c.codigo or "?")
            r[k] = r.get(k, 0) + 1
        return dict(sorted(r.items()))


@dataclass
class Analisis:
    hojas: list
    hoja: str = ""
    desde: date | None = None
    hasta: date | None = None
    columnas: list = field(default_factory=list)
    errores: list = field(default_factory=list)
    avisos: list = field(default_factory=list)

    @property
    def reconocidas(self):
        return [c for c in self.columnas if c.empleado and c.con_datos]

    @property
    def sin_empleado(self):
        return [c for c in self.columnas if not c.empleado and c.con_datos]

    @property
    def sin_columna(self):
        """Empleados activos en el periodo que no vienen en la hoja."""
        if not self.desde:
            return []
        ids = {c.empleado.id for c in self.reconocidas}
        return [
            e for e in Empleado.objects.filter(fecha_alta__lte=self.hasta).exclude(fecha_baja__lt=self.desde)
            if e.id not in ids
        ]


def _libro(contenido: bytes):
    from openpyxl import load_workbook

    return load_workbook(io.BytesIO(contenido), data_only=True)


def hoja_sugerida(nombres: list[str], hoy: date) -> str:
    """La hoja del mes actual (p. ej. «NOVIEMBRE2026»); si no hay, la última."""
    objetivo = f"{MESES[hoy.month - 1]}{hoy.year}"
    for n in nombres:
        if _norm(n).replace(" ", "") == objetivo:
            return n
    return nombres[-1] if nombres else ""


def analizar(contenido: bytes, hoja: str | None = None, hoy: date | None = None) -> Analisis:
    from django.utils import timezone

    hoy = hoy or timezone.localdate()
    try:
        wb = _libro(contenido)
    except Exception:  # noqa: BLE001
        return Analisis(hojas=[], errores=["No se pudo leer el archivo. Debe ser un Excel (.xlsx)."])
    an = Analisis(hojas=wb.sheetnames)
    an.hoja = hoja if hoja in wb.sheetnames else hoja_sugerida(wb.sheetnames, hoy)
    ws = wb[an.hoja]

    # Fila de nombres: la que dice «NOMBRE …» en la columna A
    fila_nombres = None
    for r in range(1, min(ws.max_row, 15) + 1):
        if _norm(ws.cell(r, 1).value).startswith("nombre"):
            fila_nombres = r
            break
    if not fila_nombres:
        an.errores.append("No encontré la fila de nombres (una celda «NOMBRE…» en la columna A).")
        return an

    # Filas de días
    filas = []
    for r in range(fila_nombres + 1, ws.max_row + 1):
        f = _fecha(ws.cell(r, 1).value)
        if f:
            filas.append((r, f))
    if not filas:
        an.errores.append("No encontré fechas en la columna A debajo de los nombres.")
        return an
    an.desde, an.hasta = min(f for _, f in filas), max(f for _, f in filas)

    # Empleados por nombre interno / alias
    empleados = list(Empleado.objects.all())
    por_nombre = {}
    for e in empleados:
        por_nombre.setdefault(_norm(e.nombre), e)
    por_alias = {_norm(e.alias_planeacion): e for e in empleados if e.alias_planeacion}
    horarios = {h.clave_plan.strip().upper(): h for h in Horario.objects.exclude(clave_plan="")}
    tema = _colores_tema(wb)
    sup_por_familia = {}
    for s in Empleado.objects.filter(es_supervisora=True).exclude(color_equipo=""):
        fam = familia_color(s.color_equipo)
        if fam:
            sup_por_familia.setdefault(fam, s)

    # Fila festiva: la fecha y casi todas las celdas en rojo
    festivos = set()
    for r, f in filas:
        if _color(ws.cell(r, 1)) in ROJOS:
            festivos.add(f)

    vistos = set()
    for ci in range(2, ws.max_column + 1):
        nombre = ws.cell(fila_nombres, ci).value
        if not nombre or not isinstance(nombre, str) or not _norm(nombre):
            continue
        base = _nombre_base(nombre)
        if base.startswith("turno") or base.startswith("total") or base in ("faltas",):
            continue
        col = Columna(indice=ci, nombre=nombre.strip())
        if _norm(nombre) in por_alias:
            col.empleado, col.por_alias = por_alias[_norm(nombre)], True
        else:
            col.empleado = por_nombre.get(base) or por_nombre.get(_norm(nombre))
        if col.empleado and col.empleado.id in vistos:
            an.avisos.append(f"«{nombre}» aparece dos veces; se usa la primera columna.")
            col.empleado = None
        if col.empleado:
            vistos.add(col.empleado.id)
        col.color = _rgb_relleno(ws.cell(fila_nombres, ci), tema)
        sup = sup_por_familia.get(familia_color(col.color))
        if sup and col.empleado and sup.id != col.empleado.id:
            col.supervisora = sup

        for r, f in filas:
            c = ws.cell(r, ci)
            v = c.value
            txt = "" if v is None else str(v).strip()
            color = _color(c)
            celda = Celda(fecha=f, valor=txt)
            num = None
            if isinstance(v, (int, float)) and float(v).is_integer():
                num = str(int(v))
            elif re.fullmatch(r"\d+", txt):
                num = txt
            if num is not None:
                h = horarios.get(num)
                if h:
                    celda.horario = h
                else:
                    celda.aviso = f"No hay horario con clave «{num}»"
            elif txt:
                t = _norm(txt).upper()
                if t.startswith("REC"):
                    celda.codigo = PlanDia.DESCANSO
                elif t.split(" ")[0] in TEXTO_A_CODIGO:
                    celda.codigo = TEXTO_A_CODIGO[t.split(" ")[0]]
                else:
                    celda.aviso = f"Valor «{txt}» no reconocido"
            elif color in AMARILLOS:
                celda.codigo = PlanDia.DESCANSO
            elif f in festivos or color in ROJOS:
                celda.codigo = "OH"
            else:
                continue  # vacío: la planeación no dice nada ese día
            if celda.aviso and col.empleado:
                an.avisos.append(f"{col.nombre} {f:%d/%m}: {celda.aviso}")
            col.celdas.append(celda)
        an.columnas.append(col)
    if not horarios:
        an.errores.append("Ningún horario tiene «clave en la planeación» (1, 2, 3). Ponla en Horarios.")
    return an


@transaction.atomic
def aplicar(an: Analisis, incluir: set[str], asignar: dict[str, Empleado]) -> tuple[int, int]:
    """Guarda la planeación de las columnas elegidas. Reemplaza lo que había del Excel en ese periodo.

    incluir: claves de columna a cargar. asignar: columna sin empleado → empleado elegido (se guarda como alias).
    Devuelve (empleados, días).
    """
    n_emp = n_dias = 0
    cargados = []
    for col in an.columnas:
        emp = col.empleado or asignar.get(col.clave)
        if not emp or col.clave not in incluir or not col.con_datos:
            continue
        if not col.empleado and asignar.get(col.clave):
            emp.alias_planeacion = col.nombre[:60]
            emp.save(update_fields=["alias_planeacion"])
        if col.supervisora and emp.supervisora_id != col.supervisora.id and emp.id != col.supervisora.id:
            emp.supervisora = col.supervisora
            emp.save(update_fields=["supervisora"])
        PlanDia.objects.filter(empleado=emp, fecha__range=(an.desde, an.hasta)).delete()
        PlanDia.objects.bulk_create([
            PlanDia(empleado=emp, fecha=c.fecha, horario=c.horario if not c.codigo else None, codigo=c.codigo,
                    valor=c.valor[:30])
            for c in col.celdas if (c.codigo or c.horario)
        ])
        cargados.append(emp)
        n_emp += 1
        n_dias += sum(1 for c in col.celdas if c.codigo or c.horario)
    from datetime import timedelta

    from .planning_auto import ajustar_semanas

    dias = [an.desde + timedelta(days=i) for i in range((an.hasta - an.desde).days + 1)] if an.desde else []
    ajustar_semanas(cargados, [d for d in dias if d.weekday() == 5])
    return n_emp, n_dias


DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
COD_A_TEXTO = {"V": "VAC", "AUS": "AUS", "SUSP": "SUSP", "I": "INC", "ABP": "ABP", "ABPP": "ABPP"}


def plantilla(ini: date, fin: date) -> bytes:
    """Excel de planeación del mes, en el mismo formato que se sube.

    En el mismo orden de la lista. Trae lo que ya esté cargado: número de turno, VAC, AUS…; descanso en
    amarillo y festivo en rojo. Los totales por turno cuentan solo agentes; desde su baja ya no cuenta.
    """
    from datetime import timedelta

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    empleados = [e for e in Empleado.objects.filter(activo=True, fecha_alta__lte=fin, checa_asistencia=True, solo_entrada_salida=False).exclude(fecha_baja__lte=timezone.localdate()).exclude(fecha_baja__lt=ini)
                 .select_related("supervisora")]
    empleados.sort(key=lambda e: e.clave_orden)
    turnos = list(Horario.objects.filter(activo=True).exclude(clave_plan="").order_by("clave_plan"))
    planes = {(p.empleado_id, p.fecha): p for p in
              PlanDia.objects.filter(fecha__range=(ini, fin), empleado__in=empleados).select_related("horario")}

    festivos = {f for (_eid, f), p in planes.items() if p.codigo == "OH"}
    amarillo = PatternFill("solid", fgColor="FFC000")
    rojo = PatternFill("solid", fgColor="FF0000")
    gris = PatternFill("solid", fgColor="D9D9D9")
    navy = PatternFill("solid", fgColor="201D48")
    blanco_b = Font(bold=True, color="FFFFFF")
    fino = Side(style="thin", color="BFBFBF")
    centro = Alignment(horizontal="center", vertical="center", wrap_text=True)

    wb = Workbook()
    ws = wb.active
    ws.title = f"{MESES[ini.month - 1].upper()}{ini.year}"
    ws["A1"] = f"Planeación {MESES[ini.month - 1]} {ini.year}"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "CUENTA EN TOTALES"
    ws["A3"] = "FECHA DE ENTRADA"
    ws["A4"] = "NOMBRE CRUISELINE"
    for c in ("A2", "A3", "A4"):
        ws[c].font = Font(bold=True)

    col = 2
    columnas = {}
    for e in empleados:  # el mismo orden de la lista de empleados
        columnas[e.id] = col
        ws.cell(2, col, "SI" if e.es_agente else "NO").alignment = centro
        ws.cell(3, col, e.fecha_alta).number_format = "d-mmm-yy"
        celda = ws.cell(4, col, (e.alias_planeacion or e.nombre).upper())
        celda.font = Font(bold=True)
        celda.alignment = centro
        color = (e.supervisora.color_equipo if e.supervisora and e.supervisora.color_equipo else e.color_equipo or "")
        if color.startswith("#") and len(color) == 7:
            celda.fill = PatternFill("solid", fgColor=color[1:].upper())
        ws.column_dimensions[get_column_letter(col)].width = 11
        col += 1
    ultima = get_column_letter(max(2, col - 1))
    # Totales: solo agentes
    col_tot = col + 1
    for i, t in enumerate(turnos):
        c = ws.cell(4, col_tot + i, f"TURNO {t.clave_plan} {t.entrada:%H:%M}")
        c.font, c.fill, c.alignment = blanco_b, navy, centro
        ws.column_dimensions[get_column_letter(col_tot + i)].width = 12
    c_total = col_tot + len(turnos)
    c = ws.cell(4, c_total, "TOTAL ASISTENCIA")
    c.font, c.fill, c.alignment = blanco_b, navy, centro
    ws.column_dimensions[get_column_letter(c_total)].width = 16
    ws.column_dimensions["A"].width = 30
    ws.row_dimensions[4].height = 34

    validacion = DataValidation(type="list", formula1='"' + ",".join([t.clave_plan for t in turnos] + ["VAC", "AUS", "SUSP", "INC", "D"]) + '"',
                                allow_blank=True, showErrorMessage=False)
    ws.add_data_validation(validacion)

    r = 5
    d = ini
    while d <= fin:
        a = ws.cell(r, 1, datetime(d.year, d.month, d.day))
        a.number_format = "dddd d \\de mmmm \\de yyyy"
        if d in festivos:
            a.fill = rojo
        elif d.weekday() == 6:
            a.fill = gris
        for e in empleados:
            ci = columnas[e.id]
            c = ws.cell(r, ci)
            c.alignment = centro
            c.border = Border(left=fino, right=fino, top=fino, bottom=fino)
            if d < e.fecha_alta or (e.fecha_baja and d >= e.fecha_baja):
                c.fill = gris  # dado de baja (o aún no ingresaba): vacío, no cuenta
                continue
            validacion.add(c)
            p = planes.get((e.id, d))
            if p is None:
                continue
            if p.horario_id and p.horario and p.horario.clave_plan.isdigit():
                c.value = int(p.horario.clave_plan)
            elif p.codigo == PlanDia.DESCANSO:
                c.fill = amarillo
            elif p.codigo == "OH":
                c.fill = rojo
            elif p.codigo in COD_A_TEXTO:
                c.value = COD_A_TEXTO[p.codigo]
        for i, t in enumerate(turnos):
            ws.cell(r, col_tot + i, f'=SUMPRODUCT(($B$2:${ultima}$2="SI")*(B{r}:{ultima}{r}={t.clave_plan}))').alignment = centro
        ws.cell(r, c_total, f"=SUM({get_column_letter(col_tot)}{r}:{get_column_letter(c_total - 1)}{r})").alignment = centro
        ws.cell(r, c_total).font = Font(bold=True)
        r += 1
        d += timedelta(days=1)
    ws.freeze_panes = "B5"

    ins = wb.create_sheet("INSTRUCCIONES")
    lineas = [
        "Cómo llenar la planeación",
        "",
        "En cada celda escribe el turno del día: " + " · ".join(f"{t.clave_plan} = {t.entrada:%H:%M} a {t.salida:%H:%M}" for t in turnos),
        "Descanso: deja la celda vacía y píntala de AMARILLO (o escribe D).",
        "Vacaciones: VAC · Falta: AUS · Suspensión: SUSP · Incapacidad: INC.",
        "Festivo: pinta de ROJO la fecha (columna A).",
        "Sábados y quien trabaje en domingo: turno 3.",
        "Desde 2027, quien trabaja el sábado tiene 1 hora menos jueves y viernes: al subirlo se ajusta solo.",
        "Celda vacía y sin color: el sistema usa el horario automático de esa persona.",
        "Celdas grises en la columna de alguien: ya se dio de baja (o aún no ingresaba); no cuentan.",
        "No cambies los nombres de la fila «NOMBRE CRUISELINE» ni las fechas de la columna A.",
        "Las columnas de TURNO y TOTAL se calculan solas y cuentan solo agentes (fila «CUENTA EN TOTALES» = SI).",
        "Al terminar, súbelo en Horarios y planning › Planeación mensual › Subir el Excel de planeación.",
    ]
    for i, t in enumerate(lineas, 1):
        ins.cell(i, 1, t).font = Font(bold=(i == 1), size=14 if i == 1 else 11)
    ins.column_dimensions["A"].width = 110

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
