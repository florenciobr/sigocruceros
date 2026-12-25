"""Colores y logotipo del negocio (Mi negocio).

Los colores se aplican como variables CSS sobre las del sistema; todo lo demás (verde, rojo, ámbar, grises) se queda
igual para que los avisos sigan leyéndose bien. Solo se aceptan colores que se lean con texto blanco encima.
"""

from __future__ import annotations

import io
import re

def _p(clave, nombre, principal, acento, fondo, texto, nota):
    return {"clave": clave, "nombre": nombre, "principal": principal, "acento": acento, "fondo": fondo, "texto": texto,
            "nota": nota}


PALETAS = [
    _p("sigo", "SIGO Laboral", "#1F1D47", "#1A4A91", "#F4F5FA", "#1C1B3A", "Índigo y azul: los colores del logotipo"),
    _p("cruceros", "Azul institucional", "#201D48", "#204A92", "#F5F8F9", "#1B1A33", "Marino y azul eléctrico de cruceros.com"),
]
ESTILOS_ICONOS = [
    {"clave": "lineal", "nombre": "Contorno", "nota": "Línea fina; la opción activa toma el color del tema"},
    {"clave": "marcado", "nombre": "Línea marcada", "nota": "Trazo firme en el color principal; se lee mejor"},
    {"clave": "recuadro", "nombre": "Fondo suave", "nota": "Cada ícono sobre una pastilla tenue"},
    {"clave": "solido", "nombre": "Activo sólido", "nota": "La opción activa: ícono blanco sobre el color principal"},
]
FAMILIAS_ICONOS = [
    {"clave": "cruceros", "nombre": "Clásicos", "nota": "Los de siempre: sencillos y conocidos"},
    {"clave": "tabler", "nombre": "Geométricos", "nota": "Formas redondeadas y amables, con más detalle"},
    {"clave": "lucide", "nombre": "Refinados", "nota": "Líneas limpias y precisas, de proporciones finas"},
    {"clave": "solar", "nombre": "Distinguidos", "nota": "Trazo delgado y esquinas suaves, aire de diseño editorial"},
    {"clave": "pulso", "nombre": "Animados", "nota": "Cada ícono se mueve a su manera al pasar el mouse"},
]
POR_DEFECTO = PALETAS[0]


def iconos(familia: str) -> dict:
    """Los íconos del menú de la familia elegida (si a alguna le falta uno, se usa el clásico)."""
    from ..navegacion import ICONOS

    if familia == "tabler":
        from ..iconos_familias import TABLER as fam
    elif familia == "lucide":
        from ..iconos_familias import LUCIDE as fam
    elif familia == "solar":
        from ..iconos_familias import SOLAR as fam
    elif familia == "pulso":
        from ..iconos_pulso import PULSO as fam
    else:
        return ICONOS
    return {**ICONOS, **fam}
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
LOGO_MAX_BYTES = 2 * 1024 * 1024


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, round(c))) for c in rgb))


def mezcla(a: str, b: str, t: float) -> str:
    """t=0 → a; t=1 → b."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex([ra[i] + (rb[i] - ra[i]) * t for i in range(3)])


def luminancia(h: str) -> float:
    def canal(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (canal(c) for c in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste_con_blanco(h: str) -> float:
    return 1.05 / (luminancia(h) + 0.05)


def contraste(a: str, b: str) -> float:
    la, lb = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def validar_color(h: str, nombre: str, oscuro: bool = True) -> str:
    h = (h or "").strip()
    if not HEX.match(h):
        raise ValueError(f"El {nombre} debe ser un color como #204A92.")
    if oscuro and contraste_con_blanco(h) < 4.5:
        raise ValueError(f"El {nombre} es muy claro: el texto blanco encima no se leería. Elige un tono más oscuro.")
    return h.upper()


def legible(h: str) -> str:
    """El mismo color, oscurecido lo necesario para que el texto blanco encima se lea (botones y enlaces)."""
    t = 0.0
    c = h
    while contraste_con_blanco(c) < 4.5 and t < 0.9:
        t += 0.04
        c = mezcla(h, "#000000", t)
    return c


def variables(principal: str, acento: str, fondo: str = "#F4F5FA", texto: str = "#1C1B3A") -> dict[str, str]:
    """El acento vivo se usa tal cual en detalles (barras, bordes); para botones y enlaces se usa su tono legible."""
    boton = legible(acento)
    return {
        "--navy": principal,
        "--navy-2": mezcla(principal, "#FFFFFF", 0.12),
        "--navy-osc": mezcla(principal, "#000000", 0.25),
        "--electric": boton,
        "--electric-2": mezcla(boton, "#FFFFFF", 0.15),
        "--acento-f": mezcla(acento, "#FFFFFF", 0.90),
        "--vivo": acento,
        "--fondo": fondo,
        "--tinta": texto,
        "--ice": mezcla(acento, fondo, 0.85),
        "--ice-2": mezcla(acento, fondo, 0.93),
    }


def colores(cfg) -> tuple[str, str, str, str]:
    return tuple((getattr(cfg, c) or "").upper() for c in ("color_principal", "color_acento", "color_fondo", "color_texto"))


def css(cfg) -> str:
    """Bloque :root con los colores del negocio, o vacío si son los del sistema."""
    p, a, f, t = colores(cfg)
    defecto = tuple(POR_DEFECTO[k] for k in ("principal", "acento", "fondo", "texto"))
    if (p, a, f, t) == defecto or not all(HEX.match(x) for x in (p, a, f, t)):
        return ""
    return ":root{" + ";".join(f"{k}:{v}" for k, v in variables(p, a, f, t).items()) + "}"


def paleta_actual(cfg) -> str:
    actual = colores(cfg)
    for pal in PALETAS:
        if tuple(pal[k] for k in ("principal", "acento", "fondo", "texto")) == actual:
            return pal["clave"]
    return "personalizado"


def preparar_logo(archivo) -> bytes:
    """Valida la imagen (PNG, JPG o WebP), la reduce a 640×200 como máximo y la guarda en PNG."""
    from PIL import Image, UnidentifiedImageError

    if archivo.size > LOGO_MAX_BYTES:
        raise ValueError("El logotipo pesa más de 2 MB.")
    try:
        img = Image.open(archivo)
        img.verify()
        archivo.seek(0)
        img = Image.open(archivo)
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise ValueError("No se reconoce la imagen. Usa PNG, JPG o WebP.") from None
    if img.format not in ("PNG", "JPEG", "WEBP"):
        raise ValueError("Usa PNG, JPG o WebP (de preferencia PNG con fondo transparente).")
    img = img.convert("RGBA")
    img.thumbnail((640, 200))
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()
