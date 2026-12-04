"""Estoque de materiais da clínica (usa os insumos do Financeiro) com baixa automática por procedimento."""
import logging
import unicodedata
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from core.audit import append_audit
from . import features
from .models import ProcedureMaterial, StockConsumption

logger = logging.getLogger(__name__)


def _norm(text):
    return unicodedata.normalize("NFKD", (text or "").lower()).encode("ascii", "ignore").decode()


@transaction.atomic
def move(*, tenant, product, quantity, user, kind, reason=""):
    """kind: entry (entrada), out (baixa manual) ou adjust (contagem: quantidade = novo saldo)."""
    from finance.models import Product, ProductStockMovement
    product = Product.objects.select_for_update().get(pk=product.pk, tenant=tenant)
    quantity = Decimal(quantity).quantize(Decimal("0.001"))
    if kind == "adjust":
        if quantity < 0:
            raise ValidationError("O saldo contado não pode ser negativo.")
        delta = quantity - product.stock
    else:
        if quantity <= 0:
            raise ValidationError("Informe uma quantidade maior que zero.")
        delta = quantity if kind == "entry" else -quantity
    product.stock += delta
    product.save(update_fields=["stock", "updated_at"])
    ProductStockMovement.objects.create(tenant=tenant, product=product, type="entry" if kind == "entry" else "adjustment",
                                        quantity=delta, balance_after=product.stock, user=user, reason=reason[:500])
    append_audit(tenant=tenant, user=user, action=f"clinic.stock.{kind}", entity_type="Product", entity_id=product.pk,
                 after={"delta": str(delta), "balance": str(product.stock)})
    return product


def consume_for_evolution(evolution, user=None):
    """Chamado ao finalizar a evolução. Nunca impede o atendimento: falhas só ficam no log."""
    try:
        tenant = evolution.tenant
        if not features.enabled(tenant, "estoque"):
            return 0
        from core.crypto import decrypt_text
        text = _norm(decrypt_text(evolution.procedure_encrypted) if evolution.procedure_encrypted else "")
        if not text:
            return 0
        actor = user or evolution.created_by
        count = 0
        for rule in ProcedureMaterial.objects.filter(tenant=tenant, product__active=True).select_related("product"):
            if _norm(rule.procedure).strip() and _norm(rule.procedure).strip() in text:
                try:
                    with transaction.atomic():
                        StockConsumption.objects.create(tenant=tenant, rule=rule, product=rule.product,
                                                        evolution_id=evolution.pk, quantity=rule.quantity)
                        move(tenant=tenant, product=rule.product, quantity=rule.quantity, user=actor, kind="out",
                             reason=f"Baixa automática: {rule.procedure} (evolução #{evolution.pk})")
                    count += 1
                except IntegrityError:
                    continue
        return count
    except Exception:  # estoque nunca bloqueia o prontuário
        logger.exception("Falha na baixa automática de estoque da evolução %s", getattr(evolution, "pk", None))
        return 0
