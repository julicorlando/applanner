"""Segmentos com subdomínio próprio, no mesmo sistema e no mesmo banco.

* Barbearias e salões: BARBER_HOST (ex.: barber.applanner.com.br).
* Odontologia: ODONTO_HOST (ex.: odonto.applanner.com.br).
* Estúdios de tatuagem: TATTOO_HOST (ex.: tattoo.applanner.com.br); os
  TATTOO_ALIAS_HOSTS (outra grafia, tattoo.) só redirecionam para ele.
* O login funciona em qualquer um dos domínios: logo depois dele (ou em qualquer
  acesso) o usuário é levado ao domínio do segmento da sua empresa; empresas sem
  subdomínio próprio ficam (ou voltam) no domínio principal.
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


def odonto_host():
    return (getattr(settings, "ODONTO_HOST", "") or "").lower()


def tattoo_host():
    return (getattr(settings, "TATTOO_HOST", "") or "").lower()


def segment_hosts():
    """{segmento: host} só dos subdomínios configurados."""
    return {segment: host for segment, host in (("barber", barber_host()), ("odonto", odonto_host()),
                                                    ("tattoo", tattoo_host())) if host}


def segment_for_tenant(tenant):
    if tenant is None:
        return None
    if is_tattoo_business(tenant):  # antes da barbearia: o estúdio também usa a operação dela
        return "tattoo"
    if is_barber_business(tenant):
        return "barber"
    from healthcare.navigation import dental_workspace
    if dental_workspace(tenant):
        return "odonto"
    return None


def target_host(tenant):
    return segment_hosts().get(segment_for_tenant(tenant)) or main_host()


def main_host():
    return (getattr(settings, "MAIN_HOST", "") or "").lower()


def is_barber_request(request):
    return bool(barber_host()) and _host(request) == barber_host()


def is_odonto_request(request):
    return bool(odonto_host()) and _host(request) == odonto_host()


def is_tattoo_request(request):
    return bool(tattoo_host()) and _host(request) == tattoo_host()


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


def _public_tenant(slug):
    from django.db.models import Q
    from tenants.models import Tenant
    return Tenant.objects.filter(Q(public_slug=slug) | Q(slug=slug), deleted_at__isnull=True).first()


class BarberHostMiddleware:
    """Leva cada empresa ao domínio do seu segmento (barbearia, odontologia, tatuagem ou o principal)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.tattoo_host = is_tattoo_request(request)
        # O estúdio usa o mesmo layout da barbearia, com tema próprio por cima.
        request.barber_host = request.tattoo_host or is_barber_request(request)
        request.odonto_host = is_odonto_request(request)
        response = self._route(request)
        return response or self.get_response(request)

    def _route(self, request):
        hosts, main = segment_hosts(), main_host()
        if not hosts or not main or request.method not in ("GET", "HEAD"):
            return None
        host = _host(request)
        if "tattoo" in hosts and host != hosts["tattoo"] and host in getattr(settings, "TATTOO_ALIAS_HOSTS", ()):
            if request.path == "/healthz/":
                return None
            return HttpResponsePermanentRedirect(_url(request, hosts["tattoo"], request.get_full_path()))
        if host != main and host not in hosts.values():
            return None  # domínios personalizados das empresas não mudam
        path = request.path
        match = PUBLIC_PAGE.match(path)
        if match:
            tenant = _public_tenant(match.group("slug"))
            if tenant is None:
                return None
            wanted = target_host(tenant)
            return None if wanted == host else HttpResponseRedirect(_url(request, wanted, request.get_full_path()))
        if path.startswith(SKIP_PREFIXES):
            return None
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            if host != main and path == "/" and not request.tattoo_host:  # o Tattoo tem apresentação própria
                return HttpResponseRedirect("/account/login/")
            return None
        if user.is_superuser or not user.tenant_id:
            return None
        wanted = target_host(user.tenant)
        return None if wanted == host else _handoff_redirect(request, wanted)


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
            "tattoo_ui": tattoo,
            "odonto_ui": getattr(request, "odonto_host", False) or is_odonto_request(request)}
