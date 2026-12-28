from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from tenants.models import Tenant

from .automation_switches import set_state, switches
from .models import ChatbotFlow, TenantWhatsAppConnection
from .tenant_flow import company_graph


class AutomationSwitchTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Clínica A", slug="switch-a", status="active", category="odontologia",
                                            metadata={"recall": {"months": 9, "message": "Volte, {nome}!", "auto": False}})
        self.owner = User.objects.create_user(email="dono-switch@example.test", password="Test123!", role="owner", tenant=self.tenant)
        self.flow = ChatbotFlow.objects.create(tenant=self.tenant, enabled=True, greeting="Oi!", graph=company_graph())
        TenantWhatsAppConnection.objects.create(tenant=self.tenant, enabled=True)
        self.client.force_login(self.owner)
        self.url = reverse("whatsapp-automation-toggle")

    def test_chatbot_off_and_on_keeps_flow(self):
        response = self.client.post(self.url, {"key": "chatbot", "state": "off", "next": "/app/whatsapp/conectar/"})
        self.assertEqual(response.status_code, 302)
        self.flow.refresh_from_db()
        self.assertFalse(self.flow.enabled)
        self.assertEqual(self.flow.greeting, "Oi!")
        self.assertTrue(self.flow.graph)
        self.client.post(self.url, {"key": "chatbot", "state": "on"})
        self.flow.refresh_from_db()
        self.assertTrue(self.flow.enabled)

    def test_recall_toggle_preserves_settings(self):
        set_state(self.tenant, "recall", True)
        self.tenant.refresh_from_db()
        recall = self.tenant.metadata["recall"]
        self.assertTrue(recall["auto"])
        self.assertEqual(recall["months"], 9)
        self.assertEqual(recall["message"], "Volte, {nome}!")

    def test_return_invitations_toggle(self):
        from engagement.models import ReturnMessagingSettings
        set_state(self.tenant, "return", True)
        self.assertTrue(ReturnMessagingSettings.objects.get(tenant=self.tenant).enabled)
        set_state(self.tenant, "return", False)
        self.assertFalse(ReturnMessagingSettings.objects.get(tenant=self.tenant).enabled)

    def test_cannot_enable_without_whatsapp_connected(self):
        self.flow.enabled = False
        self.flow.save()
        TenantWhatsAppConnection.objects.filter(tenant=self.tenant).update(enabled=False)
        self.client.post(self.url, {"key": "chatbot", "state": "on"})
        self.flow.refresh_from_db()
        self.assertFalse(self.flow.enabled)

    def test_reception_sees_but_cannot_toggle(self):
        reception = User.objects.create_user(email="recep-switch@example.test", password="Test123!", role="reception", tenant=self.tenant)
        self.client.force_login(reception)
        self.assertEqual(self.client.post(self.url, {"key": "chatbot", "state": "off"}).status_code, 403)
        self.flow.refresh_from_db()
        self.assertTrue(self.flow.enabled)

    def test_unsafe_next_is_ignored_and_other_tenant_untouched(self):
        other = Tenant.objects.create(name="Outra", slug="switch-b", status="active")
        other_flow = ChatbotFlow.objects.create(tenant=other, enabled=True, graph=company_graph())
        response = self.client.post(self.url, {"key": "chatbot", "state": "off", "next": "https://evil.example/", "tenant_id": other.pk})
        self.assertEqual(response.url, reverse("tenant-whatsapp-settings"))
        other_flow.refresh_from_db()
        self.assertTrue(other_flow.enabled)

    def test_unknown_key_rejected_and_listing_has_chatbot(self):
        self.assertEqual(self.client.post(self.url, {"key": "anything", "state": "on"}).status_code, 403)
        keys = [row["key"] for row in switches(self.tenant, self.owner)]
        self.assertIn("chatbot", keys)

    def test_settings_page_shows_panel(self):
        from billing.models import Module, TenantModule
        module, _ = Module.objects.get_or_create(slug="whatsapp", defaults={"name": "WhatsApp", "active": True})
        TenantModule.objects.create(tenant=self.tenant, module=module, enabled=True)
        from unittest.mock import patch
        with patch("communications.tenant_whatsapp.gateway", return_value={"state": "connected"}):
            page = self.client.get(reverse("tenant-whatsapp-settings"))
        self.assertContains(page, "Automações do WhatsApp")
        self.assertContains(page, "Fluxo de chatbot")
        self.assertContains(page, "Desativar")
