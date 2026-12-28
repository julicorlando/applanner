"""Gestor adiciona +1 profissional e o valor entra automaticamente na mensalidade.

Sem aprovação do Master e sem cobrança avulsa: o adicional é somado ao valor da
assinatura (e no Mercado Pago, quando a assinatura é recorrente) e passa a valer
na próxima cobrança.
"""
import secrets
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from .breakdown import CYCLE_MONTHS
from .entitlements import is_dental_tenant, professional_capacity
from .models import Module, ModuleRequest, Subscription, TenantModuleAddon
from .module_services import activate_module_request, cancel_module_addon, module_monthly_price

MANAGERS = {"owner", "tenant-admin", "manager"}


def seat_module(tenant):
    slug = "dental-professional-extra" if is_dental_tenant(tenant) else "professional-extra"
    return Module.objects.filter(slug=slug).first()


def _subscription(tenant):
    return (Subscription.objects.filter(tenant=tenant, status__in=["active", "trial", "past_due"])
            .select_related("plan").order_by("-started_at", "-pk").first())


def summary(tenant):
    module = seat_module(tenant)
    subscription = _subscription(tenant)
    price = module_monthly_price(module, tenant) if module and module.addon_monthly_price is not None else None
    months = CYCLE_MONTHS.get(subscription.billing_cycle, 1) if subscription else 1
    current = Decimal(subscription.contracted_price or 0).quantize(Decimal("0.01")) if subscription else Decimal("0.00")
    addon = TenantModuleAddon.objects.filter(tenant=tenant, module=module, status="active").first() if module else None
    capacity = professional_capacity(tenant, subscription)
    available = bool(module and module.active and module.addon_sellable and price and price > 0
                     and subscription and subscription.status in {"active", "trial"})
    return {
        "module": module, "subscription": subscription, "price": price, "months": months,
        "cycle_label": subscription.get_billing_cycle_display().lower() if subscription else "",
        "current_total": current, "new_total": (current + (price or 0) * months).quantize(Decimal("0.01")),
        "addon": addon, "extras": addon.quantity if addon else 0, "capacity": capacity, "available": available,
        "can_remove": bool(addon and addon.quantity and capacity.get("available", 0) >= 1),
    }


def add_professional_seat(*, tenant, user):
    if not user.is_active or user.tenant_id != tenant.pk or user.role not in MANAGERS:
        raise PermissionDenied("Somente o gestor da clínica pode adicionar profissionais ao plano.")
    info = summary(tenant)
    module, subscription = info["module"], info["subscription"]
    if not subscription:
        raise ValidationError("A empresa não tem uma assinatura ativa.")
    if subscription.status == "past_due":
        raise ValidationError("Regularize a mensalidade em atraso antes de adicionar profissionais.")
    if not info["available"]:
        raise ValidationError("O adicional de profissional ainda não tem preço definido. Fale com o suporte.")
    if TenantModuleAddon.objects.filter(tenant=tenant, module=module, status="past_due").exists():
        raise ValidationError("Há um adicional com pendência financeira. Fale com o suporte.")
    row = ModuleRequest.objects.create(
        public_id=secrets.token_hex(16), tenant=tenant, module=module, requested_by=user, quantity=1,
        quoted_monthly_price=info["price"], status=ModuleRequest.Status.APPROVED, reviewed_by=user,
        reviewed_at=timezone.now(), tenant_note="+1 profissional contratado pelo gestor",
        master_note="Autoatendimento: valor incluído na mensalidade",
    )
    adjustment = activate_module_request(module_request=row, user=user, self_service=True)
    if adjustment.status != "applied":
        raise ValidationError("Não foi possível atualizar a mensalidade agora. Nada foi alterado; tente de novo em instantes.")
    from core.audit import append_audit
    append_audit(tenant=tenant, user=user, action="billing.professional_seat.added", entity_type="ModuleRequest",
                 entity_id=row.pk, after={"monthly_price": str(info["price"]), "new_total": str(adjustment.new_amount)})
    return adjustment


def remove_professional_seat(*, tenant, user):
    if not user.is_active or user.tenant_id != tenant.pk or user.role not in MANAGERS:
        raise PermissionDenied("Somente o gestor da clínica pode remover profissionais do plano.")
    info = summary(tenant)
    if not info["addon"]:
        raise ValidationError("Não há profissional adicional contratado.")
    if not info["can_remove"]:
        raise ValidationError("Todas as vagas estão em uso. Inative um profissional antes de remover a vaga.")
    return cancel_module_addon(addon=info["addon"], user=user)
