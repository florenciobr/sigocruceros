from django import template
from django.utils import timezone

register = template.Library()


@register.filter
def hm(dt):
    if not dt:
        return ""
    return timezone.localtime(dt).strftime("%H:%M")


@register.filter
def duracion_corta(minutos):
    """«1 h 33 m» / «33 m»; vacío si es 0."""
    if not minutos:
        return ""
    m = int(minutos)
    return f"{m} m" if m < 60 else f"{m // 60} h {m % 60:02d} m"


@register.filter
def duracion(minutos):
    if minutos is None or minutos == "":
        return ""
    m = int(minutos)
    if m < 60:
        return f"{m} min"
    return f"{m // 60} h {m % 60:02d} min"


@register.filter
def get(d, k):
    try:
        return d[k]
    except (KeyError, IndexError, TypeError):
        return None


DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
DIAS_C = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


@register.filter
def dia(d):
    return DIAS[d.weekday()] if d else ""


@register.filter
def dia_corto(d):
    return DIAS_C[d.weekday()] if d else ""


@register.filter
def fecha_corta(d):
    return f"{d.day} {MESES[d.month - 1]}" if d else ""


ESTADOS = {
    "vacaciones": ("Vacaciones", "verde"),
    "libre": ("Día libre", "gris"),
    "no_laborable": ("No laborable", "gris"),
    "falta": ("Falta", "rojo"),
    "sin_entrada": ("Sin entrada", "ambar"),
    "salio": ("Salió", "gris"),
    "trabajando": ("Trabajando", "verde"),
    "pausa_desc1": ("En descanso 1", "azul"),
    "pausa_comida": ("Comiendo", "azul"),
    "pausa_desc2": ("En descanso 2", "azul"),
}


@register.filter
def estado_txt(e):
    return ESTADOS.get(e, (e, ""))[0]


@register.filter
def estado_color(e):
    return ESTADOS.get(e, (e, ""))[1]


@register.filter
def usuario(u):
    """Nombre legible de un usuario (o vacío si no hay)."""
    if not u:
        return "—"
    return u.first_name or u.username


@register.filter
def index(lista, i):
    try:
        return lista[int(i)]
    except (IndexError, ValueError, TypeError):
        return ""


@register.filter
def num(v, cero="0"):
    """Número sin ceros de más: 1.10 → 1.1, 2.00 → 2. Con cero="" deja vacío el 0 (para inputs)."""
    from decimal import Decimal

    if v in (None, ""):
        return cero
    try:
        d = Decimal(str(v))
    except Exception:  # noqa: BLE001
        return v
    if d == 0:
        return cero
    t = format(d.normalize(), "f")
    return t


@register.filter
def attr(obj, nombre):
    return getattr(obj, nombre, "")


@register.filter(name="abs")
def valor_absoluto(v):
    try:
        return abs(v)
    except TypeError:
        return v


# Colores de equipo del Excel → su tono suave en pantalla (en la base y en el Excel se quedan igual)
_SUAVES = {"00B0F0": "29B6F6", "FFFF00": "FFE53B"}


@register.filter
def color_suave(hexa):
    """Tono del color de un equipo para el planning en pantalla."""
    h = (hexa or "").lstrip("#").upper()
    if len(h) != 6:
        return hexa
    if h in _SUAVES:
        return "#" + _SUAVES[h]
    try:
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return hexa
    r, g, b = (round(c + (255 - c) * 0.15) for c in (r, g, b))
    return f"#{r:02X}{g:02X}{b:02X}"


@register.simple_tag
def avatar(emp, tam=36, clase=""):
    """Miniatura redonda del trabajador; sin foto, el ícono genérico."""
    from django.templatetags.static import static
    from django.urls import reverse
    from django.utils.html import format_html

    if emp is not None and getattr(emp, "tiene_foto", False):
        src = f"{reverse('foto_empleado', args=[emp.pk])}?v={emp.foto_version}"
    else:
        src = static("asistencia/avatar.svg")
    nombre = getattr(emp, "nombre", "") if emp is not None else ""
    return format_html('<img class="avatar {}" src="{}" width="{}" height="{}" alt="{}" loading="lazy">',
                       clase, src, tam, tam, f"Foto de {nombre}" if nombre else "")
