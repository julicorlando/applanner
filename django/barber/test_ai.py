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
        # Barbearias que já existiam continuam liberadas (migração 0006); aqui o Master libera explicitamente.
        self.allow = AIAllowance.objects.create(tenant=self.tenant, enabled=True)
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
        AIAllowance.objects.filter(tenant=self.tenant).update(monthly_limit=1)
        self.start(feature="week")
        response, _ = self.start(feature="day")
        self.assertEqual(response.status_code, 409)

    def test_disabled_company(self):
        AIAllowance.objects.filter(tenant=self.tenant).update(enabled=False)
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
        self.assertRedirects(self.client.get("/master/ia-barbearias/"), "/master/ia/", fetch_redirect_response=False)
        response = self.client.get("/master/ia/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Navalha")
        self.client.post("/master/ia/", {"action": "allowance", "tenant_id": self.tenant.pk, "enabled": "1",
                                         "monthly_tokens": "50.000", "monthly_limit": "50"})
        allow = AIAllowance.objects.get(tenant=self.tenant)
        self.assertEqual((allow.monthly_tokens, allow.monthly_limit), (50000, 50))
        # "Seguir o módulo contratado" sem números remove só a liberação do Master.
        self.client.post("/master/ia/", {"action": "allowance", "tenant_id": self.tenant.pk, "enabled": ""})
        self.assertFalse(AIAllowance.objects.filter(tenant=self.tenant).exists())
        self.assertTrue(Tenant.objects.filter(pk=self.tenant.pk).exists())

    def test_token_quota_blocks_new_analyses(self):
        AIAllowance.objects.filter(tenant=self.tenant).update(monthly_tokens=100)
        AIRun.objects.create(tenant=self.tenant, feature="week", status="done", input_tokens=60, output_tokens=40)
        response, _ = self.start(feature="day")
        self.assertEqual(response.status_code, 409)
        self.assertIn("cota", response.json()["error"])

    def test_caption_uses_real_services_and_prices(self):
        response, _ = self.start(feature="caption", topic="Corte para o fim de ano", post_type="Reels", hashtags="5")
        self.assertEqual(response.status_code, 200)
        run = AIRun.objects.get(feature="caption")
        self.assertIn("Corte (R$ 40,00)", run.facts)
        self.assertIn("Formato: Reels", run.facts)
        with mock.patch("barber.ai_service.generate", return_value=AIResult("Legenda pronta\nHASHTAGS: #corte", 0, 0)) as gen:
            execute(run.pk)
        run.refresh_from_db()
        self.assertEqual(run.status, "done")
        self.assertGreater(run.input_tokens + run.output_tokens, 0)  # estimado quando o provedor não informa
        self.assertIn("HASHTAGS", gen.call_args.args[2])
        self.assertEqual(self.start(feature="caption", topic="")[0].status_code, 400)

    def test_other_categories_need_the_module_and_clinics_send_no_notes(self):
        from billing.models import Module, TenantModule
        clinic = Tenant.objects.create(name="Sorriso", slug="sorriso", category="odontologia", status="active", onboarding_step=99)
        unit = Unit.objects.create(tenant=clinic, name="Centro", is_primary=True)
        owner = User.objects.create_user("dr@sorriso.test", "senha-de-teste-forte-123", role="owner", tenant=clinic)
        pro = Professional.objects.create(tenant=clinic, unit=unit, name="Dra. Ana Lima")
        service = Service.objects.create(tenant=clinic, unit=unit, name="Limpeza", duration_minutes=30, price=150)
        patient = Customer.objects.create(tenant=clinic, name="Marina Souza", phone="81977776666", preferences="alergia a látex")
        at = timezone.now() - timedelta(days=20)
        Appointment.objects.create(tenant=clinic, unit=unit, customer=patient, professional=pro, service=service,
                                   starts_at=at, ends_at=at + timedelta(minutes=30), status="completed", notes="dor no 36")
        self.client.force_login(owner)
        page = self.client.get("/app/profissional/assistente-ia/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Contrate o Assistente IA")
        self.assertEqual(self.start(feature="customer", customer=patient.pk)[0].status_code, 409)
        module = Module.objects.get_or_create(slug="ai-assistant", defaults={"name": "Assistente IA"})[0]
        TenantModule.objects.create(tenant=clinic, module=module, enabled=True)
        self.assertContains(self.client.get("/app/profissional/assistente-ia/"), "Ficha do paciente")
        self.assertEqual(self.start(feature="customer", customer=patient.pk)[0].status_code, 200)
        facts = AIRun.objects.get(tenant=clinic).facts
        self.assertIn("Paciente: Marina", facts)
        self.assertNotIn("Souza", facts)
        self.assertNotIn("látex", facts)
        self.assertNotIn("dor no 36", facts)
        self.assertNotIn("97777", facts)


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
