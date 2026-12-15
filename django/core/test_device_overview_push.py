from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from communications.models import UserNotification
from core import request_device
from core.request_device import ANDROID, DESKTOP, IOS, device_from_user_agent
from scheduling.models import Appointment, Customer, Professional, Service
from tenants.models import Tenant, Unit

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
ANDROID_UA = "Mozilla/5.0 (Linux; Android 14; SM-A146M) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"


class BookingDeviceTests(TestCase):
    def test_user_agent_categories(self):
        self.assertEqual(device_from_user_agent(IPHONE), IOS)
        self.assertEqual(device_from_user_agent("Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X)"), IOS)
        self.assertEqual(device_from_user_agent(ANDROID_UA), ANDROID)
        self.assertEqual(device_from_user_agent(WINDOWS), DESKTOP)
        self.assertEqual(device_from_user_agent("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5)"), DESKTOP)
        self.assertEqual(device_from_user_agent("Googlebot/2.1"), "")
        self.assertEqual(device_from_user_agent(""), "")


class OverviewDeviceAndNoticeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = Tenant.objects.create(name="Barbearia Duas", slug="barbearia-duas", category="barbearia")
        cls.unit = Unit.objects.create(tenant=cls.tenant, name="Centro", is_primary=True)
        cls.other = Unit.objects.create(tenant=cls.tenant, name="Bairro Novo")
        users = get_user_model().objects
        cls.owner = users.create_user(email="dono-duas@example.com", tenant=cls.tenant, role="owner")
        cls.reception = users.create_user(email="recepcao-duas@example.com", tenant=cls.tenant,
                                          role="reception", reception_unit=cls.unit)
        cls.service = Service.objects.create(tenant=cls.tenant, name="Corte", price=40, duration_minutes=30)
        cls.pro = Professional.objects.create(tenant=cls.tenant, unit=cls.unit, name="Barbeiro Centro")
        cls.other_pro = Professional.objects.create(tenant=cls.tenant, unit=cls.other, name="Barbeiro Bairro")
        cls.customer = Customer.objects.create(tenant=cls.tenant, name="Ana Cliente", phone="5581999000111")

    def book(self, unit, pro, *, hours=26, source="internal", device_ua=None):
        start = timezone.now() + timedelta(hours=hours)
        token = None
        if device_ua is not None:
            class Request:
                META = {"HTTP_USER_AGENT": device_ua}
            token = request_device.bind(Request)
        try:
            return Appointment.objects.create(
                tenant=self.tenant, unit=unit, customer=self.customer, professional=pro, service=self.service,
                starts_at=start, ends_at=start + timedelta(minutes=30), status="confirmed", source=source)
        finally:
            if token is not None:
                request_device.reset(token)

    def test_appointment_records_the_device_that_booked_it(self):
        self.assertEqual(self.book(self.unit, self.pro, device_ua=IPHONE).booking_device, IOS)
        self.assertEqual(self.book(self.unit, self.pro, hours=30, device_ua=ANDROID_UA).booking_device, ANDROID)
        self.assertEqual(self.book(self.unit, self.pro, hours=34).booking_device, "")

    def test_device_comes_from_the_real_request(self):
        self.client.force_login(self.owner)
        self.client.get(reverse("operation-calendar"), HTTP_USER_AGENT=WINDOWS)
        row = self.book(self.unit, self.pro)
        self.assertEqual(row.booking_device, "")  # outside a request nothing is guessed

    def test_device_badge_is_shown_in_the_agenda(self):
        row = self.book(self.unit, self.pro, hours=2, device_ua=IPHONE)
        self.client.force_login(self.owner)
        day = timezone.localtime(row.starts_at).date().isoformat()
        response = self.client.get(reverse("operation-calendar"), {"mode": "day", "date": day, "unit": self.unit.pk})
        self.assertContains(response, "booking-device--ios")
        self.assertContains(response, "Agendado pelo iPhone/iPad (iOS)")

    def test_manager_sees_all_units_and_reception_does_not(self):
        here = self.book(self.unit, self.pro, hours=2)
        there = self.book(self.other, self.other_pro, hours=3)
        day = timezone.localtime(here.starts_at).date().isoformat()
        self.client.force_login(self.owner)
        url = reverse("operation-calendar")
        response = self.client.get(url, {"mode": "day", "date": day, "unit": "all"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["unit_overview"])
        self.assertContains(response, "Todas as unidades (visão geral)")
        ids = {row.pk for column in response.context["columns"] for row in column["rows"]}
        self.assertEqual(ids, {here.pk, there.pk})
        # The choice is remembered while navigating, until a unit is picked again.
        response = self.client.get(url, {"mode": "day", "date": day})
        self.assertTrue(response.context["unit_overview"])
        response = self.client.get(url, {"mode": "day", "date": day, "unit": self.other.pk})
        self.assertFalse(response.context["unit_overview"])
        ids = {row.pk for column in response.context["columns"] for row in column["rows"]}
        self.assertEqual(ids, {there.pk})
        # Lists and the day panel accept the overview too.
        response = self.client.get(reverse("portal-resource-list", args=["agenda", "agendamentos"]), {"unit": "all"})
        self.assertEqual({row["obj"].pk for row in response.context["rows"]}, {here.pk, there.pk})
        self.client.force_login(self.reception)
        # Front desk stays locked to its own unit, like any other unit it asks for.
        self.assertEqual(self.client.get(url, {"mode": "day", "date": day, "unit": "all"}).status_code, 403)
        response = self.client.get(url, {"mode": "day", "date": day})
        self.assertNotContains(response, "Todas as unidades (visão geral)")
        ids = {row.pk for column in response.context["columns"] for row in column["rows"]}
        self.assertEqual(ids, {here.pk})

    def test_online_booking_creates_a_bell_notice_for_the_team(self):
        self.book(self.unit, self.pro, hours=5)
        self.assertFalse(UserNotification.objects.filter(type="appointment_online").exists())
        self.book(self.unit, self.pro, hours=8, source="public", device_ua=ANDROID_UA)
        notice = UserNotification.objects.get(type="appointment_online", user=self.owner)
        self.assertEqual(notice.title, "Novo agendamento online")
        self.assertIn("Android", notice.message)
        self.assertIn("pelo site", notice.message)
        self.assertTrue(notice.action_url.startswith("/app/calendario/"))
