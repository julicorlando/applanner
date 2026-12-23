from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from core.audit import client_ip
from scheduling.availability import AvailabilityService
from scheduling.customer_identity import resolve_customer
from scheduling.models import Appointment, Professional

from .models import TattooQuote

REQUESTS_PER_VISITOR = 8
REQUESTS_PER_STUDIO = 80


def allow_request(request, tenant):
    """Limite por hora, por visitante e por estúdio, contra envios automáticos."""
    for key, limit in ((f"tattoo-quote:{tenant.pk}:{client_ip(request)}", REQUESTS_PER_VISITOR),
                       (f"tattoo-quote:{tenant.pk}", REQUESTS_PER_STUDIO)):
        cache.add(key, 0, 3600)
        try:
            if cache.incr(key) > limit:
                return False
        except ValueError:
            cache.set(key, 1, 3600)
    return True


def public_path(name, tenant, token):
    return reverse(name, args=[tenant.public_slug or tenant.slug, token])


def notify_staff(quote, title):
    from accounts.models import User
    from accounts.permissions import has_capability
    from communications.models import UserNotification

    ids = [user.pk for user in User.objects.filter(
        tenant=quote.tenant, is_active=True, deleted_at__isnull=True,
        role__in=["owner", "manager", "tenant-admin", "barber-manager", "reception"]) if has_capability(user, "agenda.manage")
        and (user.role != "reception" or not quote.unit_id or user.reception_unit_id in (None, quote.unit_id))]
    if quote.professional_id and quote.professional.user_id:
        ids.append(quote.professional.user_id)
    for user_id in dict.fromkeys(ids):
        UserNotification.objects.create(
            tenant=quote.tenant, user_id=user_id, type="tattoo_quote", title=title,
            message=f"{quote.name} · {quote.body_area} · {quote.get_size_display()}"[:500],
            action_url=reverse("tattoo-quote", args=[quote.pk]))


def email_answer(quote, url):
    if not quote.email:
        return
    from django.utils.html import escape
    from communications.models import Notification

    text = (f"Olá, {quote.name}!\n\n{quote.tenant.name} respondeu ao seu pedido de orçamento.\n"
            f"Veja o valor e responda por aqui: {url}")
    html = ('<div style="font:16px/1.6 Arial,sans-serif;color:#1a1a1a;max-width:600px;margin:auto;padding:28px">'
            f'<p>Olá, {escape(quote.name)}!</p><p><strong>{escape(quote.tenant.name)}</strong> respondeu ao seu pedido de orçamento.</p>'
            f'<p><a href="{escape(url)}" style="display:inline-block;background:#c8281e;color:#fff;padding:14px 24px;border-radius:8px;'
            'text-decoration:none;font-weight:bold">Ver meu orçamento</a></p></div>')
    Notification.objects.create(tenant=quote.tenant, customer=quote.customer, channel=Notification.Channel.EMAIL,
                                destination=quote.email, template_key="tattoo_quote_answered",
                                payload={"subject": f"Seu orçamento em {quote.tenant.name}", "text": text, "html": html})


def link_customer(quote):
    """O cadastro só nasce quando o estúdio agenda ou pede a ficha, nunca no pedido público."""
    if not quote.customer_id:
        quote.customer = resolve_customer(quote.tenant, quote.name, quote.phone, quote.email)[0]
        quote.save(update_fields=["customer", "updated_at"])
    return quote.customer


@transaction.atomic
def schedule_session(quote_id, *, tenant, service, starts_at, ends_at, price, user):
    quote = TattooQuote.objects.select_for_update().get(pk=quote_id, tenant=tenant)
    if quote.status not in {TattooQuote.Status.ACCEPTED, TattooQuote.Status.SCHEDULED}:
        raise ValidationError("O cliente ainda não aceitou este orçamento.")
    if not quote.professional_id:
        raise ValidationError("Escolha o tatuador antes de agendar.")
    # O bloqueio do profissional impede dois agendamentos simultâneos no mesmo horário.
    professional = Professional.objects.select_for_update().filter(
        pk=quote.professional_id, tenant=tenant, active=True).first()
    if professional is None:
        raise ValidationError("Este tatuador não está ativo.")
    availability = AvailabilityService()
    if not availability.professional_offers(tenant, professional.pk, service.pk):
        raise ValidationError("Este tatuador não realiza o serviço escolhido.")
    if not availability.is_available(tenant, professional, starts_at, ends_at, public_rules=False):
        raise ValidationError(f"{professional.name} não está disponível neste horário. Confira o expediente, as folgas e a agenda.")
    if professional.is_manager:
        unit = quote.unit or professional.unit
    else:
        unit = professional.unit or quote.unit
    unit = unit or tenant.units.filter(active=True).order_by("-is_primary", "pk").first()
    done = quote.appointments.exclude(status__in=["cancelled", "no_show"]).count()
    appointment = Appointment.objects.create(
        tenant=tenant, unit=unit, customer=link_customer(quote), professional=professional, service=service,
        service_price_snapshot=price, starts_at=starts_at, ends_at=ends_at, status=Appointment.Status.CONFIRMED,
        source=Appointment.Source.INTERNAL, created_by=user,
        notes=f"Tatuagem: {quote.body_area}, {quote.get_size_display()}. Sessão {done + 1} de {max(quote.sessions or 1, done + 1)}. "
              f"Orçamento nº {quote.pk}.")
    quote.appointments.add(appointment)
    quote.status = TattooQuote.Status.SCHEDULED
    quote.save(update_fields=["status", "updated_at"])
    return appointment


@transaction.atomic
def decide(quote_id, tenant, accepted):
    quote = TattooQuote.objects.select_for_update().get(pk=quote_id, tenant=tenant)
    if quote.status != TattooQuote.Status.ANSWERED:
        return quote, False
    quote.status = TattooQuote.Status.ACCEPTED if accepted else TattooQuote.Status.DECLINED
    quote.decided_at = timezone.now()
    quote.save(update_fields=["status", "decided_at", "updated_at"])
    return quote, True
