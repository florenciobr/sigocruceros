"""Importación del Excel/CSV de registros que exporta el lector facial Dahua.

Cada fila del archivo es una checada (persona + fecha/hora). Se guardan todas como CHECADA;
el cálculo de la jornada toma la primera del día como entrada y la última como salida.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from ..models import Empleado, Importacion, Marcaje


def _norm(s) -> str:
    s = "" if s is None else str(s)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


ALIAS = {
    "id": [
        "id del usuario", "person id", "user id", "id de usuario", "id usuario", "id de la persona", "id de persona", "id persona", "personnel id",
        "employee id", "staff id", "no de empleado", "numero de empleado", "num empleado", "no empleado",
        "id empleado", "numero", "user no", "person no", "id",
    ],
    "nombre": ["name", "nombre", "person name", "nombre de persona", "user name", "nombre completo", "first name"],
    "fechahora": [
        "date time", "datetime", "fecha y hora", "fecha hora", "attendance time", "record time", "check time",
        "event time", "access time", "hora de registro", "hora de asistencia", "fecha de registro", "time", "hora",
    ],
    "fecha": ["date", "fecha", "attendance date", "fecha de asistencia"],
    "hora": ["time", "hora", "check in time", "hora de checada"],
}


def _buscar_col(headers: list[str], claves: list[str], excluir=()) -> int | None:
    hn = [_norm(h) for h in headers]
    for c in claves:  # exacta
        for i, h in enumerate(hn):
            if i not in excluir and h == c:
                return i
    for c in claves:  # contenida (solo alias de 4+ letras para evitar falsos positivos)
        if len(c) < 4:
            continue
        for i, h in enumerate(hn):
            if i not in excluir and c in h:
                return i
    return None


@dataclass
class Mapeo:
    fila_encabezado: int
    col_id: int
    col_nombre: int | None
    col_fechahora: int | None
    col_fecha: int | None
    col_hora: int | None
    encabezados: list


@dataclass
class Fila:
    numero_fila: int
    id_persona: str
    nombre: str
    fecha_hora: datetime | None
    error: str = ""
    empleado: Empleado | None = None
    nombre_distinto: bool = False
    vincular: bool = False  # el ID no existía: se asignará al empleado con ese nombre interno (ID provisional)


@dataclass
class Analisis:
    mapeo: Mapeo | None
    filas: list[Fila] = field(default_factory=list)
    errores: list[str] = field(default_factory=list)
    sin_empleado: list[dict] = field(default_factory=list)

    @property
    def vinculos(self):
        """Empleados con ID provisional que recibirán el ID real del lector (ligados por nombre interno)."""
        vistos = {}
        for f in self.filas:
            if f.vincular and f.id_persona not in vistos:
                vistos[f.id_persona] = {"id": f.id_persona, "nombre": f.nombre, "empleado": f.empleado}
        return list(vistos.values())

    @property
    def nombres_distintos(self):
        """IDs cuyo nombre en el archivo no coincide con el nombre interno del empleado."""
        vistos = {}
        for f in self.filas:
            if f.nombre_distinto and f.id_persona not in vistos:
                vistos[f.id_persona] = {"id": f.id_persona, "en_archivo": f.nombre, "empleado": f.empleado.nombre}
        return list(vistos.values())

    @property
    def validas(self):
        return [f for f in self.filas if f.fecha_hora and f.empleado and not f.error]

    @property
    def fecha_min(self):
        v = [timezone.localtime(f.fecha_hora).date() for f in self.validas]
        return min(v) if v else None

    @property
    def fecha_max(self):
        v = [timezone.localtime(f.fecha_hora).date() for f in self.validas]
        return max(v) if v else None


# ------------------------------------------------------------------ lectura de archivo

def leer_tabla(nombre: str, contenido: bytes) -> list[list]:
    ext = nombre.lower().rsplit(".", 1)[-1] if "." in nombre else ""
    if ext in ("xlsx", "xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
        # La hoja con más filas suele ser la de registros
        mejor = max(wb.worksheets, key=lambda ws: ws.max_row or 0)
        return [list(r) for r in mejor.iter_rows(values_only=True)]
    if ext == "xls":
        import xlrd

        wb = xlrd.open_workbook(file_contents=contenido)
        sh = max(wb.sheets(), key=lambda s: s.nrows)
        filas = []
        for r in range(sh.nrows):
            fila = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    fila.append(xlrd.xldate.xldate_as_datetime(cell.value, wb.datemode))
                else:
                    fila.append(cell.value)
            filas.append(fila)
        return filas
    if ext in ("csv", "txt"):
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texto = contenido.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialecto = csv.Sniffer().sniff(texto[:4096], delimiters=",;\t|")
        except csv.Error:
            dialecto = csv.excel
        return [list(r) for r in csv.reader(io.StringIO(texto), dialecto)]
    raise ValueError("Formato no soportado. Sube un archivo .xlsx, .xls o .csv")


def detectar_mapeo(tabla: list[list]) -> Mapeo | None:
    for i, fila in enumerate(tabla[:20]):
        headers = ["" if c is None else str(c) for c in fila]
        col_id = _buscar_col(headers, ALIAS["id"])
        if col_id is None:
            continue
        usadas = {col_id}
        col_nombre = _buscar_col(headers, ALIAS["nombre"], excluir=usadas)
        if col_nombre is not None:
            usadas.add(col_nombre)
        col_fecha = _buscar_col(headers, [a for a in ALIAS["fecha"]], excluir=usadas)
        col_fh = None
        col_hora = None
        if col_fecha is not None:
            usadas_f = usadas | {col_fecha}
            col_hora = _buscar_col(headers, ALIAS["hora"], excluir=usadas_f)
            if col_hora is None:
                # Una sola columna "fecha" que en realidad trae fecha y hora
                col_fh, col_fecha = col_fecha, None
        else:
            col_fh = _buscar_col(headers, ALIAS["fechahora"], excluir=usadas)
        # Si hay columna combinada "fecha y hora" explícita, preferirla
        col_fh_expl = _buscar_col(headers, [a for a in ALIAS["fechahora"] if a not in ("time", "hora")], excluir=usadas)
        if col_fh_expl is not None:
            col_fh, col_fecha, col_hora = col_fh_expl, None, None
        if col_fh is None and (col_fecha is None or col_hora is None):
            continue
        return Mapeo(i, col_id, col_nombre, col_fh, col_fecha, col_hora, headers)
    return None


FORMATOS_DIA_PRIMERO = [
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d/%m/%y %H:%M:%S", "%d/%m/%y %H:%M",
    "%d/%m/%Y %I:%M:%S %p", "%d/%m/%Y %I:%M %p",
]
FORMATOS_MES_PRIMERO = [
    "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m-%d-%Y %H:%M:%S", "%m-%d-%Y %H:%M", "%m/%d/%y %H:%M:%S", "%m/%d/%y %H:%M",
    "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p",
]
FORMATOS_ISO = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y%m%d %H%M%S"]


def _texto_fecha(v) -> str:
    s = str(v).strip()
    s = re.sub(r"\s+", " ", s)
    s = s.replace("a. m.", "AM").replace("p. m.", "PM").replace("a.m.", "AM").replace("p.m.", "PM")
    return s


def parse_fecha_hora(v, dia_primero=True) -> datetime | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v
    if isinstance(v, (int, float)) and 20000 < v < 80000:  # serial de Excel
        return datetime(1899, 12, 30) + timedelta(days=float(v))
    s = _texto_fecha(v)
    formatos = FORMATOS_ISO + (FORMATOS_DIA_PRIMERO + FORMATOS_MES_PRIMERO if dia_primero else FORMATOS_MES_PRIMERO + FORMATOS_DIA_PRIMERO)
    for f in formatos:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            continue
    return None


def _parse_fecha(v, dia_primero=True) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    dt = parse_fecha_hora(f"{_texto_fecha(v)} 00:00:00", dia_primero) if v not in (None, "") else None
    if dt is None and isinstance(v, (int, float)):
        dt = parse_fecha_hora(v)
    return dt.date() if dt else None


def _parse_hora(v) -> time | None:
    if isinstance(v, datetime):
        return v.time()
    if isinstance(v, time):
        return v
    if isinstance(v, (int, float)) and 0 <= v < 1:  # fracción de día en Excel
        seg = round(float(v) * 86400)
        return time(seg // 3600 % 24, seg // 60 % 60, seg % 60)
    s = _texto_fecha(v)
    for f in ("%H:%M:%S", "%H:%M", "%I:%M:%S %p", "%I:%M %p"):
        try:
            return datetime.strptime(s, f).time()
        except ValueError:
            continue
    return None


def _id_texto(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip() if v is not None else ""


PREFIJO_PROVISIONAL = "TMP-"


def _clave_id(s: str) -> str:
    s = s.strip().lstrip("0")
    return s or "0"


def _inferir_dia_primero(tabla, mapeo) -> bool:
    col = mapeo.col_fechahora if mapeo.col_fechahora is not None else mapeo.col_fecha
    for fila in tabla[mapeo.fila_encabezado + 1:]:
        if col >= len(fila) or not isinstance(fila[col], str):
            continue
        m = re.match(r"\s*(\d{1,2})[/-](\d{1,2})[/-]\d{2,4}", fila[col])
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > 12:
                return True
            if b > 12:
                return False
    return True


def analizar(nombre: str, contenido: bytes) -> Analisis:
    try:
        tabla = leer_tabla(nombre, contenido)
    except Exception as e:  # noqa: BLE001
        return Analisis(mapeo=None, errores=[f"No se pudo leer el archivo: {e}"])
    mapeo = detectar_mapeo(tabla)
    if not mapeo:
        return Analisis(
            mapeo=None,
            errores=[
                "No encontré las columnas de ID de persona y fecha/hora. Asegúrate de exportar los "
                "REGISTROS de asistencia (una fila por checada), no el reporte resumido."
            ],
        )
    dia_primero = _inferir_dia_primero(tabla, mapeo)
    todos = list(Empleado.objects.all())
    empleados = {_clave_id(e.numero): e for e in todos}
    provisionales = {}
    for e in todos:
        if e.numero.upper().startswith(PREFIJO_PROVISIONAL):
            provisionales.setdefault(_norm(e.nombre), []).append(e)
    an = Analisis(mapeo=mapeo)
    desconocidos = {}
    for idx, fila in enumerate(tabla[mapeo.fila_encabezado + 1:], start=mapeo.fila_encabezado + 2):
        def celda(c):
            return fila[c] if c is not None and c < len(fila) else None

        idp = _id_texto(celda(mapeo.col_id))
        if not idp and not any(x not in (None, "") for x in fila):
            continue  # fila vacía
        nombre_p = str(celda(mapeo.col_nombre) or "").strip()
        if mapeo.col_fechahora is not None:
            dt = parse_fecha_hora(celda(mapeo.col_fechahora), dia_primero)
        else:
            d = _parse_fecha(celda(mapeo.col_fecha), dia_primero)
            t = _parse_hora(celda(mapeo.col_hora))
            dt = datetime.combine(d, t) if d and t else None
        f = Fila(idx, idp, nombre_p, None)
        if not idp:
            f.error = "Sin ID de persona"
        elif dt is None:
            f.error = "Fecha/hora no reconocida"
        else:
            f.fecha_hora = timezone.make_aware(dt) if timezone.is_naive(dt) else dt
            f.empleado = empleados.get(_clave_id(idp))
            if not f.empleado and nombre_p:
                cand = provisionales.get(_norm(nombre_p), [])
                if len(cand) == 1:
                    f.empleado, f.vincular = cand[0], True
                    empleados[_clave_id(idp)] = cand[0]  # las siguientes filas con ese ID también
            if f.empleado and not f.vincular and nombre_p and _norm(nombre_p) not in (_norm(f.empleado.nombre), _norm(f.empleado.nombre_completo)):
                f.nombre_distinto = True
            if not f.empleado:
                f.error = "ID no registrado en el sistema"
                desconocidos.setdefault(idp, {"id": idp, "nombre": nombre_p, "filas": 0})
                desconocidos[idp]["filas"] += 1
        an.filas.append(f)
    an.sin_empleado = sorted(desconocidos.values(), key=lambda x: x["id"])
    if not an.filas:
        an.errores.append("El archivo no tiene filas de registros.")
    return an


# ------------------------------------------------------------------ choques con lo registrado en la computadora
VENTANA_EXTREMOS = timedelta(hours=2)   # entrada/salida: el Dahua y la computadora registran lo mismo
VENTANA_PAUSAS = timedelta(minutes=30)  # descansos y comida: misma pausa si están a 30 min o menos
TIPOS_PAUSA = ("DESC1_INI", "DESC1_FIN", "COMIDA_INI", "COMIDA_FIN", "DESC2_INI", "DESC2_FIN")


@dataclass
class Conflicto:
    clave: str
    empleado: Empleado
    fecha: date
    evento: str
    marcaje_pc: Marcaje
    hora_dahua: datetime
    tipo: str


def conflictos(validas) -> list[Conflicto]:
    """Checadas del archivo que repiten un evento ya registrado en la computadora (o capturado a mano).

    Entrada y salida: la primera / última checada del Dahua del día contra la entrada / salida de la computadora.
    Descansos y comida: la checada del Dahua más cercana (a 30 min o menos) a cada registro de pausa.
    """
    from collections import defaultdict

    por_dia = defaultdict(list)
    for f in validas:
        por_dia[(f.empleado, timezone.localtime(f.fecha_hora).date())].append(f.fecha_hora)
    if not por_dia:
        return []
    emps = {e.id for e, _ in por_dia}
    dias = [d for _, d in por_dia]
    ini = timezone.make_aware(datetime.combine(min(dias), time.min))
    fin = timezone.make_aware(datetime.combine(max(dias), time.max))
    pc = defaultdict(list)
    dahua_ya = set()
    for m in Marcaje.objects.filter(empleado_id__in=emps, fecha_hora__range=(ini, fin), anulado=False):
        if m.origen == Marcaje.DAHUA:
            dahua_ya.add((m.empleado_id, m.fecha_hora))
        else:
            pc[(m.empleado_id, timezone.localtime(m.fecha_hora).date())].append(m)
    res = []
    for (emp, dia), horas in sorted(por_dia.items(), key=lambda x: (x[0][1], x[0][0].clave_orden)):
        regs = sorted(pc.get((emp.id, dia), []), key=lambda m: m.fecha_hora)
        if not regs:
            continue
        horas = sorted({h for h in horas if (emp.id, h) not in dahua_ya})
        if not horas:
            continue
        usadas = set()

        def agregar(h, m, evento):
            usadas.add(h)
            res.append(Conflicto(f"{emp.id}-{h:%Y%m%d%H%M%S}", emp, dia, evento, m, h, m.tipo))

        entradas = [m for m in regs if m.tipo == Marcaje.ENTRADA]
        if entradas and horas[0] < entradas[0].fecha_hora + VENTANA_EXTREMOS:
            agregar(horas[0], entradas[0], "Entrada")
        salidas = [m for m in regs if m.tipo == Marcaje.SALIDA]
        if salidas and horas[-1] not in usadas and horas[-1] > salidas[-1].fecha_hora - VENTANA_EXTREMOS:
            agregar(horas[-1], salidas[-1], "Salida")
        for m in regs:
            if m.tipo not in TIPOS_PAUSA:
                continue
            libres = [h for h in horas if h not in usadas and abs(h - m.fecha_hora) <= VENTANA_PAUSAS]
            if libres:
                agregar(min(libres, key=lambda h: abs(h - m.fecha_hora)), m, m.get_tipo_display())
    res.sort(key=lambda c: (c.fecha, c.empleado.clave_orden, c.hora_dahua))  # en el orden del día
    return res


@transaction.atomic
def aplicar(imp: Importacion, usuario=None, decisiones: dict | None = None) -> Importacion:
    """decisiones: {clave del conflicto: "pc" | "dahua"}. Cada choque debe venir decidido."""
    an = analizar(imp.nombre_archivo, bytes(imp.contenido))
    decisiones = decisiones or {}
    choques = {(c.empleado.id, c.hora_dahua): c for c in conflictos(an.validas)}
    faltan = [c for c in choques.values() if decisiones.get(c.clave) not in ("pc", "dahua")]
    if faltan:
        raise ValueError(f"Falta elegir qué registro dejar en {len(faltan)} caso(s).")
    imp.descartadas = 0
    for v in an.vinculos:  # el empleado con ID provisional recibe su ID real del lector
        e = v["empleado"]
        if not Empleado.objects.filter(numero=v["id"]).exclude(pk=e.pk).exists():
            e.numero = v["id"]
            e.save(update_fields=["numero"])
    validas = an.validas
    existentes = set()
    if validas:
        existentes = set(
            Marcaje.objects.filter(
                origen=Marcaje.DAHUA,
                fecha_hora__gte=min(f.fecha_hora for f in validas),
                fecha_hora__lte=max(f.fecha_hora for f in validas),
            ).values_list("empleado_id", "fecha_hora")
        )
    nuevos, vistos, dup = [], set(), 0
    for f in validas:
        clave = (f.empleado.id, f.fecha_hora)
        if clave in existentes or clave in vistos:
            dup += 1
            continue
        vistos.add(clave)
        tipo = Marcaje.CHECADA
        c = choques.get(clave)
        if c:
            if decisiones[c.clave] == "pc":
                imp.descartadas += 1  # se queda lo de la computadora
                continue
            # Se queda el Dahua: el registro de la computadora se anula (no se borra) y el Dahua toma su lugar
            c.marcaje_pc.anulado = True
            c.marcaje_pc.nota = (f"{c.marcaje_pc.nota} · " if c.marcaje_pc.nota else "") + \
                f"Anulado: se dejó la checada del Dahua de las {timezone.localtime(c.hora_dahua):%H:%M} (importación {imp.pk})"
            c.marcaje_pc.save(update_fields=["anulado", "nota"])
            tipo = c.tipo
        nuevos.append(
            Marcaje(
                empleado=f.empleado, fecha_hora=f.fecha_hora, tipo=tipo, origen=Marcaje.DAHUA,
                importacion=imp, creado_por=usuario,
                nota="Elegido sobre la computadora" if c else "",
            )
        )
    Marcaje.objects.bulk_create(nuevos)
    imp.estado = Importacion.APLICADA
    imp.total_filas = len(an.filas)
    imp.importados = len(nuevos)
    imp.duplicados = dup
    imp.sin_empleado = an.sin_empleado
    imp.errores = [f"Fila {f.numero_fila}: {f.error}" for f in an.filas if f.error and f.error != "ID no registrado en el sistema"][:200]
    imp.fecha_min, imp.fecha_max = an.fecha_min, an.fecha_max
    imp.contenido = b""  # ya no se necesita el archivo
    imp.save()
    if nuevos:
        # Si alguien quedó como AUS y el Dahua sí tiene su checada, se le quita la ausencia
        from .ausencias import revisar

        revisar(min(m.fecha_hora for m in nuevos), max(m.fecha_hora for m in nuevos))
    return imp
