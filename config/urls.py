from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.http import HttpResponse
from django.urls import path
from django.views.generic import RedirectView

from asistencia import views_descansos, views_direccion, views_expediente, views_negocio, views_pwa

# Panel técnico de Django: solo superusuarios (Dirección) y entrando por /entrar/ (con bloqueo de intentos)
admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser


def salud(request):
    """Para el monitor externo: la app responde y la base de datos también."""
    from django.db import connection

    with connection.cursor() as c:
        c.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


from asistencia import views_portal as p
from asistencia import views_rondin as rondin
from asistencia.forms import LoginForm
from asistencia import views_reportes as r
from asistencia import views_rh as rh
from asistencia import views_vacaciones as v
from asistencia import views_comedor as c
from asistencia import views_buscar as buscar
from asistencia import views_fotos as fotos
from asistencia import views_gastos as gastos
from asistencia import views_mensual as mens
from asistencia import views_planeacion as pl
from asistencia import views_puntos as pts

urlpatterns = [
    path("entrar/", auth_views.LoginView.as_view(template_name="asistencia/login.html", authentication_form=LoginForm, redirect_authenticated_user=True), name="login"),
    path("salir/", auth_views.LogoutView.as_view(), name="logout"),
    path("contrasena/", p.cambiar_contrasena, name="password_change"),
    path("contrasena/nueva/", p.contrasena_nueva, name="contrasena_nueva"),
    path("contrasena/nueva/<str:uidb64>/<str:token>/", p.contrasena_confirmar, name="contrasena_confirmar"),
    path("", p.inicio, name="inicio"),
    path("mas/", p.mas, name="mas"),
    path("seccion/<slug:clave>/", p.seccion, name="seccion"),
    path("cuenta/", p.cuenta, name="cuenta"),
    # Empleado
    path("mi-jornada/", p.mi_jornada, name="mi_jornada"),
    path("mi-jornada/marcar/", p.marcar, name="marcar"),
    path("mi-jornada/confirmar/<int:pk>/", p.confirmar, name="confirmar"),
    path("mi-jornada/confirmar/<int:pk>/reenviar/", p.reenviar, name="reenviar"),
    path("mi-jornada/confirmar/<int:pk>/cancelar/", p.cancelar_codigo, name="cancelar_codigo"),
    path("mi-horario/", p.mi_horario, name="mi_horario"),
    path("mis-registros/", p.mis_registros, name="mis_registros"),
    path("mis-bonos/", p.mis_bonos, name="mis_bonos"),
    path("mis-vacaciones/", v.mis_vacaciones, name="mis_vacaciones"),
    path("mis-vacaciones/<int:pk>/cancelar/", v.cancelar_mi_solicitud, name="cancelar_mi_solicitud"),
    path("mis-vacaciones/contar/", v.contar_dias, name="contar_dias"),
    path("comida/", c.mi_comida, name="mi_comida"),
    path("comida/pedir/", c.pedir_comida, name="pedir_comida"),
    path("comida/<int:pk>/cancelar/", c.cancelar_mi_comida, name="cancelar_mi_comida"),
    path("rh/comedor/", c.pedidos_dia, name="pedidos_dia"),
    path("rh/comedor/menu/", c.menu_semanal, name="menu_semanal"),
    path("rh/comedor/rondin/", rondin.rondin_semana, name="rondin_semana"),
    path("comida/rondin/<int:pk>/", rondin.rondin_hecho, name="rondin_hecho"),
    path("rh/comedor/descuentos/", c.comedor_nomina, name="comedor_nomina"),
    path("rh/comedor/reporte/", c.reporte_comedor, name="reporte_comedor"),
    path("rh/comedor/semana/", c.pedidos_semana, name="pedidos_semana"),
    path("rh/comedor/semana/excel/", c.comidas_semana_excel, name="comidas_semana_excel"),
    path("rh/comedor/semana/<int:pk>/cancelar/", c.cancelar_comida_semana, name="cancelar_comida_semana"),
    path("rh/comedor/<int:pk>/editar/", c.editar_comida_rh, name="editar_comida_rh"),
    path("rh/comedor/<int:pk>/cancelar/", c.cancelar_comida_rh, name="cancelar_comida_rh"),
    path("buscar/", buscar.buscar, name="buscar"),
    path("foto/<int:pk>/", fotos.foto_empleado, name="foto_empleado"),
    path("mi-foto/", fotos.mi_foto, name="mi_foto"),
    path("rh/empleados/<int:pk>/foto/", fotos.empleado_foto, name="empleado_foto"),
    path("rh/gastos/", gastos.gastos, name="gastos"),
    path("rh/gastos/guardar/", gastos.gasto_guardar, name="gasto_guardar"),
    path("rh/gastos/<int:pk>/borrar/", gastos.gasto_borrar, name="gasto_borrar"),
    path("rh/gastos/<int:pk>/comprobante/", gastos.gasto_comprobante, name="gasto_comprobante"),
    path("rh/gastos/periodo/", gastos.periodo_guardar, name="periodo_guardar"),
    path("rh/gastos/informe/", gastos.gastos_informe, name="gastos_informe"),
    path("rh/vacaciones/", v.vacaciones_rh, name="vacaciones_rh"),
    path("rh/vacaciones/<int:pk>/resolver/", v.resolver_solicitud, name="resolver_solicitud"),
    path("rh/vacaciones/resolver/", v.resolver_varias, name="resolver_varias"),
    path("rh/vacaciones/<int:pk>/cancelar/", v.cancelar_solicitud_rh, name="cancelar_solicitud_rh"),
    path("rh/vacaciones/empleado/<int:pk>/", v.vacaciones_empleado, name="vacaciones_empleado"),
    # RH
    path("rh/", rh.tablero, name="tablero"),
    path("rh/cambio-horario/", rh.cambio_horario, name="cambio_horario"),
    path("rh/bitacora/", rh.bitacora, name="bitacora"),
    path("rh/respaldos/", rh.respaldos, name="respaldos"),
    path("rh/respaldos/restaurar/", rh.restaurar_respaldo, name="restaurar_respaldo"),
    path("restaurar/<str:token>/", rh.restaurar_avance, name="restaurar_avance"),
    path("rh/aceptaciones/", rh.aceptaciones, name="aceptaciones"),
    path("aceptar/", p.aceptar_documentos, name="aceptar_documentos"),
    path("rh/empleados/", rh.empleados, name="empleados"),
    path("rh/empleados/nuevo/", rh.empleado_nuevo, name="empleado_nuevo"),
    path("rh/conexiones/", rh.conexiones, name="conexiones"),
    path("rh/empleados/accesos/", rh.empleados_accesos, name="empleados_accesos"),
    path("rh/empleados/plantilla.xlsx", rh.plantilla_empleados, name="plantilla_empleados"),
    path("rh/empleados/cargar/", rh.empleados_cargar, name="empleados_cargar"),
    path("rh/empleados/historial/", rh.empleados_historial, name="empleados_historial"),
    path("rh/empleados/historial/<int:pk>/", rh.empleados_historial_revisar, name="empleados_historial_revisar"),
    path("rh/empleados/cargar/<int:pk>/", rh.empleados_cargar_revisar, name="empleados_cargar_revisar"),
    path("rh/empleados/cargar/resultado/", rh.empleados_cargar_resultado, name="empleados_cargar_resultado"),
    path("rh/empleados/<int:pk>/", rh.empleado_editar, name="empleado_editar"),
    path("rh/empleados/<int:pk>/baja/", rh.empleado_baja, name="empleado_baja"),
    path("rh/empleados/<int:pk>/reactivar/", rh.empleado_reactivar, name="empleado_reactivar"),
    path("rh/empleados/<int:pk>/password/", rh.empleado_password, name="empleado_password"),
    path("rh/empleados/<int:pk>/dia/<str:fecha>/", rh.empleado_dia, name="empleado_dia"),
    path("rh/marcajes/<int:pk>/anular/", rh.marcaje_anular, name="marcaje_anular"),
    path("rh/horarios/", rh.horarios_semanales, name="horarios_semanales"),
    path("rh/horarios/catalogo/", rh.horarios_catalogo, name="horarios_catalogo"),
    path("rh/planeacion/", pl.planeacion, name="planeacion"),
    path("mis-puntos/", pts.mis_puntos, name="mis_puntos"),
    path("planning/", pl.planning, name="planning"),
    path("puntos/", pts.puntos_equipo, name="puntos_equipo"),
    path("puntos/cierre/", pts.cierre_diario, name="cierre_diario"),
    path("puntos/importar/", pts.importar_puntos, name="importar_puntos"),
    path("puntos/plantilla.xlsx", pts.plantilla_puntos, name="plantilla_puntos"),
    path("rh/planeacion/revisar/<int:pk>/", pl.planeacion_revisar, name="planeacion_revisar"),
    path("rh/planeacion/plantilla/", pl.planeacion_plantilla, name="planeacion_plantilla"),
    path("rh/planeacion/generar/", pl.planeacion_generar, name="planeacion_generar"),
    path("rh/horarios/catalogo/<int:pk>/", rh.horarios_catalogo, name="horario_editar"),
    path("rh/dias-libres/", rh.dias_libres, name="dias_libres"),
    path("rh/dias-libres/<int:pk>/borrar/", rh.dia_libre_borrar, name="dia_libre_borrar"),
    path("rh/importar/", rh.importar, name="importar"),
    path("rh/importar/<int:pk>/", rh.importar_revisar, name="importar_revisar"),
    path("rh/importar/<int:pk>/resultado/", rh.importar_resultado, name="importar_resultado"),
    path("rh/configuracion/", rh.configuracion, name="configuracion"),
    path("rh/configuracion/correo-prueba/", rh.correo_prueba, name="correo_prueba"),
    path("rh/asistencia/", mens.asistencia_mensual, name="asistencia_mensual"),
    path("rh/reportes/", r.reporte_detalle, name="reporte_detalle"),
    path("rh/reportes/bonos/", r.reporte_bonos, name="reporte_bonos"),
    path("rh/reportes/retardos/", r.reporte_retardos, name="reporte_retardos"),
    path("rh/reportes/incidencias/", r.reporte_incidencias, name="reporte_incidencias"),
    path("pausas/", views_descansos.pausas, name="pausas"),
    path("rh/horarios-descanso/", views_descansos.horarios_descanso, name="horarios_descanso"),
    path("rh/reportes/tiempos/", r.reporte_tiempos, name="reporte_tiempos"),
    path("rh/historial/", r.historial_empleado, name="historial_empleado"),
    path("rh/configuracion/depurar/", rh.depurar_registros, name="depurar_registros"),
    path("rh/configuracion/admin/<int:pk>/acceso/", rh.admin_enviar_acceso, name="admin_enviar_acceso"),
    path(f"{settings.ADMIN_URL}login/", RedirectView.as_view(url=f"/entrar/?next=/{settings.ADMIN_URL}", query_string=False)),
    path(settings.ADMIN_URL, admin.site.urls),
    path("salud/", salud, name="salud"),
    path("manifest.webmanifest", views_pwa.manifiesto, name="manifiesto"),
    path("sw.js", views_pwa.service_worker, name="service_worker"),
    path("sin-conexion/", views_pwa.sin_conexion, name="sin_conexion"),
    path("instalar/", views_pwa.instalar, name="instalar"),
    path("direccion/", views_direccion.direccion, name="direccion"),
    path("rh/empleados/<int:pk>/expediente/", views_expediente.expediente, name="expediente"),
    path("rh/expediente/documento/<int:pk>/", views_expediente.documento_ver, name="documento_ver"),
    path("rh/expediente/documento/<int:pk>/quitar/", views_expediente.documento_borrar, name="documento_borrar"),
    path("rh/negocio/", views_negocio.negocio, name="negocio"),
    path("negocio/logo.png", views_negocio.logo_negocio, name="logo_negocio"),
    path("direccion/correo-prueba/", views_direccion.direccion_correo_prueba, name="direccion_correo_prueba"),
]
