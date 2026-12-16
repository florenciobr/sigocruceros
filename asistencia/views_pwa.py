"""SIGO como app instalable (PWA): manifiesto, service worker y página sin conexión.

El service worker NO guarda páginas ni datos del sistema en el celular (son datos personales):
solo la página «Sin conexión», para mostrarla cuando no hay internet.
"""

import json

from django.conf import settings
from django.http import HttpResponse
from django.templatetags.static import static
from django.views.decorators.cache import cache_control

VERSION_SW = "sigo-v3"


@cache_control(max_age=3600, public=True)
def manifiesto(request):
    datos = {
        "name": settings.SISTEMA_MARCA,
        "short_name": settings.SISTEMA_NOMBRE,
        "description": settings.SISTEMA_NOMBRE_LARGO,
        "id": "/",
        "start_url": "/?app=1",
        "scope": "/",
        "display": "standalone",
        "background_color": "#FFFFFF",
        "theme_color": "#FFFFFF",
        "lang": "es-MX",
        "icons": [
            {"src": static("asistencia/pwa/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": static("asistencia/pwa/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": static("asistencia/pwa/maskable-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "maskable"},
            {"src": static("asistencia/pwa/maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Hoy", "url": "/rh/"},
            {"name": "Mi jornada", "url": "/mi-jornada/"},
            {"name": "Vacaciones", "url": "/rh/vacaciones/"},
        ],
    }
    return HttpResponse(json.dumps(datos, ensure_ascii=False), content_type="application/manifest+json")


SW = """
const CACHE = '%(v)s';
const OFFLINE = '/sin-conexion/';
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.add(new Request(OFFLINE, {cache: 'reload'}))));
  self.skipWaiting();
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  if (e.request.mode === 'navigate') {
    e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
  }
});
"""


@cache_control(no_cache=True)
def service_worker(request):
    r = HttpResponse(SW % {"v": VERSION_SW}, content_type="application/javascript")
    r["Service-Worker-Allowed"] = "/"
    return r


def sin_conexion(request):
    html = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sin conexión · SIGO</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#F4F5FA;font-family:system-ui,sans-serif;color:#1C1B3A}
.c{background:#fff;border:1px solid #DDE1EC;border-radius:14px;padding:28px 26px;max-width:340px;text-align:center;margin:16px}
h1{font-size:22px;margin:0 0 8px;color:#1F1D47;letter-spacing:.06em}p{color:#555A77;margin:0 0 18px;line-height:1.45}
button{background:#1A4A91;color:#fff;border:0;border-radius:8px;padding:12px 22px;font-size:15px;font-weight:600}</style></head>
<body><div class="c"><h1>SIGO</h1><p>No hay conexión a internet. Revisa tu red y vuelve a intentarlo.</p>
<button onclick="location.reload()">Reintentar</button></div></body></html>"""
    return HttpResponse(html)


def instalar(request):
    """Página pública para compartir: instala SIGO como aplicación en Android (y explica cómo en iPhone)."""
    from django.shortcuts import render

    return render(request, "asistencia/instalar.html")


def error_csrf(request, reason=""):
    """Página amable para el 403 de CSRF (token viejo): no se guardó nada; volver y recargar."""
    from django.shortcuts import render
    from django.utils.http import url_has_allowed_host_and_scheme

    volver = request.META.get("HTTP_REFERER") or "/"
    if not url_has_allowed_host_and_scheme(volver, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        volver = "/"
    return render(request, "asistencia/error_csrf.html", {"volver": volver}, status=403)
