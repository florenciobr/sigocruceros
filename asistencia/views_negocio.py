"""Mi negocio: datos de la empresa, logo y colores, inicio de sesión, administradores, privacidad y sistema."""

import hashlib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .forms import EntradaForm, NegocioForm
from .models import Configuracion, Empleado
from .services import tema
from .utils import solo_rh


@solo_rh
def negocio(request):
    emp = getattr(request.user, "empleado", None)
    if emp and emp.vista_direccion:
        # Mi negocio es solo del administrador del sistema, no de Dirección
        messages.info(request, "Mi negocio solo lo maneja el administrador del sistema.")
        return redirect("direccion")
    cfg = Configuracion.get()
    seccion = request.POST.get("seccion") if request.method == "POST" else None
    form_datos = NegocioForm(request.POST if seccion == "datos" else None, instance=cfg, prefix="d")
    form_entrada = EntradaForm(request.POST if seccion == "entrada" else None, instance=cfg, prefix="e")

    if seccion == "datos" and form_datos.is_valid():
        form_datos.save()
        messages.success(request, "Datos del negocio guardados.")
        return redirect("negocio")
    if seccion == "entrada" and form_entrada.is_valid():
        form_entrada.save()
        messages.success(request, "Inicio de sesión actualizado.")
        return redirect(f"{_url_negocio()}#entrada")
    if seccion == "imagen":
        try:
            _guardar_imagen(request, cfg)
        except ValueError as e:
            messages.error(request, str(e))
        else:
            messages.success(request, "Logo, colores e íconos guardados. Así los ve todo el personal.")
        return redirect(f"{_url_negocio()}#imagen")

    admins = (get_user_model().objects.filter(is_staff=True, is_active=True).select_related("empleado")
              .order_by("first_name", "username"))
    from .utils import GRUPO_CONTABILIDAD

    contadores = get_user_model().objects.filter(is_active=True, groups__name=GRUPO_CONTABILIDAD).order_by("first_name")
    ips = [l.strip() for l in (cfg.ips_permitidas or "").splitlines() if l.strip()]
    from .models import AceptacionDocumento

    total = Empleado.objects.filter(activo=True, checa_asistencia=True).count()
    aceptaron = (AceptacionDocumento.objects.filter(version=cfg.documentos_version, usuario__empleado__activo=True)
                 .values("usuario").distinct().count())
    return render(request, "asistencia/rh/negocio.html", {
        "cfg": cfg, "form_datos": form_datos, "form_entrada": form_entrada,
        "paletas": [{**p, "temporada": tema.temporada(p["clave"])} for p in tema.PALETAS], "paleta_actual": tema.paleta_actual(cfg), "estilos_iconos": tema.ESTILOS_ICONOS,
        "iconos_muestra": [tema.iconos(cfg.familia_iconos)[k] for k in ("hoy", "personal", "reportes")],
        "familias_iconos": [{**f, "muestra": [tema.iconos(f["clave"])[k] for k in ("hoy", "personal", "reportes", "bonos")]}
                            for f in tema.FAMILIAS_ICONOS],
        "admins": admins, "contadores": contadores,
        "direccion": Empleado.objects.filter(vista_direccion=True, activo=True),
        "celular": Empleado.objects.filter(marca_celular=True, activo=True),
        "remotos": Empleado.objects.filter(marca_jornada_pc=True, activo=True),
        "ips": ips, "aceptaron": aceptaron, "total_aviso": total,
        "faltan_datos": [f.label for f in form_datos if f.name in ("razon_social", "rfc_empresa", "registro_patronal",
                                                                    "domicilio_centro", "representante_legal")
                         and not getattr(cfg, f.name)],
        "dominio": request.get_host(), "version": settings.SISTEMA_VERSION,
    })


def _url_negocio():
    from django.urls import reverse

    return reverse("negocio")


def _guardar_imagen(request, cfg):
    campos = []
    clave = request.POST.get("paleta", "")
    pal = next((p for p in tema.PALETAS if p["clave"] == clave), None)
    if pal:
        principal, acento, fondo, texto = pal["principal"], pal["acento"], pal["fondo"], pal["texto"]
    else:
        principal = tema.validar_color(request.POST.get("color_principal"), "color principal")
        acento = tema.validar_color(request.POST.get("color_acento"), "color de acento", oscuro=False)
        fondo = tema.validar_color(request.POST.get("color_fondo") or "#F4F5FA", "color de fondo", oscuro=False)
        texto = tema.validar_color(request.POST.get("color_texto") or "#1C1B3A", "color del texto")
        if tema.luminancia(fondo) < 0.75:
            raise ValueError("El color de fondo debe ser muy claro (casi blanco) para que todo se lea bien.")
        if tema.contraste(fondo, texto) < 7:
            raise ValueError("El texto no se leería bien sobre ese fondo. Elige un texto más oscuro.")
    cfg.color_principal, cfg.color_acento, cfg.color_fondo, cfg.color_texto = principal, acento, fondo, texto
    campos += ["color_principal", "color_acento", "color_fondo", "color_texto"]
    familia = request.POST.get("familia_iconos")
    if familia in {f["clave"] for f in tema.FAMILIAS_ICONOS}:
        cfg.familia_iconos = familia
        campos.append("familia_iconos")
    estilo = request.POST.get("estilo_iconos")
    if estilo in {e["clave"] for e in tema.ESTILOS_ICONOS}:
        cfg.estilo_iconos = estilo
        campos.append("estilo_iconos")
    if request.POST.get("quitar_logo"):
        cfg.logo = None
        cfg.logo_version += 1
        campos += ["logo", "logo_version"]
    elif request.FILES.get("logo"):
        cfg.logo = tema.preparar_logo(request.FILES["logo"])
        cfg.logo_version += 1
        campos += ["logo", "logo_version"]
    cfg.save(update_fields=campos)


def logo_negocio(request):
    """Logotipo subido en Mi negocio (público: se usa en la pantalla de entrada)."""
    cfg = Configuracion.get()
    if not cfg.logo:
        raise Http404
    datos = bytes(cfg.logo)
    etag = '"' + hashlib.sha256(datos).hexdigest()[:16] + '"'
    if request.headers.get("If-None-Match") == etag:
        return HttpResponse(status=304)
    r = HttpResponse(datos, content_type="image/png")
    r["ETag"] = etag
    r["Cache-Control"] = "public, max-age=86400"
    return r
