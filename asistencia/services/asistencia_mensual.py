"""Vista mensual / quincenal de asistencia con códigos y colores (como la hoja de RH)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from ..models import CodigoDia, Configuracion, DiaLibre, Empleado, PedidoComida, PlanDia
from .jornada import jornadas

# código: (descripción, fondo, color de texto, negritas/cursiva)
CODIGOS = {
    "A": ("Asistencia", "FFFFFF", "000000", ""),
    "AB": ("Asistencia con retardo (11 a 25 min; fin de semana y festivos desde las 10:11)", "FFC000", "000000", "bi"),
    "ABC": ("Retardo mayor a 25 min", "7030A0", "FFFFFF", "b"),
    "AUS": ("Falta", "FF0000", "FFFF00", "bi"),
    "R": ("Descanso", "DDEBF7", "000000", ""),
    "RW": ("Descanso trabajado", "C6E0B4", "000000", "b"),
    "V": ("Vacaciones", "A9D08E", "000000", ""),
    "I": ("Incapacidad IMSS", "BDD7EE", "000000", "b"),
    "ABP": ("Permiso sin goce de sueldo", "FFFF00", "000000", ""),
    "ABPP": ("Permiso con goce de sueldo", "FFF2CC", "000000", ""),
    "OH": ("Día festivo oficial", "D9D9D9", "000000", ""),
    "OHW": ("Festivo trabajado", "92D050", "000000", "b"),
    "TD": ("Día de baja", "808080", "FFFFFF", "b"),
    "FL": ("Permiso por defunción", "D9D2E9", "000000", ""),
    "SUSP": ("Suspensión", "F8CBAD", "000000", "b"),
}
NARANJA_DOMINGO = "F4B084"
CODIGOS_TRABAJADOS = {"A", "AB", "ABC", "RW", "OHW"}
ORDEN_LEYENDA = ["A", "AB", "ABC", "AUS", "R", "RW", "V", "I", "ABP", "ABPP", "OH", "OHW", "TD", "FL", "SUSP"]
DIAS_CORTOS = ["L", "M", "M", "J", "V", "S", "D"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
_LIBRE_A_CODIGO = {
    DiaLibre.VACACIONES: "V", DiaLibre.INCAPACIDAD: "I", DiaLibre.PERMISO: "ABPP",
    DiaLibre.SABADO: "R", DiaLibre.FESTIVO: "OH",
}


@dataclass
class Celda:
    fecha: date
    codigo: str = ""
    hora: str = ""
    manual: bool = False
    nota: str = ""
    domingo_trabajado: bool = False
    salida: str = ""
    plan: str = ""  # lo que dice la planeación: 1, 2, 3, D, VAC…
    plan_horario: str = ""
    salida_antes: int = 0  # minutos que salió antes de su hora (si pasa la tolerancia)
    salida_despues: int = 0  # minutos después de su hora (si pasa el aviso)
    descansos_excedidos: list = field(default_factory=list)  # [(nombre, minutos de exceso)]

    @property
    def fondo(self):
        if self.domingo_trabajado:
            return NARANJA_DOMINGO
        return CODIGOS.get(self.codigo, ("", "FFFFFF", "000000", ""))[1] if self.codigo else ""

    @property
    def texto(self):
        return CODIGOS.get(self.codigo, ("", "", "000000", ""))[2]

    @property
    def estilo(self):
        return CODIGOS.get(self.codigo, ("", "", "", ""))[3]

    @property
    def descripcion(self):
        d = CODIGOS.get(self.codigo, ("",))[0]
        if self.domingo_trabajado:
            d += " · domingo trabajado (prima dominical)"
        return d


@dataclass
class Resumen:
    ret_leves: int = 0  # AB
    ret_graves: int = 0  # ABC
    ret_descansos: int = 0  # descansos excedidos (cuentan como retardo si así está configurado)
    descanso_cuenta: bool = False
    faltas: int = 0  # AUS
    domingos: int = 0
    comedor: Decimal = Decimal("0")
    comedor_q1: Decimal = Decimal("0")
    comedor_q2: Decimal = Decimal("0")
    pierde_puntualidad: bool = False
    pierde_despensa: bool = False
    motivos: list = field(default_factory=list)
    conteo: dict = field(default_factory=dict)

    @property
    def total_ret(self):
        return self.ret_leves + self.ret_graves + (self.ret_descansos if self.descanso_cuenta else 0)


@dataclass
class Fila:
    empleado: Empleado
    celdas: list
    resumen: Resumen


def _retardo_o(j, codigo: str) -> str:
    """Si vino tarde en su descanso / festivo se marca el retardo; si no, el código del día trabajado."""
    if j.retardo_grave:
        return "ABC"
    if j.retardo:
        return "AB"
    return codigo


def codigo_automatico(j, hoy: date) -> str:
    e, d = j.empleado, j.fecha
    if d < e.fecha_alta:
        return ""
    if e.fecha_baja and d > e.fecha_baja:
        return "TD" if d == e.fecha_baja + timedelta(days=1) else ""
    if j.dia_libre:
        c = _LIBRE_A_CODIGO.get(j.dia_libre.tipo, "R")
        if j.entrada and c in ("OH", "R"):
            return _retardo_o(j, {"OH": "OHW", "R": "RW"}[c])
        return c
    if j.festivo_ley:
        return _retardo_o(j, "OHW") if j.entrada else "OH"
    if not j.laborable:
        return _retardo_o(j, "RW") if j.entrada else "R"
    if j.entrada:
        if j.retardo_grave:
            return "ABC"
        if j.retardo:
            return "AB"
        return "A"
    if d < hoy:
        return "AUS"
    return ""


def matriz(desde: date, hasta: date, empleados=None, ahora=None) -> list[Fila]:
    cfg = Configuracion.get()
    hoy = timezone.localdate(ahora)
    if empleados is None:
        empleados = list(
            Empleado.objects.filter(fecha_alta__lte=hasta, checa_asistencia=True).exclude(fecha_baja__lt=desde - timedelta(days=1))
        )
    manuales = {(c.empleado_id, c.fecha): c for c in CodigoDia.objects.filter(empleado__in=empleados, fecha__range=(desde, hasta))}
    planes = {
        (p.empleado_id, p.fecha): p
        for p in PlanDia.objects.filter(empleado__in=empleados, fecha__range=(desde, hasta)).select_related("horario")
    }
    comedor = defaultdict(lambda: [Decimal("0"), Decimal("0")])
    for p in PedidoComida.objects.filter(empleado__in=empleados, estado=PedidoComida.ACTIVO, fecha__range=(desde, hasta)):
        comedor[p.empleado_id][0 if p.fecha.day <= 15 else 1] += p.precio
    por_emp = defaultdict(list)
    for j in jornadas(empleados, desde, hasta, ahora):
        por_emp[j.empleado.id].append(j)
    filas = []
    for e in empleados:
        celdas, r = [], Resumen(descanso_cuenta=cfg.descanso_cuenta_retardo)
        for j in por_emp[e.id]:
            c = Celda(fecha=j.fecha)
            m = manuales.get((e.id, j.fecha))
            if m and m.codigo != CodigoDia.LAB:
                c.codigo, c.manual, c.nota = m.codigo, True, m.nota
                if j.entrada and c.codigo in ("OH", "R"):
                    c.codigo = _retardo_o(j, {"OH": "OHW", "R": "RW"}[c.codigo])  # vino en su festivo / descanso
            else:
                c.codigo = codigo_automatico(j, hoy)
                p = planes.get((e.id, j.fecha))
                if not m and p and p.codigo and p.codigo not in ("AUS", "R") and not j.dia_libre and j.fecha >= e.fecha_alta:
                    c.codigo, c.nota = p.codigo, "Planeación"
                    if j.entrada and c.codigo == "OH":
                        c.codigo = _retardo_o(j, "OHW")
                if m:
                    c.manual, c.nota = True, m.nota or "Laborable por producción"
            p = planes.get((e.id, j.fecha))
            if p:
                c.plan = p.etiqueta
                if p.horario_id and not p.codigo:
                    c.plan_horario = f"{p.horario.entrada:%H:%M}–{p.horario.salida:%H:%M}"
            if j.entrada:
                c.hora = timezone.localtime(j.entrada).strftime("%H:%M")
            if j.salida:
                c.salida = timezone.localtime(j.salida).strftime("%H:%M")
                c.salida_antes = j.salida_antes_min if j.salida_anticipada else 0
                c.salida_despues = j.salida_despues_min if j.salida_tardia else 0
            c.domingo_trabajado = j.fecha.weekday() == 6 and c.codigo in CODIGOS_TRABAJADOS
            celdas.append(c)
            r.conteo[c.codigo] = r.conteo.get(c.codigo, 0) + 1
            if c.codigo == "AB":
                r.ret_leves += 1
            elif c.codigo == "ABC":
                r.ret_graves += 1
            elif c.codigo == "AUS":
                r.faltas += 1
            if c.domingo_trabajado:
                r.domingos += 1
            if not (c.manual and c.codigo == "A"):  # «A» puesto por RH = asistencia normal, sin retardos
                c.descansos_excedidos = [(p.nombre, p.exceso_min) for k, p in j.pausas.items()
                                         if k != "comida" and p.exceso_min and not p.en_curso]
                r.ret_descansos += len(c.descansos_excedidos)
        r.comedor_q1, r.comedor_q2 = comedor[e.id]
        r.comedor = r.comedor_q1 + r.comedor_q2
        if r.total_ret > cfg.max_retardos_puntualidad:
            r.pierde_puntualidad = True
            r.motivos.append(f"{r.total_ret} retardos")
        if r.ret_graves:
            r.pierde_puntualidad = True
            r.motivos.append(f"{r.ret_graves} retardo(s) > {cfg.retardo_grave_min} min")
        if r.total_ret > cfg.max_retardos_despensa:
            r.pierde_despensa = True
        if r.faltas and cfg.falta_quita_despensa:
            r.pierde_despensa = True
        if r.faltas and cfg.falta_quita_puntualidad:
            r.pierde_puntualidad = True
        if r.faltas:
            r.motivos.append(f"{r.faltas} falta(s)")
        filas.append(Fila(e, celdas, r))
    return filas


def poner_codigo(empleados, desde: date, hasta: date, codigo: str, nota: str, usuario) -> int:
    """Pone (o quita, con codigo='AUTO') el código manual en un rango de días."""
    n, d = 0, desde
    validos = {c for c, _ in CodigoDia.CODIGOS}
    if codigo != "AUTO" and codigo not in validos:
        raise ValueError("Código no válido")
    from .vacaciones import sincronizar_codigo_v

    while d <= hasta:
        for e in empleados:
            previo = CodigoDia.objects.filter(empleado=e, fecha=d).values_list("codigo", flat=True).first()
            if codigo == "AUTO":
                n += CodigoDia.objects.filter(empleado=e, fecha=d).delete()[0]
            else:
                CodigoDia.objects.update_or_create(
                    empleado=e, fecha=d, defaults={"codigo": codigo, "nota": nota[:200], "actualizado_por": usuario}
                )
                n += 1
            if codigo == "V" or previo == "V":
                # La «V» puesta a mano también se registra en Vacaciones (resta del saldo y sale en el calendario)
                sincronizar_codigo_v(e, d, codigo == "V", usuario)
        d += timedelta(days=1)
    from .ausencias import revisar_sin_fallar

    revisar_sin_fallar(desde, hasta)  # con asistencia puesta, el AUS automático sale del planning en el momento
    return n


@dataclass
class ResultadoCarga:
    puestos: int = 0
    vacios: int = 0
    empleados: int = 0
    errores: list = field(default_factory=list)


def cargar_codigos(nombre: str, contenido: bytes, anio: int, usuario) -> ResultadoCarga:
    """Carga códigos desde una hoja como la de RH: columna Nick (nombre interno) y una columna por día.

    Los encabezados de día pueden ser fechas, «2026-11-01», «01/11/2026» o «01-nov». Cada celda trae el
    código (se ignora la hora si viene «A 09:00»). Las celdas vacías no se tocan.
    """
    import re

    from .dahua import _norm, leer_tabla

    res = ResultadoCarga()
    validos = {c for c, _ in CodigoDia.CODIGOS} - {CodigoDia.LAB}
    tabla = leer_tabla(nombre, contenido)
    meses = {m: i + 1 for i, m in enumerate(MESES)}

    def fecha_de(h):
        from datetime import datetime as _dt

        if isinstance(h, _dt):
            return h.date()
        if isinstance(h, date):
            return h
        t = str(h or "").strip().lower()
        m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", t)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", t)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = re.match(r"^(\d{1,2})[-/ ]([a-z]{3})", t)
        if m and m.group(2) in meses:
            return date(anio, meses[m.group(2)], int(m.group(1)))
        return None

    enc_idx, col_nick, cols = None, None, {}
    for i, fila in enumerate(tabla[:10]):
        hn = [_norm(x) for x in fila]
        if "nick" in hn or "nombre interno" in hn:
            enc_idx = i
            col_nick = hn.index("nick") if "nick" in hn else hn.index("nombre interno")
            for j, h in enumerate(fila):
                f = fecha_de(h)
                if f:
                    cols[j] = f
            break
    if enc_idx is None or not cols:
        res.errores.append("No encontré la columna «Nick» (nombre interno) ni columnas de fechas.")
        return res
    por_nick = {_norm(e.nombre): e for e in Empleado.objects.all()}
    for fila in tabla[enc_idx + 1:]:
        if col_nick >= len(fila) or not str(fila[col_nick] or "").strip():
            continue
        nick = str(fila[col_nick]).strip()
        e = por_nick.get(_norm(nick))
        if not e:
            res.errores.append(f"No existe el empleado «{nick}».")
            continue
        res.empleados += 1
        for j, d in cols.items():
            v = str(fila[j] if j < len(fila) and fila[j] is not None else "").strip().upper()
            v = v.split()[0].rstrip("*") if v else ""
            if not v:
                res.vacios += 1
                continue
            if v not in validos:
                res.errores.append(f"{nick} {d:%d/%m}: código «{v}» no válido.")
                continue
            CodigoDia.objects.update_or_create(
                empleado=e, fecha=d, defaults={"codigo": v, "nota": "Cargado de la hoja de RH", "actualizado_por": usuario}
            )
            res.puestos += 1
    if res.puestos:
        from .ausencias import revisar_sin_fallar

        revisar_sin_fallar(min(cols.values()), max(cols.values()))
    return res


def columnas(desde: date, hasta: date) -> list:
    """Columnas de días; en vista mensual se intercala el comedor de la 1a quincena después del día 15."""
    cols, d = [], desde
    mensual = desde.day == 1 and (hasta + timedelta(days=1)).day == 1 and (hasta - desde).days > 16
    while d <= hasta:
        cols.append(("dia", d))
        if mensual and d.day == 15:
            cols.append(("comedor_q1", None))
        d += timedelta(days=1)
    cols.append(("comedor_q2" if mensual else "comedor", None))
    return cols


def excel(filas: list[Fila], desde: date, hasta: date, titulo: str) -> bytes:
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    fino = Side(style="thin", color="A6A6A6")
    borde = Border(left=fino, right=fino, top=fino, bottom=fino)
    centro = Alignment(horizontal="center", vertical="center")
    cols = columnas(desde, hasta)
    wb = Workbook()
    ws = wb.active
    ws.title = titulo[:31]
    extra = ["RET. 11-25", "RET. >25", "TOTAL RET", "FALTAS", "B. PUNTUALIDAD", "VALES DESPENSA"]
    enc1, enc2 = ["Nick", "Nombre"], ["", ""]
    for tipo, d in cols:
        if tipo == "dia":
            enc1.append(f"{d.day:02d}-{MESES[d.month - 1]}")
            enc2.append(DIAS_CORTOS[d.weekday()])
        else:
            enc1.append({"comedor_q1": "COMEDOR 1-15", "comedor_q2": "COMEDOR 16-FIN"}.get(tipo, "COMEDOR"))
            enc2.append("")
    ws.append(enc1 + extra)
    ws.append(enc2 + [""] * len(extra))
    for r in (1, 2):
        for c in ws[r]:
            c.font = Font(bold=True, color="FFFFFF" if r == 1 else "000000", size=9)
            c.fill = PatternFill("solid", fgColor="201D48" if r == 1 else "D9D9D9")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = borde
    for i, (tipo, d) in enumerate(cols):
        if tipo == "dia" and d.weekday() >= 5:
            ws.cell(row=2, column=3 + i).fill = PatternFill("solid", fgColor="BDD7EE")
    for f in filas:
        r = f.resumen
        por_fecha = {c.fecha: c for c in f.celdas}
        fila = [f.empleado.nombre, f.empleado.nombre_completo or f.empleado.nombre]
        for tipo, d in cols:
            if tipo == "dia":
                c = por_fecha.get(d)
                fila.append((c.codigo + (f" {c.hora}" if c.hora else "")) if c and c.codigo else "")
            else:
                fila.append(float({"comedor_q1": r.comedor_q1, "comedor_q2": r.comedor_q2}.get(tipo, r.comedor)))
        fila += [r.ret_leves, r.ret_graves, r.total_ret, r.faltas,
                 "SIN B. PUNTUALIDAD" if r.pierde_puntualidad else "", "SIN DESPENSA" if r.pierde_despensa else ""]
        ws.append(fila)
        n = ws.max_row
        ws.cell(row=n, column=1).font = Font(bold=True, size=9)
        ws.cell(row=n, column=1).fill = PatternFill("solid", fgColor="DDEBF7")
        ws.cell(row=n, column=2).font = Font(size=9)
        for i, (tipo, d) in enumerate(cols):
            cel = ws.cell(row=n, column=3 + i)
            cel.border = borde
            cel.alignment = centro
            if tipo != "dia":
                cel.number_format = '"$"#,##0.00'
                cel.font = Font(size=9, bold=True)
                continue
            c = por_fecha.get(d)
            if not c:
                continue
            cel.font = Font(size=8, bold="b" in c.estilo, italic="i" in c.estilo, color=c.texto or "000000")
            if c.fondo:
                cel.fill = PatternFill("solid", fgColor=c.fondo)
        base = 3 + len(cols)
        for k in range(len(extra)):
            cel = ws.cell(row=n, column=base + k)
            cel.border = borde
            cel.alignment = centro
            cel.font = Font(size=9, bold=k in (2, 4, 5))
        if r.total_ret:
            ws.cell(row=n, column=base + 2).fill = PatternFill("solid", fgColor="F8CBAD" if r.pierde_puntualidad else "FFF2CC")
        for k, pierde in ((4, r.pierde_puntualidad), (5, r.pierde_despensa)):
            if pierde:
                ws.cell(row=n, column=base + k).font = Font(size=9, bold=True, color="C00000")
    ws.column_dimensions["A"].width = 12
    ws.column_dimensions["B"].width = 30
    for i, (tipo, _) in enumerate(cols):
        ws.column_dimensions[get_column_letter(3 + i)].width = 9.5 if tipo == "dia" else 12
    for k, w in enumerate((9, 9, 9, 8, 19, 15)):
        ws.column_dimensions[get_column_letter(3 + len(cols) + k)].width = w
    ws.row_dimensions[1].height = 28
    ws.freeze_panes = "C3"
    tot = ws.max_row + 2
    ws.cell(row=tot, column=2, value="COMEDOR (total del periodo)").font = Font(bold=True)
    c = ws.cell(row=tot, column=3, value=float(sum(f.resumen.comedor for f in filas)))
    c.number_format = '"$"#,##0.00'
    c.font = Font(bold=True)
    ley = tot + 2
    ws.cell(row=ley, column=1, value="CÓDIGOS").font = Font(bold=True)
    for i, cod in enumerate(ORDEN_LEYENDA + ["DOM"]):
        r = ley + 1 + i
        if cod == "DOM":
            c = ws.cell(row=r, column=1, value="A 09:00")
            c.fill = PatternFill("solid", fgColor=NARANJA_DOMINGO)
            ws.cell(row=r, column=2, value="Domingo trabajado (prima dominical)")
        else:
            desc, fondo, texto, est = CODIGOS[cod]
            c = ws.cell(row=r, column=1, value=cod)
            c.fill = PatternFill("solid", fgColor=fondo)
            c.font = Font(bold=True, color=texto, italic="i" in est)
            ws.cell(row=r, column=2, value=desc)
        c.alignment = centro
        c.border = borde
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
