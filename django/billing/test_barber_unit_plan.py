from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from billing.barber_plan import BARBER_MODULES, BARBER_PLAN_SLUG
from billing.entitlements import module_enabled
from billing.models import Plan, Subscription
from billing.module_services import cancel_module_addon, sync_per_unit_addon_pricing
from tenants.models import Tenant, TenantOnboarding


class BarberUnitPlanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_modules", "--preserve-existing", verbosity=0)
        call_command("seed_sales_plans", "--preserve-existing", verbosity=0)
        cls.plan = Plan.objects.get(slug=BARBER_PLAN_SLUG)

    def signup(self):
        response = self.client.post(reverse("billing-signup"), {
            "plan": self.plan.pk, "billing_cycle": "monthly", "payment_method": "pix",
            "business_name": "Barbearia de teste", "postal_code": "55818255",
            "category": "barbearia", "owner_name": "Gestor de teste",
            "email": "barbearia-plano@example.com", "password": "SyntheticTest2026!",
            "password_confirm": "SyntheticTest2026!",
        })
        self.assertEqual(response.status_code, 302)
        tenant = Tenant.objects.get(slug="barbearia-de-teste")
        TenantOnboarding.objects.filter(tenant=tenant).update(required=False)
        return tenant, Subscription.objects.get(tenant=tenant)

    def test_signup_includes_modules_and_primary_unit(self):
        tenant, subscription = self.signup()
        self.assertEqual(subscription.contracted_price, self.plan.monthly_price)
        self.assertTrue(tenant.units.get().is_primary)
        for slug in (*BARBER_MODULES, "multiunit"):
            self.assertTrue(module_enabled(tenant, slug), slug)
        addon = tenant.module_addons.get(module__slug="multiunit")
        self.assertEqual(addon.monthly_price, 0)
        self.assertEqual(addon.quantity, 0)
        with self.assertRaises(ValidationError):
            cancel_module_addon(addon=addon, user=tenant.users.get())
        self.assertContains(self.client.get(reverse("billing-subscription-status")), "109,90")

    def test_unit_confirmation_and_recalculation(self):
        tenant, subscription = self.signup()
        create = reverse("portal-resource-create", args=["agenda", "unidades"])
        response = self.client.post(create, {"name": "Filial", "active": "on"})
        self.assertContains(response, "Confirme a cobrança mensal")
        self.assertEqual(tenant.units.count(), 1)
        response = self.client.post(create, {
            "name": "Filial", "active": "on", "confirm_unit_billing": "on",
        })
        self.assertEqual(response.status_code, 302)
        branch = tenant.units.get(is_primary=False)
        self.assertEqual(sync_per_unit_addon_pricing(tenant.pk).contracted_price,
                         self.plan.monthly_price + Decimal("109.90"))
        self.assertEqual(sync_per_unit_addon_pricing(tenant.pk).addon_contracted_price, Decimal("109.90"))

        another = tenant.units.create(name="Terceira")
        self.assertEqual(sync_per_unit_addon_pricing(tenant.pk).addon_contracted_price, Decimal("219.80"))
        another.delete()
        edit = reverse("portal-resource-edit", args=["agenda", "unidades", branch.pk])
        self.assertEqual(self.client.post(edit, {"name": "Filial"}).status_code, 302)
        self.assertEqual(sync_per_unit_addon_pricing(tenant.pk).contracted_price, self.plan.monthly_price)
        response = self.client.post(edit, {"name": "Filial", "active": "on"})
        self.assertContains(response, "Confirme a cobrança mensal")
