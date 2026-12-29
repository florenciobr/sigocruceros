"""Plantilla de Excel y carga masiva de empleados."""

from __future__ import annotations

import io
import re
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from ..forms import correo_sugerido
from ..models import Empleado, Horario
from .dahua import _id_texto, _norm, leer_tabla

COLUMNAS = [
    # clave, encabezado, ancho, obligatoria, ayuda
    ("numero", "ID", 10, False, "Igual al ID en el lector Dahua. Vacío = el siguiente consecutivo."),
    ("numero_nomina", "No. de empleado (Nomilínea)", 16, False, "Ej. CRUV0178. Vacío en uno nuevo = el siguiente CRUV."),
    ("nombre", "Nombre interno", 18, True, "Como se le conoce en la empresa."),
    ("nombre_completo", "Nombre real con apellidos", 32, False, "Vacío si capturas apellidos y nombre del empleado."),
    ("fecha_alta", "Fecha de ingreso", 15, True, "Formato dd/mm/aaaa."),
    ("email", "Correo empresarial", 30, False, "Vacío = nombreinterno@dominio de la empresa"),
    ("puesto", "Puesto", 18, False, ""),
    ("tipo_horario", "Tipo de horario", 15, False, "Rotativo, Fijo o Remoto. Vacío = Rotativo."),
    ("grupo_rotacion", "Grupo de rotación", 12, False, "1 o 2 (solo rotativos). Vacío = 1."),
    ("horario_fijo", "Horario fijo", 14, False, "Nombre del turno (ej. Turno 9). Obligatorio si es Fijo."),
    ("marca_web", "Marca desde computadora", 14, False, "Sí o No. Vacío = Sí."),
    ("vac_quedan", "Días de vacaciones que le quedan", 14, False,
     "Los que tiene disponibles hoy. Vacío = nuevo: los de ley; existente: no cambia."),
    # Datos personales, fiscales y de nómina (mismos encabezados que la hoja de Contabilidad)
    ("apellido_paterno", "Apellido paterno", 16, False, ""),
    ("apellido_materno", "Apellido materno", 16, False, ""),
    ("nombres", "Nombre del empleado", 20, False, "Nombre(s). Con apellidos, el nombre real se arma solo."),
    ("rfc", "RFC", 15, False, ""),
    ("regimen_fiscal", "Régimen fiscal", 20, False, ""),
    ("curp", "CURP", 20, False, ""),
    ("nss", "Número de seguro social", 14, False, "11 dígitos."),
    ("fecha_nacimiento", "Fecha de nacimiento", 14, False, "dd/mm/aaaa"),
    ("infonavit", "INFONAVIT", 12, False, "NO o número de crédito."),
    ("tipo_beneficios", "Tipo de beneficios", 12, False, "Ley / Superiores"),
    ("prest_vacaciones", "Vacaciones", 10, False, "Días por contrato."),
    ("prima_vacacional", "Prima vacacional", 10, False, "Ej. 0.25"),
    ("aguinaldo_dias", "Aguinaldo", 10, False, "Días."),
    ("banco", "Banco", 14, False, ""),
    ("numero_cuenta", "# de cuenta", 20, False, "Cuenta o CLABE."),
    ("correo_personal", "Correo electrónico", 26, False, "Correo personal."),
    ("periodicidad_pago", "Periodicidad del pago", 12, False, "Quincenal / Semanal / Mensual"),
    ("sueldo_diario", "Sueldo diario", 12, False, ""),
    ("sueldo_mensual", "Sueldo mensual", 12, False, ""),
    ("tipo_empleado", "Tipo de empleado", 14, False, "Administrativo / Operativo / Confianza"),
    ("tipo_contrato", "Tipo de contrato", 28, False, ""),
    ("tipo_jornada", "Tipo de jornada", 12, False, "Mixta / Diurna / Nocturna"),
    ("regimen_pago", "Régimen de pago", 14, False, "Sueldos / Asimilados"),
    ("sindicalizado", "Sindicalizado", 16, False, "No Sindicalizado / Sindicalizado"),
    ("comentarios", "Comentarios", 30, False, ""),
]
# Tipo de cada campo extra: txt, mayus, fecha, entero, decimal, email
EXTRA = {
    "apellido_paterno": "mayus", "apellido_materno": "mayus", "nombres": "mayus", "rfc": "mayus",
    "regimen_fiscal": "txt", "curp": "mayus", "nss": "txt", "fecha_nacimiento": "fecha", "infonavit": "txt",
    "tipo_beneficios": "txt", "prest_vacaciones": "entero", "prima_vacacional": "decimal", "aguinaldo_dias": "entero",
    "banco": "txt", "numero_cuenta": "txt", "correo_personal": "email", "periodicidad_pago": "txt",
    "sueldo_diario": "decimal", "sueldo_mensual": "decimal", "tipo_empleado": "txt", "tipo_contrato": "txt",
    "tipo_jornada": "txt", "regimen_pago": "txt", "sindicalizado": "txt", "comentarios": "txt",
}
ALIAS = {
    "numero": ["id", "id del usuario", "id empleado", "id dahua", "numero", "id (numero de empleado)"],
    "numero_nomina": ["numero de trabajador (nomilinea)", "numero de trabajador nomilinea", "numero de trabajador",
                      "nomilinea", "no nomilinea", "numero nomina", "no de trabajador", "no de empleado",
                      "numero de empleado", "no empleado", "no de empleado nomilinea"],
    "nombre": ["nombre interno", "nombre"],
    "nombre_completo": ["nombre real con apellidos", "nombre real", "nombre completo", "nombre con apellidos"],
    "fecha_alta": ["fecha de ingreso", "fecha ingreso", "ingreso", "fecha de alta", "fecha de inicio"],
    "email": ["correo empresarial", "correo", "email", "e mail"],
    "puesto": ["puesto"],
    "tipo_horario": ["tipo de horario", "tipo horario", "horario tipo"],
    "grupo_rotacion": ["grupo de rotacion", "grupo rotacion", "grupo"],
    "horario_fijo": ["horario fijo", "turno"],
    "marca_web": ["marca desde computadora", "marca web", "puede marcar desde su computadora", "marca en compu"],
    "apellido_paterno": ["apellido paterno"],
    "apellido_materno": ["apellido materno"],
    "nombres": ["nombre del empleado", "nombres", "nombre s"],
    "rfc": ["rfc"],
    "regimen_fiscal": ["regime fiscal", "regimen fiscal"],
    "curp": ["curp"],
    "nss": ["numero de seguro social", "nss", "no de seguro social", "imss"],
    "fecha_nacimiento": ["fecha de nacimiento", "nacimiento"],
    "infonavit": ["infonavit"],
    "tipo_beneficios": ["tipo de beneficios", "beneficios"],
    "prest_vacaciones": ["vacaciones", "dias de vacaciones por contrato"],
    "prima_vacacional": ["prima vacacional"],
    "aguinaldo_dias": ["aguinaldo"],
    "banco": ["banco"],
    "numero_cuenta": ["de cuenta", "numero de cuenta", "no de cuenta", "cuenta", "clabe"],
    "correo_personal": ["correo electronico", "correo personal", "email personal"],
    "periodicidad_pago": ["periodicidad del pago", "periodicidad de pago", "periodicidad"],
    "sueldo_diario": ["sueldo diario"],
    "sueldo_mensual": ["sueldo mensual"],
    "tipo_empleado": ["tipo de empleado administrativo operativo", "tipo de empleado"],
    "tipo_contrato": ["tipo de contrato"],
    "tipo_jornada": ["tipo de jornada"],
    "regimen_pago": ["regimen de pago"],
    "sindicalizado": ["sindicalizado"],
    "comentarios": ["comentarios", "observaciones"],
    "vac_quedan": ["dias de vacaciones que le quedan", "dias que le quedan", "vacaciones que le quedan", "dias disponibles",
                   "dias de vacaciones disponibles", "le quedan"],
}
TIPOS = {"rotativo": Empleado.ROTATIVO, "fijo": Empleado.FIJO, "remoto": Empleado.REMOTO}


# ------------------------------------------------------------------ plantilla

def plantilla() -> bytes:
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = "Empleados"
    marino, cielo = "201D48", "204A92"
    for i, (_, enc, ancho, oblig, ayuda) in enumerate(COLUMNAS, start=1):
        c = ws.cell(row=1, column=i, value=enc + (" *" if oblig else ""))
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=marino if oblig else cielo)
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        if ayuda:
            c.comment = Comment(ayuda, "Asistencia")
        ws.column_dimensions[get_column_letter(i)].width = ancho
    ws.row_dimensions[1].height = 34
    ws.freeze_panes = "A2"
    ejemplos = [
        ["101", "5001", "Maria", "María Fernanda López Ruiz", date(2023, 6, 5), "", "Agente de ventas", "Rotativo", 1, "", "Sí", 4],
        ["102", "5002", "Jorge", "Jorge Alberto Pérez Sosa", date(2026, 4, 2), "", "Agente de ventas", "Rotativo", 2, "", "Sí", 0],
        ["103", "5003", "Carlos", "Carlos Ruiz Tun", date(2025, 1, 15), "", "Supervisor", "Fijo", "", "Turno 9", "Sí", 6],
    ]
    for r in ejemplos:
        ws.append(r)
    filas = 500
    letra = {clave: get_column_letter(i) for i, (clave, *_r) in enumerate(COLUMNAS, start=1)}
    idx = {clave: i for i, (clave, *_r) in enumerate(COLUMNAS, start=1)}
    for fila in range(2, filas + 2):
        ws.cell(row=fila, column=idx["fecha_alta"]).number_format = "DD/MM/YYYY"
        ws.cell(row=fila, column=idx["numero"]).number_format = "@"
        ws.cell(row=fila, column=idx["numero_nomina"]).number_format = "@"
    horarios = ",".join(h.nombre for h in Horario.objects.filter(activo=True, corto_de=None))[:250]
    validaciones = [
        (letra["tipo_horario"], '"Rotativo,Fijo,Remoto"'),
        (letra["grupo_rotacion"], '"1,2"'),
        (letra["marca_web"], '"Sí,No"'),
    ]
    if horarios:
        validaciones.append((letra["horario_fijo"], f'"{horarios}"'))
    for col, formula in validaciones:
        dv = DataValidation(type="list", formula1=formula, allow_blank=True)
        dv.add(f"{col}2:{col}{filas + 1}")
        ws.add_data_validation(dv)
    fecha = DataValidation(type="date", operator="greaterThan", formula1="DATE(1950,1,1)", allow_blank=True)
    fecha.error = "Escribe una fecha válida (dd/mm/aaaa)."
    fecha.add(f"{letra['fecha_alta']}2:{letra['fecha_alta']}{filas + 1}")
    ws.add_data_validation(fecha)
    num = DataValidation(type="whole", operator="between", formula1="0", formula2="60", allow_blank=True)
    num.add(f"{letra['vac_quedan']}2:{letra['vac_quedan']}{filas + 1}")
    ws.add_data_validation(num)

    inst = wb.create_sheet("Instrucciones")
    inst.column_dimensions["A"].width = 32
    inst.column_dimensions["B"].width = 90
    inst.append(["Cómo llenar la plantilla de empleados"])
    inst["A1"].font = Font(bold=True, size=14, color=marino)
    inst.append([])
    inst.append(["1.", "Borra las 3 filas de ejemplo de la hoja «Empleados» y escribe una fila por empleado."])
    inst.append(["2.", "Las columnas en azul marino (con *) son obligatorias; las azul cielo son opcionales."])
    inst.append(["3.", "Si un ID ya existe en el sistema, sus datos se actualizan (no se duplica ni cambia su contraseña)."])
    inst.append(["4.", "Súbela en Empleados → Cargar desde Excel. Verás una vista previa antes de guardar."])
    inst.append([])
    inst.append(["Columna", "Qué poner"])
    inst["A8"].font = inst["B8"].font = Font(bold=True)
    for _, enc, _, oblig, ayuda in COLUMNAS:
        inst.append([enc + (" (obligatoria)" if oblig else ""), ayuda or "—"])
    inst.append([])
    if horarios:
        inst.append(["Horarios fijos disponibles", horarios.replace(",", ", ")])
    for row in inst.iter_rows(min_row=3):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ lectura

@dataclass
class FilaEmp:
    fila: int
    datos: dict
    errores: list = field(default_factory=list)
    existente: Empleado | None = None

    @property
    def accion(self):
        if self.errores:
            return "error"
        return "actualizar" if self.existente else "crear"


@dataclass
class AnalisisEmp:
    filas: list = field(default_factory=list)
    errores: list = field(default_factory=list)
    columnas: dict = field(default_factory=dict)

    @property
    def validas(self):
        return [f for f in self.filas if not f.errores]

    @property
    def nuevas(self):
        return [f for f in self.validas if not f.existente]

    @property
    def actualizar(self):
        return [f for f in self.validas if f.existente]

    @property
    def con_error(self):
        return [f for f in self.filas if f.errores]


def _leer(nombre: str, contenido: bytes):
    if nombre.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
        ws = wb["Empleados"] if "Empleados" in wb.sheetnames else wb.worksheets[0]
        return [list(r) for r in ws.iter_rows(values_only=True)]
    return leer_tabla(nombre, contenido)


def _mapear(encabezados):
    hn = [_norm(str(h or "").replace("*", "")) for h in encabezados]
    mapa = {}
    for clave, alias in ALIAS.items():
        for a in alias:
            if a in hn and hn.index(a) not in mapa.values():
                mapa[clave] = hn.index(a)
                break
    return mapa


def _fecha(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and 20000 < v < 80000:
        from datetime import timedelta

        return (datetime(1899, 12, 30) + timedelta(days=float(v))).date()
    s = str(v or "").strip()
    meses = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9, "sept": 9,
             "oct": 10, "nov": 11, "dic": 12}
    m = re.fullmatch(r"(\d{1,2})[-/ ]+([a-záéíóú]+)\.?[-/ ]+(\d{4})", s.lower())
    if m and m.group(2)[:4].rstrip(".") in meses or (m and m.group(2)[:3] in meses):
        mes = meses.get(m.group(2)[:4].rstrip(".")) or meses[m.group(2)[:3]]
        try:
            return date(int(m.group(3)), mes, int(m.group(1)))
        except ValueError:
            return None
    for f in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y", "%Y/%m/%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(s.split(" ")[0], f).date()
        except ValueError:
            continue
    return None


def _texto(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _horario(v, horarios):
    t = _texto(v)
    if not t:
        return None
    tn = _norm(t)
    for h in horarios:
        if _norm(h.nombre) == tn:
            return h
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?$", t)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2) or 0)
        for h in horarios:
            if h.entrada.hour == hh and h.entrada.minute == mm:
                return h
    return None


def analizar(nombre: str, contenido: bytes) -> AnalisisEmp:
    an = AnalisisEmp()
    try:
        tabla = _leer(nombre, contenido)
    except Exception as e:  # noqa: BLE001
        an.errores.append(f"No se pudo leer el archivo: {e}")
        return an
    enc_idx, mapa = None, {}
    for i, fila in enumerate(tabla[:10]):
        m = _mapear(fila)
        if "nombre" in m and set(m) & {"numero", "numero_nomina", "nombre_completo", "apellido_paterno"}:
            enc_idx, mapa = i, m
            break
    if enc_idx is None:
        an.errores.append("No encontré los encabezados (Nombre interno y ID o No. de empleado…). Usa la plantilla del sistema.")
        return an
    an.columnas = {clave: _texto(tabla[enc_idx][i]) for clave, i in mapa.items()}
    faltan = [enc for clave, enc, _, oblig, _ in COLUMNAS if oblig and clave not in mapa]
    if faltan:
        an.errores.append("Faltan columnas obligatorias: " + ", ".join(faltan))
        return an

    horarios = list(Horario.objects.filter(activo=True, corto_de=None))
    existentes = {e.numero: e for e in Empleado.objects.all()}
    por_email = {e.email.lower(): e for e in existentes.values()}
    User = get_user_model()
    usuarios = {u.lower(): pk for pk, u in User.objects.values_list("pk", "username")}
    vistos_id, vistos_email, vistos_nom = {}, {}, {}
    nominas = {e.numero_nomina: e for e in existentes.values() if e.numero_nomina}

    from ..forms import siguiente_id, siguiente_nomina

    sig_id = int(siguiente_id())
    sig_cruv = int(siguiente_nomina()[4:])
    for n, fila in enumerate(tabla[enc_idx + 1:], start=enc_idx + 2):
        def val(clave):
            i = mapa.get(clave)
            return fila[i] if i is not None and i < len(fila) else None

        if not any(_texto(x) for x in fila):
            continue
        d, err = {}, []
        d["numero"] = _id_texto(val("numero"))
        d["nombre"] = _texto(val("nombre"))
        d["nombre_completo"] = _texto(val("nombre_completo"))
        d["numero_nomina"] = _id_texto(val("numero_nomina"))[:30]
        if not d["numero"]:
            # Sin ID: el siguiente consecutivo (si es alguien que ya existe, se busca por correo o nombre más abajo)
            d["numero"] = str(sig_id)
            sig_id += 1
        if not d["numero_nomina"] and d["numero"] not in existentes:
            d["numero_nomina"] = f"CRUV{sig_cruv:04d}"
            sig_cruv += 1
        if not d["nombre"]:
            err.append("Falta el nombre interno")
        elif len(d["nombre"]) > 80:
            err.append("Nombre interno demasiado largo")
        fa = _fecha(val("fecha_alta"))
        if not fa:
            err.append("Fecha de ingreso inválida o vacía")
        elif (fa - timezone.localdate()).days > 366:
            err.append("Fecha de ingreso en el futuro lejano")
        d["fecha_alta"] = fa
        d["puesto"] = _texto(val("puesto"))[:100]

        tipo = _norm(_texto(val("tipo_horario"))) or "rotativo"
        d["tipo_horario"] = TIPOS.get(tipo)
        if not d["tipo_horario"]:
            err.append(f"Tipo de horario «{_texto(val('tipo_horario'))}» no válido (Rotativo, Fijo o Remoto)")
        g = _texto(val("grupo_rotacion")) or "1"
        d["grupo_rotacion"] = int(g) if g in ("1", "2") else None
        if d["grupo_rotacion"] is None:
            err.append("Grupo de rotación debe ser 1 o 2")
        hf_txt = _texto(val("horario_fijo"))
        d["horario_fijo"] = _horario(hf_txt, horarios)
        if hf_txt and not d["horario_fijo"]:
            err.append(f"No existe el horario «{hf_txt}»")
        if d["tipo_horario"] == Empleado.FIJO and not d["horario_fijo"]:
            err.append("Los empleados fijos necesitan horario fijo")
        mw = _norm(_texto(val("marca_web"))) or "si"
        if mw not in ("si", "no", "s", "n", "1", "0", "true", "false", "verdadero", "falso"):
            err.append("«Marca desde computadora» debe ser Sí o No")
        d["marca_web"] = mw in ("si", "s", "1", "true", "verdadero")
        for clave, tipo in EXTRA.items():
            if clave not in mapa:
                continue
            v, txt = val(clave), _texto(val(clave))
            try:
                if tipo == "fecha":
                    d[clave] = _fecha(v) if txt else None
                    if txt and not d[clave]:
                        err.append(f"{clave.replace('_', ' ').capitalize()}: fecha «{txt}» no válida")
                elif tipo == "entero":
                    d[clave] = int(float(txt)) if txt else None
                elif tipo == "decimal":
                    limpio = txt.replace("$", "").replace(",", "").replace("%", "").strip()
                    d[clave] = Decimal(limpio).quantize(Decimal("0.01")) if limpio else None
                elif tipo == "email":
                    d[clave] = txt.lower()
                    if txt:
                        validate_email(d[clave])
                elif tipo == "mayus":
                    d[clave] = txt.upper()
                else:
                    d[clave] = txt
            except (ValueError, ArithmeticError, ValidationError):
                err.append(f"{dict((c[0], c[1]) for c in COLUMNAS)[clave]}: «{txt}» no es válido")
                d[clave] = None if tipo in ("fecha", "entero", "decimal") else ""
        for clave, largo in (("rfc", 13), ("curp", 18), ("nss", 11)):
            if d.get(clave) and len(d[clave].replace(" ", "")) != largo and not (clave == "rfc" and len(d[clave]) == 12):
                err.append(f"{clave.upper()} «{d[clave]}» no tiene {largo} caracteres")
        if not d["nombre_completo"] and d.get("apellido_paterno") and d.get("nombres"):
            d["nombre_completo"] = " ".join(x for x in (d["apellido_paterno"], d.get("apellido_materno"), d["nombres"]) if x)
        if not d["nombre_completo"]:
            err.append("Falta el nombre real (o apellido paterno y nombre del empleado)")
        qd = _texto(val("vac_quedan"))
        d["vac_quedan"] = None
        if qd:
            try:
                d["vac_quedan"] = int(float(qd))
                if not 0 <= d["vac_quedan"] <= 200:
                    raise ValueError
            except ValueError:
                err.append("Días de vacaciones que le quedan debe ser un número entre 0 y 200")
                d["vac_quedan"] = None

        existente = existentes.get(d["numero"])
        email = _texto(val("email")).lower() or (existente.email if existente else correo_sugerido(d["nombre"]))
        try:
            validate_email(email)
        except ValidationError:
            err.append(f"Correo «{email}» no válido")
        otro = por_email.get(email)
        if otro and otro != existente:
            err.append(f"El correo {email} ya es de {otro.nombre} (ID {otro.numero})")
        elif email in usuarios and not (existente and existente.usuario_id == usuarios[email]):
            err.append(f"Ya existe un usuario con el correo {email}")
        d["email"] = email

        if d["numero_nomina"]:
            otro_n = nominas.get(d["numero_nomina"])
            if otro_n and otro_n != existente:
                err.append(f"El número de Nomilínea {d['numero_nomina']} ya es de {otro_n.nombre}")
            if d["numero_nomina"] in vistos_nom:
                err.append(f"Número de Nomilínea repetido en el archivo (fila {vistos_nom[d['numero_nomina']]})")
            vistos_nom.setdefault(d["numero_nomina"], n)
        if d["numero"] in vistos_id:
            err.append(f"ID repetido en el archivo (fila {vistos_id[d['numero']]})")
        if email in vistos_email:
            err.append(f"Correo repetido en el archivo (fila {vistos_email[email]})")
        vistos_id.setdefault(d["numero"], n)
        vistos_email.setdefault(email, n)
        an.filas.append(FilaEmp(n, d, err, existente))
    if not an.filas:
        an.errores.append("El archivo no tiene empleados.")
    return an


def _password():
    return "Asis-" + secrets.token_urlsafe(6)


@transaction.atomic
def aplicar(an: AnalisisEmp, usuario=None) -> list[dict]:
    """Crea/actualiza. Devuelve credenciales de los usuarios nuevos."""
    User = get_user_model()
    hoy = timezone.localdate()
    credenciales = []
    for f in an.validas:
        d = dict(f.datos)
        quedan = d.pop("vac_quedan", None)
        if f.existente:
            e = f.existente
            from .vacaciones import quedan_sin_solicitudes

            cambia_quedan = quedan is not None and quedan != quedan_sin_solicitudes(e, hoy)
            cambia_alta = d["fecha_alta"] != e.fecha_alta
            for k, v in d.items():
                setattr(e, k, v)
            if cambia_quedan:
                e.vac_quedan_corte, e.vac_usados_corte, e.vac_corte = quedan, 0, hoy
            elif cambia_alta and e.vac_quedan_corte is None:
                e.vac_corte = hoy if e.fecha_alta < hoy else None
            e.save()
            if e.usuario and e.usuario.username != e.email:
                e.usuario.username = e.usuario.email = e.email
                e.usuario.save(update_fields=["username", "email"])
        else:
            pw = _password()
            u = User.objects.create_user(username=d["email"], email=d["email"], password=pw, first_name=d["nombre"][:150])
            e = Empleado(**d, usuario=u, vac_corte=hoy if d["fecha_alta"] < hoy else None)
            if quedan is not None and d["fecha_alta"] < hoy:
                e.vac_quedan_corte = quedan
            e.save()
            credenciales.append({"numero": e.numero, "numero_nomina": e.numero_nomina, "nombre": e.nombre, "nombre_completo": e.nombre_completo,
                                 "email": e.email, "password": pw})
    return credenciales


def excel_credenciales(cred: list[dict], url: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Accesos"
    ws.append(["ID", "No. Nomilínea", "Nombre interno", "Nombre real", "Usuario (correo)", "Contraseña temporal", "Dirección"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="201D48")
    for c in cred:
        ws.append([c["numero"], c.get("numero_nomina", ""), c["nombre"], c["nombre_completo"], c["email"], c["password"], url])
    for col, w in zip("ABCDEFG", (8, 12, 16, 30, 30, 20, 40)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
