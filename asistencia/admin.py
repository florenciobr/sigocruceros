from django.contrib import admin

from .models import AsignacionSemanal, CodigoVerificacion, Configuracion, DiaLibre, Empleado, Horario, Importacion, Marcaje


@admin.register(Empleado)
class EmpleadoAdmin(admin.ModelAdmin):
    list_display = ["numero", "nombre", "email", "tipo_horario", "grupo_rotacion", "activo"]
    list_filter = ["activo", "tipo_horario"]
    search_fields = ["numero", "nombre", "email"]


@admin.register(Marcaje)
class MarcajeAdmin(admin.ModelAdmin):
    list_display = ["empleado", "fecha_hora", "tipo", "origen", "anulado", "ip"]
    list_filter = ["origen", "tipo", "anulado"]
    search_fields = ["empleado__nombre", "empleado__numero"]
    date_hierarchy = "fecha_hora"


@admin.register(CodigoVerificacion)
class CodigoAdmin(admin.ModelAdmin):
    list_display = ["empleado", "accion", "solicitado_en", "usado", "invalidado", "intentos", "ip"]
    readonly_fields = ["codigo_hash"]


admin.site.register([Horario, Configuracion, AsignacionSemanal, DiaLibre, Importacion])
admin.site.site_header = "Asistencia · administración técnica"
