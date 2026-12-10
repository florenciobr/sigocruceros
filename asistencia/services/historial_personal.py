"""Historial de personal: sube la hoja «Solicitud de alta de personal» (la de Contabilidad / Nomilínea).

- Quien ya existe en SIGO (por No. de empleado, CURP, RFC o nombre real) NO se toca.
- Quien no existe se agrega como BAJA, con sus datos personales y de nómina, para conservar el historial.
  No checa asistencia, no tiene usuario y no aparece en el planning ni en los reportes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction

from ..models import Empleado
from .dahua import _norm
from .empleados_excel import EXTRA, _fecha, _leer, _mapear, _texto


@dataclass
class FilaHist:
    numero_fila: int
    datos: dict
    existente: Empleado | None = None
    motivo: str = ""        # por qué se reconoció como existente
    errores: list = field(default_factory=list)

    @property
    def nombre_real(self):
        return self.datos.get("nombre_completo", "")


def _convertir(clave, v):
    tipo, txt = EXTRA.get(clave, "txt"), _texto(v)
    if not txt:
        return None if tipo in ("fecha", "entero", "decimal") else ""
    if tipo == "fecha":
        return _fecha(v)
    if tipo == "entero":
        return int(float(txt))
    if tipo == "decimal":
        limpio = txt.replace("$", "").replace(",", "").replace("%", "").strip()
        return Decimal(limpio).quantize(Decimal("0.01"))
    if tipo == "mayus":
        return txt.upper()
    if tipo == "email":
        return txt.lower()
    return txt


def analizar(nombre: str, contenido: bytes) -> tuple[list[FilaHist], list[str]]:
    tabla = _leer(nombre, contenido)
    if not tabla:
        return [], ["El archivo está vacío."]
    fila_enc = next((i for i, r in enumerate(tabla[:10]) if "curp" in [_norm(str(x or "")) for x in r]), None)
    if fila_enc is None:
        return [], ["No encontré los encabezados (No. de empleado, apellidos, nombre, CURP…)."]
    mapa = _mapear(tabla[fila_enc])
    if "apellido_paterno" not in mapa or "nombres" not in mapa:
        return [], ["Faltan las columnas APELLIDO PATERNO y NOMBRE DEL EMPLEADO."]
    emps = list(Empleado.objects.all())
    por_nomina = {e.numero_nomina.strip().upper(): e for e in emps if e.numero_nomina}
    por_curp = {e.curp.strip().upper(): e for e in emps if e.curp}
    por_rfc = {e.rfc.strip().upper()[:10]: e for e in emps if e.rfc}
    por_nombre = {_norm(e.nombre_completo): e for e in emps if e.nombre_completo}
    filas = []
    for i, r in enumerate(tabla[fila_enc + 1:], start=fila_enc + 2):
        if not any(x not in (None, "") for x in r):
            continue
        d, err = {}, []
        for clave, col in mapa.items():
            if clave not in EXTRA and clave not in ("numero_nomina", "fecha_alta", "puesto", "nombre_completo"):
                continue
            v = r[col] if col < len(r) else None
            try:
                d[clave] = _fecha(v) if clave == "fecha_alta" else (_texto(v).upper() if clave == "numero_nomina"
                                                                    else _convertir(clave, v))
            except (ValueError, ArithmeticError):
                err.append(f"{clave.replace('_', ' ')}: «{_texto(v)}» no es válido")
                d[clave] = None
        d["nombre_completo"] = d.get("nombre_completo") or " ".join(
            x for x in (d.get("apellido_paterno"), d.get("apellido_materno"), d.get("nombres")) if x)
        if not d["nombre_completo"]:
            continue
        f = FilaHist(i, d, errores=err)
        nom = (d.get("numero_nomina") or "").upper()
        if nom and nom in por_nomina:
            f.existente, f.motivo = por_nomina[nom], "No. de empleado"
        elif d.get("curp") and d["curp"] in por_curp:
            f.existente, f.motivo = por_curp[d["curp"]], "CURP"
        elif d.get("rfc") and d["rfc"][:10] in por_rfc:
            f.existente, f.motivo = por_rfc[d["rfc"][:10]], "RFC"
        elif _norm(d["nombre_completo"]) in por_nombre:
            f.existente, f.motivo = por_nombre[_norm(d["nombre_completo"])], "nombre"
        if not f.existente and not d.get("fecha_alta"):
            f.errores.append("Sin fecha de inicio")
        filas.append(f)
    return filas, []


def _nombre_interno(d, usados):
    base = (d.get("nombres") or d["nombre_completo"]).split()[0].lower()
    nombre = base
    if nombre in usados:
        nombre = f"{base} {(d.get('apellido_paterno') or 'x')[0].lower()}"
    n = 2
    while nombre in usados:
        nombre, n = f"{base} {n}", n + 1
    usados.add(nombre)
    return nombre


@transaction.atomic
def aplicar(filas: list[FilaHist], elegidos: set[int]) -> list[Empleado]:
    """Crea como baja las filas nuevas elegidas (por número de fila). Las existentes no se tocan."""
    usados = {n.lower() for n in Empleado.objects.values_list("nombre", flat=True)}
    numeros = set(Empleado.objects.values_list("numero", flat=True))
    correos = set(Empleado.objects.values_list("email", flat=True))
    creados = []
    for f in filas:
        if f.existente or f.errores or f.numero_fila not in elegidos:
            continue
        d = f.datos
        nom = (d.get("numero_nomina") or "").upper()
        numero = nom or f"H{f.numero_fila:04d}"
        while numero in numeros:
            numero += "-H"
        numeros.add(numero)
        email = f"{(nom or numero).lower()}@historial.invalid"
        while email in correos:
            email = "x" + email
        correos.add(email)
        campos = {k: v for k, v in d.items() if k in EXTRA and v not in (None, "")}
        comentario = "Alta en el historial (hoja de altas de Contabilidad). Fecha de baja por capturar."
        if campos.get("comentarios"):
            comentario = f"{campos['comentarios']} · {comentario}"
        campos["comentarios"] = comentario
        e = Empleado(
            numero=numero, numero_nomina=nom, nombre=_nombre_interno(d, usados), nombre_completo=d["nombre_completo"],
            email=email, puesto=d.get("puesto") or "", fecha_alta=d["fecha_alta"], activo=False,
            checa_asistencia=False, marca_web=False, captura_puntos=False, **campos,
        )
        e.save()
        creados.append(e)
    return creados
