from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from . import test_professional_capacity_addons as fixtures
from .models import Plan
from .plan_hub import upgrade_options, upgrade_plan


class PlanHubTests(TestCase):
    def setUp(self):
        fixtures.ProfessionalCapacityAddonTests.setUp(self)
        self.reception = User.objects.create_user(email="rec-hub@example.test", tenant=self.tenant, role="reception")
        self.bigger = Plan.objects.create(name="Plano Maior", slug="plano-maior-hub", monthly_price=Decimal("59.90"),
                                          features={"professionals": 10, "units": 1}, public_visible=True, active=True)
        Plan.objects.create(name="Plano Menor", slug="plano-menor-hub", monthly_price=Decimal("9.90"), public_visible=True, active=True)

    def test_only_more_complete_plans_are_offered(self):
        slugs = [o["plan"].slug for o in upgrade_options(self.tenant, self.subscription)]
        self.assertIn("plano-maior-hub", slugs)
        self.assertNotIn("plano-menor-hub", slugs)

    def test_manager_upgrades_and_fee_follows_difference(self):
        upgrade_plan(tenant=self.tenant, user=self.owner, plan=self.bigger)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.plan, self.bigger)
        self.assertEqual(self.subscription.contracted_price, Decimal("59.90"))
        with self.assertRaises(PermissionDenied):
            upgrade_plan(tenant=self.tenant, user=self.reception, plan=self.bigger)

    def test_reception_sees_hub_without_upgrade_form(self):
        self.client.force_login(self.reception)
        page = self.client.get(reverse("billing-plan-hub"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Mensalidade")
        self.assertContains(page, "Somente o gestor muda o plano")
        self.assertNotContains(page, "Mudar para este plano")
        self.client.force_login(self.owner)
        page = self.client.get(reverse("billing-plan-hub"))
        self.assertContains(page, "Mudar para este plano")
        self.client.post(reverse("billing-plan-hub"), {"action": "upgrade", "plan": self.bigger.pk})
        self.subscription.refresh_from_db()
        self.assertNotEqual(self.subscription.plan, self.bigger)  # sem confirmação não muda
