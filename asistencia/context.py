from .models import Configuracion


def global_context(request):
    emp = None
    if request.user.is_authenticated:
        emp = getattr(request.user, "empleado", None)
    tema_css, logo_url, mensaje_login, mostrar_frase, estilo_iconos = "", None, "", True, "lineal"
    familia_iconos = "cruceros"
    temp = None
    try:
        cfg = Configuracion.get()
        empresa, dominio = cfg.nombre_empresa, cfg.dominio_correo
        from django.urls import reverse

        from .services.tema import css

        tema_css = css(cfg)
        if cfg.logo:
            logo_url = f"{reverse('logo_negocio')}?v={cfg.logo_version}"
        mensaje_login, mostrar_frase, estilo_iconos = cfg.mensaje_login, cfg.mostrar_frase, cfg.estilo_iconos
        familia_iconos = cfg.familia_iconos
        from .services.tema import paleta_actual, temporada

        temp = temporada(paleta_actual(cfg))
    except Exception:  # noqa: BLE001 (p. ej. antes de migrar)
        empresa, dominio = "", ""
    from django.conf import settings

    pendientes = 0
    if request.user.is_authenticated and request.user.is_staff:
        from .models import SolicitudVacaciones

        pendientes = SolicitudVacaciones.objects.filter(estado=SolicitudVacaciones.PENDIENTE).count()

    from django.utils import timezone

    sistema = {
        "nombre": settings.SISTEMA_NOMBRE, "marca": settings.SISTEMA_MARCA, "lema": settings.SISTEMA_LEMA, "descriptor": settings.SISTEMA_DESCRIPTOR,
        "nombre_largo": settings.SISTEMA_NOMBRE_LARGO, "version": settings.SISTEMA_VERSION, "moneda": settings.SISTEMA_MONEDA,
        "sitio": settings.SISTEMA_SITIO, "autor": settings.SISTEMA_AUTOR, "anio": timezone.localdate().year,
    }
    from .utils import es_contabilidad

    menu = None
    if request.user.is_authenticated and getattr(request, "resolver_match", None):
        from .navegacion import construir

        try:
            menu = construir(request, emp, es_contabilidad(request.user), pendientes)
            if familia_iconos != "cruceros":
                from .services.tema import iconos

                menu["iconos"] = iconos(familia_iconos)
        except Exception:  # noqa: BLE001 — el menú nunca debe tumbar una página
            menu = None

    from .frases import frase_del_dia

    validas = ("claro", "oscuro", "auto")
    apariencia = getattr(emp, "apariencia", None) or request.COOKIES.get("sigo_apariencia", "claro")
    if apariencia not in validas:
        apariencia = "claro"

    return {"empleado_actual": emp, "apariencia": apariencia, "nav_menu": menu, "frase": frase_del_dia() if mostrar_frase else None,
            "tema_css": tema_css, "logo_url": logo_url, "mensaje_login": mensaje_login, "estilo_iconos": estilo_iconos, "temporada": temp, "sistema": sistema, "es_contabilidad": es_contabilidad(request.user), "nombre_empresa": empresa, "TIME_ZONE": settings.TIME_ZONE,
            "vacaciones_pendientes": pendientes,
            "dominio_correo": dominio}
