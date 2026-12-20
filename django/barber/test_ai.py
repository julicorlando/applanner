from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from scheduling.models import Appointment, Customer, Professional, Service
from tenants.models import Tenant, Unit

from .ai_client import AIResult
from .ai_models import AIAllowance, AIProvider, AIRun
from .ai_service import execute


@override_settings(AI_OLLAMA_URL="", AI_DEFAULT_MONTHLY_LIMIT=3)
class AssistantTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Navalha", slug="navalha", category="Barbearia", status="active", onboarding_step=99)
        unit = Unit.objects.create(tenant=self.tenant, name="Centro", is_primary=True)
        self.owner = User.objects.create_user("dono@navalha.test", "senha-de-teste-forte-123", role="owner", tenant=self.tenant)
        self.pro = Professional.objects.create(tenant=self.tenant, unit=unit, name="Rafael Andrade")
        self.service = Service.objects.create(tenant=self.tenant, unit=unit, name="Corte", duration_minutes=30, price=40)
        self.customer = Customer.objects.create(tenant=self.tenant, name="Lucas Ferreira", phone="81999990000",
                                                preferences="Degradê baixo")
        for days in (60, 35, 10):
            at = timezone.now() - timedelta(days=days)
            Appointment.objects.create(tenant=self.tenant, unit=unit, customer=self.customer, professional=self.pro,
                                       service=self.service, starts_at=at, ends_at=at + timedelta(minutes=30), status="completed")
        AIProvider.objects.create(kind="ollama", base_url="http://ollama:11434", model="qwen2.5:3b")
        self.client.force_login(self.owner)

    def start(self, **data):
        with mock.patch("barber.tasks.run_ai.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post("/app/profissional/assistente-ia/analisar/", data)
        return response, delay

    def test_customer_brief_uses_history_without_phone(self):
        response, delay = self.start(feature="customer", customer=self.customer.pk)
        self.assertEqual(response.status_code, 200)
        run = AIRun.objects.get()
        self.assertIn("Lucas", run.facts)
        self.assertNotIn("Ferreira", run.facts)
        self.assertNotIn("99999", run.facts)
        self.assertIn("Degradê baixo", run.facts)
        self.assertIn("atendimentos concluídos: 3", run.facts)
        delay.assert_called_once_with(run.pk)
        with mock.patch("barber.ai_service.generate", return_value=AIResult("Perfil: cliente fiel.", 10, 5)):
            execute(run.pk)
        run.refresh_from_db()
        self.assertEqual(run.status, "done")
        self.assertEqual(self.client.get(f"/app/profissional/assistente-ia/{run.pk}/").json()["output"], "Perfil: cliente fiel.")

    def test_monthly_limit_set_by_master(self):
        AIAllowance.objects.create(tenant=self.tenant, monthly_limit=1)
        self.start(feature="week")
        response, _ = self.start(feature="day")
        self.assertEqual(response.status_code, 409)

    def test_disabled_company(self):
        AIAllowance.objects.create(tenant=self.tenant, enabled=False)
        response, _ = self.start(feature="week")
        self.assertEqual(response.status_code, 409)

    def test_failing_provider_marks_failed(self):
        from .ai_client import AIProviderError
        self.start(feature="day")
        run = AIRun.objects.get()
        with mock.patch("barber.ai_service.generate", side_effect=AIProviderError("fora do ar")):
            execute(run.pk)
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")

    def test_professional_sees_only_own_customers_and_no_diagnosis(self):
        user = User.objects.create_user("rafa@navalha.test", "senha-de-teste-forte-123", role="professional", tenant=self.tenant)
        other = Customer.objects.create(tenant=self.tenant, name="Outro Cliente", phone="81988887777")
        self.pro.user = user
        self.pro.save()
        self.client.force_login(user)
        self.assertEqual(self.client.get("/app/profissional/assistente-ia/").status_code, 200)
        self.assertEqual(self.start(feature="customer", customer=other.pk)[0].status_code, 404)
        self.assertEqual(self.start(feature="week")[0].status_code, 403)
        self.assertEqual(self.start(feature="customer", customer=self.customer.pk)[0].status_code, 200)

    def test_master_page(self):
        master = User.objects.create_superuser("master@applanner.test", "senha-de-teste-forte-123")
        self.client.force_login(master)
        response = self.client.get("/master/ia-barbearias/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Navalha")
        self.client.post("/master/ia-barbearias/", {"action": "allowance", "tenant_id": self.tenant.pk, "enabled": "1", "monthly_limit": "50"})
        self.assertEqual(AIAllowance.objects.get(tenant=self.tenant).monthly_limit, 50)

    def test_other_segments_have_no_assistant(self):
        clinic = Tenant.objects.create(name="Sorriso", slug="sorriso", category="odontologia", status="active", onboarding_step=99)
        doctor = User.objects.create_user("dr@sorriso.test", "senha-de-teste-forte-123", role="owner", tenant=clinic)
        self.client.force_login(doctor)
        self.assertEqual(self.client.get("/app/profissional/assistente-ia/").status_code, 403)


@override_settings(AI_OLLAMA_URL="http://ollama:11434", AI_OLLAMA_MODEL="qwen2.5:3b")
class OwnOllamaTests(TestCase):
    def test_global_provider_created_and_model_pull_scheduled(self):
        from .ai_service import ordered_providers
        tenant = Tenant.objects.create(name="Navalha", slug="navalha", category="Barbearia", status="active")
        with mock.patch("barber.tasks.pull_ollama_model.delay") as pull, self.captureOnCommitCallbacks(execute=True):
            rows = ordered_providers(tenant)
        self.assertEqual([(p.kind, p.base_url, p.model) for p in rows], [("ollama", "http://ollama:11434", "qwen2.5:3b")])
        pull.assert_called_once_with(rows[0].pk)

    def test_missing_model_triggers_download(self):
        from .ai_client import AIProviderError
        tenant = Tenant.objects.create(name="Navalha", slug="navalha", category="Barbearia", status="active")
        with mock.patch("barber.tasks.pull_ollama_model.delay"), self.captureOnCommitCallbacks(execute=True):
            from .ai_service import ordered_providers
            ordered_providers(tenant)
        run = AIRun.objects.create(tenant=tenant, feature="week", facts="x")
        with mock.patch("barber.ai_service.generate", side_effect=AIProviderError("nope", 404)), \
                mock.patch("barber.tasks.pull_ollama_model.delay") as pull:
            execute(run.pk)
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        self.assertIn("primeira vez", run.error)
        pull.assert_called_once()
