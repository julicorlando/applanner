from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from barber.models import BarberQueueEntry
from finance.models import CashSession, Product, Sale
from legal.models import LegalDocument
from legal.use_policy import blocks_for
from scheduling.models import Appointment, Customer, Professional, ProfessionalAvailability, Service
from tenants.models import Tenant, Unit


class BarberReceptionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = Tenant.objects.create(name="Barbearia Teste", slug="barber-test", category="barbearia")
        cls.unit = Unit.objects.create(tenant=cls.tenant, name="Centro", is_primary=True)
        cls.other = Unit.objects.create(tenant=cls.tenant, name="Segundo Local")
        users = get_user_model().objects
        cls.owner = users.create_user(email="barber-owner@example.com", tenant=cls.tenant, role="owner")
        cls.reception = users.create_user(email="barber-front@example.com", tenant=cls.tenant,
                                          role="reception", reception_unit=cls.unit)
        cls.customer = Customer.objects.create(tenant=cls.tenant, registered_unit=cls.unit,
                                               name="Cliente da Unidade", phone="5581999123001")
        cls.other_customer = Customer.objects.create(tenant=cls.tenant, registered_unit=cls.other,
                                                     name="Cliente da Outra", phone="5581999123002")
        cls.service = Service.objects.create(tenant=cls.tenant, name="Corte", price=40, duration_minutes=30)
        cls.pro = Professional.objects.create(tenant=cls.tenant, unit=cls.unit, name="Barbeiro Centro")
        cls.other_pro = Professional.objects.create(tenant=cls.tenant, unit=cls.other, name="Barbeiro Filial")

    def test_acknowledgements_use_barbershop_words(self):
        document = LegalDocument(version="1.0")
        statements = str(blocks_for(self.owner, document))
        self.assertIn("A Barbearia", statements)
        self.assertIn("clientes", statements)
        self.assertNotIn("A Clínica", statements)

    def test_inline_queue_creates_customer_and_entry_together(self):
        self.client.force_login(self.owner)
        url = reverse("portal-resource-create", args=["barbearia", "fila"])
        self.assertContains(self.client.get(url), "Novo cliente")
        data = {"service": self.service.pk, "status": "waiting", "priority": 0,
                "customer_name": "Cliente na Fila", "customer_phone": "81999123003"}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, getattr(response, "context", ""))
        entry = BarberQueueEntry.objects.get()
        self.assertEqual(entry.customer.name, data["customer_name"])
        self.assertEqual(entry.customer.registered_unit, self.unit)
        self.assertFalse(entry.customer.consent_marketing)
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(BarberQueueEntry.objects.count(), 1)

    def test_search_and_schedule_reception_never_cross_units(self):
        self.client.force_login(self.reception)
        home = self.client.get(reverse("reception-panel"))
        self.assertContains(home, "Agendamentos de hoje")
        self.assertNotContains(home, "Funil de agendamento")
        self.assertNotContains(home, "Comissões")
        search = self.client.get(reverse("operation-search"), {"q": "Cliente da"})
        self.assertContains(search, "Cliente da Unidade")
        self.assertNotContains(search, "Cliente da Outra")
        booking = reverse("portal-resource-create", args=["agenda", "agendamentos"])
        self.assertContains(search, f"{booking}?customer={self.customer.pk}")
        self.assertEqual(self.client.get(booking, {"unit": self.other.pk}).status_code, 403)
        self.assertEqual(self.client.get(reverse("finance-commissions")).status_code, 403)
        self.assertEqual(self.client.get(reverse("customer-history", args=[self.other_customer.pk])).status_code, 403)

        from zoneinfo import ZoneInfo
        start = (timezone.now().astimezone(ZoneInfo("America/Recife")) + timedelta(days=1)).replace(
            hour=10, minute=0, second=0, microsecond=0,
        )
        ProfessionalAvailability.objects.create(tenant=self.tenant, professional=self.pro,
                                                 weekday=start.isoweekday(), start_time=time(8), end_time=time(18))
        response = self.client.get(reverse("availability"), {
            "service_id": self.service.pk, "professional_id": self.other_pro.pk, "date": start.date(),
        })
        self.assertEqual(response.status_code, 403)
        data = {"unit": self.other.pk, "professional": self.pro.pk, "customer": self.customer.pk,
                "service": self.service.pk, "status": "confirmed", "source": "internal",
                "starts_at": start.isoformat()}
        response = self.client.post(booking, data)
        self.assertEqual(response.status_code, 302, getattr(response, "context", ""))
        self.assertEqual(Appointment.objects.get().unit, self.unit)

    def test_manager_assigns_existing_profile_and_multiunit_has_no_default(self):
        get_user_model().objects.filter(pk=self.reception.pk).update(reception_unit=None)
        self.client.force_login(self.reception)
        self.assertContains(self.client.get(reverse("reception-panel")), "vincular seu acesso")
        self.assertEqual(self.client.get(reverse("finance-cash")).status_code, 403)
        self.client.force_login(self.owner)
        team = reverse("reception-access")
        self.assertContains(self.client.get(team), "Unidade da recepção")
        response = self.client.post(team, {"action": "assign-unit", "user": self.reception.pk, "unit": self.other.pk})
        self.assertEqual(response.status_code, 302)
        self.reception.refresh_from_db()
        self.assertEqual(self.reception.reception_unit, self.other)

    def test_cash_and_point_of_sale_use_assigned_unit(self):
        self.client.force_login(self.reception)
        cash = reverse("finance-cash")
        open_other = CashSession.objects.create(tenant=self.tenant, unit=self.other, opened_by=self.owner,
                                               opened_at=timezone.now(), opening_amount=50)
        self.assertEqual(self.client.post(cash, {"action": "open", "unit": self.other.pk,
                                               "opening_amount": 30}).status_code, 302)
        own = CashSession.objects.get(unit=self.unit)
        self.assertEqual(self.client.post(cash, {"action": "movement"}).status_code, 403)
        self.assertEqual(self.client.post(cash, {"action": "close", "closing_amount": 30}).status_code, 302)
        own.refresh_from_db()
        open_other.refresh_from_db()
        self.assertEqual(own.status, "closed")
        self.assertEqual(open_other.status, "open")
        foreign = Product.objects.create(tenant=self.tenant, unit=self.other,
                                         name="Produto de outra unidade", sale_price=20, stock=5)
        pos = reverse("finance-pos")
        self.assertNotContains(self.client.get(pos), foreign.name)
        self.assertEqual(self.client.post(pos, {"product": foreign.pk, "quantity": 1,
                                               "payment_method": "pix"}).status_code, 200)
        self.assertFalse(Sale.objects.exists())
        own_product = Product.objects.create(tenant=self.tenant, unit=self.unit, name="Produto local",
                                             sale_price=20, stock=5)
        self.assertEqual(self.client.post(pos, {"product": own_product.pk, "unit": self.other.pk,
                                               "quantity": 1, "payment_method": "pix"}).status_code, 302)
        self.assertEqual(Sale.objects.get().unit, self.unit)
