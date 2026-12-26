import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from scheduling.models import Appointment, Customer, Professional, Service
from tenants.models import Tenant

from .models import TenantWhatsAppConnection, WhatsAppConversation, WhatsAppDeliveryLog
from .tenant_whatsapp import gateway
from .whatsapp_integrity import digest, problems, summary


def response(data, status=200):
    mock = Mock(ok=200 <= status < 300, status_code=status)
    mock.json.return_value = data
    return mock


@override_settings(MASTER_WHATSAPP_GATEWAY_TOKEN="segredo-teste", TENANT_WHATSAPP_GATEWAY_URL="http://gateway:3100")
class WhatsAppIntegrityTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Clínica WA", slug="clinica-wa", category="odontologia", status=Tenant.Status.ACTIVE)
        self.owner = User.objects.create_user(email="wa-owner@test.invalid", tenant=self.tenant, role="owner")

    def test_text_checks(self):
        self.assertEqual(problems("Olá, Maria! Até amanhã às 10h."), [])
        self.assertIn("variável sem preencher {nome}", problems("Olá, {nome}!"))
        self.assertIn("acentuação quebrada", problems("OlÃ¡, Maria"))
        self.assertTrue(problems("Olá, None!"))
        self.assertTrue(problems("   "))

    def test_broken_text_is_blocked_and_never_sent(self):
        with patch("communications.tenant_whatsapp.requests.request") as call:
            with self.assertRaises(ValueError):
                gateway(self.tenant, "POST", "send", {"to": "5581999999999", "text": "Olá, {nome}!", "idempotencyKey": "birthday_1"})
            call.assert_not_called()
        row = WhatsAppDeliveryLog.objects.get()
        self.assertEqual((row.status, row.purpose), ("blocked", "birthday"))

    def test_hash_mismatch_marks_corrupted_and_receipts_advance(self):
        text = "Olá, Maria! Seu horário é amanhã."
        with patch("communications.tenant_whatsapp.requests.request", return_value=response({"id": "MSG1", "sha256": digest(text)})):
            gateway(self.tenant, "POST", "send", {"to": "5581999999999", "text": text})
        with patch("communications.tenant_whatsapp.requests.request", return_value=response({"id": "MSG2", "sha256": "0" * 64})):
            gateway(self.tenant, "POST", "send", {"to": "5581999999999", "text": text})
        self.assertEqual(WhatsAppDeliveryLog.objects.get(provider_message_id="MSG2").status, "corrupted")
        url = reverse("tenant-whatsapp-receive")
        for status in ("server", "read", "delivered"):
            self.client.post(url, json.dumps({"tenant_id": self.tenant.pk, "event": "receipt", "to": "123456789012345@lid",
                                              "id": "MSG1", "status": status}), content_type="application/json",
                             HTTP_AUTHORIZATION="Bearer segredo-teste")
        row = WhatsAppDeliveryLog.objects.get(provider_message_id="MSG1")
        self.assertEqual(row.status, "read")  # recibo atrasado de "entregue" não volta o status
        self.assertTrue(row.server_at and row.delivered_at and row.read_at)
        self.assertEqual(summary(self.tenant)["read"], 1)

    def test_gateway_error_is_logged_as_failed(self):
        from .tenant_whatsapp import WhatsAppPermanentError
        with patch("communications.tenant_whatsapp.requests.request", return_value=response({"error": "Este número não tem WhatsApp."}, 422)):
            with self.assertRaises(WhatsAppPermanentError):
                gateway(self.tenant, "POST", "send", {"to": "5581999999999", "text": "Olá!"})
        with patch("communications.tenant_whatsapp.requests.request", return_value=response({"error": "Conecte o WhatsApp antes de enviar."}, 409)):
            try:
                gateway(self.tenant, "POST", "send", {"to": "5581999999999", "text": "Olá!"})
            except WhatsAppPermanentError:
                self.fail("sessão desconectada é temporária: deve tentar de novo")
            except ValueError:
                pass
        WhatsAppDeliveryLog.objects.filter(error__icontains="Conecte").delete()
        row = WhatsAppDeliveryLog.objects.get()
        self.assertEqual(row.status, "failed")
        self.assertIn("não tem WhatsApp", row.error)

    def test_unconfirmed_listed_on_page(self):
        row = WhatsAppDeliveryLog.objects.create(tenant=self.tenant, provider_message_id="OLD", destination="5581", text_sha256="x", status="server")
        WhatsAppDeliveryLog.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(hours=5))
        self.client.force_login(self.owner)
        page = self.client.get(reverse("whatsapp-deliveries") + "?ver=pendentes")
        self.assertContains(page, "Sem recibo do celular")
        self.assertEqual(summary(self.tenant)["unconfirmed"], 1)


@override_settings(MASTER_WHATSAPP_GATEWAY_TOKEN="segredo-teste")
class ConfirmationReplyTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Clínica C", slug="clinica-confirma", category="odontologia", status=Tenant.Status.ACTIVE)
        owner = User.objects.create_user(email="c-owner@test.invalid", tenant=self.tenant, role="owner")
        from clinicextras.features import save
        save(self.tenant, owner, {"confirmacao_whatsapp": True})
        self.tenant.refresh_from_db()
        professional = Professional.objects.create(tenant=self.tenant, name="Dra")
        service = Service.objects.create(tenant=self.tenant, name="Consulta", duration_minutes=30, price=Decimal("100"))
        self.customer = Customer.objects.create(tenant=self.tenant, name="Maria Paciente", phone="5581988887777")
        start = timezone.now() + timedelta(days=1)
        self.appointment = Appointment.objects.create(tenant=self.tenant, customer=self.customer, professional=professional, service=service,
                                                      starts_at=start, ends_at=start + timedelta(minutes=30),
                                                      service_price_snapshot=Decimal("100"), status=Appointment.Status.PENDING)
        TenantWhatsAppConnection.objects.create(tenant=self.tenant, enabled=True)
        WhatsAppConversation.objects.create(tenant=self.tenant, customer=self.customer, appointment=self.appointment,
                                            wa_id="5581988887777", last_message_at=timezone.now())

    def reply(self, text, msg_id):
        with patch("communications.tenant_whatsapp.gateway") as sent, self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("tenant-whatsapp-receive"), json.dumps({"tenant_id": self.tenant.pk, "from": "5581988887777@s.whatsapp.net",
                             "id": msg_id, "text": text}), content_type="application/json", HTTP_AUTHORIZATION="Bearer segredo-teste")
        return sent

    def test_reminder_asks_and_reply_1_confirms(self):
        from .tenant_whatsapp import appointment_text
        self.assertIn("Responda *1*", appointment_text(self.appointment, "reminder"))
        sent = self.reply("1", "in-1")
        self.appointment.refresh_from_db()
        self.assertIsNotNone(self.appointment.customer_confirmed_at)
        self.assertEqual(self.appointment.status, Appointment.Status.CONFIRMED)
        self.assertIn("Presença confirmada", sent.call_args.args[3]["text"])

    def test_reply_2_asks_reception_to_reschedule(self):
        self.reply("2", "in-2")
        conversation = WhatsAppConversation.objects.get(tenant=self.tenant)
        self.assertEqual(conversation.status, WhatsAppConversation.Status.WAITING_HUMAN)
        self.assertEqual(conversation.context["reschedule_requested_appointment_id"], self.appointment.pk)
