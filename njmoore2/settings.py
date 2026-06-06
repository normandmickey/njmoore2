import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "false").lower() == "true"
ALLOWED_HOSTS = [host.strip() for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",") if host.strip()]
CSRF_TRUSTED_ORIGINS = [origin.strip() for origin in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if origin.strip()]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True

INSTALLED_APPS = [
    "jazzmin",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "web",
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

ROOT_URLCONF = "njmoore2.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "web.context_processors.app_labels",
            ],
        },
    },
]

WSGI_APPLICATION = "njmoore2.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "njmoore2"),
        "USER": os.environ.get("POSTGRES_USER", "postgres"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/New_York"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = Path(os.environ.get("DJANGO_STATIC_ROOT", BASE_DIR / "staticfiles"))
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("DJANGO_MEDIA_ROOT", BASE_DIR.parent / "runtime" / "preview" / "uploads"))
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LIST_MANAGER_API_KEY = os.environ.get("LIST_MANAGER_API_KEY", "")
AGENTMAIL_API_KEY = os.environ.get("AGENTMAIL_API_KEY", "")
AGENTMAIL_API_BASE = os.environ.get("AGENTMAIL_API_BASE", "https://api.agentmail.to/v0")
AGENTMAIL_INBOX_ID = os.environ.get("AGENTMAIL_INBOX_ID", "")
AGENTMAIL_DEFAULT_FROM_NAME = os.environ.get("AGENTMAIL_DEFAULT_FROM_NAME", "njmoore2")

JAZZMIN_SETTINGS = {
    "site_title": "njmoore2 admin",
    "site_header": "njmoore2",
    "site_brand": "njmoore2",
    "welcome_sign": "Welcome to njmoore2",
    "copyright": "SaaSClaw",
    "show_sidebar": True,
    "navigation_expanded": True,
}

CHAT_WIDGET_ENABLED = os.environ.get("CHAT_WIDGET_ENABLED", "false").lower() == "true"
CHAT_WIDGET_GATEWAY_URL = os.environ.get("CHAT_WIDGET_GATEWAY_URL", "")
CHAT_WIDGET_GATEWAY_TOKEN = os.environ.get("CHAT_WIDGET_GATEWAY_TOKEN", "")
CHAT_WIDGET_TITLE = os.environ.get("CHAT_WIDGET_TITLE", "AI Copilot")
CHAT_WIDGET_WELCOME_MESSAGE = os.environ.get("CHAT_WIDGET_WELCOME_MESSAGE", "Hi — ask me anything about njmoore2.")
CHAT_WIDGET_SYSTEM_PROMPT = os.environ.get("CHAT_WIDGET_SYSTEM_PROMPT", "You are the njmoore2 assistant. Be concise and helpful.")
CHAT_WIDGET_BUTTON_LABEL = os.environ.get("CHAT_WIDGET_BUTTON_LABEL", "AI Copilot")
APP_AI_PROVIDER = os.environ.get("APP_AI_PROVIDER", "openai")
APP_AI_MODEL = os.environ.get("APP_AI_MODEL", "")
APP_AI_GATEWAY_URL = os.environ.get("APP_AI_GATEWAY_URL", "")
APP_AI_GATEWAY_TOKEN = os.environ.get("APP_AI_GATEWAY_TOKEN", "")
APP_AI_SYSTEM_PROMPT = os.environ.get("APP_AI_SYSTEM_PROMPT", "")
