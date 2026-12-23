import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from tenants.models import Tenant

from .models import HelpArticle, HelpQuestion


class HelpCenterTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = Tenant.objects.create(name="Clínica Ajuda", slug="clinica-ajuda", category="odontologia")
        self.owner = User.objects.create_user(email="ajuda-owner@example.invalid", tenant=self.tenant, role="owner")
        self.reception = User.objects.create_user(email="ajuda-rec@example.invalid", tenant=self.tenant, role="reception")

    def test_seeded_tutorials_exist(self):
        self.assertTrue(HelpArticle.objects.filter(slug="sangria", active=True).exists())
        self.assertGreaterEqual(HelpArticle.objects.count(), 20)

    def test_search_finds_tutorial_by_synonym_and_logs_question(self):
        self.client.force_login(self.reception)
        response = self.client.get(reverse("help-search"), {"q": "como tirar dinheiro do caixa", "path": "/app/clinica/financeiro/", "final": "1"})
        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["results"][0]["slug"], "sangria")
        self.assertEqual(data["source"], "search")
        self.assertTrue(data["results"][0]["steps"])
        question = HelpQuestion.objects.get(pk=data["question"])
        self.assertEqual(question.tenant, self.tenant)
        self.assertEqual(question.article.slug, "sangria")

    def test_live_search_does_not_log(self):
        self.client.force_login(self.reception)
        self.client.get(reverse("help-search"), {"q": "sangria"})
        self.assertFalse(HelpQuestion.objects.exists())

    def test_manager_only_tutorials_hidden_from_reception(self):
        self.client.force_login(self.reception)
        slugs = [r["slug"] for r in self.client.get(reverse("help-suggestions"), {"all": "1"}).json()["results"]]
        self.assertNotIn("permissoes-recepcao", slugs)
        self.assertIn("lancar-despesa", slugs)
        self.client.force_login(self.owner)
        slugs = [r["slug"] for r in self.client.get(reverse("help-suggestions"), {"all": "1"}).json()["results"]]
        self.assertIn("permissoes-recepcao", slugs)

    def test_dental_tutorials_hidden_for_other_segments(self):
        other = Tenant.objects.create(name="Barbearia", slug="barbearia-ajuda", category="barbearia")
        user = User.objects.create_user(email="ajuda-barber@example.invalid", tenant=other, role="owner")
        self.client.force_login(user)
        slugs = [r["slug"] for r in self.client.get(reverse("help-suggestions"), {"all": "1"}).json()["results"]]
        self.assertNotIn("pagamento-protetico", slugs)
        self.assertIn("conectar-whatsapp", slugs)

    def test_context_suggestions_come_first(self):
        self.client.force_login(self.owner)
        data = self.client.get(reverse("help-suggestions"), {"path": "/app/clinica/financeiro/caixa-do-dia/"}).json()
        self.assertEqual(data["results"][0]["slug"], "abrir-caixa")
        self.assertEqual(data["results"][0]["url"], reverse("clinic-cash-panel"))

    def test_unknown_question_without_ai_is_logged_as_unanswered(self):
        self.client.force_login(self.owner)
        data = self.client.get(reverse("help-search"), {"q": "trocar a senha do wifi", "final": "1"}).json()
        self.assertEqual(data["source"], "none")
        self.assertEqual(HelpQuestion.objects.get().source, "none")

    def test_ai_can_only_pick_existing_tutorials(self):
        from communications.models import MasterWhatsAppFlow
        flow, _ = MasterWhatsAppFlow.objects.get_or_create(pk=1)
        flow.ai_enabled = True
        flow.ai_model = "modelo-teste"
        flow.ai_key_encrypted = "x"
        flow.save()
        target = HelpArticle.objects.get(slug="agendar-consulta")
        answer = {"choices": [{"message": {"content": json.dumps({"ids": ["t999999", f"t{target.pk}"]})}}]}
        self.client.force_login(self.owner)
        with patch("communications.master_integrations.request_json", return_value=answer), patch("core.crypto.decrypt_text", return_value="k"):
            data = self.client.get(reverse("help-search"), {"q": "o cliente quer vir amanhã às 10", "final": "1"}).json()
        self.assertEqual(data["source"], "ai")
        self.assertEqual([r["slug"] for r in data["results"]], ["agendar-consulta"])

    def test_feedback_updates_counters_and_question(self):
        self.client.force_login(self.owner)
        data = self.client.get(reverse("help-search"), {"q": "fechar o caixa", "final": "1"}).json()
        response = self.client.post(reverse("help-feedback"), json.dumps({"article": "fechar-caixa", "helpful": False, "question": data["question"]}),
                                    content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(HelpArticle.objects.get(slug="fechar-caixa").helpful_no, 1)
        self.assertIs(HelpQuestion.objects.get().helpful, False)

    def test_widget_rendered_on_app_pages_and_master_list_protected(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("help-center"))
        self.assertContains(page, "data-help-root")
        self.assertContains(page, "Como abrir o caixa do dia")
        self.assertEqual(self.client.get(reverse("master-help-questions")).status_code, 403)

    def test_anonymous_cannot_search(self):
        response = self.client.get(reverse("help-search"), {"q": "caixa"})
        self.assertEqual(response.status_code, 302)
