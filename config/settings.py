"""Configuración del sistema de asistencia. Todo lo sensible viene de variables de entorno."""

import os
from pathlib import Path
from urllib.parse import unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    """Variable de entorno; vacía cuenta como no definida (docker compose pasa "" si no se configuró)."""
    v = os.environ.get(name)
    return default if v is None or v.strip() == "" else v


def env_bool(name, default=False):
    v = os.environ.get(name)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "si", "sí", "on")


def env_list(name, default=""):
    return [x.strip() for x in env(name, default).split(",") if x.strip()]


SECRET_KEY = env("SECRET_KEY", "dev-insecure-cambia-esto")
DEBUG = env_bool("DEBUG", False)
DOMINIO = env("DOMINIO", "cruceros.sigolaboral.com")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "*" if DEBUG else f"{DOMINIO},localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "" if DEBUG else f"https://{DOMINIO}")

# Si el sistema está detrás de un proxy (Traefik en Dokploy), confiar en X-Forwarded-For/Proto
TRUST_PROXY = env_bool("TRUST_PROXY", True)
PROXY_SALTOS = int(env("PROXY_SALTOS", "1"))  # proxies de confianza delante de la app (Traefik = 1)
if TRUST_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# En producción (DEBUG apagado) las protecciones van encendidas aunque falte la variable
SESSION_COOKIE_SECURE = env_bool("COOKIES_SEGURAS", not DEBUG)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 horas
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24  # el enlace de «contraseña nueva» vence en 24 h
CSRF_FAILURE_VIEW = "asistencia.views_pwa.error_csrf"  # 403 amable: «la página estaba desactualizada»
# Administradores, RH, Contabilidad, Dirección y supervisoras: se cierra tras estos minutos sin actividad
SESION_INACTIVA_MIN = int(env("SESION_INACTIVA_MIN", "30"))
LOGIN_URL_PATH = "/entrar/"
SECURE_HSTS_SECONDS = int(env("HSTS_SEGUNDOS", "0" if DEBUG else "31536000"))  # 1 año
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
# Content-Security-Policy: solo recursos del propio sitio
CSP = env("CSP", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                 "script-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'")

# Llave(s) de cifrado de RFC, CURP, NSS y CLABE (ver asistencia/cifrado.py)
CIFRADO_LLAVE = env("CIFRADO_LLAVE", "")

RESPALDOS_DIR = env("RESPALDOS_DIR", "/respaldos")

# Bloqueo por intentos fallidos de inicio de sesión
LOGIN_MAX_INTENTOS = int(env("LOGIN_MAX_INTENTOS", "5"))
LOGIN_BLOQUEO_MIN = int(env("LOGIN_BLOQUEO_MIN", "15"))
# Ruta del panel técnico de Django (solo superusuarios)
ADMIN_URL = env("ADMIN_URL", "panel-tecnico/").strip("/") + "/"

# Caché compartida entre los workers (contadores de intentos): tabla en la base de datos
CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "sici_cache"}}

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "asistencia",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.gzip.GZipMiddleware",  # páginas y reportes: ~6 veces menos datos
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "asistencia.middleware.EncabezadosSeguridad",
    "asistencia.middleware.UsuarioActual",
    "asistencia.middleware.SesionInactiva",
    "asistencia.middleware.AceptacionDocumentos",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "asistencia.context.global_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


def _database_from_url(url):
    if not url:
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
    p = urlparse(url)
    if p.scheme.startswith("postgres"):
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": p.path.lstrip("/"),
            "USER": unquote(p.username or ""),
            "PASSWORD": unquote(p.password or ""),
            "HOST": p.hostname or "",
            "PORT": str(p.port or 5432),
            "CONN_MAX_AGE": 60,
        }
    if p.scheme == "sqlite":
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": p.path}
    raise ValueError(f"DATABASE_URL no soportada: {url}")


DATABASES = {"default": _database_from_url(env("DATABASE_URL"))}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
]

LANGUAGE_CODE = "es-mx"
TIME_ZONE = env("TZ_EMPRESA", "America/Cancun")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
if DEBUG:
    STORAGES["staticfiles"] = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "inicio"
LOGOUT_REDIRECT_URL = "login"

DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024

# --- Correo (para los códigos de verificación) ---
# Opción 1 (recomendada con Microsoft 365): Microsoft Graph con OAuth
MS_TENANT_ID = env("MS_TENANT_ID", "")
MS_CLIENT_ID = env("MS_CLIENT_ID", "")
MS_CLIENT_SECRET = env("MS_CLIENT_SECRET", "")
MS_REMITENTE = env("MS_REMITENTE", "")
# Opción 2: SMTP tradicional
if MS_TENANT_ID and MS_CLIENT_ID and MS_CLIENT_SECRET:
    EMAIL_BACKEND = "asistencia.correo_graph.GraphEmailBackend"
elif env("EMAIL_HOST"):
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = env("EMAIL_HOST")
    EMAIL_PORT = int(env("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
    EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
    EMAIL_TIMEOUT = int(env("EMAIL_TIMEOUT", "15"))
else:
    # Sin SMTP configurado los correos se imprimen en el log del contenedor (solo para pruebas)
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "SIGO Laboral <no-responder@sigolaboral.com>")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
}


# Identidad del sistema (pie de página)
# Marca del producto (igual para todos los clientes). Los datos de cada empresa viven en Ajustes → Mi negocio.
SISTEMA_NOMBRE = "SIGO"
SISTEMA_MARCA = "SIGO Laboral"
SISTEMA_DESCRIPTOR = "Gestión de personal y jornada"
SISTEMA_NOMBRE_LARGO = f"{SISTEMA_MARCA} · {SISTEMA_DESCRIPTOR}"
SISTEMA_LEMA = "Gestión que fortalece tu empresa"
SISTEMA_VERSION = "1.11.1"
SISTEMA_MONEDA = "MXN"
SISTEMA_SITIO = "sigolaboral.com"
SISTEMA_AUTOR = "iconectando"
SISTEMA_TITULAR = "Florencio Balderas Rosas"  # titular de los derechos de autor del software
