from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from finance.models import Product
from healthcare import test_dental_assessments as dental
from healthcare.evolution_models import DentalEvolution

from . import features
from .models import InsuranceGuide, InsurancePlan, ProcedureMaterial, RecallDelivery
from .recall import candidates
from .stock import consume_for_evolution


class OperationsTests(TestCase):
    create = dental.DentalAssessmentTests.create

    def setUp(self):
        dental.DentalAssessmentTests.setUp(self)
        features.save(self.tenant, self.owner, {"convenios": True, "estoque": True, "recall": True})
        self.tenant.refresh_from_db()

    def test_insurance_guide_with_glosa_becomes_partial(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("extras-insurance"), {"action": "plan", "name": "OdontoPrev", "payment_days": 30, "active": "on"})
        plan = InsurancePlan.objects.get()
        self.client.post(reverse("extras-insurance-plan", args=[plan.pk]), {"action": "procedure", "name": "Restauração", "price": "45,00"})
        self.client.post(reverse("extras-insurance"), {"action": "guide", "plan": plan.pk, "customer": self.patient.pk,
                                                         "issued_on": date.today().isoformat()})
        guide = InsuranceGuide.objects.get()
        url = reverse("extras-insurance-guide", args=[guide.pk])
        self.client.post(url, {"action": "item", "procedure": plan.procedures.get().pk, "tooth": "46"})
        self.client.post(url, {"action": "item", "name": "Profilaxia", "amount": "30"})
        self.client.post(url, {"action": "send", "number": "123"})
        guide.refresh_from_db()
        self.assertEqual(guide.status, "sent")
        self.assertEqual(guide.total, Decimal("75.00"))
        first = guide.items.order_by("pk").first()
        self.client.post(url, {"action": "pay", f"glosa_{first.pk}": "45,00", f"motivo_{first.pk}": "Sem raio X"})
        guide.refresh_from_db()
        self.assertEqual(guide.status, "partial")
        self.assertEqual(guide.paid_amount, Decimal("30.00"))

    def test_finalized_evolution_consumes_stock_once(self):
        product = Product.objects.create(tenant=self.tenant, kind="internal", name="Resina A2", sale_price=0, stock=Decimal("5"))
        ProcedureMaterial.objects.create(tenant=self.tenant, procedure="restauração", product=product, quantity=Decimal("1"))
        evolution = DentalEvolution(tenant=self.tenant, customer=self.patient, professional=self.professional, tooth="46",
                                    clinical_date=date.today(), author_name="Dra", created_by=self.doctor, pk=987654)
        from core.crypto import encrypt_text
        evolution.procedure_encrypted = encrypt_text("Restauração classe II")
        self.assertEqual(consume_for_evolution(evolution, self.doctor), 1)
        self.assertEqual(consume_for_evolution(evolution, self.doctor), 0)
        product.refresh_from_db()
        self.assertEqual(product.stock, Decimal("4"))

    def test_stock_page_and_recall_page_render(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("extras-stock"), {"action": "material", "name": "Anestésico", "unit_label": "tubete",
                                                     "minimum": "10", "initial": "3"})
        page = self.client.get(reverse("extras-stock"))
        self.assertContains(page, "Abaixo do mínimo")
        self.assertEqual(self.client.get(reverse("extras-recall")).status_code, 200)
        self.assertEqual(candidates(self.tenant), [])
        self.assertFalse(RecallDelivery.objects.exists())
