"""Settings for the Penn Medicine agent-orchestration demo (local demo host, not production)."""

import os
import secrets
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> None:
    """Load KEY=VALUE lines from the local, git-ignored credentials file without overriding real env."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_env_file(BASE_DIR / "env.txt")
_load_env_file(BASE_DIR / ".env")

TESTING = "pytest" in sys.modules or os.environ.get("DEMO_TESTING") == "1"


def _signing_key() -> str:
    """Workers run as separate processes, so the token signing key lives in a local file."""
    if os.environ.get("DEMO_SIGNING_KEY"):
        return os.environ["DEMO_SIGNING_KEY"]
    path = BASE_DIR / ".signing_key"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(48))
        path.chmod(0o600)
    return path.read_text().strip()


SECRET_KEY = _signing_key()
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")


def proxy_settings(env) -> dict:
    """Settings for running behind a TLS-terminating proxy (the hosted demo). Nothing changes on a laptop."""
    found = {"CSRF_TRUSTED_ORIGINS": [o.strip() for o in env.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]}
    if env.get("DJANGO_BEHIND_PROXY") == "1":
        found["SECURE_PROXY_SSL_HEADER"] = ("HTTP_X_FORWARDED_PROTO", "https")
    return found


globals().update(proxy_settings(os.environ))

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "demo",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.messages.context_processors.messages",
                "demo.views.nav_context",
            ]
        },
    }
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("DEMO_DB") or BASE_DIR / "db.sqlite3",  # DEMO_DB: a scratch copy for rehearsal
        # Several worker processes write concurrently: WAL + immediate transactions + a long busy timeout.
        "OPTIONS": {
            "timeout": 30,
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
        },
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "America/New_York"
STATIC_URL = "static/"
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
MESSAGE_STORAGE = "django.contrib.messages.storage.cookie.CookieStorage"

# --- demo knobs -----------------------------------------------------------------
ENDPOINTS_FILE = Path(os.environ.get("DEMO_ENDPOINTS_FILE", BASE_DIR / "config" / "endpoints.yaml"))
WORKFLOWS_DIR = BASE_DIR / "workflows"
EXPORTS_DIR = BASE_DIR / "exports"
# In tests: no real model calls, no simulated system-of-record latency.
DEMO_FORCE_MOCK_LLM = TESTING or os.environ.get("DEMO_LLM") == "mock"
DEMO_NO_SIM_LATENCY = TESTING or os.environ.get("DEMO_FAST") == "1"
TOKEN_TTL_SECONDS = int(os.environ.get("DEMO_TOKEN_TTL", "300"))
WORKER_LEASE_SECONDS = int(os.environ.get("DEMO_WORKER_LEASE", "10"))
WORKER_RESTART_DELAY_SECONDS = float(os.environ.get("DEMO_WORKER_RESTART_DELAY", "4"))
