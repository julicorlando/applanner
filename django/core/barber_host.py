"""Barbearias e salões usam o mesmo sistema no subdomínio BARBER_HOST e os
estúdios de tatuagem no TATTOO_HOST, com as mesmas regras.

* Usuários de empresas da categoria barbearia/salão são levados ao BARBER_HOST
  logo depois do login (ou em qualquer acesso pelo domínio principal).
* Usuários das demais categorias (odontologia, fisioterapia...) que abrirem um
  desses subdomínios voltam ao domínio principal.
* TATTOO_ALIAS_HOSTS (ex.: a outra grafia, tattoo.) só redirecionam ao TATTOO_HOST.
* A sessão não é compartilhada entre os domínios: a passagem usa um token
  assinado, de uso único e válido por poucos segundos. A sessão de origem é
  encerrada para que sair em um domínio não deixe o outro aberto.
* Páginas públicas (/p/<slug>/) de barbearias e salões passam a abrir no
  BARBER_HOST; links antigos continuam funcionando por redirecionamento.
"""
import re
import secrets
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.core import signing
from django.core.cache import cache
from django.http import HttpResponseBadRequest, HttpResponsePermanentRedirect, HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache

from .barber_reception import is_barber_business, is_tattoo_business

HANDOFF_SALT = "applanner.barber-host.handoff"
HANDOFF_MAX_AGE = 90
HANDOFF_PATH = "/account/troca-de-dominio/"
SKIP_PREFIXES = (
    "/static/", "/media/", "/api/", "/webhooks/", "/healthz/", "/status/", "/imagens/",
    "/tracking/", "/tv/", "/offline/", "/admin", "/master/", "/commercial/", "/legal/",
    "/account/logout/", HANDOFF_PATH, "/agendamento/", "/avaliar/", "/pix/", "/s/",
    "/vaga-beleza/", "/validar/", "/indique/", "/desenvolvimento/",
)
PUBLIC_PAGE = re.compile(r"^/p/(?P<slug>[-a-zA-Z0-9_]+)/")


def _host(request):
    return request.get_host().split(":", 1)[0].lower().rstrip(".")


def barber_host():
    return (getattr(settings, "BARBER_HOST", "") or "").lower()


def tattoo_host():
    return (getattr(settings, "TATTOO_HOST", "") or "").lower()


def main_host():
    return (getattr(settings, "MAIN_HOST", "") or "").lower()


def is_barber_request(request):
    return bool(barber_host()) and _host(request) == barber_host()


def is_tattoo_request(request):
    return bool(tattoo_host()) and _host(request) == tattoo_host()


def home_host(tenant):
    """Domínio em que a empresa trabalha; um subdomínio não configurado equivale ao principal."""
    if is_tattoo_business(tenant):
        return tattoo_host() or main_host()
    if is_barber_business(tenant):
        return barber_host() or main_host()
    return main_host()


def _scheme(request):
    return request.scheme if settings.DEBUG else "https"


def _port(request):
    if not settings.DEBUG:
        return ""
    raw = request.get_host()
    return ":" + raw.rsplit(":", 1)[1] if ":" in raw and not raw.endswith("]") else ""


def _url(request, host, path):
    return f"{_scheme(request)}://{host}{_port(request)}{path}"


def _handoff_redirect(request, target_host):
    user = request.user
    nonce = secrets.token_urlsafe(18)
    cache.set(f"barber-handoff:{nonce}", user.pk, HANDOFF_MAX_AGE)
    token = signing.dumps(
        {"u": user.pk, "n": nonce, "v": getattr(user, "session_version", 0), "h": target_host},
        salt=HANDOFF_SALT, compress=True,
    )
    next_path = request.get_full_path()
    if next_path.startswith("/account/login"):
        next_path = "/"
    logout(request)
    return HttpResponseRedirect(_url(request, target_host, HANDOFF_PATH + "?" + urlencode({"t": token, "next": next_path})))


def _public_slug_host(slug):
    from django.db.models import Q
    from tenants.models import Tenant
    tenant = Tenant.objects.filter(Q(public_slug=slug) | Q(slug=slug), deleted_at__isnull=True).only("category").first()
    return None if tenant is None else home_host(tenant)


class BarberHostMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.tattoo_host = is_tattoo_request(request)
        # O estúdio usa o mesmo layout da barbearia, com tema próprio por cima.
        request.barber_host = request.tattoo_host or is_barber_request(request)
        response = self._route(request)
        return response or self.get_response(request)

    def _route(self, request):
        main = main_host()
        segment_hosts = {host for host in (barber_host(), tattoo_host()) if host}
        if not main or not segment_hosts or request.method not in ("GET", "HEAD"):
            return None
        host = _host(request)
        if tattoo_host() and host in getattr(settings, "TATTOO_ALIAS_HOSTS", ()) and host != tattoo_host():
            if request.path == "/healthz/":
                return None
            return HttpResponsePermanentRedirect(_url(request, tattoo_host(), request.get_full_path()))
        if host != main and host not in segment_hosts:
            return None  # domínios personalizados das empresas não mudam
        path = request.path
        match = PUBLIC_PAGE.match(path)
        if match:
            target = _public_slug_host(match.group("slug"))
            if target and target != host:
                return HttpResponseRedirect(_url(request, target, request.get_full_path()))
            return None
        if path.startswith(SKIP_PREFIXES):
            return None
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            if barber_host() and host == barber_host() and path == "/":
                return HttpResponseRedirect("/account/login/")
            return None
        if user.is_superuser or not user.tenant_id:
            return None
        target = home_host(user.tenant)
        if target != host:
            return _handoff_redirect(request, target)
        return None


@never_cache
def handoff(request):
    """Recebe o usuário vindo do outro domínio e abre a sessão aqui."""
    from accounts.views import _record_login_event

    try:
        data = signing.loads(request.GET.get("t", ""), salt=HANDOFF_SALT, max_age=HANDOFF_MAX_AGE)
    except signing.BadSignature:
        return HttpResponseRedirect("/account/login/")
    if data.get("h") != _host(request):
        return HttpResponseBadRequest("Link de acesso inválido.")
    key = f"barber-handoff:{data.get('n')}"
    if cache.get(key) != data.get("u") or not cache.delete(key):
        return HttpResponseRedirect("/account/login/")
    user = get_user_model().objects.filter(pk=data.get("u"), is_active=True).first()
    if user is None or getattr(user, "session_version", 0) != data.get("v"):
        return HttpResponseRedirect("/account/login/")
    if request.user.is_authenticated and request.user.pk != user.pk:
        logout(request)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session["session_version"] = getattr(user, "session_version", 0)
    _record_login_event(request, user.email, user=user, result="success", reason="domain_handoff")
    destination = request.GET.get("next") or "/"
    if not url_has_allowed_host_and_scheme(destination, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        destination = "/"
    return HttpResponseRedirect(destination)


def context(request):
    tattoo = getattr(request, "tattoo_host", False) or is_tattoo_request(request)
    return {"barber_ui": tattoo or getattr(request, "barber_host", False) or is_barber_request(request),
            "tattoo_ui": tattoo}
