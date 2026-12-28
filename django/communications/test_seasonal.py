from datetime import timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from billing.models import Module, TenantModule
from scheduling.models import Customer
from tenants.models import Tenant

from .models import Notification, TenantWhatsAppConnection, WhatsAppConversation
from .seasonal import CampaignForm, default_messages, queue_all, render_text, send, tick, validate
from .seasonal_models import SeasonalCampaign, SeasonalDelivery
from .tenant_whatsapp import is_opt_out, mark_inbound_appointment


class SeasonalCampaignTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Clínica Sorriso", slug="seasonal-clinic", category="odontologia", timezone="America/Recife")
        zone = ZoneInfo("America/Recife")
        self.now = timezone.localtime(timezone.now(), zone).replace(hour=15, minute=0).astimezone(ZoneInfo("UTC"))
        self.day = timezone.localtime(self.now, zone).date()
        clock = patch("django.utils.timezone.now", return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)
        state = patch("communications.tenant_whatsapp.live_state", return_value="connected")
        self.state = state.start()
        self.addCleanup(state.stop)
        module, _ = Module.objects.get_or_create(slug="whatsapp", defaults={"name": "WhatsApp", "active": True})
        TenantModule.objects.create(tenant=self.tenant, module=module, enabled=True)
        TenantWhatsAppConnection.objects.create(tenant=self.tenant, enabled=True)
        self.ana = Customer.objects.create(tenant=self.tenant, name="ana souza", phone="81999990001", consent_marketing=True)
        self.bia = Customer.objects.create(tenant=self.tenant, name="Bia Lima", phone="81999990002", consent_marketing=True)
        self.campaign = SeasonalCampaign.objects.create(
            tenant=self.tenant, kind="natal", year=self.day.year, messages=default_messages("natal"),
            send_date=self.day, recent_months=0, status="scheduled")

    def _send_pending(self):
        notice = Notification.objects.get(template_key="seasonal_greeting", status="queued")
        notice.status = "sent"
        notice.sent_at = self.now
        notice.save()
        return notice

    def test_one_message_at_a_time_with_random_gap_and_name(self):
        self.assertEqual(tick(self.campaign.pk), 1)
        self.assertEqual(tick(self.campaign.pk), 0)  # uma por vez: espera a anterior sair
        first = self._send_pending()
        self.assertIn("Ana", first.payload["text"])
        self.assertIn("Clínica Sorriso", first.payload["text"])
        self.assertIn("SAIR", first.payload["text"])
        self.assertEqual(tick(self.campaign.pk), 1)
        second = Notification.objects.get(status="queued")
        gap = (second.scheduled_at - first.sent_at).total_seconds()
        self.assertGreaterEqual(gap, self.campaign.min_gap_seconds)
        self.assertLessEqual(gap, self.campaign.max_gap_seconds)
        self._send_pending()
        self.assertEqual(tick(self.campaign.pk), 0)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, "done")

    def test_only_consented_active_once_per_phone(self):
        Customer.objects.create(tenant=self.tenant, name="Sem autorização", phone="81999990003", consent_marketing=False)
        Customer.objects.create(tenant=self.tenant, name="Inativo", phone="81999990004", consent_marketing=True, active=False)
        Customer.objects.create(tenant=self.tenant, name="Filho da Ana", phone="(81) 99999-0001", consent_marketing=True)
        sent = 0
        while tick(self.campaign.pk):
            self._send_pending()
            sent += 1
        self.assertEqual(sent, 2)

    def test_recent_months_requires_recent_appointment(self):
        self.campaign.recent_months = 12
        self.campaign.save()
        self.assertEqual(tick(self.campaign.pk), 0)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, "done")

    def test_respects_day_hour_and_daily_limit(self):
        self.campaign.send_date = self.day + timedelta(days=1)
        self.campaign.save()
        self.assertEqual(tick(self.campaign.pk), 0)
        self.campaign.send_date = self.day
        self.campaign.start_hour = 16
        self.campaign.save()
        self.assertEqual(tick(self.campaign.pk), 0)
        self.campaign.start_hour = 9
        self.campaign.daily_limit = 1
        self.campaign.save()
        self.assertEqual(tick(self.campaign.pk), 1)
        self._send_pending()
        self.assertEqual(tick(self.campaign.pk), 0)
        self.assertEqual(SeasonalDelivery.objects.count(), 1)

    def test_pauses_when_session_drops_or_failures_repeat(self):
        self.state.return_value = "close"
        self.assertEqual(tick(self.campaign.pk), 0)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, "paused")
        self.assertIn("caiu", self.campaign.pause_reason)
        self.state.return_value = "connected"
        self.campaign.status = "scheduled"
        self.campaign.save()
        for index in range(5):
            customer = Customer.objects.create(tenant=self.tenant, name=f"F{index}", phone=f"8199998000{index}")
            notice = Notification.objects.create(tenant=self.tenant, customer=customer, channel="whatsapp",
                                                 template_key="seasonal_greeting", destination="x", status="failed")
            SeasonalDelivery.objects.create(campaign=self.campaign, customer=customer, notification=notice)
        self.assertEqual(tick(self.campaign.pk), 0)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, "paused")

    def test_validate_skips_revoked_and_returns_paused_to_queue(self):
        tick(self.campaign.pk)
        notice = Notification.objects.get(status="queued")
        self.assertIsNotNone(validate(notice))
        self.campaign.status = "paused"
        self.campaign.save()
        self.assertIsNone(validate(notice))
        notice.refresh_from_db()
        self.assertEqual(notice.status, "skipped")
        self.assertFalse(SeasonalDelivery.objects.exists())  # volta para a fila quando continuar
        self.campaign.status = "scheduled"
        self.campaign.save()
        tick(self.campaign.pk)
        notice = Notification.objects.get(status="queued")
        Customer.objects.filter(pk=notice.customer_id).update(consent_marketing=False)
        self.assertIsNone(validate(notice))
        self.assertTrue(SeasonalDelivery.objects.filter(notification=notice).exists())

    def test_send_uses_stable_idempotency_key(self):
        tick(self.campaign.pk)
        notice = Notification.objects.get(status="queued")
        row = validate(notice)
        with patch("communications.tenant_whatsapp.gateway", return_value={"id": "wa-1"}) as gateway:
            self.assertEqual(send(notice, row), "wa-1")
        payload = gateway.call_args.args[3]
        self.assertEqual(payload["idempotencyKey"], f"seasonal_{self.campaign.pk}_{row.customer_id}")
        self.assertEqual(payload["to"], notice.destination)

    def test_queue_all_runs_only_scheduled(self):
        self.campaign.status = "draft"
        self.campaign.save()
        self.assertEqual(queue_all(), 0)

    def test_variations_alternate(self):
        texts = {render_text(self.campaign, Customer(pk=pk, name="Maria"))[0].split("\n")[0] for pk in range(3)}
        self.assertEqual(len(texts), 3)

    def test_form_blocks_links_and_robotic_pace(self):
        data = {"messages": "Feliz Natal, {nome}! www.site.com", "opt_out_line": True, "send_date": self.day.isoformat(),
                "start_hour": 9, "end_hour": 19, "daily_limit": 80, "min_gap_seconds": 5, "max_gap_seconds": 10, "recent_months": 12}
        form = CampaignForm(data, instance=self.campaign)
        self.assertFalse(form.is_valid())
        self.assertIn("messages", form.errors)
        self.assertIn("min_gap_seconds", form.errors)

    def test_opt_out_reply_stops_every_record_with_that_phone(self):
        twin = Customer.objects.create(tenant=self.tenant, name="Ana filha", phone="81999990001", consent_marketing=True)
        conversation = WhatsAppConversation.objects.create(tenant=self.tenant, wa_id="5581999990001", customer=self.ana, last_message_at=self.now)
        self.assertTrue(is_opt_out("Sair."))
        self.assertFalse(is_opt_out("Obrigada, feliz natal!"))
        mark_inbound_appointment(conversation, "sair")
        self.ana.refresh_from_db()
        twin.refresh_from_db()
        self.assertFalse(self.ana.consent_marketing)
        self.assertFalse(twin.consent_marketing)

    def test_owner_creates_from_defaults_and_reception_cannot(self):
        SeasonalCampaign.objects.all().delete()
        owner = User.objects.create_user(email="dono-natal@example.invalid", tenant=self.tenant, role="owner")
        self.client.force_login(owner)
        page = self.client.get(reverse("clinic-seasonal"))
        self.assertContains(page, "Criar mensagem de Natal")
        response = self.client.post(reverse("clinic-seasonal"), {"kind": "ano_novo"})
        campaign = SeasonalCampaign.objects.get()
        self.assertRedirects(response, reverse("clinic-seasonal-detail", args=[campaign.pk]))
        self.assertEqual(campaign.status, "draft")
        self.assertIn("{nome}", campaign.messages)
        detail = self.client.get(reverse("clinic-seasonal-detail", args=[campaign.pk]))
        self.assertContains(detail, "Como o sistema protege o seu WhatsApp")
        reception = User.objects.create_user(email="recep-natal@example.invalid", tenant=self.tenant, role="reception")
        self.client.force_login(reception)
        self.assertEqual(self.client.get(reverse("clinic-seasonal")).status_code, 403)
