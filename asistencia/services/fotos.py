"""Foto del trabajador: la toma RH con la cámara o la sube el propio trabajador. Se guarda en la base como JPEG
cuadrado de 320 px (recortado al centro y bien orientado). Sin foto se muestra un ícono genérico."""

import io

MAX_BYTES = 10 * 1024 * 1024
LADO = 320


class ErrorFoto(ValueError):
    pass


def preparar(archivo) -> bytes:
    from PIL import Image, ImageOps, UnidentifiedImageError

    if not archivo:
        raise ErrorFoto("Elige o toma una foto.")
    if archivo.size > MAX_BYTES:
        raise ErrorFoto("La foto pesa más de 10 MB.")
    try:
        img = Image.open(archivo, formats=("JPEG", "PNG", "WEBP", "GIF", "BMP"))
        img.load()
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise ErrorFoto("No se reconoce la imagen. Usa una foto JPG o PNG.") from None
    img = ImageOps.exif_transpose(img).convert("RGB")
    img = ImageOps.fit(img, (LADO, LADO), method=Image.LANCZOS, centering=(0.5, 0.4))  # un poco arriba: la cara
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return out.getvalue()


def guardar(empleado, archivo, usuario=None):
    from ..models import FotoEmpleado

    datos = preparar(archivo)
    FotoEmpleado.objects.update_or_create(empleado=empleado, defaults={"imagen": datos, "subida_por": usuario})
    empleado.tiene_foto = True
    empleado.foto_version += 1
    empleado.save(update_fields=["tiene_foto", "foto_version"])


def quitar(empleado):
    from ..models import FotoEmpleado

    FotoEmpleado.objects.filter(empleado=empleado).delete()
    empleado.tiene_foto = False
    empleado.foto_version += 1
    empleado.save(update_fields=["tiene_foto", "foto_version"])


def puede_ver(user, empleado) -> bool:
    """RH/administración, supervisoras y Contabilidad (ven Hoy), y el propio trabajador."""
    if not user.is_authenticated:
        return False
    if user.is_staff:
        return True
    yo = getattr(user, "empleado", None)
    if yo and (yo.id == empleado.id or yo.es_supervisora):
        return True
    from ..utils import es_contabilidad

    return es_contabilidad(user)
