from decimal import Decimal

from django.urls import reverse

from finance.models import Product

from .models import Bill, PurchaseOrder, Supplier
from .tests import ExtrasBase


class PurchaseTests(ExtrasBase):
    def test_suggested_order_received_updates_stock_and_creates_bill(self):
        self.turn_on("estoque", "contas_pagar")
        resin = Product.objects.create(tenant=self.tenant, kind="internal", name="Resina", sale_price=0, stock=Decimal("1"),
                                       minimum_stock=Decimal("5"), cost_price=Decimal("30"))
        supplier = Supplier.objects.create(tenant=self.tenant, name="Dental Sul", phone="81999990000")
        self.client.force_login(self.owner)
        self.client.post(reverse("extras-purchases"), {"action": "order", "supplier": supplier.pk, "suggest": "on"})
        order = PurchaseOrder.objects.get()
        self.assertEqual(order.items.get().quantity, Decimal("9"))
        page = self.client.get(reverse("extras-purchase-order", args=[order.pk]))
        self.assertContains(page, "wa.me/5581999990000")
        self.client.post(reverse("extras-purchase-order", args=[order.pk]), {"action": "send"})
        self.client.post(reverse("extras-purchase-order", args=[order.pk]), {"action": "receive"})
        resin.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(resin.stock, Decimal("10"))
        self.assertEqual(order.status, "received")
        self.assertEqual(Bill.objects.get().amount, Decimal("270.00"))
