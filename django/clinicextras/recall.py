"""Retorno automático: chama pelo WhatsApp quem está há X meses sem atendimento e sem consulta marcada."""
import logging
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.db.models import OuterRef, Q, Subquery
from django.db.models.functions import TruncDate
from django.utils import timezone

from . import features
from .models import RecallDelivery

logger = logging.getLogger(__name__)
DEFAULT_MESSAGE = ("Olá, {nome}! Faz {meses} meses desde a sua última consulta na {empresa}. "
                   "Que tal agendar sua revisão? Responda esta mensagem para marcar o melhor horário. 😊")
VARIABLES = [("{nome}", "Primeiro nome do paciente"), ("{meses}", "Meses desde a última consulta"), ("{empresa}", "Nome da clínica")]


def config(tenant):
    stored = (tenant.metadata or {}).get("recall") or {}
    return {"months": int(stored.get("months") or 6), "message": stored.get("message") or DEFAULT_MESSAGE,
            "auto": bool(stored.get("auto", False)), "hour": int(stored.get("hour") or 10),
            "consent_only": bool(stored.get("consent_only", True)), "daily_limit": int(stored.get("daily_limit") or 30)}


def candidates(tenant, limit=300):
    """Pacientes ativos com telefone, última visita antes do corte e sem consulta futura."""
    from healthcare.evolution_models import DentalEvolution
    from scheduling.models import Appointment, Customer
    cfg = config(tenant)
    today = timezone.localdate()
    cutoff = today - relativedelta(months=cfg["months"])
    last_evo = DentalEvolution.objects.filter(tenant=tenant, customer=OuterRef("pk"), status="finalized").order_by("-clinical_date").values("clinical_date")[:1]
    last_appt = (Appointment.objects.filter(tenant=tenant, customer=OuterRef("pk"), status="completed")
                 .order_by("-starts_at").annotate(day=TruncDate("starts_at")).values("day")[:1])
    future = Appointment.objects.filter(tenant=tenant, starts_at__gte=timezone.now(),
                                        status__in=["pending", "confirmed", "waiting", "in_progress"]).values("customer_id")
    rows = (Customer.objects.filter(tenant=tenant, active=True).exclude(phone="").exclude(pk__in=future)
            .annotate(last_evo=Subquery(last_evo), last_appt=Subquery(last_appt)))
    out = []
    for customer in rows.filter(Q(last_evo__isnull=False) | Q(last_appt__isnull=False)).order_by("name")[:3000]:
        last = max(d for d in (customer.last_evo, customer.last_appt) if d)
        if last > cutoff:
            continue
        customer.last_visit = last
        customer.months_away = (today.year - last.year) * 12 + today.month - last.month
        customer.already = RecallDelivery.objects.filter(tenant=tenant, customer=customer, last_visit=last).exclude(status="failed").exists()
        out.append(customer)
        if len(out) >= limit:
            break
    return out


def render(tenant, customer, months):
    cfg = config(tenant)
    first = (customer.name or "").split()[0] if customer.name else ""
    return cfg["message"].replace("{nome}", first).replace("{meses}", str(months)).replace("{empresa}", tenant.name)[:1000]


def send(tenant, customer, *, manual=False):
    from communications.phone import whatsapp_number
    from communications.tenant_whatsapp import gateway
    delivery, created = RecallDelivery.objects.get_or_create(tenant=tenant, customer=customer, last_visit=customer.last_visit,
                                                             defaults={"manual": manual})
    if not created and delivery.status == "sent":
        return delivery
    try:
        gateway(tenant, "POST", "send", {"to": whatsapp_number(customer.phone), "text": render(tenant, customer, customer.months_away),
                                         "idempotencyKey": f"recall_{tenant.pk}_{customer.pk}_{customer.last_visit:%Y%m%d}"})
        delivery.status = "sent"
    except Exception:
        logger.exception("Falha no envio do retorno para o paciente %s", customer.pk)
        delivery.status = "failed"
    delivery.save(update_fields=["status"])
    return delivery


def run_tenant(tenant, now=None):
    if not features.enabled(tenant, "recall"):
        return 0
    cfg = config(tenant)
    if not cfg["auto"]:
        return 0
    from communications.models import TenantWhatsAppConnection
    if not TenantWhatsAppConnection.objects.filter(tenant=tenant, enabled=True).exists():
        return 0
    local = timezone.localtime(now or timezone.now())
    if not cfg["hour"] <= local.hour <= 19:
        return 0
    used = RecallDelivery.objects.filter(tenant=tenant, created_at__gte=timezone.now() - timedelta(hours=24)).count()
    quota = max(0, cfg["daily_limit"] - used)
    sent = 0
    for customer in candidates(tenant):
        if sent >= quota:
            break
        if customer.already or (cfg["consent_only"] and not customer.consent_marketing):
            continue
        if send(tenant, customer).status == "sent":
            sent += 1
    return sent


def run_all():
    from tenants.models import Tenant
    total = 0
    for tenant in Tenant.objects.filter(metadata__clinic_features__recall=True, deleted_at__isnull=True, archived_at__isnull=True):
        try:
            total += run_tenant(tenant)
        except Exception:
            logger.exception("Falha no retorno automático da empresa %s", tenant.pk)
    return total
