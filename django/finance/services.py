from decimal import Decimal
import hashlib
import json

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    FinancialTransaction,
    Product,
    ProductStockMovement,
    ProfessionalCommission,
    Sale,
    SaleItem,
)


def _money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


@transaction.atomic
def create_sale(
    *,
    tenant,
    user,
    items,
    payment_method,
    unit=None,
    customer=None,
    professional=None,
    discount=Decimal("0"),
    idempotency_key="",
):
    if not items:
        raise ValidationError("A venda precisa ter ao menos um item.")

    idempotency_key=(idempotency_key or "").strip()
    if len(idempotency_key)>100:
        raise ValidationError("Chave de idempotência inválida.")

    raw_items=list(items)
    fingerprint=hashlib.sha256(
        json.dumps({
            "items":[
                {
                    "product_id":int(item["product_id"]),
                    "quantity":str(item.get("quantity") or 0),
                    "unit_price":str(item.get("unit_price") or ""),
                    "discount":str(item.get("discount") or 0),
                }
                for item in raw_items
            ],
            "payment_method":payment_method or "",
            "unit_id":getattr(unit,"pk",None),
            "customer_id":getattr(customer,"pk",None),
            "professional_id":getattr(professional,"pk",None),
            "discount":str(discount or 0),
        },sort_keys=True,separators=(",",":"),default=str).encode("utf-8")
    ).hexdigest()

    if idempotency_key:
        existing=Sale.objects.filter(tenant=tenant,idempotency_key=idempotency_key).first()
        if existing:
            if existing.idempotency_fingerprint and existing.idempotency_fingerprint!=fingerprint:
                raise ValidationError("Esta chave de idempotência já foi usada em outra venda.")
            return existing

    product_ids=sorted({int(item["product_id"]) for item in raw_items})
    locked_products={
        product.pk:product for product in Product.objects.select_for_update().filter(
            pk__in=product_ids,tenant=tenant,active=True
        ).order_by("pk")
    }
    if len(locked_products)!=len(product_ids):
        raise ValidationError("Um ou mais produtos não foram encontrados.")
    from core.barber_reception import assigned_unit, is_barber_reception
    if is_barber_reception(user):
        assigned = assigned_unit(user)
        if (not assigned or assigned.tenant_id != tenant.pk or unit != assigned
                or any(product.unit_id not in (None, assigned.pk) for product in locked_products.values())):
            raise ValidationError("A venda deve usar os produtos disponíveis na sua unidade.")

    # A segunda checagem acontece depois do lock dos produtos. Em duas requisições
    # simultâneas com a mesma chave, a segunda só prossegue depois da primeira.
    if idempotency_key:
        existing=Sale.objects.filter(tenant=tenant,idempotency_key=idempotency_key).first()
        if existing:
            if existing.idempotency_fingerprint and existing.idempotency_fingerprint!=fingerprint:
                raise ValidationError("Esta chave de idempotência já foi usada em outra venda.")
            return existing

    normalized=[]
    subtotal=Decimal("0")
    for raw in raw_items:
        product=locked_products[int(raw["product_id"])]
        if product.kind != "retail":
            raise ValidationError("Insumos de uso interno não podem ser vendidos.")
        quantity=Decimal(str(raw.get("quantity") or 0))
        if quantity<=0:
            raise ValidationError("Quantidade deve ser maior que zero.")
        if product.stock<quantity:
            raise ValidationError(f"Estoque insuficiente para {product.name}.")

        unit_price=_money(raw.get("unit_price",product.sale_price))
        item_discount=_money(raw.get("discount",0))
        gross=(quantity*unit_price).quantize(Decimal("0.01"))
        total=gross-item_discount
        if total<0:
            raise ValidationError("Desconto do item não pode superar o valor bruto.")

        normalized.append((product,quantity,unit_price,item_discount,total))
        subtotal+=total

    discount=_money(discount)
    total=_money(subtotal-discount)
    if total<0:
        raise ValidationError("Desconto total inválido.")

    sale=Sale.objects.create(
        tenant=tenant,
        unit=unit,
        professional=professional,
        customer=customer,
        user=user,
        subtotal=_money(subtotal),
        discount=discount,
        total=total,
        payment_method=payment_method,
        idempotency_key=idempotency_key,
        idempotency_fingerprint=fingerprint if idempotency_key else "",
    )

    allocated=Decimal("0")
    for index,(product,quantity,unit_price,item_discount,item_total) in enumerate(normalized):
        commission=Decimal("0")
        rate=None
        if professional:
            if product.commission_type==Product.CommissionType.PERCENT:
                rate=product.commission_value
                commission=(item_total*rate/Decimal("100")).quantize(Decimal("0.01"))
            elif product.commission_type==Product.CommissionType.FIXED:
                commission=_money(product.commission_value)

        from .commission_engine import calculate,save_snapshot
        net_gross=_money(total-allocated) if index==len(normalized)-1 else _money(item_total*total/subtotal) if subtotal else Decimal(0)
        allocated+=net_gross
        result=calculate(tenant=tenant,professional=professional,gross=net_gross,product=product) if professional else None
        if result:
            commission=result[0]
            rate=Decimal(result[1]['rate'])
        item=SaleItem.objects.create(
            sale=sale,
            product=product,
            quantity=quantity,
            unit_price=unit_price,
            discount=item_discount,
            total=item_total,
            cost_snapshot=product.cost_price,
            commission_amount_snapshot=commission,
        )

        product.stock=product.stock-quantity
        product.save(update_fields=["stock","updated_at"])

        ProductStockMovement.objects.create(
            tenant=tenant,
            product=product,
            sale=sale,
            type=ProductStockMovement.Type.SALE,
            quantity=-quantity,
            balance_after=product.stock,
            user=user,
            reason=f"Venda #{sale.pk}",
        )

        if professional and (commission>0 or result):
            commission_row=ProfessionalCommission.objects.create(
                tenant=tenant,
                professional=professional,
                source_type="product",
                source_id=item.pk,
                gross_amount=net_gross if result else item_total,
                rate_percent=rate,
                commission_amount=commission,
            )
            save_snapshot(commission_row,result)

    FinancialTransaction.objects.create(
        tenant=tenant,
        unit=unit or (professional.unit if professional and professional.unit_id else None),
        type=FinancialTransaction.Type.INCOME,
        description=f"Venda #{sale.pk}",
        amount=total,
        payment_method=payment_method,
        competence_at=timezone.localdate(),
        status=FinancialTransaction.Status.PAID,
        idempotency_key=f"sale:{sale.pk}",
        source_type="sale",
        source_id=sale.pk,
        paid_at=timezone.now(),
    )

    if discount>0 or any(item[3]>0 for item in normalized):
        from core.audit import append_audit
        append_audit(
            tenant=tenant,user=user,action="SALE_WITH_DISCOUNT",
            entity_type="finance.Sale",entity_id=sale.pk,
            before=None,
            after={
                "subtotal":str(sale.subtotal),"sale_discount":str(sale.discount),
                "total":str(sale.total),
                "item_discounts":[str(item[3]) for item in normalized],
            },
        )
    return sale


@transaction.atomic
def cancel_sale(*,sale,user,reason):
    sale=Sale.objects.select_for_update(of=("self",)).select_related("tenant").get(pk=sale.pk)
    if sale.status==Sale.Status.CANCELLED:
        return sale

    list(Product.objects.select_for_update().filter(tenant=sale.tenant,pk__in=sale.items.values("product_id")).order_by("pk"))
    for item in sale.items.select_related("product").order_by("product_id"):
        product=Product.objects.select_for_update().get(pk=item.product_id)
        product.stock=product.stock+item.quantity
        product.save(update_fields=["stock","updated_at"])
        ProductStockMovement.objects.create(
            tenant=sale.tenant,
            product=product,
            sale=sale,
            type=ProductStockMovement.Type.SALE_REVERSAL,
            quantity=item.quantity,
            balance_after=product.stock,
            user=user,
            reason=f"Cancelamento da venda #{sale.pk}: {reason}"[:500],
        )
        ProfessionalCommission.objects.filter(
            tenant=sale.tenant,
            source_type="product",
            source_id=item.pk,
            status=ProfessionalCommission.Status.PENDING,
        ).update(status=ProfessionalCommission.Status.REVERSED)

    FinancialTransaction.objects.filter(
        tenant=sale.tenant,
        source_type="sale",
        source_id=sale.pk,
    ).update(status=FinancialTransaction.Status.CANCELLED,updated_at=timezone.now())

    sale.status=Sale.Status.CANCELLED
    sale.cancel_reason=reason[:500]
    sale.cancelled_by=user
    sale.cancelled_at=timezone.now()
    sale.save(update_fields=["status","cancel_reason","cancelled_by","cancelled_at"])
    return sale


@transaction.atomic
def open_cash_session(*,tenant,user,opening_amount=0,unit=None,notes=""):
    from .models import CashSession
    from tenants.models import Unit,Tenant
    if unit:
        if unit.tenant_id != tenant.pk:
            raise ValidationError("A unidade pertence a outra empresa.")
        Unit.objects.select_for_update().get(pk=unit.pk,tenant=tenant)
    else:
        Tenant.objects.select_for_update().get(pk=tenant.pk)
    if CashSession.objects.filter(tenant=tenant,unit=unit,status=CashSession.Status.OPEN).exists():
        raise ValidationError("Já existe um caixa aberto para esta unidade.")
    return CashSession.objects.create(
        tenant=tenant,unit=unit,opened_by=user,opening_amount=_money(opening_amount),
        opened_at=timezone.now(),notes=notes[:500],
    )


@transaction.atomic
def close_cash_session(*,session,user,closing_amount,notes=""):
    from .models import CashSession
    session=CashSession.objects.select_for_update().get(pk=session.pk)
    if session.status!=CashSession.Status.OPEN:
        raise ValidationError("Caixa já está fechado.")
    from .advanced_services import cash_balance
    expected=cash_balance(session)
    closing=_money(closing_amount)
    session.closing_amount=closing
    session.expected_amount=expected
    session.difference_amount=_money(closing-expected)
    session.closed_by=user
    session.closed_at=timezone.now()
    session.status=CashSession.Status.CLOSED
    if notes:
        session.notes=(session.notes+"\n"+notes).strip()[:500]
    session.save()
    return session


@transaction.atomic
def pay_commission(*,commission,user):
    commission=ProfessionalCommission.objects.select_for_update().get(pk=commission.pk)
    if commission.status!=ProfessionalCommission.Status.PENDING:
        raise ValidationError("Comissão não está pendente.")
    commission.status=ProfessionalCommission.Status.PAID
    commission.paid_at=timezone.now()
    commission.paid_by=user
    commission.save(update_fields=["status","paid_at","paid_by","updated_at"])
    FinancialTransaction.objects.get_or_create(
        tenant=commission.tenant,
        idempotency_key=f"commission:{commission.pk}",
        defaults={
            "unit":commission.professional.unit,
            "source_type":"professional_commission","source_id":commission.pk,
            "type":FinancialTransaction.Type.EXPENSE,
            "description":f"Comissão · {commission.professional.name}",
            "amount":commission.commission_amount,
            "status":FinancialTransaction.Status.PAID,
            "competence_at":timezone.localdate(),
            "paid_at":timezone.now(),
        },
    )
    return commission
