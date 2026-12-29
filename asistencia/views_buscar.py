"""Buscador del menú lateral: páginas del menú (y atajos) que la persona puede abrir y, para RH, empleados."""

import unicodedata

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.urls import reverse

# Atajos que no están en el menú (solo RH/administración). (texto, ruta, palabras clave)
ATAJOS_RH = [
    ("Reporte de bonos", "reporte_bonos", "puntualidad despensa pierden conservan"),
    ("Retardos y ausencias", "reporte_retardos", "super retardos faltas"),
    ("Reporte de incidencias", "reporte_incidencias", "faltas retardos"),
    ("Detalle de asistencia", "reporte_detalle", "checadas entradas salidas"),
    ("Tiempos de descanso y comida", "reporte_tiempos", "exceso pausas"),
    ("Pausas", "pausas", "wc baño llamada"),
    ("Asistencia del mes", "asistencia_mensual", "códigos mensual"),
    ("Importar checadas del Dahua", "importar", "excel entradas salidas checador"),
    ("Importar puntos de venta", "importar_puntos", "csv excel seguimiento"),
    ("Cierre del día (puntos)", "cierre_diario", "bk reports"),
    ("Cambios de horario", "cambio_horario", "enroque intercambio turno"),
    ("Días libres", "dias_libres", "descanso festivo"),
    ("Horarios de descanso", "horarios_descanso", "ventanas descanso"),
    ("Catálogo de horarios", "horarios_catalogo", "turnos"),
    ("Menú semanal del comedor", "menu_semanal", "comida platillos"),
    ("Pedidos de la semana", "pedidos_semana", "comida"),
    ("Descuentos de comida (nómina)", "comedor_nomina", "comida quincena"),
    ("Rondín del comedor", "rondin_semana", "limpieza"),
    ("Gastos", "gastos", "comprobantes fondo"),
    ("Nuevo empleado", "empleado_nuevo", "alta"),
    ("Conexiones", "conexiones", "en línea conectado última conexión"),
    ("Enviar contraseñas a empleados", "empleados_accesos", "accesos contraseña correo"),
    ("Cargar empleados desde Excel", "empleados_cargar", "alta masiva"),
    ("Configuración", "configuracion", "ajustes tolerancia correo"),
    ("Mi negocio", "negocio", "logo colores íconos razón social privacidad"),
    ("Bitácora", "bitacora", "cambios historial quién"),
    ("Respaldos", "respaldos", "copia seguridad"),
    ("Aceptaciones de documentos", "aceptaciones", "aviso privacidad términos"),
]


def normal(t: str) -> str:
    """minúsculas y sin acentos, para buscar «garcia» y encontrar «García»."""
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _coincide(q_palabras, texto):
    texto = normal(texto)
    return all(p in texto for p in q_palabras)


@login_required
def buscar(request):
    from .navegacion import construir
    from .utils import es_contabilidad

    q = (request.GET.get("q") or "").strip()[:60]
    palabras = normal(q).split()
    if not palabras:
        return JsonResponse({"paginas": [], "empleados": []})
    paginas, vistos = [], set()
    emp = getattr(request.user, "empleado", None)
    try:
        nav = construir(request, emp, es_contabilidad(request.user), 0) or {}
    except Exception:  # noqa: BLE001
        nav = {}
    for g in nav.get("grupos", []):
        for i in g["items"]:
            if i["url"] not in vistos and _coincide(palabras, f"{i['txt']} {i.get('sub', '')} {g.get('titulo') or ''}"):
                vistos.add(i["url"])
                paginas.append({"txt": i["txt"], "sub": i.get("sub") or g.get("titulo") or "", "url": i["url"]})
    empleados = []
    if request.user.is_staff:
        for txt, ruta, claves in ATAJOS_RH:
            url = reverse(ruta)
            if url not in vistos and _coincide(palabras, f"{txt} {claves}"):
                vistos.add(url)
                paginas.append({"txt": txt, "sub": "Atajo", "url": url})
        from .models import Empleado

        for e in Empleado.objects.order_by("-activo", "nombre").only(
                "id", "nombre", "nombre_completo", "numero", "activo", "tiene_foto", "foto_version"):
            if _coincide(palabras, f"{e.nombre} {e.nombre_completo} {e.numero or ''}"):
                empleados.append({
                    "nombre": e.nombre, "completo": e.nombre_completo or "", "activo": e.activo,
                    "foto": (reverse("foto_empleado", args=[e.pk]) + f"?v={e.foto_version}") if e.tiene_foto else "",
                    "ficha": reverse("empleado_editar", args=[e.pk]),
                    "vacaciones": reverse("vacaciones_empleado", args=[e.pk]),
                    "historial": reverse("historial_empleado") + f"?empleado={e.pk}",
                })
                if len(empleados) >= 8:
                    break
    def peso(p):  # primero lo que empieza igual, luego lo que lo trae en el título, al final lo de la descripción
        t = normal(p["txt"])
        return 0 if t.startswith(palabras[0]) else 1 if all(x in t for x in palabras) else 2

    paginas.sort(key=peso)
    return JsonResponse({"paginas": paginas[:8], "empleados": empleados})
