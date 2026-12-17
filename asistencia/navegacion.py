"""Menú del sistema en un solo lugar: barra lateral (PC), menú inferior (celular/tableta) y la página «Más».

Cada rol ve lo mismo que antes del rediseño; solo cambia cómo se agrupa.
"""

from django.urls import reverse

# Íconos de trazo (24x24) que usa la plantilla: nombre -> contenido del <svg>
ICONOS = {
    "direccion": '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/><circle cx="19" cy="8" r="1.2"/>',
    "negocio": '<path d="M3 21h18"/><path d="M5 21V8l7-5 7 5v13"/><path d="M9 21v-6h6v6"/>',
    "entradas": '<path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><path d="m10 17 5-5-5-5"/><path d="M15 12H3"/>',
    "descansos": '<path d="M17 8h1a4 4 0 1 1 0 8h-1"/><path d="M3 8h14v9a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4Z"/><path d="M6 2v2M10 2v2M14 2v2"/>',
    "tiempos": '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2 2"/><path d="M10 2h4"/><path d="M12 2v3"/>',
    "hoy": '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
    "personal": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "permisos": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
    "reportes": '<path d="M3 3v18h18"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>',
    "mas": '<circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/>',
    "jornada": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "planning": '<path d="M21 7.5V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h3.5"/><path d="M16 2v4M8 2v4M3 10h5"/><circle cx="16" cy="16" r="6"/><path d="M16 14v2.2l1.6 1"/>',
    "puntos": '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>',
    "comida": '<path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/><path d="M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3zm0 0v7"/>',
    "vacaciones": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
    "registros": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    "empleados": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "horarios": '<path d="M21 7.5V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h3.5"/><path d="M16 2v4M8 2v4M3 10h5"/><circle cx="16" cy="16" r="6"/><path d="M16 14v2.2l1.6 1"/>',
    "cambio": '<path d="M8 3 4 7l4 4"/><path d="M4 7h16"/><path d="m16 21 4-4-4-4"/><path d="M20 17H4"/>',
    "dias": '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/><path d="m14 14-4 4M10 14l4 4"/>',
    "asistencia": '<path d="M3 3v18h18"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>',
    "bano": '<circle cx="12" cy="12" r="10"/><path d="M10 15V9M14 15V9"/>',
    "incidencias": '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M12 12v3M12 18h.01"/>',
    "bonos": '<circle cx="12" cy="8" r="6"/><path d="M15.48 12.89 17 22l-5-3-5 3 1.52-9.11"/>',
    "gastos": '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2z"/><path d="M9 8h6"/><path d="M9 12h6"/><path d="M9 16h3"/>',
    "salidas": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    "comedor": '<path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/><path d="M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3zm0 0v7"/>',
    "rondin": '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 14 2 2 4-4"/>',
    "importar": '<path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M8 14s1.5 2 4 2 4-2 4-2M9 9h.01M15 9h.01"/>',
    "config": '<path d="M20 7h-9M14 17H5"/><circle cx="17" cy="17" r="3"/><circle cx="7" cy="7" r="3"/>',
    "respaldos": '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/>',
    "bitacora": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
    "documentos": '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/>',
    "cuenta": '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="10" r="3"/><path d="M7 20.66V19a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v1.66"/>',
}

COMEDOR = {"pedidos_dia", "menu_semanal", "pedidos_semana", "reporte_comedor"}
PUNTOS = {"puntos_equipo", "cierre_diario", "importar_puntos"}
GASTOS = {"gastos"}
ASISTENCIA = {"asistencia_mensual", "reporte_detalle", "historial_empleado"}
REPORTES = ASISTENCIA | {"reporte_tiempos", "reporte_bonos", "comedor_nomina", "reporte_incidencias", "pausas"}
EMPLEADOS = {"expediente", "empleados_historial", "empleados_historial_revisar", "empleado_nuevo", "empleado_editar", "empleado_dia", "plantilla_empleados", "empleados_cargar",
             "empleados_cargar_revisar", "empleados_cargar_resultado"}
HORARIOS = {"horarios_descanso", "horarios_catalogo", "horario_editar", "horarios_semanales", "planeacion_revisar", "planeacion_plantilla"}
PERSONAL = EMPLEADOS | HORARIOS | {"planeacion", "cambio_horario"}


def _item(txt, nombre, icono, activos=(), badge=0, sub=""):
    activos = set(activos) | {nombre}
    return {"txt": txt, "url": reverse(nombre), "icono": icono, "badge": badge, "sub": sub, "activos": activos}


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
        abajo = [
            _item("Dirección", "direccion", "direccion"),
            _item("Ventas", "puntos_equipo", "puntos", PUNTOS),
            _item("Personal", "empleados", "personal", PERSONAL),
            _item("Reportes", "asistencia_mensual", "reportes", REPORTES),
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
        abajo = [
            _item("Hoy", "tablero", "hoy"),
            _item("Reportes", "asistencia_mensual", "reportes", REPORTES),
            _item("Personal", "empleados", "personal", PERSONAL),
            _item("Permisos", "vacaciones_rh", "permisos", {"vacaciones_empleado", "dias_libres"}, badge=pendientes),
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

    for g in grupos:
        for i in g["items"]:
            i["on"] = u in i["activos"]
    en_abajo = False
    for i in abajo:
        i["on"] = u in i["activos"]
        en_abajo = en_abajo or i["on"]
    # «Más» siempre al final; queda marcado cuando la página no está en el menú inferior
    abajo.append({"txt": "Más", "url": reverse("mas"), "icono": "mas", "badge": 0, "on": not en_abajo})
    return {"grupos": grupos, "abajo": abajo, "iconos": ICONOS}
