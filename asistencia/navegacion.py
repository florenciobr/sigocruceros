"""Menú del sistema en un solo lugar: barra lateral (PC), menú inferior (celular/tableta) y la página «Más».

Cada rol ve lo mismo que antes del rediseño; solo cambia cómo se agrupa.
"""

from django.urls import reverse
from django.utils.text import slugify

from .iconos import ICONOS

COMEDOR = {"pedidos_dia", "menu_semanal", "pedidos_semana", "reporte_comedor"}
PUNTOS = {"puntos_equipo", "cierre_diario", "importar_puntos"}
GASTOS = {"gastos"}
ASISTENCIA = {"asistencia_mensual", "reporte_detalle", "historial_empleado"}
REPORTES = ASISTENCIA | {"reporte_tiempos", "reporte_bonos", "reporte_retardos", "comedor_nomina", "reporte_incidencias", "pausas"}
EMPLEADOS = {"empleados_accesos", "expediente", "empleados_historial", "empleados_historial_revisar", "empleado_nuevo", "empleado_editar", "empleado_dia", "plantilla_empleados", "empleados_cargar",
             "empleados_cargar_revisar", "empleados_cargar_resultado"}
HORARIOS = {"horarios_descanso", "horarios_catalogo", "horario_editar", "horarios_semanales", "planeacion_revisar", "planeacion_plantilla"}
PERSONAL = EMPLEADOS | HORARIOS | {"planeacion", "cambio_horario", "conexiones"}


def _item(txt, nombre, icono, activos=(), badge=0, sub=""):
    activos = set(activos) | {nombre}
    return {"txt": txt, "url": reverse(nombre), "icono": icono, "badge": badge, "sub": sub, "activos": activos}


def _seccion(grupo, icono):
    """Botón del menú inferior que abre la lista de páginas de un grupo; se marca en cualquiera de ellas."""
    clave = slugify(grupo["titulo"])
    return {"txt": grupo["titulo"], "url": reverse("seccion", args=[clave]), "icono": icono, "clave": clave,
            "badge": sum(i["badge"] for i in grupo["items"]), "sub": "",
            "activos": set().union(*(i["activos"] for i in grupo["items"]))}


def _mi_dia(emp):
    """Lo que ve cualquier empleado que checa asistencia (agentes, supervisoras, y RH si checa)."""
    if not emp or not emp.activo:
        return []
    if not emp.checa_asistencia:
        return [_item("Pedir comida", "mi_comida", "comida")]
    items = [_item("Jornada", "mi_jornada", "jornada", {"confirmar"}), _item("Bonos", "mis_bonos", "bonos"),
             _item("Planning", "planning", "planning")]
    if emp.tipo_horario == "REMOTO":
        items.append(_item("Horario", "mi_horario", "horarios"))
    items += [_item("Registros", "mis_registros", "registros"), _item("Comida", "mi_comida", "comida"),
              _item("Vacaciones", "mis_vacaciones", "vacaciones")]
    from .models import Configuracion

    if emp.captura_puntos and not emp.es_supervisora and Configuracion.get().puntos_agentes:
        items.append(_item("Puntos", "mis_puntos", "puntos"))
    return items


_DESEMPENO = {"mis_bonos", "mis_registros", "mis_puntos"}
_SOLICITUDES = {"mis_vacaciones"}


def _grupos_agente(items):
    """El menú de los agentes en tres grupos: Mi día, Mi desempeño y Solicitudes."""
    def es(i, nombres):
        return bool(i["activos"] & nombres)

    dia = [i for i in items if not es(i, _DESEMPENO | _SOLICITUDES)]
    desempeno = sorted((i for i in items if es(i, _DESEMPENO)),
                       key=lambda i: ["mis_bonos", "mis_registros", "mis_puntos"].index(next(iter(i["activos"] & _DESEMPENO))))
    solicitudes = [i for i in items if es(i, _SOLICITUDES)]
    return [{"titulo": t, "items": g} for t, g in
            (("Mi día", dia), ("Mi desempeño", desempeno), ("Solicitudes", solicitudes)) if g]


def _reportes(bano=False):
    extra = [_item("Pausas", "pausas", "bano", sub="Quién está fuera y tiempo en pausa")] if bano else []
    return [
        _item("Asistencia del mes", "asistencia_mensual", "asistencia", ASISTENCIA, sub="Faltas, retardos y detalle"),
        _item("Tiempos del mes", "reporte_tiempos", "tiempos", sub="Entradas, descansos, comida y salidas"),
        _item("Retardos y ausencias", "reporte_retardos", "entradas", sub="Retardos, súper retardos y ausencias"),
        _item("Bonos", "reporte_bonos", "bonos", sub="Puntualidad y despensa"),
        _item("Incidencias", "reporte_incidencias", "incidencias", sub="Faltas, justificantes y art. 47"),
        _item("Comedor", "comedor_nomina", "comedor", sub="Descuentos por quincena"),
    ] + extra


def construir(request, emp, es_contabilidad, pendientes):
    """Devuelve {"grupos": [...], "abajo": [...]} para el usuario de la petición."""
    user = request.user
    u = getattr(request.resolver_match, "url_name", "") or ""
    grupos = []
    abajo = []
    mi_dia = _mi_dia(emp)

    if user.is_staff and emp and emp.vista_direccion:
        # Dirección: lo que decide (ventas, cumplimiento, tendencia, cobertura, vacaciones); lo técnico queda fuera
        # del menú, pero sigue disponible por su dirección si hace falta.
        grupos = [
            {"titulo": "", "items": [
                _item("Dirección", "direccion", "direccion", sub="Ventas, cumplimiento, cobertura y vacaciones"),
                _item("Hoy", "tablero", "hoy", {"empleado_dia"}, sub="Detalle del día: quién llegó y retardos"),
            ]},
            {"titulo": "Ventas", "items": [
                _item("Puntos de venta", "puntos_equipo", "puntos", PUNTOS, sub="Avance del equipo y cierre del día"),
            ]},
            {"titulo": "Operación", "items": [
                _item("Gastos", "gastos", "gastos", GASTOS, sub="Fondo del mes, gastos y comprobantes"),
            ]},
            {"titulo": "Personal", "items": [
                _item("Empleados", "empleados", "empleados", EMPLEADOS, sub="Altas, bajas y accesos"),
                _item("Horarios y planning", "planeacion", "horarios", HORARIOS, sub="Turnos y planning"),
                _item("Cambios de horario", "cambio_horario", "cambio", sub="Cambios y enroques del día"),
            ]},
            {"titulo": "Permisos", "items": [
                _item("Vacaciones", "vacaciones_rh", "vacaciones", {"vacaciones_empleado"}, badge=pendientes,
                      sub="Por aprobar, saldos y ajustes"),
                _item("Días libres", "dias_libres", "dias", sub="Descansos, incapacidades y permisos"),
            ]},
            {"titulo": "Reportes", "items": _reportes(bano=True)},
            {"titulo": "Ajustes", "items": [
                _item("Respaldos", "respaldos", "respaldos", sub="Descargar copias de la base"),
                _item("Bitácora", "bitacora", "bitacora", sub="Quién cambió qué y cuándo"),
                _item("Documentos", "aceptaciones", "documentos", sub="Aviso de privacidad y aceptaciones"),
            ]},
        ]
        # Sin «Pedir comida»: si llega a pedir, RH o el contador le registran el pedido en Comedor → Pedidos del día.
        # En el celular: Dirección · Reportes · Personal · Gastos · Más
        por_titulo = {g["titulo"]: g for g in grupos}
        abajo = [
            _item("Dirección", "direccion", "direccion"),
            _seccion(por_titulo["Reportes"], "reportes"),
            _seccion(por_titulo["Personal"], "personal"),
            _item("Gastos", "gastos", "gastos", GASTOS),
        ]
    elif user.is_staff:
        grupos = [
            {"titulo": "", "items": [_item("Hoy", "tablero", "hoy", sub="Quién llegó, retardos y avisos")]},
            {"titulo": "Reportes", "items": _reportes(bano=user.is_superuser)},
            {"titulo": "Operación", "items": [
                _item("Puntos de venta", "puntos_equipo", "puntos", PUNTOS, sub="Captura, importar Excel y cierre del día"),
                _item("Comedor", "pedidos_dia", "comedor", COMEDOR, sub="Menú, pedidos y nómina del comedor"),
                _item("Rondín del comedor", "rondin_semana", "rondin", sub="Quién lo hace cada día"),
                _item("Gastos", "gastos", "gastos", GASTOS, sub="Fondo del mes, gastos y comprobantes"),
            ]},
            {"titulo": "Personal", "items": [
                _item("Empleados", "empleados", "empleados", EMPLEADOS, sub="Altas, bajas y accesos"),
                _item("Horarios y planning", "planeacion", "horarios", HORARIOS, sub="Turnos e importar planning"),
                _item("Cambios de horario", "cambio_horario", "cambio", sub="Cambios y enroques del día"),
                _item("Conexiones", "conexiones", "conexiones", sub="Quién está en línea y desde dónde"),
            ]},
            {"titulo": "Permisos", "items": [
                _item("Vacaciones", "vacaciones_rh", "vacaciones", {"vacaciones_empleado"}, badge=pendientes,
                      sub="Por aprobar, saldos y ajustes"),
                _item("Días libres", "dias_libres", "dias", sub="Descansos, incapacidades y permisos"),
            ]},
            {"titulo": "Ajustes", "items": [
                _item("Mi negocio", "negocio", "negocio", sub="Datos, logo, colores y accesos"),
                _item("Importar Dahua", "importar", "importar", {"importar_revisar", "importar_resultado"}, sub="Archivo del reloj checador"),
                _item("Configuración", "configuracion", "config", {"correo_prueba"}, sub="Tolerancias, correos y avisos"),
                _item("Respaldos", "respaldos", "respaldos", sub="Descargar copias de la base"),
                _item("Bitácora", "bitacora", "bitacora", sub="Quién cambió qué y cuándo"),
                _item("Documentos", "aceptaciones", "documentos", sub="Aviso de privacidad y aceptaciones"),
            ]},
        ]
        if mi_dia:
            grupos.insert(1, {"titulo": "Mi día", "items": mi_dia})
        # En el celular: Hoy · Operación · Mi día · Personal · Más. Cada sección abre la lista de sus páginas.
        por_titulo = {g["titulo"]: g for g in grupos}
        abajo = [
            _item("Hoy", "tablero", "hoy"),
            _seccion(por_titulo["Operación"], "direccion"),
            _seccion(por_titulo["Mi día"], "jornada") if mi_dia else _seccion(por_titulo["Reportes"], "reportes"),
            _seccion(por_titulo["Personal"], "personal"),
        ]
    elif es_contabilidad:
        grupos = [
            {"titulo": "Contabilidad", "items": [
                _item("Asistencia", "asistencia_mensual", "reportes", {"reporte_detalle"}),
                _item("Empleados", "empleados", "empleados", {"empleado_nuevo", "empleado_editar"}),
                _item("Vacaciones", "vacaciones_rh", "vacaciones", {"vacaciones_empleado"}),
                _item("Comedor", "pedidos_dia", "comedor", COMEDOR),
                _item("Descuentos del comedor", "comedor_nomina", "bonos", sub="Por quincena"),
                _item("Rondín del comedor", "rondin_semana", "rondin"),
            ]},
        ]
        if mi_dia:
            grupos.insert(0, {"titulo": "Mi día", "items": mi_dia})
        abajo = [dict(i) for i in grupos[-1]["items"][:4]]  # en el celular: 4 + «Más» (el rondín queda en «Más»)
    else:
        grupos += _grupos_agente(mi_dia)
        if emp and emp.activo and (emp.es_supervisora or emp.gestiona_puntos):
            eq = [_item("Puntos de venta", "puntos_equipo", "puntos", PUNTOS)]
            if emp.es_supervisora:
                eq.append(_item("Pausas", "pausas", "bano"))
            grupos.append({"titulo": "Mi equipo", "items": eq})
        todos = [i for g in grupos for i in g["items"]]
        prefer = ["mi_jornada", "planning", "mi_comida", "mis_bonos", "puntos_equipo", "mis_registros", "mis_vacaciones", "mis_puntos"]
        por_nombre = {next(iter(i["activos"] & set(prefer)), None): i for i in todos}
        abajo = [por_nombre[n] for n in prefer if n in por_nombre][:4]
        if not abajo:
            abajo = todos[:4]
        if emp and emp.activo and emp.es_supervisora:
            # Supervisoras: Jornada · Mi equipo · Planning · Comida · Más
            abajo = [por_nombre[n] for n in ("mi_jornada", "planning", "mi_comida") if n in por_nombre]
            abajo.insert(1 if "mi_jornada" in por_nombre else 0, _seccion(grupos[-1], "empleados"))

    clave = request.resolver_match.kwargs.get("clave") if u == "seccion" else None
    seccion = None
    for g in grupos:
        g["clave"] = slugify(g["titulo"])
        if clave and g["clave"] == clave:
            seccion = g
        for i in g["items"]:
            i["on"] = u in i["activos"]
    en_abajo = False
    for i in abajo:
        i["on"] = u in i["activos"] or bool(clave and i.get("clave") == clave)
        en_abajo = en_abajo or i["on"]
    # «Más» siempre al final; queda marcado cuando la página no está en el menú inferior
    # (la página «Mi cuenta» se abre desde arriba y no marca ninguno). Si hay secciones abajo, «Más» muestra el resto.
    con_seccion = {i["clave"] for i in abajo if i.get("clave")}
    resto = grupos
    if con_seccion:
        urls = {i["url"] for i in abajo}
        resto = [{**g, "items": [i for i in g["items"] if i["url"] not in urls]} for g in grupos if g["clave"] not in con_seccion]
        resto = [g for g in resto if g["items"]]
    avisos = sum(i["badge"] for g in resto for i in g["items"]) if con_seccion else 0
    abajo.append({"txt": "Más", "url": reverse("mas"), "icono": "mas", "badge": avisos,
                  "on": not en_abajo and u != "cuenta"})
    return {"grupos": grupos, "abajo": abajo, "iconos": ICONOS, "resto": resto, "seccion": seccion}
