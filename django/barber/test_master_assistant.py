from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from billing.models import Plan, Subscription
from scheduling.models import Customer
from tenants.models import Tenant, Unit

from .ai_client import AIResult
from .ai_models import AIProvider, AIRun
from .ai_service import execute, month_tokens


@override_settings(AI_OLLAMA_URL="")
class MasterAssistantTests(TestCase):
    def setUp(self):
        self.master = User.objects.create_superuser("master@applanner.test", "senha-de-teste-forte-123")
        self.tenant = Tenant.objects.create(name="Agulha", slug="agulha", category="tatuagem", status="trial",
                                            email="segredo@agulha.test", phone="81999990000", onboarding_step=99)
        Unit.objects.create(tenant=self.tenant, name="Centro", is_primary=True)
        Customer.objects.create(tenant=self.tenant, name="Cliente Sigiloso", phone="81977776666")
        self.owner = User.objects.create_user("dona@agulha.test", "senha-de-teste-forte-123", role="owner", tenant=self.tenant)
        plan = Plan.objects.create(name="Estúdio de Tatuagem", slug="t", monthly_price="99.90", trial_days=7, public_visible=True,
                                   features={"segments": ["tatuagem"], "included_features": ["Portfólio"]})
        now = timezone.now()
        Subscription.objects.create(tenant=self.tenant, plan=plan, status="trial", started_at=now, contracted_price="99.90",
                                    trial_ends_at=now + timedelta(days=3))
        AIProvider.objects.create(kind="ollama", base_url="http://ollama:11434", model="m")
        self.client.force_login(self.master)

    def ask(self, **data):
        with mock.patch("barber.tasks.run_ai.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            return self.client.post("/master/ia/assistente/analisar/", data), delay

    def test_only_the_master_can_use(self):
        self.client.force_login(self.owner)
        self.assertNotEqual(self.client.get("/master/ia/assistente/").status_code, 200)
        self.assertNotEqual(self.ask(feature="m-platform")[0].status_code, 200)
        self.assertFalse(AIRun.objects.exists())

    def test_platform_summary_runs_outside_company_quota(self):
        response, delay = self.ask(feature="m-platform")
        run = AIRun.objects.get()
        delay.assert_called_once_with(run.pk)
        self.assertIsNone(run.tenant)
        self.assertIn("em teste: 1", run.facts)
        self.assertIn("Agulha", run.facts)
        with mock.patch("barber.ai_service.generate", return_value=AIResult("Como está: bem.", 50, 10)) as generate:
            execute(run.pk)
        self.assertIn("dono do ApPlanner", generate.call_args.args[1])
        self.assertEqual(self.client.get(f"/master/ia/assistente/{run.pk}/").json()["output"], "Como está: bem.")
        self.assertEqual(month_tokens(self.tenant), 0)
        again, delay = self.ask(feature="m-platform")
        self.assertEqual(again.json()["id"], run.pk)
        delay.assert_not_called()
        self.assertContains(self.client.get("/master/ia/assistente/"), "60 tokens")

    def test_company_analysis_never_sends_contacts(self):
        facts = self.ask(feature="m-company", company=self.tenant.pk)[0].json()["facts"]
        for text in ("Agulha", "Estúdio de Tatuagem", "R$ 99,90", "Clientes cadastrados: 1"):
            self.assertIn(text, facts)
        for text in ("segredo@", "dona@", "81999990000", "Sigiloso", "81977776666"):
            self.assertNotIn(text, facts)

    def test_promo_uses_real_plans_and_validates_input(self):
        facts = self.ask(feature="m-promo", topic="Orçamento sem direct", audience="Estúdios de tatuagem", post_type="Reels")[0].json()["facts"]
        self.assertIn("Plano Estúdio de Tatuagem: R$ 99,90 por mês, 7 dias de teste grátis", facts)
        for data in ({"feature": "m-promo", "topic": ""}, {"feature": "m-company"}, {"feature": "customer"}):
            self.assertEqual(self.ask(**data)[0].status_code, 400)

    def test_without_provider_and_company_status_is_isolated(self):
        self.ask(feature="m-platform")
        run = AIRun.objects.get()
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(f"/app/profissional/assistente-ia/{run.pk}/").status_code, 404)
        self.client.force_login(self.master)
        AIProvider.objects.all().delete()
        self.assertEqual(self.ask(feature="m-platform", refresh="1")[0].status_code, 409)
        self.assertContains(self.client.get("/master/ia/assistente/"), "Nenhum provedor de IA ativo")
