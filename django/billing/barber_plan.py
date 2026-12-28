from decimal import Decimal

from .models import Module, TenantModuleAddon


BARBER_PLAN_SLUG = "segment-barbearia-salao"
BARBER_CATEGORIES = {"barbearia", "salao"}
TATTOO_PLAN_SLUG = "segment-tatuagem"
# Planos com uma unidade incluída e cobrança por filial, e o plano de cada categoria.
UNIT_PLAN_SLUGS = {BARBER_PLAN_SLUG, TATTOO_PLAN_SLUG}
CATEGORY_PLANS = {"barbearia": BARBER_PLAN_SLUG, "salao": BARBER_PLAN_SLUG, "tatuagem": TATTOO_PLAN_SLUG}
BARBER_MODULES = (
    "finance", "products", "stock", "packages", "loyalty", "waitlist",
    "behavior", "whatsapp",
)
ADDITIONAL_UNIT_PRICE_KEY = "additional_barber_unit_monthly_price"
ADDITIONAL_UNIT_MONTHLY_PRICE = "109.90"


def included_unit_pricing(subscription):
    if subscription is None:
        return None
    price = (subscription.commercial_snapshot or {}).get(ADDITIONAL_UNIT_PRICE_KEY)
    return Decimal(price) if price is not None else None


def start_barber_unit_billing(subscription):
    price = included_unit_pricing(subscription)
    if price is None:
        return
    module = Module.objects.get(slug="multiunit", active=True, per_unit_billing=True)
    TenantModuleAddon.objects.create(
        tenant=subscription.tenant, module=module,
        monthly_price=0, quantity=0, pricing_components=[str(price)],
        status=TenantModuleAddon.Status.ACTIVE,
        billing_mode=TenantModuleAddon.BillingMode.MERGED,
        started_at=subscription.started_at, next_billing_at=subscription.next_billing_at,
    )
