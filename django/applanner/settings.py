from pathlib import Path
import environ
from .hostnames import normalize_public_base_url, public_allowed_host

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env(DJANGO_DEBUG=(bool, False), SECURE_SSL_REDIRECT=(bool, True), EMAIL_USE_TLS=(bool, True))
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY")
MASTER_WHATSAPP_GATEWAY_TOKEN = env("MASTER_WHATSAPP_GATEWAY_TOKEN",default="")
MASTER_WHATSAPP_GATEWAY_URL = env("MASTER_WHATSAPP_GATEWAY_URL",default="")
TENANT_WHATSAPP_GATEWAY_URL = env("TENANT_WHATSAPP_GATEWAY_URL",default="")
FIELD_ENCRYPTION_KEY = env("DJANGO_FIELD_ENCRYPTION_KEY")
TRUSTED_DEVICE_DAYS = env.int("TRUSTED_DEVICE_DAYS", default=30)
DEPLOYMENT_ENVIRONMENT = env("DEPLOYMENT_ENVIRONMENT",default="production")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost","127.0.0.1"])
PUBLIC_BASE_URL = normalize_public_base_url(env("PUBLIC_BASE_URL",default=""))
_public_host = public_allowed_host(PUBLIC_BASE_URL)
if _public_host and _public_host not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_public_host)
if MASTER_WHATSAPP_GATEWAY_TOKEN and "web" not in ALLOWED_HOSTS:
    # The gateway calls the web service over the private Compose network.
    ALLOWED_HOSTS.append("web")
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])
# Barbearias e salões usam o mesmo sistema em um subdomínio próprio, com outro visual.
BARBER_HOST = env("BARBER_HOST", default="").strip().lower()
MAIN_HOST = env("APP_MAIN_HOST", default=_public_host or "").strip().lower()
# Odontologia também tem subdomínio próprio (vazio = desativado).
ODONTO_HOST = env("ODONTO_HOST", default="").strip().lower()
# Estúdios de tatuagem: mesmo mecanismo. Os aliases (outra grafia) só redirecionam.
TATTOO_HOST = env("TATTOO_HOST", default="").strip().lower()
TATTOO_ALIAS_HOSTS = [host.strip().lower() for host in env.list("TATTOO_ALIAS_HOSTS", default=[]) if host.strip()]
for _segment_host in (BARBER_HOST, ODONTO_HOST, TATTOO_HOST, *TATTOO_ALIAS_HOSTS):
    if not _segment_host:
        continue
    if _segment_host not in ALLOWED_HOSTS and "*" not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_segment_host)
    _segment_origin = ("http://" if DEBUG else "https://") + _segment_host
    if _segment_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_segment_origin)

INSTALLED_APPS = [
    "django.contrib.admin","django.contrib.auth","django.contrib.contenttypes",
    "django.contrib.sessions","django.contrib.messages","django.contrib.staticfiles",
    "rest_framework","django_celery_beat","core","tenants","accounts","scheduling.apps.SchedulingConfig","billing.apps.BillingConfig",
    "finance","communications","barber","tattoo.apps.TattooConfig","arena","engagement","auto","commercial","healthcare","legal","operations","growth","contenthub","development","clinicextras.apps.ClinicExtrasConfig",
]
MIDDLEWARE = [
    "core.work_notes.PrivateMediaGuard",
    "django.middleware.security.SecurityMiddleware",
    "operations.telemetry.RuntimeMonitoringMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "operations.maintenance.MaintenanceModeMiddleware",
    "operations.middleware.SupportImpersonationMiddleware",
    "accounts.middleware.SessionVersionMiddleware",
    "core.barber_host.BarberHostMiddleware",
    "development.middleware.ClientAccessMiddleware",
    "accounts.master_access.MasterAdminGateMiddleware",
    "billing.access_middleware.SubscriptionAccessMiddleware",
    "accounts.middleware.MustChangePasswordMiddleware",
    "accounts.route_middleware.CapabilityRouteMiddleware",
    "accounts.master_access.MasterAccessMiddleware",
    "core.middleware.TenantContextMiddleware",
    "legal.middleware.LegalAcceptanceMiddleware",
    "tenants.onboarding_middleware.IncompleteOnboardingMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF="applanner.urls"
WSGI_APPLICATION="applanner.wsgi.application"
ASGI_APPLICATION="applanner.asgi.application"

TEMPLATES=[{
    "BACKEND":"django.template.backends.django.DjangoTemplates",
    "DIRS":[BASE_DIR/"templates"],"APP_DIRS":True,
    "OPTIONS":{"context_processors":[
        "django.template.context_processors.request",
        "core.clinical_context.environment",
        "healthcare.rooms.room_context",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "core.mobile_workspace.navigation","core.workspace.navigation","core.barber_host.context","core.branding.platform_branding","core.simple_mode.company_context","core.unit_scope.operation_unit_context","billing.access.trial_prompt","billing.reminders.payment_reminder",
    ]},
}]
DATABASES={"default":env.db("DATABASE_URL")}
DATABASES["default"]["CONN_MAX_AGE"]=60
CACHES={"default":{"BACKEND":"django_redis.cache.RedisCache","LOCATION":env("REDIS_URL",default="redis://redis:6379/0"),"OPTIONS":{"CLIENT_CLASS":"django_redis.client.DefaultClient"}}}

AUTH_USER_MODEL="accounts.User"
AUTH_PASSWORD_VALIDATORS=[
    {"NAME":"django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME":"django.contrib.auth.password_validation.MinimumLengthValidator","OPTIONS":{"min_length":12}},
    {"NAME":"django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME":"django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_HASHERS=[
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "accounts.hashers.PHPBcryptPasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]
LANGUAGE_CODE="pt-br"
LANGUAGES=[("pt-br","Português (Brasil)")]
TIME_ZONE=env("TIME_ZONE",default="America/Recife")
USE_I18N=True
USE_TZ=True
STATIC_URL="/static/"
STATICFILES_DIRS=[BASE_DIR/"static"]
STATIC_ROOT=BASE_DIR/"staticfiles"
MEDIA_URL="/media/"
MEDIA_ROOT=BASE_DIR/"media"
STORAGES={
    "default":{"BACKEND":"django.core.files.storage.FileSystemStorage"},
    "staticfiles":{"BACKEND":"whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD="django.db.models.BigAutoField"

SESSION_COOKIE_HTTPONLY=True
SESSION_COOKIE_SAMESITE="Lax"
CSRF_COOKIE_SAMESITE="Lax"
SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO","https")
SECURE_SSL_REDIRECT=env.bool("SECURE_SSL_REDIRECT",default=not DEBUG)
SESSION_COOKIE_SECURE=not DEBUG
CSRF_COOKIE_SECURE=not DEBUG
SECURE_HSTS_SECONDS=31536000 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS=not DEBUG
SECURE_HSTS_PRELOAD=not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF=True
X_FRAME_OPTIONS="DENY"
SECURE_REFERRER_POLICY="same-origin"

REST_FRAMEWORK={
    "DEFAULT_AUTHENTICATION_CLASSES":["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES":["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_CLASSES":["rest_framework.throttling.AnonRateThrottle","rest_framework.throttling.UserRateThrottle"],
    "DEFAULT_THROTTLE_RATES":{"anon":"60/min","user":"600/min"},
}
CELERY_BROKER_URL=env("CELERY_BROKER_URL",default="redis://redis:6379/1")
CELERY_RESULT_BACKEND=env("CELERY_RESULT_BACKEND",default="redis://redis:6379/2")
CELERY_TASK_ACKS_LATE=True
CELERY_WORKER_PREFETCH_MULTIPLIER=1
CELERY_BEAT_SCHEDULER="django_celery_beat.schedulers:DatabaseScheduler"

EMAIL_BACKEND=env("EMAIL_BACKEND",default="django.core.mail.backends.smtp.EmailBackend")
if EMAIL_BACKEND=="django.core.mail.backends.smtp.EmailBackend":
    EMAIL_BACKEND="applanner.email_backend.PlatformEmailBackend"
EMAIL_HOST=env("EMAIL_HOST",default="")
EMAIL_PORT=env.int("EMAIL_PORT",default=587)
EMAIL_HOST_USER=env("EMAIL_HOST_USER",default="")
EMAIL_HOST_PASSWORD=env("EMAIL_HOST_PASSWORD",default="")
EMAIL_USE_TLS=env.bool("EMAIL_USE_TLS",default=True)
EMAIL_USE_SSL=env.bool("EMAIL_USE_SSL",default=False)
EMAIL_TIMEOUT=env.int("EMAIL_TIMEOUT",default=15)
DEFAULT_FROM_EMAIL=env("DEFAULT_FROM_EMAIL",default="contato@applanner.com.br")

WHATSAPP_GRAPH_BASE_URL=env("WHATSAPP_GRAPH_BASE_URL",default="")
WHATSAPP_ACCESS_TOKEN=env("WHATSAPP_ACCESS_TOKEN",default="")
WHATSAPP_PHONE_NUMBER_ID=env("WHATSAPP_PHONE_NUMBER_ID",default="")
WHATSAPP_VERIFY_TOKEN=env("WHATSAPP_VERIFY_TOKEN",default="")
WHATSAPP_APP_SECRET=env("WHATSAPP_APP_SECRET",default="")
META_GRAPH_BASE_URL=env("META_GRAPH_BASE_URL",default="")
META_PIXEL_ID=env("META_PIXEL_ID",default="")
META_CONVERSION_ACCESS_TOKEN=env("META_CONVERSION_ACCESS_TOKEN",default="")

SENTRY_DSN=env("SENTRY_DSN",default="")
# Rascunho da evolução odontológica vira FINALIZADO (imutável) após estas horas, mesmo sem clicar em finalizar.
DENTAL_EVOLUTION_DRAFT_HOURS=env.int("DENTAL_EVOLUTION_DRAFT_HOURS",default=12)
if SENTRY_DSN:
    import sentry_sdk
    sentry_sdk.init(dsn=SENTRY_DSN,send_default_pii=False,traces_sample_rate=0.05)

LOGIN_URL="/account/login/"
LOGIN_REDIRECT_URL="/"
LOGOUT_REDIRECT_URL="/account/login/"

SUBSCRIPTION_ACCESS_ENFORCED=True

OPERATION_SLOW_REQUEST_MS=2000

# Assistente de IA das barbearias e salões (mesmo Ollama gratuito do Axion Social, ou Gemini/OpenAI pelo Master)
AI_OLLAMA_URL = "" if env("AI_OLLAMA_URL", default="").strip().lower() == "off" else env("AI_OLLAMA_URL", default="").strip()
AI_OLLAMA_MODEL = env("AI_OLLAMA_MODEL", default="qwen2.5:3b")
AI_TIMEOUT = env.float("AI_TIMEOUT", default=240.0)
AI_DEFAULT_MONTHLY_LIMIT = env.int("AI_DEFAULT_MONTHLY_LIMIT", default=200)
# Cota padrão do Assistente IA por empresa (tokens de entrada + saída por mês); o Master muda por empresa.
AI_DEFAULT_MONTHLY_TOKENS = env.int("AI_DEFAULT_MONTHLY_TOKENS", default=200000)
