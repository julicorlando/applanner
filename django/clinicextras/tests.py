from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from billing.models import Module, TenantModule
from finance.clinic_models import ClinicExpense, ClinicPaymentMethod
from scheduling.models import Customer, Professional
from tenants.models import Tenant, Unit

from . import features
from .models import Bill, PaymentLink, RepassRule
from .pix import brcode, crc16
from .views import create_link, pay_bill, repasse_map


class ExtrasBase(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Clínica Extra", slug="clinica-extra", category="odontologia")
        self.unit = Unit.objects.create(tenant=self.tenant, name="Unidade", is_primary=True)
        self.owner = User.objects.create_user(email="extra-owner@test.invalid", tenant=self.tenant, role="owner")
        self.reception = User.objects.create_user(email="extra-rec@test.invalid", tenant=self.tenant, role="reception")
        self.patient = Customer.objects.create(tenant=self.tenant, name="Paciente Extra", phone="5581999999999")
        module, _ = Module.objects.get_or_create(slug="finance", defaults={"name": "Financeiro", "active": True})
        TenantModule.objects.create(tenant=self.tenant, module=module, enabled=True)
        self.pix = ClinicPaymentMethod.objects.create(tenant=self.tenant, name="Pix", kind="pix")
        self.dentist = Professional.objects.create(tenant=self.tenant, name="Dr. Jairo")

    def turn_on(self, *keys):
        features.save(self.tenant, self.owner, {key: True for key in keys})
        self.tenant.refresh_from_db()


class FeatureFlagTests(ExtrasBase):
    def test_everything_off_by_default_and_pages_refuse(self):
        self.assertFalse(any(features.current(self.tenant).values()))
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("extras-bills")).status_code, 403)
        self.assertEqual(self.client.get(reverse("extras-hub")).status_code, 200)

    def test_only_manager_toggles(self):
        with self.assertRaises(PermissionDenied):
            features.save(self.tenant, self.reception, {"contas_pagar": True})
        self.client.force_login(self.owner)
        self.client.post(reverse("extras-features"), {"contas_pagar": "on"})
        self.tenant.refresh_from_db()
        self.assertTrue(features.enabled(self.tenant, "contas_pagar"))
        self.assertFalse(features.enabled(self.tenant, "convenios"))


class BillTests(ExtrasBase):
    def test_paying_bill_records_expense_and_creates_next_month(self):
        self.turn_on("contas_pagar")
        today = timezone.localdate()
        bill = Bill.objects.create(tenant=self.tenant, description="Aluguel", amount=Decimal("1500.00"), due_date=today,
                                   recurrence="monthly", created_by=self.owner)
        pay_bill(bill=bill, user=self.owner, method=self.pix, paid_on=today, unit=self.unit)
        bill.refresh_from_db()
        self.assertEqual(bill.status, "paid")
        self.assertTrue(ClinicExpense.objects.filter(pk=bill.expense_id).exists())
        nxt = Bill.objects.get(previous=bill)
        self.assertEqual(nxt.status, "open")
        self.assertGreater(nxt.due_date, today + timedelta(days=27))

    def test_page_create_and_alert(self):
        self.turn_on("contas_pagar")
        self.client.force_login(self.reception)
        response = self.client.post(reverse("extras-bills"), {"action": "create", "description": "Laboratório", "amount": "300.00",
                                                              "due_date": timezone.localdate().isoformat(), "recurrence": "none",
                                                              "category": "prosthetist"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Bill.objects.get().category, "prosthetist")
        self.assertContains(self.client.get(reverse("clinic-finance-desk")), "conta(s) a pagar vencendo")


class RepasseTests(ExtrasBase):
    def test_percent_saved_and_exposed_only_when_on(self):
        RepassRule.objects.create(tenant=self.tenant, professional=self.dentist, dentist_percent=Decimal("40"))
        self.assertEqual(repasse_map(self.tenant), {})
        self.turn_on("repasse")
        self.assertEqual(repasse_map(self.tenant), {str(self.dentist.pk): 40.0})
        self.client.force_login(self.owner)
        self.client.post(reverse("extras-repasse"), {f"p{self.dentist.pk}": "55,5"})
        self.assertEqual(RepassRule.objects.get().dentist_percent, Decimal("55.50"))


class PixTests(ExtrasBase):
    def test_crc_matches_central_bank_example(self):
        payload = ("00020126580014br.gov.bcb.pix0136123e4567-e12b-12d1-a456-4266554400005204000053039865802BR5913Fulano de Tal"
                   "6008BRASILIA62070503***6304")
        self.assertEqual(crc16(payload), "1D3D")
        code = brcode(key="81 98939-0062", kind="phone", name="Clínica Ação", city="Carpina", amount=Decimal("80.5"))
        self.assertIn("+5581989390062", code)
        self.assertIn("540580.50", code)
        self.assertEqual(code[-4:], crc16(code[:-4]))

    def test_link_flow_public_page(self):
        self.turn_on("cobranca_link")
        self.tenant.metadata = {**self.tenant.metadata, "pix_link": {"key": "+5581989390062", "key_kind": "phone", "name": "Clinica", "city": "Recife"}}
        self.tenant.save()
        row = create_link(tenant=self.tenant, user=self.reception, amount="150,00", description="Parcela 2", customer=self.patient)
        self.assertEqual(row.amount, Decimal("150.00"))
        page = self.client.get(reverse("extras-pix-public", args=[row.token]))
        self.assertContains(page, "br.gov.bcb.pix")
        self.assertContains(page, "<svg")
        self.client.force_login(self.reception)
        self.client.post(reverse("extras-payment-links"), {"action": "paid", "link": row.pk})
        row.refresh_from_db()
        self.assertEqual(row.status, PaymentLink.Status.PAID)
        self.assertContains(self.client.get(reverse("extras-pix-public", args=[row.token])), "Pagamento confirmado")
