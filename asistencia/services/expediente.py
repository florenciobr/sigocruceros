"""Expediente laboral del empleado: documentos en PDF o imagen, cifrados en la base (y en los respaldos).

Qué se pide y por qué (LFT y prácticas de cumplimiento):
- Al dar de alta: identificación, CURP, constancia fiscal, NSS, acta de nacimiento, comprobante de domicilio,
  contrato firmado (art. 24-25 LFT), alta al IMSS, aviso de privacidad, consentimiento biométrico, convenio de
  registro electrónico de jornada y anexo de asignación de cuenta.
- No se piden documentos que la ley prohíbe exigir: certificado de no embarazo (art. 133, fr. XIV LFT) ni otros
  que puedan ser discriminatorios.
"""

from __future__ import annotations

import io

from ..cifrado import _f
from ..models import DocumentoEmpleado

MAX_BYTES = 10 * 1024 * 1024
TIPOS = {t[0]: t for t in DocumentoEmpleado.TIPOS}


def _tipo_archivo(datos: bytes) -> tuple[str, str]:
    """(mime, extensión) si es PDF o imagen válida; si no, ValueError."""
    if datos[:5] == b"%PDF-":
        return "application/pdf", "pdf"
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(datos), formats=("JPEG", "PNG", "WEBP", "GIF", "BMP"))
        img.verify()
        fmt = img.format
    except Exception:  # noqa: BLE001
        raise ValueError("Solo se aceptan PDF o imágenes (JPG, PNG o WebP).") from None
    tipos = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png"), "WEBP": ("image/webp", "webp")}
    if fmt not in tipos:
        raise ValueError("Solo se aceptan PDF o imágenes (JPG, PNG o WebP).")
    return tipos[fmt]


def guardar(empleado, tipo: str, archivo, usuario=None, vence=None, nota="", desde=None, hasta=None) -> DocumentoEmpleado:
    if tipo not in TIPOS:
        raise ValueError("Elige el tipo de documento.")
    if archivo.size > MAX_BYTES:
        raise ValueError("El archivo pesa más de 10 MB. Escanéalo en menor resolución o en PDF.")
    datos = archivo.read()
    if not datos:
        raise ValueError("El archivo está vacío.")
    mime, _ext = _tipo_archivo(datos)
    nombre = (archivo.name or f"{tipo}.{_ext}").replace("/", "_").replace("\\", "_")[-200:]
    return DocumentoEmpleado.objects.create(
        empleado=empleado, tipo=tipo, archivo=_f().encrypt(datos), nombre_archivo=nombre, mime=mime,
        tamano=len(datos), vence=vence, nota=(nota or "")[:200], subido_por=usuario,
        desde=desde, hasta=(hasta or desde) if desde else None,
    )


def contenido(doc: DocumentoEmpleado) -> bytes:
    return _f().decrypt(bytes(doc.archivo))


def expediente(empleado):
    """Lista por etapa: [(etapa, [(clave, nombre, requerido, [documentos])])] y cuántos requeridos faltan."""
    docs = {}
    for d in empleado.documentos.defer("archivo").order_by("-subido"):
        docs.setdefault(d.tipo, []).append(d)
    etapas, faltan = [], 0
    for clave, nombre, etapa, requerido in DocumentoEmpleado.TIPOS:
        if not etapas or etapas[-1][0] != etapa:
            etapas.append((etapa, []))
        lista = docs.get(clave, [])
        if requerido and not lista:
            faltan += 1
        etapas[-1][1].append({"clave": clave, "nombre": nombre, "requerido": requerido, "docs": lista})
    return etapas, faltan
