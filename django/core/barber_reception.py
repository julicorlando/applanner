"""Capabilities and query scope of the front desk in a barbershop or salon."""
import unicodedata
from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.db.models import Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone


AGENDA_RESOURCES = {"agendamentos", "clientes", "expedientes", "intervalos", "folgas"}


TATTOO_WORDS = ("tatua", "tattoo", "tatoo", "piercing")


def business_labels(tenant):
    category = unicodedata.normalize("NFKD", tenant.category or "").encode("ascii", "ignore").decode().lower()
    if any(word in category for word in ("barbear", "barber")):
        return "A Barbearia", "clientes"
    if any(word in category for word in ("salao", "cabel")):
        return "O Salão", "clientes"
    if any(word in category for word in TATTOO_WORDS):
        return "O Estúdio", "clientes"
    if any(word in category for word in ("clinic", "dent", "odonto", "fisioterap", "saude")):
        return "A Clínica", "pacientes"
    return "A Empresa", "clientes"


def is_barber_business(tenant):
    """Negócios que usam a operação de fila, comandas e comissões (inclui estúdios de tatuagem)."""
    return bool(tenant and business_labels(tenant)[0] in {"A Barbearia", "O Salão", "O Estúdio"})


def is_tattoo_business(tenant):
    return bool(tenant and business_labels(tenant)[0] == "O Estúdio")


def is_barber_reception(user):
    return bool(user and user.is_authenticated and not user.is_superuser
                and user.role == "reception" and user.tenant_id and is_barber_business(user.tenant))


def assigned_unit(user):
    from tenants.models import Unit

    active = Unit.objects.filter(tenant_id=user.tenant_id, active=True)
    if user.reception_unit_id:
        return active.filter(pk=user.reception_unit_id).first()
    # Only legacy accounts in a company with an unambiguous unit assignment can fall back.
    units = list(active.order_by("pk")[:2])
    return units[0] if len(units) == 1 else None


def unit_customers(queryset, unit):
    from scheduling.models import Appointment

    scope = Q(registered_unit=unit) | Q(appointments__unit=unit)
    if not unit.tenant.units.filter(active=True).exclude(pk=unit.pk).exists():
        elsewhere = Appointment.objects.filter(customer=OuterRef("pk"), tenant_id=unit.tenant_id)
        elsewhere = elsewhere.filter(unit__isnull=False).exclude(unit=unit)
        scope |= Q(registered_unit__isnull=True) & ~Exists(elsewhere)
    return queryset.filter(tenant_id=unit.tenant_id).filter(scope).distinct()


def today_start(tenant):
    zone = ZoneInfo(tenant.timezone or "America/Recife")
    return datetime.combine(timezone.localtime(timezone.now(), zone).date(), time.min, zone)


def shortcuts(user):
    from accounts.permissions import has_capability
    from billing.entitlements import active_subscription, module_enabled

    if not assigned_unit(user):
        return []
    links = []
    if has_capability(user, "agenda.manage"):
        agenda = reverse("portal-resource-list", args=["agenda", "agendamentos"])
        links.extend([
            ("Calendário", reverse("operation-calendar"), "calendar"),
            ("Agendamentos de hoje", agenda + "?period=today", "calendar"),
            ("Próximos agendamentos", agenda + "?period=upcoming", "calendar"),
            ("Horários da equipe", reverse("portal-resource-list", args=["agenda", "expedientes"]), "calendar"),
            ("Bloqueios e folgas", reverse("portal-resource-list", args=["agenda", "folgas"]), "calendar"),
            ("Buscar clientes", reverse("operation-search"), "users"),
            ("Cadastrar cliente", reverse("portal-resource-create", args=["agenda", "clientes"]), "users"),
        ])
    subscription = active_subscription(user.tenant)
    if not subscription or module_enabled(user.tenant, "products"):
        links.append(("Vendas de produtos", reverse("finance-pos"), "card"))
    if not subscription or module_enabled(user.tenant, "finance"):
        links.append(("Caixa do dia", reverse("finance-cash"), "card"))
    return links
