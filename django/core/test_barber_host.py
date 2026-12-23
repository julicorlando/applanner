from urllib.parse import parse_qs, urlsplit

from django.core.cache import cache
from django.test import TestCase, override_settings

from accounts.models import User
from tenants.models import Tenant

MAIN = "app.example.com"
BARBER = "barber.example.com"


@override_settings(BARBER_HOST=BARBER, MAIN_HOST=MAIN, ALLOWED_HOSTS=[MAIN, BARBER, "testserver"],
                   CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class BarberHostTests(TestCase):
    password = "senha-de-teste-forte-123"

    def setUp(self):
        cache.clear()
        self.barber = Tenant.objects.create(name="Navalha", slug="navalha", public_slug="navalha",
                                            category="Barbearia", status="active", public_enabled=True)
        self.salon = Tenant.objects.create(name="Bella", slug="bella", category="Salão de beleza", status="active")
        self.dental = Tenant.objects.create(name="Sorriso", slug="sorriso", public_slug="sorriso",
                                            category="odontologia", status="active", public_enabled=True)
        self.barber_user = User.objects.create_user("dono@navalha.test", self.password, role="owner", tenant=self.barber)
        self.salon_user = User.objects.create_user("dona@bella.test", self.password, role="owner", tenant=self.salon)
        self.dental_user = User.objects.create_user("dr@sorriso.test", self.password, role="owner", tenant=self.dental)

    def _login(self, user, host=MAIN):
        return self.client.post("/account/login/", {"email": user.email, "password": self.password}, HTTP_HOST=host)

    def _follow_handoff(self, location):
        parts = urlsplit(location)
        return self.client.get(parts.path, parse_qs(parts.query), HTTP_HOST=parts.hostname)

    def test_barber_login_moves_to_barber_host_and_closes_main_session(self):
        self._login(self.barber_user)
        response = self.client.get("/", HTTP_HOST=MAIN)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(f"https://{BARBER}/account/troca-de-dominio/"))
        self.assertNotIn("_auth_user_id", self.client.session)
        landed = self._follow_handoff(response["Location"])
        self.assertEqual(landed.status_code, 302)
        self.assertEqual(landed["Location"], "/")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.barber_user.pk)

    def test_salon_also_moves(self):
        self._login(self.salon_user)
        response = self.client.get("/app/", HTTP_HOST=MAIN)
        self.assertIn(BARBER, response["Location"])
        self.assertIn("next=%2Fapp%2F", response["Location"])

    def test_handoff_token_is_single_use(self):
        self._login(self.barber_user)
        location = self.client.get("/", HTTP_HOST=MAIN)["Location"]
        self._follow_handoff(location)
        self.client.logout()
        again = self._follow_handoff(location)
        self.assertEqual(again["Location"], "/account/login/")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_handoff_rejects_other_host_and_tampering(self):
        self._login(self.barber_user)
        location = self.client.get("/", HTTP_HOST=MAIN)["Location"]
        parts = urlsplit(location)
        wrong_host = self.client.get(parts.path, parse_qs(parts.query), HTTP_HOST=MAIN)
        self.assertEqual(wrong_host.status_code, 400)
        tampered = self.client.get(parts.path, {"t": "x" + parse_qs(parts.query)["t"][0]}, HTTP_HOST=BARBER)
        self.assertEqual(tampered["Location"], "/account/login/")

    def test_handoff_ignores_external_next(self):
        self._login(self.barber_user)
        location = self.client.get("/", HTTP_HOST=MAIN)["Location"]
        parts = urlsplit(location)
        query = parse_qs(parts.query)
        query["next"] = ["https://evil.example/"]
        landed = self.client.get(parts.path, query, HTTP_HOST=BARBER)
        self.assertEqual(landed["Location"], "/")

    def test_dental_user_stays_on_main_and_is_sent_back_from_barber(self):
        self._login(self.dental_user)
        stay = self.client.get("/", HTTP_HOST=MAIN)
        self.assertNotIn("troca-de-dominio", stay.get("Location", ""))
        response = self.client.get("/app/", HTTP_HOST=BARBER)
        self.assertTrue(response["Location"].startswith(f"https://{MAIN}/account/troca-de-dominio/"))

    def test_login_page_and_home_on_main_are_unchanged_for_visitors(self):
        self.assertEqual(self.client.get("/account/login/", HTTP_HOST=MAIN).status_code, 200)
        self.assertEqual(self.client.get("/", HTTP_HOST=MAIN).status_code, 200)
        self.assertEqual(self.client.get("/", HTTP_HOST=BARBER)["Location"], "/account/login/")
        self.assertEqual(self.client.get("/account/login/", HTTP_HOST=BARBER).status_code, 200)

    def test_public_pages_follow_the_segment(self):
        moved = self.client.get("/p/navalha/?unit=1", HTTP_HOST=MAIN)
        self.assertEqual(moved["Location"], f"https://{BARBER}/p/navalha/?unit=1")
        back = self.client.get("/p/sorriso/", HTTP_HOST=BARBER)
        self.assertEqual(back["Location"], f"https://{MAIN}/p/sorriso/")

    def test_posts_and_apis_are_never_redirected(self):
        self._login(self.barber_user)
        response = self.client.get("/api/public/navalha/availability/", HTTP_HOST=MAIN)
        self.assertNotEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def test_custom_domains_are_untouched(self):
        self._login(self.barber_user, host="testserver")
        self.assertNotIn("troca-de-dominio", self.client.get("/", HTTP_HOST="testserver").get("Location", ""))

    @override_settings(BARBER_HOST="")
    def test_disabled_without_setting(self):
        self._login(self.barber_user)
        self.assertNotIn("troca-de-dominio", self.client.get("/", HTTP_HOST=MAIN).get("Location", ""))


@override_settings(BARBER_HOST=BARBER, MAIN_HOST=MAIN, ALLOWED_HOSTS=[MAIN, BARBER, "testserver"],
                   CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class BarberLayoutTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Navalha", slug="navalha", public_slug="navalha", category="Barbearia",
                                            status="active", public_enabled=True, public_booking_enabled=True, onboarding_step=99)
        self.owner = User.objects.create_user("dono@navalha.test", "senha-de-teste-forte-123", role="owner",
                                              first_name="Rafael", tenant=self.tenant)

    def test_dashboard_uses_new_layout_only_on_barber_host(self):
        self.client.force_login(self.owner)
        response = self.client.get("/", HTTP_HOST=BARBER)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "barber_ui/dashboard.html")
        self.assertContains(response, "bx-topbar")
        self.assertContains(response, "Painel do dia")
        self.assertContains(response, "barber-ui.")

    def test_public_page_uses_new_hero_on_barber_host(self):
        response = self.client.get("/p/navalha/", HTTP_HOST=BARBER)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "bxp-hero")
        self.assertContains(response, "barber-public.")

    def test_other_hosts_keep_the_current_layout(self):
        with self.settings(BARBER_HOST=""):
            self.client.force_login(self.owner)
            response = self.client.get("/", HTTP_HOST=MAIN)
            self.assertNotContains(response, "bx-topbar")
            self.assertNotContains(response, "barber-ui.")
            public = self.client.get("/p/navalha/", HTTP_HOST=MAIN)
            self.assertNotContains(public, "bxp-hero")


class BarberMenuTests(TestCase):
    def test_menu_regroups_without_losing_items(self):
        from core.templatetags.barber_ui import barber_menu
        groups = [{"title": "Agenda", "items": [
            {"title": "Clientes", "url": "/c/", "icon": "users", "active": False},
            {"title": "Caixa", "url": "/x/", "icon": "card", "active": True},
            {"title": "Algo novo", "url": "/n/", "icon": "home", "active": False}]}]
        sections = {s["key"]: s for s in barber_menu(groups)}
        self.assertEqual(sections["clientes"]["items"][0]["hint"], "Cadastro, histórico e preferências")
        self.assertTrue(sections["dinheiro"]["items"][0]["active"])
        self.assertEqual(sections["mais"]["items"][0]["url"], "/n/")


@override_settings(BARBER_HOST=BARBER, MAIN_HOST=MAIN, ALLOWED_HOSTS=[MAIN, BARBER, "testserver"],
                   CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class ProfessionalColourTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        from scheduling.models import Appointment, Customer, Professional, Service
        from tenants.models import Unit
        from core.calendar_grid import PROFESSIONAL_PALETTE
        self.palette = PROFESSIONAL_PALETTE
        self.tenant = Tenant.objects.create(name="Navalha", slug="navalha", category="Barbearia", status="active", onboarding_step=99)
        unit = Unit.objects.create(tenant=self.tenant, name="Centro", is_primary=True)
        self.owner = User.objects.create_user("dono@navalha.test", "senha-de-teste-forte-123", role="owner", tenant=self.tenant)
        service = Service.objects.create(tenant=self.tenant, unit=unit, name="Corte", duration_minutes=30, price=40)
        customer = Customer.objects.create(tenant=self.tenant, name="Cliente", phone="81999990000")
        self.pros = [Professional.objects.create(tenant=self.tenant, unit=unit, name=name) for name in ("Ana", "Bruno")]
        start = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0)
        for index, pro in enumerate(self.pros):
            at = start + timedelta(hours=index)
            Appointment.objects.create(tenant=self.tenant, unit=unit, customer=customer, professional=pro, service=service,
                                       starts_at=at, ends_at=at + timedelta(minutes=30), status="confirmed")
        self.client.force_login(self.owner)

    def test_each_professional_gets_its_own_colour_on_barber_host(self):
        response = self.client.get(f"/app/calendario/?mode=day&unit={self.pros[0].unit_id}", HTTP_HOST=BARBER)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["colour_by"], "professional")
        legend = {row["name"]: row["colour"] for row in response.context["services"]}
        self.assertEqual(legend, {"Ana": self.palette[0], "Bruno": self.palette[1]})
        self.assertContains(response, "Cores por profissional")

    def test_switch_back_to_service_colours_is_remembered(self):
        self.client.get("/app/calendario/?cor=servico", HTTP_HOST=BARBER)
        response = self.client.get("/app/calendario/?mode=day", HTTP_HOST=BARBER)
        self.assertEqual(response.context["colour_by"], "service")
        self.assertEqual([row["name"] for row in response.context["services"]], ["Corte"])


class QuickCustomerTests(TestCase):
    def setUp(self):
        from tenants.models import Unit
        self.tenant = Tenant.objects.create(name="Navalha", slug="navalha", category="Barbearia", status="active", onboarding_step=99)
        Unit.objects.create(tenant=self.tenant, name="Centro", is_primary=True)
        self.owner = User.objects.create_user("dono@navalha.test", "senha-de-teste-forte-123", role="owner", tenant=self.tenant)
        other = Tenant.objects.create(name="Outra", slug="outra", category="Barbearia", status="active")
        from scheduling.models import Customer
        Customer.objects.create(tenant=other, name="Cliente de outra empresa", phone="81977776666")
        self.client.force_login(self.owner)
        self.url = "/app/agenda/clientes-rapido/"

    def post(self, **data):
        import json
        return self.client.post(self.url, json.dumps(data), content_type="application/json")

    def test_creates_customer_and_lists_only_own_tenant(self):
        response = self.post(name="Carlos Eduardo", phone="(81) 98888-7777")
        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.json()["existing"])
        names = [row["name"] for row in self.client.get(self.url).json()["results"]]
        self.assertEqual(names, ["Carlos Eduardo"])

    def test_same_phone_reuses_existing_customer(self):
        first = self.post(name="Carlos Eduardo", phone="81988887777").json()["customer"]
        again = self.post(name="Carlos E.", phone="(81) 98888-7777")
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["existing"])
        self.assertEqual(again.json()["customer"]["id"], first["id"])

    def test_phone_of_another_company_is_not_revealed(self):
        response = self.post(name="Outro", phone="81977776666")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["customer"]["name"], "Outro")

    def test_invalid_data_returns_message(self):
        response = self.post(name="A", phone="123")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()["error"])

    def test_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)


ODONTO = "odonto.example.com"


@override_settings(BARBER_HOST=BARBER, ODONTO_HOST=ODONTO, MAIN_HOST=MAIN, ALLOWED_HOSTS=[MAIN, BARBER, ODONTO, "testserver"],
                   CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class OdontoHostTests(TestCase):
    """Clínicas odontológicas em ODONTO_HOST; o login pelo domínio principal continua valendo."""
    password = BarberHostTests.password
    setUp = BarberHostTests.setUp
    _login = BarberHostTests._login
    _follow_handoff = BarberHostTests._follow_handoff

    def test_dental_login_on_main_moves_to_odonto_host(self):
        self._login(self.dental_user)
        response = self.client.get("/", HTTP_HOST=MAIN)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(f"https://{ODONTO}/account/troca-de-dominio/"))
        arrived = self._follow_handoff(response["Location"])
        self.assertEqual(arrived.status_code, 302)
        # Já no domínio certo: nada de nova troca, e o domínio principal ficou sem sessão.
        self.assertNotIn("troca-de-dominio", self.client.get("/app/", HTTP_HOST=ODONTO).get("Location", ""))

    def test_dental_can_log_in_directly_on_odonto_host(self):
        response = self._login(self.dental_user, host=ODONTO)
        self.assertEqual(response.status_code, 302)
        self.assertNotIn(MAIN, response.get("Location", ""))

    def test_other_segments_leave_odonto_host(self):
        self._login(self.barber_user, host=ODONTO)
        response = self.client.get("/app/", HTTP_HOST=ODONTO)
        self.assertTrue(response["Location"].startswith(f"https://{BARBER}/account/troca-de-dominio/"))

    def test_dental_public_page_opens_on_odonto_host(self):
        response = self.client.get("/p/sorriso/", HTTP_HOST=MAIN)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], f"https://{ODONTO}/p/sorriso/")
        response = self.client.get("/p/navalha/", HTTP_HOST=ODONTO)
        self.assertEqual(response["Location"], f"https://{BARBER}/p/navalha/")

    def test_login_page_on_odonto_host_has_clinic_branding(self):
        response = self.client.get("/account/login/", HTTP_HOST=ODONTO)
        self.assertContains(response, "Também funciona pelo applanner.com.br")
        self.assertNotContains(self.client.get("/account/login/", HTTP_HOST=MAIN), "odonto-login-intro")
