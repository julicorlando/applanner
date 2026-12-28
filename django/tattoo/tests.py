import shutil
import tempfile
from datetime import timedelta
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from accounts.models import User
from scheduling.models import Appointment, Customer, Professional, ProfessionalAvailability, Service
from tenants.models import Tenant, Unit

from .models import HealthForm, PortfolioItem, QuoteReference, StudioSettings, TattooQuote

MAIN, BARBER, TATTOO, ALIAS = "app.example.com", "barber.example.com", "tatoo.example.com", "tattoo.example.com"
PASSWORD = "senha-de-teste-forte-123"
MEDIA = tempfile.mkdtemp()
HOSTS = dict(BARBER_HOST=BARBER, TATTOO_HOST=TATTOO, TATTOO_ALIAS_HOSTS=[ALIAS], MAIN_HOST=MAIN,
             ALLOWED_HOSTS=[MAIN, BARBER, TATTOO, ALIAS, "testserver"], MEDIA_ROOT=MEDIA,
             CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})


def tearDownModule():
    shutil.rmtree(MEDIA, ignore_errors=True)


def picture(name="ref.png", size=(60, 40)):
    out = BytesIO()
    Image.new("RGB", size, "black").save(out, "PNG")
    return SimpleUploadedFile(name, out.getvalue(), content_type="image/png")


@override_settings(**HOSTS)
class StudioCase(TestCase):
    def setUp(self):
        cache.clear()
        self.tenant = self.make("Agulha", "agulha", "tatuagem")
        self.unit = Unit.objects.create(tenant=self.tenant, name="Centro", is_primary=True)
        self.owner = User.objects.create_user("dona@agulha.test", PASSWORD, role="owner", tenant=self.tenant)
        self.artist_user = User.objects.create_user("bia@agulha.test", PASSWORD, role="professional", tenant=self.tenant)
        self.artist = Professional.objects.create(tenant=self.tenant, unit=self.unit, name="Bia", user=self.artist_user)
        self.other_user = User.objects.create_user("leo@agulha.test", PASSWORD, role="professional", tenant=self.tenant)
        self.other = Professional.objects.create(tenant=self.tenant, unit=self.unit, name="Leo", user=self.other_user)
        self.reception = User.objects.create_user("rec@agulha.test", PASSWORD, role="reception", tenant=self.tenant,
                                                  reception_unit=self.unit)
        self.service = Service.objects.create(tenant=self.tenant, name="Sessão", duration_minutes=120, price=300)
        for weekday in range(1, 8):
            ProfessionalAvailability.objects.create(tenant=self.tenant, professional=self.artist, weekday=weekday,
                                                    start_time="09:00", end_time="20:00")

    def make(self, name, slug, category):
        return Tenant.objects.create(name=name, slug=slug, public_slug=slug, category=category, status="active",
                                     public_enabled=True, public_booking_enabled=True, onboarding_step=99)

    def quote(self, **extra):
        data = dict(tenant=self.tenant, unit=self.unit, professional=self.artist, name="Ana Lima", phone="5581988887777",
                    idea="Galho", body_area="Antebraço", size="m")
        return TattooQuote.objects.create(**{**data, **extra})

    def ask(self, **extra):
        data = {"idea": "Galho de oliveira", "body_area": "Antebraço", "size": "m", "style": "fine_line", "color": "black",
                "name": "Ana Lima", "phone": "(81) 98888-7777", "email": "ana@cliente.test", "consent": "on", **extra}
        return self.client.post("/p/agulha/orcamento/", data, HTTP_HOST=TATTOO)

    def staff(self, user, path, data=None):
        self.client.force_login(user)
        if data is None:
            return self.client.get(path, HTTP_HOST=TATTOO)
        return self.client.post(path, data, HTTP_HOST=TATTOO)


class HostTests(StudioCase):
    def test_studio_moves_to_its_own_host_and_barber_does_not(self):
        self.client.post("/account/login/", {"email": self.owner.email, "password": PASSWORD}, HTTP_HOST=MAIN)
        moved = self.client.get("/", HTTP_HOST=MAIN)["Location"]
        self.assertTrue(moved.startswith(f"https://{TATTOO}/account/troca-de-dominio/"))
        parts = urlsplit(moved)
        self.assertEqual(self.client.get(parts.path, parse_qs(parts.query), HTTP_HOST=TATTOO)["Location"], "/")
        barber = self.make("Navalha", "navalha", "Barbearia")
        user = User.objects.create_user("dono@navalha.test", PASSWORD, role="owner", tenant=barber)
        self.assertIn(BARBER, self.staff(user, "/")["Location"])

    def test_public_pages_follow_the_segment(self):
        for host in (MAIN, BARBER):
            self.assertEqual(self.client.get("/p/agulha/?unit=1", HTTP_HOST=host)["Location"], f"https://{TATTOO}/p/agulha/?unit=1")
        self.make("Navalha", "navalha", "Barbearia")
        self.assertEqual(self.client.get("/p/navalha/", HTTP_HOST=TATTOO)["Location"], f"https://{BARBER}/p/navalha/")

    def test_alias_redirects_permanently_and_landing_is_public(self):
        response = self.client.get("/p/agulha/orcamento/?unit=2", HTTP_HOST=ALIAS)
        self.assertEqual((response.status_code, response["Location"]), (301, f"https://{TATTOO}/p/agulha/orcamento/?unit=2"))
        self.assertTemplateUsed(self.client.get("/", HTTP_HOST=TATTOO), "tattoo/landing.html")
        self.assertEqual(self.client.get("/", HTTP_HOST=BARBER)["Location"], "/account/login/")

    @override_settings(TATTOO_HOST="", TATTOO_ALIAS_HOSTS=[])
    def test_without_tattoo_host_the_studio_stays_on_main(self):
        self.client.force_login(self.owner)
        self.assertNotIn("Location", self.client.get("/", HTTP_HOST=MAIN))

    def test_dashboard_and_menu_use_studio_wording(self):
        response = self.staff(self.owner, "/")
        for text in ("tattoo-ui", "Seu estúdio", "Tatuadores", "Orçamentos novos", "/app/profissional/estudio/portfolio/"):
            self.assertContains(response, text)
        self.assertNotContains(response, "Sua barbearia")

    def test_app_identity(self):
        self.assertEqual(self.client.get("/imagens/app.webmanifest", HTTP_HOST=TATTOO).json()["name"], "ApPlanner Tattoo")
        self.assertEqual(self.client.get("/imagens/app.webmanifest", HTTP_HOST=MAIN).json()["name"], "ApPlanner")
        self.assertEqual(self.client.get("/imagens/app/192.png", HTTP_HOST=TATTOO).status_code, 200)


class QuoteTests(StudioCase):
    def test_client_request_reaches_the_studio(self):
        response = self.ask(references=[picture("a.png"), picture("b.png")], professional=self.artist.pk)
        quote = TattooQuote.objects.get()
        self.assertEqual(response["Location"], f"/p/agulha/orcamento/{quote.token}/")
        self.assertEqual((quote.unit, quote.phone, quote.references.count()), (self.unit, "5581988887777", 2))
        self.assertFalse(Customer.objects.exists())
        from communications.models import UserNotification
        self.assertEqual(set(UserNotification.objects.values_list("user_id", flat=True)),
                         {self.owner.pk, self.reception.pk, self.artist_user.pk})
        page = self.client.get(response["Location"], HTTP_HOST=TATTOO)
        self.assertContains(page, "Pedido enviado")
        self.assertIn("noindex", page["X-Robots-Tag"])

    def test_invalid_requests(self):
        self.assertContains(self.ask(phone="123"), "telefone")
        self.assertContains(self.ask(consent=""), "Confira os campos")
        self.assertContains(self.ask(references=SimpleUploadedFile("x.png", b"<svg onload=1>")), "Envie fotos em JPG")
        self.assertContains(self.ask(references=[picture() for _ in range(6)]), "até 5 fotos")
        self.ask(website="spam")
        foreign = Professional.objects.create(tenant=self.make("Outro", "outro", "tatuagem"), name="Zé")
        self.assertEqual(self.ask(professional=foreign.pk).status_code, 200)
        self.assertFalse(TattooQuote.objects.exists())

    def test_rate_limit_and_disabled_form(self):
        for _ in range(8):
            self.assertEqual(self.ask().status_code, 302)
        self.assertEqual(self.ask().status_code, 429)
        StudioSettings.objects.filter(tenant=self.tenant).update(quotes_enabled=False)
        self.assertEqual(self.client.get("/p/agulha/orcamento/", HTTP_HOST=TATTOO).status_code, 404)

    def test_only_studios_have_the_form(self):
        self.make("Navalha", "navalha", "Barbearia")
        self.assertEqual(self.client.get("/p/navalha/orcamento/", HTTP_HOST=BARBER).status_code, 404)

    def test_reference_photos_are_private(self):
        self.ask(references=picture(), professional=self.artist.pk)
        ref = QuoteReference.objects.get()
        url = f"/app/profissional/estudio/referencia/{ref.pk}/"
        self.assertEqual(self.client.get(url, HTTP_HOST=TATTOO).status_code, 302)
        self.assertEqual(self.client.get("/media/" + ref.image.name, HTTP_HOST=TATTOO).status_code, 404)
        self.assertEqual(self.staff(self.artist_user, url).status_code, 200)
        self.assertEqual(self.staff(self.other_user, url).status_code, 404)

    def test_answer_accept_and_schedule(self):
        quote = self.quote(email="ana@cliente.test")
        url = f"/app/profissional/estudio/orcamentos/{quote.pk}/"
        reply = {"action": "reply", "professional": self.artist.pk, "price": "600", "deposit": "150", "sessions": "2",
                 "session_minutes": "150", "reply": "Fica lindo"}
        self.assertContains(self.staff(self.artist_user, url, {**reply, "deposit": "700"}), "maior que o valor total")
        self.assertEqual(self.staff(self.artist_user, url, reply).status_code, 302)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "answered")
        from communications.models import Notification
        self.assertIn(quote.token, Notification.objects.get(template_key="tattoo_quote_answered").payload["text"])
        day = timezone.localdate() + timedelta(days=5)
        plan = {"action": "schedule", "service": self.service.pk, "date": day.isoformat(), "time": "14:00", "minutes": "150", "price": "300"}
        self.staff(self.owner, url, plan)  # o cliente ainda não aceitou
        self.assertFalse(Appointment.objects.exists())
        self.client.logout()
        public = f"/p/agulha/orcamento/{quote.token}/"
        self.assertContains(self.client.get(public, HTTP_HOST=TATTOO), "R$ 600,00")
        self.client.post(public, {"action": "accept"}, HTTP_HOST=TATTOO)
        self.client.post(public, {"action": "decline"}, HTTP_HOST=TATTOO)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "accepted")
        self.assertEqual(self.staff(self.reception, url, plan).status_code, 302)
        appointment = Appointment.objects.get()
        self.assertEqual((appointment.professional, appointment.unit, appointment.status, appointment.service_price_snapshot),
                         (self.artist, self.unit, "confirmed", 300))
        self.assertEqual(appointment.ends_at - appointment.starts_at, timedelta(minutes=150))
        self.assertEqual(appointment.customer.phone, "5581988887777")
        self.assertContains(self.staff(self.owner, url, plan), "não está disponível")
        self.assertContains(self.staff(self.owner, url, {**plan, "time": "07:00"}), "não está disponível")
        self.assertEqual(Appointment.objects.count(), 1)

    def test_scope_between_artists_and_studios(self):
        mine, free, theirs = self.quote(), self.quote(professional=None), self.quote(professional=self.other)
        base = "/app/profissional/estudio/orcamentos/"
        for row, status in ((mine, 200), (free, 200), (theirs, 404)):
            self.assertEqual(self.staff(self.artist_user, f"{base}{row.pk}/").status_code, status)
        north = Unit.objects.create(tenant=self.tenant, name="Norte")
        self.assertEqual(self.staff(self.reception, f"{base}{self.quote(unit=north).pk}/").status_code, 404)
        stranger = User.objects.create_user("x@outro.test", PASSWORD, role="owner", tenant=self.make("Outro", "outro", "tatuagem"))
        self.assertEqual(self.staff(stranger, f"{base}{mine.pk}/").status_code, 404)
        barber = User.objects.create_user("b@b.test", PASSWORD, role="owner", tenant=self.make("Navalha", "navalha", "Barbearia"))
        self.client.force_login(barber)
        self.assertEqual(self.client.get(base, HTTP_HOST=BARBER).status_code, 403)


class HealthFormTests(StudioCase):
    def setUp(self):
        super().setUp()
        customer = Customer.objects.create(tenant=self.tenant, name="Ana Lima", phone="5581988887777")
        self.row = HealthForm.objects.create(tenant=self.tenant, customer=customer, professional=self.artist)
        self.url = f"/p/agulha/ficha/{self.row.token}/"

    def sign(self, **extra):
        data = {f"q_{key}": "no" for key, _ in HealthForm.QUESTIONS}
        version = str(StudioSettings.for_tenant(self.tenant).updated_at.timestamp())
        data.update(birth_date="1990-05-10", signer_name="Ana Lima", accept="on", consent_version=version, **extra)
        return self.client.post(self.url, data, HTTP_HOST=TATTOO)

    def test_signature_is_encrypted_and_final(self):
        self.assertContains(self.sign(q_allergy="yes"), "Explique as respostas")
        self.assertEqual(self.sign(q_allergy="yes", details="Alergia a látex").status_code, 302)
        self.row.refresh_from_db()
        self.assertEqual(self.row.answers["details"], "Alergia a látex")
        with connection.cursor() as cursor:
            cursor.execute("SELECT answers_encrypted FROM tattoo_healthform WHERE id=%s", [self.row.pk])
            self.assertNotIn("látex", cursor.fetchone()[0])
        signed_at = self.row.signed_at
        self.sign(details="outra coisa")
        self.row.refresh_from_db()
        self.assertEqual((self.row.signed_at, self.row.answers["details"]), (signed_at, "Alergia a látex"))
        page = self.client.get(self.url, HTTP_HOST=TATTOO)
        self.assertContains(page, "Ficha assinada")
        self.assertNotContains(page, "látex, pomada")
        settings = StudioSettings.for_tenant(self.tenant)
        settings.consent_text = "Termo novo"
        settings.save()
        self.row.refresh_from_db()
        self.assertNotEqual(self.row.consent_text, "Termo novo")

    def test_minor_old_term_and_expired_link(self):
        young = (timezone.localdate() - timedelta(days=365 * 16)).isoformat()
        data = {f"q_{key}": "no" for key, _ in HealthForm.QUESTIONS}
        self.assertContains(self.client.post(self.url, {**data, "birth_date": young}, HTTP_HOST=TATTOO), "responsável legal")
        old = self.client.post(self.url, {**data, "birth_date": "1990-01-01", "signer_name": "Ana Lima", "accept": "on",
                                          "consent_version": "1"}, HTTP_HOST=TATTOO)
        self.assertContains(old, "atualizou o termo")
        HealthForm.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.get(self.url, HTTP_HOST=TATTOO).status_code, 410)
        self.assertIsNone(HealthForm.objects.get().signed_at)

    def test_who_can_read_the_answers(self):
        self.sign()
        path = f"/app/profissional/estudio/fichas/{self.row.pk}/"
        for user, status in ((self.owner, 200), (self.artist_user, 200), (self.other_user, 404), (self.reception, 403)):
            self.assertEqual(self.staff(user, path).status_code, status, user.email)
        self.assertEqual(self.staff(self.reception, "/app/profissional/estudio/fichas/").status_code, 200)


class PortfolioAndPlanTests(StudioCase):
    def test_portfolio_is_public_until_hidden(self):
        url = "/app/profissional/estudio/portfolio/"
        self.staff(self.artist_user, url, {"image": picture(), "title": "Serpente", "style": "blackwork"})
        self.assertFalse(PortfolioItem.objects.exists())
        self.staff(self.artist_user, url, {"image": picture(), "title": "Serpente", "style": "blackwork", "authorized": "on"})
        item = PortfolioItem.objects.get()
        self.assertEqual(item.professional, self.artist)
        self.staff(self.other_user, url, {"action": "delete", "item": item.pk})
        self.client.logout()
        page = self.client.get("/p/agulha/", HTTP_HOST=TATTOO)
        self.assertContains(page, "Serpente")
        self.assertContains(page, "/p/agulha/orcamento/")
        image = f"/imagens/tatuagem/{item.pk}/"
        self.assertEqual(self.client.get(image, HTTP_HOST=TATTOO).status_code, 200)
        self.staff(self.owner, url, {"action": "toggle", "item": item.pk})
        self.client.logout()
        self.assertEqual(self.client.get(image, HTTP_HOST=TATTOO).status_code, 404)

    def test_settings_are_for_managers(self):
        self.assertEqual(self.staff(self.artist_user, "/app/profissional/estudio/textos/").status_code, 403)
        self.assertEqual(self.staff(self.owner, "/app/profissional/estudio/textos/").status_code, 200)

    def test_plan_and_signup(self):
        from django.core.management import call_command
        from billing.models import Plan
        from billing.segment_access import segment_enabled
        call_command("seed_modules", verbosity=0)
        call_command("seed_sales_plans", preserve_existing=True, verbosity=0)
        plan = Plan.objects.get(slug="segment-tatuagem")
        self.assertEqual(str(plan.monthly_price), "99.90")
        self.client.logout()
        self.assertContains(self.client.get("/", HTTP_HOST=TATTOO), f"?plan={plan.pk}")
        self.assertNotContains(self.client.get("/", HTTP_HOST=MAIN), "Estúdio de Tatuagem")
        data = {"plan": plan.pk, "billing_cycle": "monthly", "payment_method": "card", "business_name": "Traço Fino",
                "postal_code": "55810-000", "category": "tatuagem", "owner_name": "Rui", "email": "rui@traco.test",
                "phone": "81977776666", "password": PASSWORD, "password_confirm": PASSWORD}
        wrong = Plan.objects.get(slug="segment-barbearia-salao")
        self.client.post("/cadastro/", {**data, "plan": wrong.pk}, HTTP_HOST=TATTOO)
        self.assertFalse(Tenant.objects.filter(name="Traço Fino").exists())
        page = self.client.get(f"/cadastro/?plan={plan.pk}", HTTP_HOST=TATTOO)
        quotes = {row["id"]: row["quotes"]["monthly"] for row in page.context["plan_conditions"]}
        response = self.client.post("/cadastro/", {**data, "price_quote": quotes[str(plan.pk)]}, HTTP_HOST=TATTOO)
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        tenant = Tenant.objects.get(name="Traço Fino")
        self.assertTrue(segment_enabled(tenant, "barbearia"))
        self.assertTrue(segment_enabled(tenant, "tatuagem"))
        self.assertFalse(segment_enabled(tenant, "arena"))
