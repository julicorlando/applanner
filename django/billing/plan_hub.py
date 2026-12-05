"""Plano ApPlanner: um só lugar para pagar a mensalidade, mudar de plano e contratar profissionais."""
import hashlib
import logging
import secrets
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from .access import eligible_for_payment
from .breakdown import CYCLE_MONTHS, subscription_charge_breakdown
from .commercial_pricing import cycle_price
from .models import Payment, PixCharge, Plan, Subscription, SubscriptionModuleAdjustment

logger = logging.getLogger(__name__)
MANAGERS = {"owner", "tenant-admin", "manager"}
HUB_ROLES = MANAGERS | {"reception"}
SEGMENTS = ("barbearia", "arena", "auto", "saude")


def _subscription(tenant, lock=False):
    rows = Subscription.objects.filter(tenant=tenant).select_related("plan").order_by("-started_at", "-pk")
    return (rows.select_for_update() if lock else rows).first()


def tenant_segments(tenant):
    from .segment_access import segment_enabled
    return {s for s in SEGMENTS if segment_enabled(tenant, s)}


def upgrade_options(tenant, subscription):
    """Planos do catálogo, do mesmo segmento, mais completos (mais caros) que o atual."""
    if not subscription or subscription.status not in {"active", "trial"}:
        return []
    current = cycle_price(subscription.plan, subscription.billing_cycle)
    mine = tenant_segments(tenant)
    options = []
    for plan in Plan.objects.filter(active=True, public_visible=True, is_custom=False).exclude(pk=subscription.plan_id).order_by("sort_order", "name"):
        segments = set((plan.features or {}).get("segments") or [])
        if segments and mine and not segments & mine:
            continue
        price = cycle_price(plan, subscription.billing_cycle)
        if price > current:
            options.append({"plan": plan, "price": price, "difference": (price - current).quantize(Decimal("0.01")),
                            "new_total": (Decimal(subscription.contracted_price or current) + price - current).quantize(Decimal("0.01"))})
    return options


@transaction.atomic
def upgrade_plan(*, tenant, user, plan):
    if not user.is_active or user.tenant_id != tenant.pk or user.role not in MANAGERS:
        raise PermissionDenied("Somente o gestor pode mudar o plano.")
    subscription = _subscription(tenant, lock=True)
    option = next((o for o in upgrade_options(tenant, subscription) if o["plan"].pk == plan.pk), None)
    if not option:
        raise ValidationError("Este plano não está disponível como upgrade para a sua assinatura.")
    previous_plan = subscription.plan
    previous_total = Decimal(subscription.contracted_price or cycle_price(previous_plan, subscription.billing_cycle)).quantize(Decimal("0.01"))
    previous_base = subscription.base_contracted_price
    if previous_base is None:
        previous_base = cycle_price(previous_plan, subscription.billing_cycle)
    new_base = (Decimal(previous_base) + option["difference"]).quantize(Decimal("0.01"))
    new_total = (previous_total + option["difference"]).quantize(Decimal("0.01"))
    from .module_services import _gateway_for, invalidate_pending_subscription_charges
    from .payment_services import platform_provider
    adjustment = SubscriptionModuleAdjustment.objects.create(
        idempotency_key=hashlib.sha256(f"upgrade|{subscription.pk}|{plan.pk}|{secrets.token_hex(8)}".encode()).hexdigest(),
        public_id=secrets.token_hex(16), tenant=tenant, subscription=subscription, action="add",
        previous_amount=previous_total, new_amount=new_total, addon_monthly_price=option["difference"], created_by=user)
    gateway = _gateway_for(subscription)
    if gateway:
        platform_provider(gateway).update_subscription_amount(subscription.provider_subscription_id, new_total)
        adjustment.provider = "mercadopago"
        adjustment.provider_reference = subscription.provider_subscription_id
    subscription.plan = plan
    subscription.base_contracted_price = new_base
    subscription.contracted_price = new_total
    subscription.save(update_fields=["plan", "base_contracted_price", "contracted_price", "updated_at"])
    invalidate_pending_subscription_charges(subscription)
    adjustment.status = "applied"
    adjustment.applied_at = timezone.now()
    adjustment.save()
    from core.audit import append_audit
    append_audit(tenant=tenant, user=user, action="billing.plan.upgraded", entity_type="Subscription", entity_id=subscription.pk,
                 before={"plan": previous_plan.slug, "total": str(previous_total)}, after={"plan": plan.slug, "total": str(new_total)})
    return subscription


@login_required
@never_cache
def plan_hub(request):
    user = request.user
    if not user.tenant_id or user.role not in HUB_ROLES:
        raise PermissionDenied("Somente a gestão e a recepção acessam o plano do ApPlanner.")
    tenant = user.tenant
    manager = user.role in MANAGERS
    subscription = _subscription(tenant)
    if request.method == "POST" and request.POST.get("action") == "upgrade":
        try:
            plan = get_object_or_404(Plan, pk=request.POST.get("plan"), active=True)
            if request.POST.get("confirm") != "yes":
                raise ValidationError("Confirme o novo valor da mensalidade.")
            row = upgrade_plan(tenant=tenant, user=user, plan=plan)
            messages.success(request, f"Plano alterado para {plan.name}. Nova mensalidade: R$ {row.contracted_price}.")
        except (ValidationError, ValueError, RuntimeError) as exc:
            messages.error(request, " ".join(getattr(exc, "messages", [str(exc)])))
        return redirect("billing-plan-hub")
    from .reminders import billing_notice
    from .seat_self_service import summary as seats_summary
    pending_pix = (PixCharge.objects.filter(subscription=subscription, payment__status=Payment.Status.PENDING,
                                            payment__purpose="subscription", expires_at__gt=timezone.now())
                   .order_by("-created_at").first() if subscription else None)
    return render(request, "billing/plan_hub.html", {
        "subscription": subscription, "manager": manager,
        "breakdown": subscription_charge_breakdown(subscription) if subscription else None,
        "cycle_months": CYCLE_MONTHS.get(subscription.billing_cycle, 1) if subscription else 1,
        "notice": billing_notice(subscription, window=31) if subscription else None,
        "can_pay": bool(subscription and eligible_for_payment(subscription)), "pending_pix": pending_pix,
        "upgrades": upgrade_options(tenant, subscription), "seats": seats_summary(tenant),
    })
