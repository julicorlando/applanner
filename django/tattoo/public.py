"""Páginas do cliente: pedir orçamento, acompanhar, assinar a ficha e ver o portfólio."""
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from core.audit import append_audit, client_ip
from core.barber_reception import is_tattoo_business
from tenants.models import Tenant, Unit

from . import services
from .forms import HealthAnswersForm, QuoteRequestForm
from .models import HealthForm, PortfolioItem, QuoteReference, StudioSettings, TattooQuote

LIVE = [Tenant.Status.TRIAL, Tenant.Status.ACTIVE]


THEME = {"tattoo_ui": True, "barber_ui": True}


def _private(response):
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _by_token(model, slug, token):
    """O link individual continua valendo mesmo com a página pública desligada."""
    return get_object_or_404(model.objects.select_related("tenant", "professional"),
                             Q(tenant__public_slug=slug) | Q(tenant__slug=slug), token=token,
                             tenant__status__in=LIVE, tenant__deleted_at__isnull=True, tenant__archived_at__isnull=True)


def quote_request(request, slug):
    from scheduling.customer_portal import tenant_for
    tenant = tenant_for(slug)
    studio = StudioSettings.for_tenant(tenant) if is_tattoo_business(tenant) else None
    if studio is None or not studio.quotes_enabled:
        raise Http404
    raw = request.GET.get("unit") or ""
    unit = Unit.objects.filter(pk=int(raw), tenant=tenant, active=True).first() if raw.isascii() and raw.isdigit() and len(raw) < 12 else None
    initial = {}
    artist = request.GET.get("tatuador") or ""
    if artist.isascii() and artist.isdigit() and len(artist) < 12:
        initial["professional"] = artist
    status = 200
    form = QuoteRequestForm(request.POST or None, request.FILES or None, tenant=tenant, unit=unit, initial=initial)
    if request.method == "POST":
        if request.POST.get("website"):  # campo invisível: só robôs preenchem
            return redirect("tenant-public", slug=slug)
        if not services.allow_request(request, tenant):
            form.add_error(None, "Recebemos muitos pedidos agora. Tente de novo em uma hora ou chame o estúdio no WhatsApp.")
            status = 429
        elif form.is_valid():
            with transaction.atomic():
                quote = form.save(commit=False)
                quote.tenant = tenant
                if not quote.unit_id:
                    quote.unit = unit or tenant.units.filter(active=True).order_by("-is_primary", "pk").first()
                quote.save()
                for image in form.cleaned_data["references"]:
                    QuoteReference.objects.create(quote=quote, image=image)
                services.notify_staff(quote, "Novo pedido de orçamento")
            return redirect("tattoo-quote-public", slug=slug, token=quote.token)
    return render(request, "tattoo/quote_request.html", {**THEME, "tenant": tenant, "form": form, "slug": slug}, status=status)


@never_cache
def quote_public(request, slug, token):
    quote = _by_token(TattooQuote, slug, token)
    if request.method == "POST" and request.POST.get("action") in {"accept", "decline"}:
        accepted = request.POST["action"] == "accept"
        quote, changed = services.decide(quote.pk, quote.tenant, accepted)
        if changed:
            services.notify_staff(quote, "Orçamento aceito pelo cliente" if accepted else "Orçamento recusado pelo cliente")
        return redirect("tattoo-quote-public", slug=slug, token=token)
    appointments = quote.appointments.exclude(status="cancelled").order_by("starts_at")
    whatsapp = (quote.unit.whatsapp if quote.unit_id else "") or quote.tenant.phone
    from core.barber_dashboard import _wa_link
    return _private(render(request, "tattoo/quote_public.html", {
        **THEME, "tenant": quote.tenant, "quote": quote, "slug": slug, "appointments": appointments,
        "health_form": quote.health_forms.filter(signed_at__isnull=True, expires_at__gt=timezone.now()).first(),
        "aftercare": StudioSettings.for_tenant(quote.tenant).aftercare_text if appointments else "",
        "whatsapp": _wa_link(whatsapp, f"Oi! Sou {quote.name}, sobre meu orçamento nº {quote.pk}."),
    }))


@never_cache
def health_public(request, slug, token):
    row = _by_token(HealthForm, slug, token)
    studio = StudioSettings.for_tenant(row.tenant)
    if row.signed_at or row.expired:
        return _private(render(request, "tattoo/health_public.html", {**THEME, "tenant": row.tenant, "row": row, "slug": slug,
                                                                      "aftercare": studio.aftercare_text}, status=200 if row.signed_at else 410))
    form = HealthAnswersForm(request.POST or None, initial={"signer_name": row.customer.name})
    if request.method == "POST" and form.is_valid():
        # O texto exibido volta assinado no formulário: se o estúdio mudou o termo, o cliente relê antes de aceitar.
        if request.POST.get("consent_version") != str(studio.updated_at.timestamp()):
            form.add_error("accept", "O estúdio atualizou o termo. Leia de novo antes de assinar.")
        else:
            with transaction.atomic():
                locked = HealthForm.objects.select_for_update().get(pk=row.pk)
                if not locked.signed_at:
                    locked.answers = form.answers()
                    locked.consent_text = studio.consent_text
                    locked.signer_name = form.cleaned_data["signer_name"].strip()
                    locked.signed_at = timezone.now()
                    locked.signed_ip = client_ip(request)
                    locked.save()
                    append_audit(tenant=row.tenant, action="TATTOO_HEALTH_FORM_SIGNED", entity_type="tattoo.HealthForm",
                                 entity_id=row.pk, request=request)
            return redirect("tattoo-health-public", slug=slug, token=token)
    return _private(render(request, "tattoo/health_public.html", {
        **THEME, "tenant": row.tenant, "row": row, "form": form, "consent_text": studio.consent_text, "slug": slug,
        "consent_version": str(studio.updated_at.timestamp())}))


def portfolio_image(request, pk):
    row = get_object_or_404(PortfolioItem.objects.select_related("tenant"), pk=pk, tenant__deleted_at__isnull=True)
    visible = row.active and row.tenant.public_enabled and row.tenant.status in LIVE
    user = request.user
    if not visible and not (user.is_authenticated and (user.is_superuser or user.tenant_id == row.tenant_id)):
        raise Http404
    response = FileResponse(row.image.open("rb"), content_type="image/jpeg")
    response["Cache-Control"] = "public, max-age=3600" if visible else "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
