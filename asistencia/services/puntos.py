"""Seguimiento de puntos de venta: lo que cada agente registra por día, la columna RESA y el TOTAL.

Permisos:
- Agente (captura_puntos): edita solo lo suyo, del mes en curso y hasta hoy. Ve RESA y TOTAL.
- Supervisora (es_supervisora): ve a todo el equipo y modifica los puntos de todos los agentes y RESA del mes
  en curso (no captura puntos propios).
- Corrige puntos (gestiona_puntos, p. ej. Selena): como supervisora en la captura, pero sigue con sus puntos propios.
- Supervisoras no tienen puntos personales.
- Administrador (is_staff): edita todo, de cualquier mes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import Q

from ..models import Empleado, RegistroPuntos

CAMPOS = [c for c, _ in RegistroPuntos.CAMPOS]
ETIQUETAS = dict(RegistroPuntos.CAMPOS)
DECIMALES = RegistroPuntos.DECIMALES


def empleado_de(user):
    return getattr(user, "empleado", None) if user and user.is_authenticated else None


def es_supervisora(user) -> bool:
    e = empleado_de(user)
    return bool(e and e.activo and e.es_supervisora)


def gestiona_puntos(user) -> bool:
    """Supervisoras y quien tenga permiso de corregir puntos (p. ej. Selena): todos los agentes y RESA."""
    e = empleado_de(user)
    return bool(e and e.activo and (e.es_supervisora or e.gestiona_puntos))


def ve_equipo(user) -> bool:
    return bool(user and user.is_authenticated and (user.is_staff or gestiona_puntos(user)))


def mes_abierto(fecha: date, hoy: date) -> bool:
    return (fecha.year, fecha.month) == (hoy.year, hoy.month)


def puede_editar(user, empleado: Empleado | None, fecha: date, hoy: date) -> bool:
    """empleado=None es la columna RESA."""
    if user.is_staff:
        return True
    if fecha > hoy or not mes_abierto(fecha, hoy):
        return False
    if gestiona_puntos(user):
        return True  # supervisoras (y quien tenga el permiso) corrigen los puntos de todos los agentes y RESA del mes en curso
    if empleado is None:
        return False
    yo = empleado_de(user)
    return bool(yo and yo.id == empleado.id and yo.captura_puntos)


class ErrorPuntos(Exception):
    pass


def _valor(campo, texto):
    texto = (texto or "").strip().replace(",", ".")
    if texto == "":
        return Decimal("0") if campo in DECIMALES else 0
    try:
        if campo in DECIMALES:
            v = Decimal(texto).quantize(Decimal("0.01"))
        else:
            v = int(Decimal(texto))
            if Decimal(texto) != v:
                raise ErrorPuntos(f"{ETIQUETAS[campo]}: debe ser un número entero.")
    except (InvalidOperation, ValueError):
        raise ErrorPuntos(f"{ETIQUETAS[campo]}: «{texto}» no es un número.") from None
    if v < 0:
        raise ErrorPuntos(f"{ETIQUETAS[campo]}: no puede ser negativo.")
    if v > 100000:
        raise ErrorPuntos(f"{ETIQUETAS[campo]}: valor demasiado grande.")
    return v


def guardar(user, empleado: Empleado | None, fecha: date, datos: dict, hoy: date) -> bool:
    """datos: {campo: texto}. Solo se tocan los campos presentes. Devuelve True si cambió algo."""
    if not puede_editar(user, empleado, fecha, hoy):
        raise ErrorPuntos("No puedes modificar ese registro.")
    if empleado is not None and not empleado.activo_en(fecha):
        raise ErrorPuntos(f"{empleado.nombre} no trabajaba el {fecha:%d/%m/%Y}.")
    valores = {c: _valor(c, datos[c]) for c in CAMPOS if c in datos}
    if not valores:
        return False
    reg = RegistroPuntos.objects.filter(empleado=empleado, fecha=fecha).first()
    if reg is None:
        if not any(valores.values()):
            return False
        reg = RegistroPuntos(empleado=empleado, fecha=fecha)
    cambio = any(getattr(reg, c) != v for c, v in valores.items()) or reg.pk is None
    if not cambio:
        return False
    for c, v in valores.items():
        setattr(reg, c, v)
    if reg.vacio():
        if reg.pk:
            reg.delete()
        return True
    reg.actualizado_por = user
    reg.save()
    return True


# ---------- Lecturas


def agentes(desde: date, hasta: date):
    return list(
        Empleado.objects.filter(captura_puntos=True, es_supervisora=False, fecha_alta__lte=hasta)
        .exclude(fecha_baja__lt=desde)
        .filter(Q(activo=True) | Q(fecha_baja__gte=desde))
    )


def _suma(regs):
    t = {c: (Decimal("0") if c in DECIMALES else 0) for c in CAMPOS}
    for r in regs:
        if r is None:
            continue
        for c in CAMPOS:
            t[c] += getattr(r, c)
    return t


@dataclass
class Bloque:
    """Un día (o un periodo sumado) como en la hoja: filas = campos, columnas = agentes + RESA + TOTAL."""

    titulo: str
    fecha: date | None
    agentes: list
    valores: dict = field(default_factory=dict)  # {empleado_id: {campo: valor}}
    resa: dict = field(default_factory=dict)
    total: dict = field(default_factory=dict)

    def filas(self):
        for c in CAMPOS:
            yield c, ETIQUETAS[c], [(a, self.valores.get(a.id, {}).get(c, 0)) for a in self.agentes], self.resa.get(c, 0), self.total.get(c, 0)


def bloques(desde: date, hasta: date, empleados=None) -> tuple[list[Bloque], Bloque]:
    """Un bloque por día con registros (o todos los días si se pide) y el bloque del periodo."""
    ags = empleados if empleados is not None else agentes(desde, hasta)
    regs = list(RegistroPuntos.objects.filter(fecha__range=(desde, hasta)))
    por_dia = {}
    for r in regs:
        por_dia.setdefault(r.fecha, []).append(r)
    ids = {a.id for a in ags}
    out = []
    d = desde
    from datetime import timedelta

    while d <= hasta:
        rs = por_dia.get(d, [])
        b = Bloque(titulo=f"{d.day}-{['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'][d.month - 1]}", fecha=d, agentes=[a for a in ags if a.activo_en(d)])
        for r in rs:
            if r.empleado_id is None:
                b.resa = _suma([r])
            elif r.empleado_id in ids:
                b.valores[r.empleado_id] = _suma([r])
        b.total = _suma([r for r in rs if r.empleado_id is None or r.empleado_id in ids])
        out.append(b)
        d += timedelta(days=1)
    periodo = Bloque(titulo="Total", fecha=None, agentes=ags)
    for a in ags:
        periodo.valores[a.id] = _suma([r for r in regs if r.empleado_id == a.id])
    periodo.resa = _suma([r for r in regs if r.empleado_id is None])
    periodo.total = _suma([r for r in regs if r.empleado_id is None or r.empleado_id in ids])
    return out, periodo


def excel(desde: date, hasta: date) -> bytes:
    """Como la hoja de RH: un bloque por día (Contratos…Puntos E4 × agentes, RESA y TOTAL) y el total del periodo."""
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    dias, periodo = bloques(desde, hasta)
    wb = Workbook()
    ws = wb.active
    ws.title = f"{desde:%Y-%m}"
    fino = Side(style="thin", color="000000")
    borde = Border(left=fino, right=fino, top=fino, bottom=fino)
    rojo = Font(bold=True, color="FF0000")
    negrita = Font(bold=True)
    crema = PatternFill("solid", fgColor="FCE4D6")
    centro = Alignment(horizontal="center", vertical="center")
    fila = 1
    ags = periodo.agentes

    def escribir(b: Bloque):
        nonlocal fila
        ws.cell(fila, 1, b.titulo).font = rojo
        for i, a in enumerate(ags, start=2):
            c = ws.cell(fila, i, a.nombre.upper())
            c.font = negrita
        col_resa = len(ags) + 3
        ws.cell(fila, col_resa, "RESA").font = negrita
        ws.cell(fila, col_resa + 1, "TOTAL").font = rojo
        for cc in list(range(1, len(ags) + 2)) + [col_resa, col_resa + 1]:
            ws.cell(fila, cc).border = borde
            ws.cell(fila, cc).alignment = centro
        ws.cell(fila, col_resa).fill = crema
        for campo, etiqueta, vals, resa, total in b.filas():
            fila += 1
            ws.cell(fila, 1, etiqueta.upper()).font = negrita
            for i, (_, v) in enumerate(vals, start=2):
                ws.cell(fila, i, float(v) if campo in DECIMALES else v)
            ws.cell(fila, col_resa, float(resa) if campo in DECIMALES else resa).fill = crema
            ws.cell(fila, col_resa + 1, float(total) if campo in DECIMALES else total).font = negrita
            for cc in list(range(1, len(ags) + 2)) + [col_resa, col_resa + 1]:
                ws.cell(fila, cc).border = borde
                ws.cell(fila, cc).alignment = centro
        fila += 2

    escribir(periodo)
    for b in dias:
        if b.fecha.weekday() == 6 and not any(b.total.values()):
            continue
        escribir(b)
    ws.column_dimensions["A"].width = 18
    for i in range(2, len(ags) + 5):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = 12
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------- Metas mensuales por antigüedad

GRUPO_ANIO, GRUPO_SEMESTRE, GRUPO_NUEVO = "ANIO", "SEMESTRE", "NUEVO"
GRUPOS = {GRUPO_ANIO: "Más de 1 año", GRUPO_SEMESTRE: "De 6 a 12 meses", GRUPO_NUEVO: "Menos de 6 meses (sin meta)"}
META_ANIO, META_SEMESTRE = Decimal("22"), Decimal("18")
CAMPOS_PUNTOS = ("puntos_contrato", "puntos_ad", "puntos_e4")


def inicio_antiguedad(fecha_alta: date) -> date:
    """Mes desde el que cuenta su antigüedad para metas: si entró del 1 al 10, ese mes; si después del 10, el siguiente."""
    if fecha_alta.day <= 10:
        return fecha_alta.replace(day=1)
    return (fecha_alta.replace(day=28) + timedelta(days=4)).replace(day=1)


def meses_antiguedad(empleado: Empleado, mes: date) -> int:
    ini = inicio_antiguedad(empleado.fecha_alta)
    return (mes.year - ini.year) * 12 + (mes.month - ini.month)


def grupo(empleado: Empleado, mes: date) -> str:
    m = meses_antiguedad(empleado, mes)
    if m >= 12:
        return GRUPO_ANIO
    if m >= 6:
        return GRUPO_SEMESTRE
    return GRUPO_NUEVO


def mes_que_cambia(empleado: Empleado, mes: date) -> date | None:
    """Primer mes en que pasa al siguiente grupo (para avisarle)."""
    ini = inicio_antiguedad(empleado.fecha_alta)
    for umbral in (6, 12):
        destino = date(ini.year + (ini.month - 1 + umbral) // 12, (ini.month - 1 + umbral) % 12 + 1, 1)
        if destino > mes:
            return destino
    return None


def meta_global(mes: date):
    """Meta del equipo completo para el mes (la del mes o la última definida); None si nunca se ha puesto."""
    from ..models import MetaPuntos

    m = MetaPuntos.objects.filter(mes__lte=mes.replace(day=1), meta_global__isnull=False).order_by("-mes").first()
    return m.meta_global if m else None


@dataclass
class AvanceGlobal:
    meta: Decimal | None
    puntos: Decimal
    agentes_con_puntos: int

    @property
    def porcentaje(self):
        return int(min(self.puntos / self.meta * 100, 999)) if self.meta else None

    @property
    def faltan(self):
        return max(self.meta - self.puntos, Decimal("0")) if self.meta else None

    @property
    def cumplida(self):
        return bool(self.meta) and self.puntos >= self.meta


def avance_global(mes: date) -> AvanceGlobal:
    """Puntos de todo el equipo en el mes (todos los agentes + RESA) contra la meta global."""
    import calendar

    ini = mes.replace(day=1)
    fin = ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])
    total, agentes_ids = Decimal("0"), set()
    for r in RegistroPuntos.objects.filter(fecha__range=(ini, fin)):
        p = sum(getattr(r, c) for c in CAMPOS_PUNTOS)
        total += p
        if r.empleado_id and p:
            agentes_ids.add(r.empleado_id)
    return AvanceGlobal(meta_global(ini), total, len(agentes_ids))


def metas_del_mes(mes: date):
    """(meta más de 1 año, meta 6–12 meses, registro o None). Si el mes no tiene, se usa la última definida."""
    from ..models import MetaPuntos

    mes = mes.replace(day=1)
    m = MetaPuntos.objects.filter(mes__lte=mes).order_by("-mes").first()
    if m:
        return m.meta_anio, m.meta_semestre, (m if m.mes == mes else None)
    return META_ANIO, META_SEMESTRE, None


def puede_editar_metas(user, mes: date, hoy: date) -> bool:
    if user.is_staff:
        return True
    return es_supervisora(user) and mes.replace(day=1) >= hoy.replace(day=1)


def guardar_metas(user, mes: date, anio, semestre, hoy: date, global_=None):
    from ..models import MetaPuntos

    if not puede_editar_metas(user, mes, hoy):
        raise ErrorPuntos("No puedes cambiar las metas de ese mes.")
    vals = []
    for etiqueta, v in (("Más de 1 año", anio), ("De 6 a 12 meses", semestre), ("Meta global", global_)):
        if etiqueta == "Meta global" and (v is None or str(v).strip() == ""):
            vals.append(None)
            continue
        try:
            d = Decimal(str(v).replace(",", ".").strip()).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            raise ErrorPuntos(f"Meta «{etiqueta}»: «{v}» no es un número.") from None
        if d < 0 or d > 1000000:
            raise ErrorPuntos(f"Meta «{etiqueta}» fuera de rango.")
        vals.append(d)
    MetaPuntos.objects.update_or_create(mes=mes.replace(day=1), defaults={
        "meta_anio": vals[0], "meta_semestre": vals[1], "meta_global": vals[2], "actualizado_por": user})


@dataclass
class AvanceMeta:
    empleado: Empleado
    grupo: str
    meta: Decimal | None
    puntos: Decimal
    contratos: Decimal = Decimal("0")

    @property
    def grupo_txt(self):
        return GRUPOS[self.grupo]

    @property
    def porcentaje(self):
        if not self.meta:
            return None
        return int(min(self.puntos / self.meta * 100, 999))

    @property
    def faltan(self):
        return max(self.meta - self.puntos, Decimal("0")) if self.meta else None

    @property
    def cumplida(self):
        return bool(self.meta) and self.puntos >= self.meta


def avance(mes: date, empleados=None) -> list[AvanceMeta]:
    """Puntos del mes (puntos/contrato + puntos AD + puntos E4) contra la meta de su grupo."""
    import calendar

    ini = mes.replace(day=1)
    fin = ini.replace(day=calendar.monthrange(ini.year, ini.month)[1])
    ags = empleados if empleados is not None else agentes(ini, fin)
    meta_a, meta_s, _ = metas_del_mes(ini)
    regs = RegistroPuntos.objects.filter(fecha__range=(ini, fin), empleado__in=ags)
    suma, contratos = {}, {}
    for r in regs:
        suma[r.empleado_id] = suma.get(r.empleado_id, Decimal("0")) + sum(getattr(r, c) for c in CAMPOS_PUNTOS)
        contratos[r.empleado_id] = contratos.get(r.empleado_id, Decimal("0")) + r.contratos
    out = []
    for a in ags:
        g = grupo(a, ini)
        meta = meta_a if g == GRUPO_ANIO else meta_s if g == GRUPO_SEMESTRE else None
        out.append(AvanceMeta(a, g, meta, suma.get(a.id, Decimal("0")), contratos.get(a.id, Decimal("0"))))
    return out
