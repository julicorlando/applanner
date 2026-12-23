from django.utils import timezone

from .barber_plan import included_unit_pricing
from .models import Module, Subscription, TenantModule


def active_subscription(tenant):
    return (
        Subscription.objects
        .filter(
            tenant=tenant,
            status__in=[Subscription.Status.TRIAL,Subscription.Status.ACTIVE],
        )
        .select_related("plan")
        .order_by("-started_at")
        .first()
    )


def module_enabled(tenant, module_slug: str) -> bool:
    override=(
        TenantModule.objects
        .filter(tenant=tenant,module__slug=module_slug,module__active=True)
        .values_list("enabled",flat=True)
        .first()
    )
    if override is not None:
        return bool(override)

    subscription=active_subscription(tenant)
    if not subscription:
        return False

    if subscription.status==Subscription.Status.TRIAL and subscription.trial_ends_at:
        if subscription.trial_ends_at < timezone.now():
            return False

    if module_slug == "multiunit" and included_unit_pricing(subscription) is not None:
        return Module.objects.filter(slug=module_slug, active=True).exists()
    return subscription.plan.module_links.filter(
        module__slug=module_slug,
        module__active=True,
        enabled=True,
    ).exists()


def require_module(tenant,module_slug: str):
    if not module_enabled(tenant,module_slug):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied(f"Módulo '{module_slug}' não está disponível para este estabelecimento.")


def professional_capacity(tenant, subscription=None):
    """Plano + 3 vagas por unidade adicional contratada + vagas extras avulsas."""
    from .models import TenantModuleAddon

    if is_dental_tenant(tenant):
        extras=(TenantModuleAddon.objects.filter(tenant=tenant,module__slug="dental-professional-extra",
            status=TenantModuleAddon.Status.ACTIVE).values_list("quantity",flat=True).first() or 0)
        used=tenant.professionals.filter(active=True).count()
        limit=1+extras
        return {"plan_limit":1,"limit":limit,"used":used,"overridden":False,"unlimited":False,
                "available":max(0,limit-used),"exceeded":used>limit,
                "active_units":max(1,tenant.units.filter(active=True).count()),"additional_units":0,
                "unit_bonus":0,"extra_professionals":extras}
    subscription=subscription or active_subscription(tenant)
    raw=(subscription.plan.features or {}).get("professionals") if subscription else None

    def positive_limit(value):
        return int(value) if not isinstance(value,bool) and str(value).isdigit() and int(value)>0 else None

    plan_limit=positive_limit(raw)
    # A empresa usa o primeiro perfil clínico sem contratar vagas adicionais.
    if is_healthcare_tenant(tenant):
        plan_limit=max(1,plan_limit or 0)
    active_units=max(tenant.units.filter(active=True).count(),1)
    multiunit_active=active_units>1 and module_enabled(tenant,"multiunit")
    additional_units=max(active_units-1,0) if multiunit_active else 0
    unit_bonus=additional_units*3

    extra_professionals=(
        TenantModuleAddon.objects.filter(
            tenant=tenant,module__slug="professional-extra",
            status=TenantModuleAddon.Status.ACTIVE,
        ).values_list("quantity",flat=True).first() or 0
    )

    override=(tenant.metadata or {}).get("professional_limit_override")
    unlimited=override==0 and not isinstance(override,bool)
    overridden=unlimited or positive_limit(override) is not None

    automatic_limit=(
        plan_limit+unit_bonus+extra_professionals
        if plan_limit is not None else None
    )
    effective=None if unlimited else positive_limit(override) if overridden else automatic_limit
    # O gestor que também atende (barbearias e salões) não ocupa vaga do plano.
    used=tenant.professionals.filter(active=True,is_manager=False).count()

    return {
        "plan_limit":plan_limit,
        "limit":effective,
        "used":used,
        "overridden":overridden,
        "unlimited":unlimited,
        "available":max(0,effective-used) if effective is not None else None,
        "exceeded":effective is not None and used>effective,
        "active_units":active_units,
        "additional_units":additional_units,
        "unit_bonus":unit_bonus,
        "extra_professionals":extra_professionals,
    }


def is_dental_tenant(tenant):
    category=(tenant.category or "").strip().lower()
    return category in {"odontologia", "odontologica", "odontológico", "odontologico"} or module_enabled(tenant,"dentistry")


def is_healthcare_tenant(tenant):
    """Clinical plans include the first company-facing booking profile."""
    category=(tenant.category or "").strip().lower()
    if is_dental_tenant(tenant):
        return True
    if category in {"clinica","clínica","saude","saúde","medico","médico","fisioterapia"}:
        return True
    subscription=active_subscription(tenant)
    if not subscription:
        return False
    plan=subscription.plan
    segments=set((plan.features or {}).get("segments", []))
    return bool(segments & {"saude","fisioterapia","physiotherapy","odontologia","medical","dentistry"}) or any(
        word in (plan.slug or "").lower() for word in ("fisio","medico","medical","odont","dental")
    )


def validate_professional_capacity(professional):
    from django.core.exceptions import ValidationError
    if not professional.tenant_id or not professional.active:
        return
    # Editing an existing active professional must not suspend legacy operation.
    if professional.pk and type(professional).objects.filter(pk=professional.pk,
            tenant_id=professional.tenant_id,active=True).exists():
        return
    # Dental clinics include one active dentist; extra seats require a paid addon.
    # Do not retroactively invalidate an existing active professional.
    if is_dental_tenant(professional.tenant):
        from .models import TenantModuleAddon
        paid=TenantModuleAddon.objects.filter(
            tenant=professional.tenant,
            module__slug="dental-professional-extra",
            status=TenantModuleAddon.Status.ACTIVE,
        ).values_list("quantity", flat=True).first() or 0
        allowed=1+paid
        active=professional.tenant.professionals.filter(active=True).count()
        if active>=allowed:
            raise ValidationError(
                f"O plano odontológico inclui 1 profissional. Limite atual: {allowed}. "
                "O gestor pode adicionar +1 profissional em Assinatura › Profissionais do plano; o valor entra na mensalidade."
            )
        return
    if getattr(professional,"is_manager",False):
        return  # vaga do gestor validada em validate_manager_professional
    capacity=professional_capacity(professional.tenant)
    if capacity["limit"] is not None and capacity["used"]>=capacity["limit"]:
        raise ValidationError(
            f"Limite de {capacity['limit']} profissionais ativos atingido. "
            "Desative um profissional ou, como gestor, adicione +1 profissional em Assinatura › Profissionais do plano."
        )


def arena_limit(tenant,key):
    """Zero/absent means unrestricted; explicit Master releases win over the plan."""
    override=(tenant.metadata or {}).get(f"{key}_limit_override")
    subscription=active_subscription(tenant)
    raw=(subscription.plan.features or {}).get(key) if subscription else None
    if override is not None:
        raw=override
    return int(raw) if not isinstance(raw,bool) and str(raw).isdigit() and int(raw)>0 else None


def validate_court_capacity(court):
    from django.core.exceptions import ValidationError
    if not court.tenant_id or not court.active:
        return
    if court.pk and type(court).objects.filter(pk=court.pk,tenant_id=court.tenant_id,active=True).exists():
        return
    limit=arena_limit(court.tenant,"courts")
    if limit is not None and court.tenant.sports_courts.filter(active=True).count()>=limit:
        label="quadra ativa" if limit==1 else "quadras ativas"
        raise ValidationError(f"Limite de {limit} {label} atingido. Desative uma quadra ou solicite uma liberação ao Master.")


def validate_reservation_capacity(tenant,start):
    from zoneinfo import ZoneInfo
    from datetime import datetime
    from django.core.exceptions import ValidationError
    from arena.models import Reservation
    limit=arena_limit(tenant,"reservations")
    if limit is None:
        return
    tz=ZoneInfo(tenant.timezone or "America/Recife")
    month=start.astimezone(tz)
    beginning=datetime(month.year,month.month,1,tzinfo=tz)
    end=datetime(month.year+1,1,1,tzinfo=tz) if month.month==12 else datetime(month.year,month.month+1,1,tzinfo=tz)
    used=Reservation.objects.filter(tenant=tenant,starts_at__gte=beginning,starts_at__lt=end,
        status__in=[Reservation.Status.PENDING_PAYMENT,Reservation.Status.CONFIRMED,Reservation.Status.COMPLETED]).count()
    if used>=limit:
        label="reserva" if limit==1 else "reservas"
        raise ValidationError(f"Limite de {limit} {label} neste mês atingido. Entre em contato com a arena para verificar uma liberação.")


MANAGER_ROLES={"owner","manager","tenant-admin","barber-manager"}


def validate_manager_professional(professional):
    """Gestor que atende: só em barbearias/salões e no máximo um por gestor cadastrado na empresa."""
    from django.core.exceptions import ValidationError
    if not getattr(professional,"is_manager",False) or not professional.tenant_id:
        return
    from core.barber_reception import is_barber_business
    if not is_barber_business(professional.tenant):
        raise ValidationError({"is_manager":"Disponível apenas para barbearias e salões."})
    if not professional.active:
        return
    from django.contrib.auth import get_user_model
    allowed=max(1,get_user_model().objects.filter(tenant_id=professional.tenant_id,is_active=True,role__in=MANAGER_ROLES).count())
    others=type(professional).objects.filter(tenant_id=professional.tenant_id,active=True,is_manager=True).exclude(pk=professional.pk).count()
    if others>=allowed:
        raise ValidationError({"is_manager":f"A empresa tem {allowed} acesso(s) de gestão; cada gestor pode ter um perfil de atendimento sem ocupar vaga."})
