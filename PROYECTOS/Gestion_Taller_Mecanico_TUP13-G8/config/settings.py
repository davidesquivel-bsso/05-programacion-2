import os
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:  # python-dotenv es opcional
    pass

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "clave-solo-para-desarrollo-no-usar-en-produccion")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
SITE_URL = os.environ.get("SITE_URL", "http://localhost:8000").rstrip("/")
CSRF_TRUSTED_ORIGINS = [SITE_URL] if SITE_URL.startswith("https://") else []

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "taller.apps.TallerConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "taller.context.negocio",
    ]},
}]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "es"
TIME_ZONE = os.environ.get("TIME_ZONE", "America/Argentina/Buenos_Aires")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"  # fotos de los productos de la tienda
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

SESSION_COOKIE_HTTPONLY = True
if not DEBUG:
    SECURE_SSL_REDIRECT = os.environ.get("DJANGO_SSL_REDIRECT", "1") == "1"
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --- Datos del taller ---
TALLER_NOMBRE = os.environ.get("TALLER_NOMBRE", "Taller Mecánico")
TALLER_TELEFONO = os.environ.get("TALLER_TELEFONO", "")
TALLER_DIRECCION = os.environ.get("TALLER_DIRECCION", "")
TALLER_HORARIOS = os.environ.get("TALLER_HORARIOS", "Lunes a viernes de 8 a 18 h, sábados de 8 a 13 h")
TALLER_EMAIL = os.environ.get("TALLER_EMAIL", "")
TALLER_WHATSAPP = "".join(c for c in os.environ.get("TALLER_WHATSAPP", "") if c.isdigit())  # para el botón del sitio
TALLER_MAPA_URL = os.environ.get("TALLER_MAPA_URL", "")  # URL de "insertar mapa" de Google Maps (opcional)

# --- Turnos ---
MAX_TURNOS_DIA = int(os.environ.get("MAX_TURNOS_DIA", "6"))
DIAS_ATENCION = (0, 1, 2, 3, 4, 5)  # 0 = lunes ... 6 = domingo
HORA_APERTURA = 8
HORA_CIERRE = 18

# --- Google Calendar (turnos) ---
# Cuenta de servicio de Google. Si GOOGLE_CALENDAR_ID o las credenciales quedan vacíos, la sincronización está apagada.
GOOGLE_CALENDAR_ID = os.environ.get("GOOGLE_CALENDAR_ID", "")
GOOGLE_CREDENCIALES_ARCHIVO = os.environ.get("GOOGLE_CREDENCIALES_ARCHIVO", "")  # ruta al JSON (relativa al proyecto o absoluta)
GOOGLE_CREDENCIALES_JSON = os.environ.get("GOOGLE_CREDENCIALES_JSON", "")  # alternativa: el contenido del JSON (para hostings sin archivos)
DURACION_TURNO_MIN = int(os.environ.get("DURACION_TURNO_MIN", "60"))

# --- Tienda ---
TIENDA_ACTIVA = os.environ.get("TIENDA_ACTIVA", "1") == "1"
TIENDA_COSTO_ENVIO = Decimal(os.environ.get("TIENDA_COSTO_ENVIO", "0") or "0")
# Datos para pagar por transferencia; separá las líneas con " | ", por ejemplo: Titular: Juan Pérez | CBU: 000... | Alias: taller.pagos
TIENDA_DATOS_TRANSFERENCIA = os.environ.get("TIENDA_DATOS_TRANSFERENCIA", "").replace(" | ", "\n")
TIENDA_DIAS_RESERVA = int(os.environ.get("TIENDA_DIAS_RESERVA", "3"))  # pedidos sin pagar más viejos se pueden vencer

# --- WhatsApp Cloud API ---
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_ID = os.environ.get("WHATSAPP_PHONE_ID", "")
WHATSAPP_VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")
WHATSAPP_API_VERSION = os.environ.get("WHATSAPP_API_VERSION", "v21.0")
