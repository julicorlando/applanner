from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from . import test_professional_capacity_addons as fixtures
from .entitlements import professional_capacity
from .models import Module, ModuleRequest, TenantModuleAddon
from .seat_self_service import add_professional_seat, remove_professional_seat


class ProfessionalSeatSelfServiceTests(TestCase):
    def setUp(self):
        fixtures.ProfessionalCapacityAddonTests.setUp(self)
        self.tenant.category = "odontologia"
        self.tenant.save()
        self.module, _ = Module.objects.get_or_create(slug="dental-professional-extra", defaults={"name": "Dentista extra"})
        self.module.active = True
        self.module.addon_sellable = True
        self.module.addon_monthly_price = Decimal("49.90")
        self.module.save()
        self.manager = User.objects.create_user(email="gestor-vagas@example.test", tenant=self.tenant, role="manager")
        self.reception = User.objects.create_user(email="recepcao-vagas@example.test", tenant=self.tenant, role="reception")

    def test_manager_adds_seat_and_monthly_fee_grows_without_master(self):
        before = professional_capacity(self.tenant)["limit"]
        adjustment = add_professional_seat(tenant=self.tenant, user=self.manager)
        self.assertEqual(adjustment.status, "applied")
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.contracted_price, Decimal("79.80"))
        self.assertEqual(professional_capacity(self.tenant)["limit"], before + 1)
        self.assertEqual(ModuleRequest.objects.get().status, "active")
        add_professional_seat(tenant=self.tenant, user=self.owner)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.contracted_price, Decimal("129.70"))
        self.assertEqual(TenantModuleAddon.objects.get(module=self.module).quantity, 2)

    def test_reception_cannot_add_and_past_due_is_blocked(self):
        with self.assertRaises(PermissionDenied):
            add_professional_seat(tenant=self.tenant, user=self.reception)
        self.subscription.status = "past_due"
        self.subscription.save()
        with self.assertRaises(ValidationError):
            add_professional_seat(tenant=self.tenant, user=self.manager)

    def test_remove_free_seat_lowers_fee(self):
        add_professional_seat(tenant=self.tenant, user=self.manager)
        remove_professional_seat(tenant=self.tenant, user=self.manager)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.contracted_price, Decimal("29.90"))

    def test_page_requires_confirmation(self):
        self.client.force_login(self.manager)
        page = self.client.get(reverse("billing-professional-seats"))
        self.assertContains(page, "Adicionar +1 profissional")
        self.assertContains(page, "79,80")
        self.client.post(reverse("billing-professional-seats"), {"action": "add"})
        self.assertFalse(TenantModuleAddon.objects.filter(module=self.module).exists())
        self.client.post(reverse("billing-professional-seats"), {"action": "add", "confirm": "yes"})
        self.assertEqual(TenantModuleAddon.objects.get(module=self.module).quantity, 1)
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("billing-professional-seats")).status_code, 403)
