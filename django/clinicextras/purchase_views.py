from decimal import Decimal
from datetime import date
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from core.audit import append_audit
from . import features
from .common import clinic_tenant
from .models import Bill, PurchaseOrder, PurchaseOrderItem, Supplier
from .ops_views import _dec


def _qty(value):
    return f"{value:f}".rstrip("0").rstrip(".") if value is not None else "0"


@transaction.atomic
def receive_order(*, order, user):
    from .stock import move
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if order.status not in {PurchaseOrder.Status.SENT, PurchaseOrder.Status.DRAFT}:
        raise ValidationError("Este pedido já foi recebido ou cancelado.")
    if not order.items.exists():
        raise ValidationError("O pedido não tem itens.")
    for item in order.items.select_related("product"):
        move(tenant=order.tenant, product=item.product, quantity=item.quantity, user=user, kind="entry",
             reason=f"Pedido de compra #{order.pk} · {order.supplier.name}")
        if item.unit_cost:
            item.product.cost_price = item.unit_cost
            item.product.save(update_fields=["cost_price", "updated_at"])
    order.status, order.received_at = PurchaseOrder.Status.RECEIVED, timezone.now()
    total = order.total
    if total and features.enabled(order.tenant, "contas_pagar") and not order.bill_id:
        order.bill = Bill.objects.create(tenant=order.tenant, description=f"Pedido #{order.pk} · {order.supplier.name}"[:160],
                                         category="supplies", amount=total, due_date=timezone.localdate(), created_by=user,
                                         notes="Gerada ao receber o pedido de compra; ajuste o vencimento se necessário.")
    order.save(update_fields=["status", "received_at", "bill"])
    append_audit(tenant=order.tenant, user=user, action="clinic.purchase.received", entity_type="PurchaseOrder", entity_id=order.pk,
                 after={"total": str(total)})
    return order


@login_required
@never_cache
def purchases(request):
    tenant = clinic_tenant(request, feature="estoque", managers_only=True)
    from finance.models import Product
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "supplier":
                name = " ".join((request.POST.get("name") or "").split())[:120]
                if not name:
                    raise ValidationError("Informe o nome do fornecedor.")
                Supplier.objects.create(tenant=tenant, name=name, phone=(request.POST.get("phone") or "")[:30],
                                        email=(request.POST.get("email") or "")[:254], notes=(request.POST.get("notes") or "")[:300])
                messages.success(request, "Fornecedor cadastrado.")
            elif action == "order":
                supplier = get_object_or_404(Supplier, pk=request.POST.get("supplier") or 0, tenant=tenant, active=True)
                order = PurchaseOrder.objects.create(tenant=tenant, supplier=supplier, created_by=request.user)
                if request.POST.get("suggest") == "on":
                    for product in Product.objects.filter(tenant=tenant, kind="internal", active=True):
                        if product.stock <= product.minimum_stock:
                            need = max(product.minimum_stock * 2 - product.stock, Decimal("1"))
                            PurchaseOrderItem.objects.create(order=order, product=product, quantity=need, unit_cost=product.cost_price)
                return redirect(reverse("extras-purchase-order", args=[order.pk]))
            else:
                raise PermissionDenied
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("extras-purchases")
    return render(request, "clinicextras/purchases.html", {
        "suppliers": Supplier.objects.filter(tenant=tenant, active=True),
        "orders": PurchaseOrder.objects.filter(tenant=tenant).select_related("supplier").prefetch_related("items")[:100],
        "low": Product.objects.filter(tenant=tenant, kind="internal", active=True).count(),
    })


@login_required
@never_cache
def purchase_order(request, pk):
    tenant = clinic_tenant(request, feature="estoque", managers_only=True)
    from finance.models import Product
    order = get_object_or_404(PurchaseOrder.objects.select_related("supplier"), pk=pk, tenant=tenant)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "item":
                if order.status != "draft":
                    raise ValidationError("Só dá para mudar itens enquanto o pedido está em montagem.")
                product = get_object_or_404(Product, pk=request.POST.get("product") or 0, tenant=tenant, kind="internal")
                PurchaseOrderItem.objects.create(order=order, product=product, quantity=_dec(request.POST.get("quantity"), "0.001"),
                                                 unit_cost=_dec(request.POST.get("unit_cost") or "0", "0.01", True))
            elif action == "item-delete":
                if order.status != "draft":
                    raise ValidationError("O pedido já foi feito.")
                order.items.filter(pk=request.POST.get("item") or 0).delete()
            elif action == "send":
                if not order.items.exists():
                    raise ValidationError("Inclua os itens antes de fazer o pedido.")
                order.status, order.sent_at = "sent", timezone.now()
                raw = request.POST.get("expected_date")
                order.expected_date = date.fromisoformat(raw) if raw else None
                order.save(update_fields=["status", "sent_at", "expected_date"])
                messages.success(request, "Pedido marcado como feito. Envie ao fornecedor pelo WhatsApp se quiser.")
            elif action == "receive":
                receive_order(order=order, user=request.user)
                messages.success(request, "Pedido recebido: o estoque foi atualizado" + (" e a conta a pagar foi criada." if order.bill_id or features.enabled(tenant, "contas_pagar") else "."))
            elif action == "cancel":
                if order.status == "received":
                    raise ValidationError("Pedido já recebido.")
                order.status = "cancelled"
                order.save(update_fields=["status"])
            else:
                raise PermissionDenied
        except ValueError:
            messages.error(request, "Data inválida.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect(reverse("extras-purchase-order", args=[order.pk]))
    items = list(order.items.select_related("product"))
    lines = [f"- {_qty(i.quantity)} {i.product.unit_label} de {i.product.name}" for i in items]
    text = f"Olá! Pedido da {tenant.name}:\n" + "\n".join(lines) + "\nPodem confirmar valor e prazo de entrega? Obrigado!"
    from communications.phone import whatsapp_number
    phone = whatsapp_number(order.supplier.phone) if order.supplier.phone else ""
    return render(request, "clinicextras/purchase_order.html", {
        "order": order, "items": items, "products": Product.objects.filter(tenant=tenant, kind="internal", active=True).order_by("name"),
        "whatsapp": f"https://wa.me/{phone}?text={quote(text)}" if phone else f"https://wa.me/?text={quote(text)}", "today": timezone.localdate(),
    })
