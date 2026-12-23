from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from datetime import timedelta

from accounts.models import User
from billing.entitlements import professional_capacity
from scheduling.models import Appointment, Customer, Professional, Service
from tenants.models import Tenant, Unit


class ManagerProfessionalTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Navalha", slug="navalha", public_slug="navalha", category="Barbearia",
                                            status="active", public_enabled=True, public_booking_enabled=True,
                                            metadata={"professional_limit_override": 1})
        self.centro = Unit.objects.create(tenant=self.tenant, name="Centro", is_primary=True)
        self.bairro = Unit.objects.create(tenant=self.tenant, name="Bairro")
        User.objects.create_user("dono@navalha.test", "senha-de-teste-forte-123", role="owner", tenant=self.tenant)

    def pro(self, name, unit=None, manager=False):
        professional = Professional(tenant=self.tenant, unit=unit or self.centro, name=name, is_manager=manager)
        professional.full_clean()
        professional.save()
        return professional

    def test_manager_does_not_use_a_plan_slot(self):
        self.pro("Barbeiro")
        gestor = self.pro("Gestor", manager=True)
        capacity = professional_capacity(self.tenant)
        self.assertEqual(capacity["used"], 1)
        self.assertFalse(capacity["exceeded"])
        with self.assertRaises(ValidationError):
            self.pro("Outro barbeiro")
        self.assertTrue(gestor.pk)

    def test_one_manager_profile_per_management_account(self):
        self.pro("Gestor", manager=True)
        with self.assertRaises(ValidationError):
            self.pro("Segundo gestor", manager=True)

    def test_only_barbershops_and_salons(self):
        clinic = Tenant.objects.create(name="Sorriso", slug="sorriso", category="odontologia", status="active")
        unit = Unit.objects.create(tenant=clinic, name="Matriz", is_primary=True)
        with self.assertRaises(ValidationError):
            Professional(tenant=clinic, unit=unit, name="Dr", is_manager=True).full_clean()

    def test_manager_works_in_every_unit(self):
        gestor = self.pro("Gestor", manager=True)
        barbeiro = self.pro("Barbeiro")
        team = Professional.objects.filter(tenant=self.tenant).for_unit(self.bairro)
        self.assertEqual(list(team), [gestor])
        service = Service.objects.create(tenant=self.tenant, name="Corte", duration_minutes=30, price=40)
        customer = Customer.objects.create(tenant=self.tenant, name="Cliente", phone="81999990000")
        start = timezone.now() + timedelta(days=1)
        ok = Appointment(tenant=self.tenant, unit=self.bairro, customer=customer, professional=gestor, service=service,
                         starts_at=start, ends_at=start + timedelta(minutes=30))
        ok.clean()
        wrong = Appointment(tenant=self.tenant, unit=self.bairro, customer=customer, professional=barbeiro, service=service,
                            starts_at=start, ends_at=start + timedelta(minutes=30))
        with self.assertRaises(ValidationError):
            wrong.clean()

    def test_public_page_of_other_unit_lists_the_manager(self):
        self.pro("Gestor Rafael", manager=True)
        response = self.client.get(f"/p/navalha/?unit={self.bairro.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Gestor Rafael", [p.name for p in response.context["professionals"]])
