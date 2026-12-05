"""Capture real dental and physiotherapy screens with disposable, explicitly synthetic data.

Every name, phone, CRO/CREFITO and clinical note below is invented. Always uses a NEW SQLite
database under /tmp and never reads a deployment database. Images are printed to the job log
(base64) so they can be reviewed and committed without production access.
"""
import base64
import hashlib
import io
import json
import os
import secrets
import sys
import tempfile
import threading
import uuid
from datetime import datetime, time, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from wsgiref.simple_server import make_server

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
STAMP = "20261205"
BASE = "http://127.0.0.1:8766"

DENTAL_PATIENTS = [
    ("Mariana Costa Albuquerque", "81991230001"), ("Lucas Henrique Barros", "81991230002"),
    ("Beatriz Nogueira Lima", "81991230003"), ("Rafael Antunes Moreira", "81991230004"),
    ("Camila Torres Vasconcelos", "81991230005"), ("Pedro Augusto Sales", "81991230006"),
    ("Helena Duarte Pires", "81991230007"), ("Gustavo Menezes Rocha", "81991230008"),
    ("Isabela Freitas Cardoso", "81991230009"), ("Thiago Brandão Lopes", "81991230010"),
]
PHYSIO_PATIENTS = [
    ("Ricardo Almeida Fontes", "81992340001"), ("Fernanda Siqueira Melo", "81992340002"),
    ("Joana Pereira Batista", "81992340003"), ("Carlos Eduardo Pinto", "81992340004"),
    ("Luiza Martins Queiroz", "81992340005"), ("André Luiz Carvalho", "81992340006"),
]
HIDE = """
.help-fab,.help-dialog,.app-install-strip,[data-app-install-strip],.due-popup,#due-popup,.billing-due-popup{display:none!important}
*{caret-color:transparent!important}
"""


def main():
    with tempfile.TemporaryDirectory(prefix="applanner-clinic-preview-") as temporary:
        os.environ.update(
            DJANGO_SETTINGS_MODULE="applanner.test_settings",
            DATABASE_URL="sqlite:///" + str(Path(temporary) / "preview.sqlite3"),
            DJANGO_DEBUG="true", DJANGO_ALLOWED_HOSTS="127.0.0.1,localhost,testserver",
            DJANGO_SECRET_KEY=secrets.token_urlsafe(64),
            DJANGO_FIELD_ENCRYPTION_KEY=base64.urlsafe_b64encode(os.urandom(32)).decode(),
            SECURE_SSL_REDIRECT="false", PUBLIC_BASE_URL=BASE,
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
            CELERY_BROKER_URL="memory://", CELERY_RESULT_BACKEND="cache+memory://",
        )
        import django
        from django.conf import settings
        settings.MEDIA_ROOT = Path(temporary) / "media"
        settings.STORAGES = {
            "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
        }
        settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
        settings.DATABASES["default"]["CONN_MAX_AGE"] = 0
        django.setup()
        from django.core.management import call_command
        from django.contrib.staticfiles.handlers import StaticFilesHandler
        from django.core.wsgi import get_wsgi_application
        from django.test import Client
        from playwright.sync_api import sync_playwright

        import billing.entitlements as entitlements
        # Demo clinics show a two-professional team; the paid-seat rule is not what we are filming.
        entitlements.validate_professional_capacity = lambda professional: None
        call_command("migrate", verbosity=0, interactive=False)
        call_command("seed_modules", preserve_existing=True, verbosity=0)
        dental = build_clinic("odontologia")
        physio = build_clinic("fisioterapia")

        def cookie_for(user):
            client = Client()
            client.force_login(user)
            return client.cookies[settings.SESSION_COOKIE_NAME].value

        cookies = {(clinic["tenant"].pk, who): cookie_for(clinic[who])
                   for clinic in (dental, physio) for who in ("owner", "doctor", "reception")}
        server = make_server("127.0.0.1", 8766, StaticFilesHandler(get_wsgi_application()))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        shots = [
            # name, clinic, user key, url, wait selector, mobile, clip selector
            ("odonto-prontuario", dental, "doctor", dental["urls"]["assessment"], "main", False, None),
            ("odonto-odontograma", dental, "doctor", dental["urls"]["assessment"], ".odontogram", False, ".da-chart"),
            ("odonto-recepcao", dental, "owner", dental["urls"]["reception"], "main", False, None),
            ("odonto-agenda", dental, "owner", dental["urls"]["calendar"], "main", False, None),
            ("odonto-dashboard", dental, "owner", dental["urls"]["dashboard"], "main", False, None),
            ("odonto-odontograma-celular", dental, "doctor", dental["urls"]["assessment"], ".odontogram", True, ".da-chart"),
            ("odonto-recepcao-celular", dental, "owner", dental["urls"]["reception"], ".rp-day", True, ".rp-day"),
            ("fisio-avaliacao", physio, "doctor", physio["urls"]["assessment"], "main", False, None),
            ("fisio-mapa", physio, "doctor", physio["urls"]["assessment"], "#pa-body-maps", False, "PARENT:#pa-body-maps"),
            ("fisio-agenda", physio, "owner", physio["urls"]["calendar"], "main", False, None),
            ("fisio-dashboard", physio, "owner", physio["urls"]["dashboard"], "main", False, None),
            ("fisio-mapa-celular", physio, "doctor", physio["urls"]["assessment"], "#pa-body-maps", True, "PARENT:#pa-body-maps"),
        ]
        only = set(filter(None, os.environ.get("CAPTURE_ONLY", "").split(",")))
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                for name, clinic, who, url, selector, mobile, clip in shots:
                    if only and name not in only:
                        continue
                    options = (dict(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                    is_mobile=True, has_touch=True) if mobile
                               else dict(viewport={"width": 1440, "height": 900}))
                    context = browser.new_context(locale="pt-BR", color_scheme="light",
                                                  reduced_motion="reduce", timezone_id="America/Recife", **options)
                    context.route("**/*", lambda route: route.continue_()
                                  if urlsplit(route.request.url).hostname in {"127.0.0.1", "localhost"}
                                  else route.abort())
                    context.add_cookies([{"name": settings.SESSION_COOKIE_NAME,
                                          "value": cookies[(clinic["tenant"].pk, who)], "url": BASE}])
                    context.add_init_script("try{localStorage.setItem('applanner-theme','light')}catch(e){}")
                    page = context.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    response = page.goto(BASE + url, wait_until="networkidle")
                    try:
                        page.locator(selector).first.wait_for(state="visible", timeout=8000)
                    except Exception as exc:  # keep the evidence; the log shows what went wrong
                        errors.append("wait:" + str(exc)[:200])
                    page.add_style_tag(content=HIDE)
                    page.evaluate("document.fonts.ready")
                    page.wait_for_timeout(500)
                    info = page.evaluate("""() => ({url: location.pathname + location.search,
                        h1: (document.querySelector('h1')||{}).textContent || '',
                        height: document.documentElement.scrollHeight})""")
                    print("APPLANNER_SHOT " + json.dumps({"name": name, "status": response.status,
                          "errors": errors, **info}, ensure_ascii=False), flush=True)
                    if clip and clip.startswith("PARENT:"):
                        target = page.locator(clip[7:]).first.locator("xpath=ancestor-or-self::section[1]")
                    elif clip:
                        target = page.locator(clip).first
                    if clip:
                        target.scroll_into_view_if_needed()
                        page.wait_for_timeout(300)
                        picture = target.screenshot(animations="disabled")
                    else:
                        picture = page.screenshot(animations="disabled")
                    with Image.open(io.BytesIO(picture)) as probe:
                        native = probe.width
                    sizes = [780] if mobile else ([1440, 960] if native >= 1400 else [min(native, 1200), min(native, 800)])
                    for width in sorted(set(sizes), reverse=True):
                        output_image(f"clinic-{name}-{STAMP}-{width}.webp", picture, width)
                    context.close()
                for width in (1440, 390):
                    if only and "home" not in only:
                        break
                    context = browser.new_context(viewport={"width": width, "height": 900 if width > 700 else 844},
                                                  device_scale_factor=1 if width > 700 else 2,
                                                  locale="pt-BR", color_scheme="light", reduced_motion="reduce")
                    context.route("**/*", lambda route: route.continue_()
                                  if urlsplit(route.request.url).hostname in {"127.0.0.1", "localhost"}
                                  else route.abort())
                    page = context.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    response = page.goto(BASE + "/", wait_until="networkidle")
                    section = page.locator("#clinicas")
                    for tab in ("odonto", "fisio"):
                        page.locator(f'[data-clinic-tab="{tab}"]').click()
                        section.scroll_into_view_if_needed()
                        page.evaluate("document.querySelectorAll('#clinicas img').forEach(i => i.loading = 'eager')")
                        page.wait_for_function("[...document.querySelectorAll('#clinicas .clinic-panel:not([hidden]) img')].every(i => i.complete && i.naturalWidth)")
                        page.wait_for_timeout(700)
                        overflow = page.evaluate("document.documentElement.scrollWidth > innerWidth")
                        print("APPLANNER_SHOT " + json.dumps({"name": f"home-{tab}-{width}", "status": response.status,
                              "errors": errors, "overflow": overflow}), flush=True)
                        output_image(f"proof-home-clinicas-{tab}-{width}.webp", section.screenshot(animations="disabled"),
                                     1440 if width > 700 else 780)
                    context.close()
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
        print("APPLANNER_CAPTURE_OK", json.dumps({"source": os.environ.get("GITHUB_SHA", ""),
              "synthetic_data": True, "production_access": False}), flush=True)


def build_clinic(kind):
    from django.utils import timezone
    from zoneinfo import ZoneInfo
    from accounts.models import User
    from billing.models import Module, TenantModule
    from healthcare.models import ClinicalRegistration
    from scheduling.models import (Appointment, Customer, Professional, ProfessionalAvailability,
                                   ProfessionalBreak, Service, TenantScheduleSettings)
    from tenants.models import Tenant, Unit, UnitBusinessHours
    from django.urls import reverse

    dental = kind == "odontologia"
    name = "Clínica Sorriso Aberto" if dental else "Movimento Fisioterapia"
    slug = "sorriso-aberto-demo" if dental else "movimento-fisio-demo"
    tenant = Tenant.objects.create(
        name=name, slug=slug, public_slug=slug, category=kind, status="active",
        public_enabled=True, public_booking_enabled=True,
        description="Clínica de demonstração. Todos os nomes e dados são fictícios.")
    for module_slug in ("medical_records", "dentistry" if dental else "physiotherapy"):
        module, _ = Module.objects.get_or_create(slug=module_slug, defaults={"name": module_slug})
        TenantModule.objects.update_or_create(tenant=tenant, module=module, defaults={"enabled": True})
    unit = Unit.objects.create(tenant=tenant, name="Unidade Boa Viagem", is_primary=True,
                               address="Avenida Demonstração", address_number="100", city="Recife",
                               state="PE", postal_code="51000-000", latitude=-8.12, longitude=-34.9)
    owner = User.objects.create_user(email=f"gestao@{slug}.example.test", first_name="Patrícia",
                                     last_name="Gomes", role="owner", tenant=tenant)
    reception = User.objects.create_user(email=f"recepcao@{slug}.example.test", first_name="Renata",
                                         last_name="Alves", role="reception", tenant=tenant)
    pros = []
    team = ([("Dra. Camila Rocha", "Ortodontia", "CRO", "12345"), ("Dr. Bruno Teixeira", "Implantodontia", "CRO", "23456")]
            if dental else [("Dr. Rafael Lima", "Ortopédica", "CREFITO", "123456-F"), ("Dra. Sofia Ramos", "Neurofuncional", "CREFITO", "234567-F")])
    for index, (pro_name, specialty, council, number) in enumerate(team, 1):
        first, last = pro_name.split(" ", 1)[1].split(" ", 1)
        user = User.objects.create_user(email=f"pro{index}@{slug}.example.test", first_name=first,
                                        last_name=last, role="professional", tenant=tenant)
        pro = Professional.objects.create(tenant=tenant, unit=unit, user=user, name=pro_name,
                                          specialty=specialty, public_slug=f"{slug}-pro-{index}")
        ClinicalRegistration.objects.create(professional=pro, council=council, number=number,
                                            jurisdiction="PE", professional_name=pro_name)
        pros.append(pro)
    services = [Service.objects.create(tenant=tenant, unit=unit, name=s, duration_minutes=d, price=p)
                for s, d, p in ([("Avaliação odontológica", 30, 120), ("Limpeza e profilaxia", 45, 180),
                                 ("Restauração em resina", 60, 250), ("Manutenção ortodôntica", 30, 150)]
                                if dental else
                                [("Avaliação fisioterapêutica", 60, 150), ("Sessão de fisioterapia", 50, 110),
                                 ("Pilates clínico", 50, 90), ("RPG", 50, 120)])]
    for weekday in range(1, 8):
        UnitBusinessHours.objects.create(tenant=tenant, unit=unit, weekday=weekday, opens_at=time(8), closes_at=time(19))
        for pro in pros:
            ProfessionalAvailability.objects.create(tenant=tenant, professional=pro, weekday=weekday,
                                                    start_time=time(8), end_time=time(19))
            ProfessionalBreak.objects.create(tenant=tenant, professional=pro, weekday=weekday,
                                             start_time=time(12), end_time=time(13), label="Almoço")
    TenantScheduleSettings.objects.create(tenant=tenant, minimum_notice_minutes=0)
    people = DENTAL_PATIENTS if dental else PHYSIO_PATIENTS
    from datetime import date
    patients = [Customer.objects.create(tenant=tenant, name=n, phone=p, email=f"paciente{i}@example.test",
                                        birth_date=date(1980 + i * 3, (i % 12) + 1, 10 + i), street="Rua Demonstração",
                                        address_number=str(100 + i), district="Boa Viagem", city="Recife",
                                        state="PE", postal_code="51000-000")
                for i, (n, p) in enumerate(people, 1)]
    tz = ZoneInfo(tenant.timezone)
    now = timezone.now().astimezone(tz)
    today = now.date()
    monday = today - timedelta(days=today.weekday())
    hours = [8, 9, 10, 11, 14, 15, 16, 17]
    slot = 0
    for day_index in range(6):
        day = monday + timedelta(days=day_index)
        for hour_index, hour in enumerate(hours):
            if (day_index + hour_index) % 3 == 2:
                continue
            pro = pros[(hour_index + day_index) % 2]
            service = services[(hour_index + day_index) % len(services)]
            patient = patients[slot % len(patients)]
            slot += 1
            start = datetime.combine(day, time(hour, 30 if hour_index % 2 else 0), tzinfo=tz)
            status = ("completed" if start < now - timedelta(hours=1) else
                      "confirmed" if hour_index % 2 == 0 else "pending")
            row = Appointment.objects.create(tenant=tenant, unit=unit, customer=patient, professional=pro,
                                             service=service, starts_at=start,
                                             ends_at=start + timedelta(minutes=service.duration_minutes),
                                             status=status, source="internal")
            if status == "confirmed" and hasattr(row, "customer_confirmed_at"):
                row.customer_confirmed_at = now - timedelta(hours=3)
                row.save(update_fields=["customer_confirmed_at"])
    # A completed visit with the main patient, so the record and assessment are linked to the dentist/physio.
    main, doctor_pro = patients[0], pros[0]
    visit_start = now - timedelta(days=7)
    visit = Appointment.objects.create(tenant=tenant, unit=unit, customer=main, professional=doctor_pro,
                                       service=services[0], starts_at=visit_start,
                                       ends_at=visit_start + timedelta(minutes=60), status="completed",
                                       source="internal")
    doctor = doctor_pro.user
    if dental:
        assessment = dental_assessment(tenant, main, doctor_pro, doctor, visit)
        urls = {"assessment": reverse("dental-assessment-detail", args=[assessment.pk]),
                "record": reverse("dental-patient-record", args=[main.pk]),
                "dashboard": reverse("dental-dashboard")}
    else:
        assessment = physio_assessment(tenant, main, doctor_pro, doctor, visit)
        urls = {"assessment": reverse("physio-assessment-detail", args=[assessment.pk]),
                "dashboard": reverse("physio-dashboard")}
    urls["reception"] = reverse("reception-panel")
    urls["calendar"] = reverse("operation-calendar") + f"?mode=week&unit={unit.pk}&date={today.isoformat()}"
    return {"tenant": tenant, "owner": owner, "reception": reception, "doctor": doctor, "urls": urls}


def dental_assessment(tenant, patient, pro, doctor, visit):
    from healthcare.dental_assessment_forms import AssessmentForm
    from healthcare.dental_assessment_services import save_assessment
    odontogram = {
        "16": [{"condition": "restauracao", "surfaces": ["oclusal"], "note": "Resina antiga, sem infiltração"}],
        "26": [{"condition": "carie", "surfaces": ["mesial", "oclusal"], "note": "Lesão inicial"}],
        "36": [{"condition": "endodontia", "surfaces": ["raiz"], "note": "Canal tratado"}],
        "46": [{"condition": "carie", "surfaces": ["oclusal"], "note": "Indicada restauração"}],
        "18": [{"condition": "extracao_indicada", "surfaces": [], "note": "Terceiro molar semi-incluso"}],
        "11": [{"condition": "coroa", "surfaces": [], "note": "Coroa cerâmica"}],
        "24": [{"condition": "selante", "surfaces": ["oclusal"], "note": ""}],
        "37": [{"condition": "ausente", "surfaces": [], "note": ""}],
    }
    plan = [
        {"text": "Restauração em resina", "tooth": "46", "amount": "250.00", "status": "pending"},
        {"text": "Restauração em resina", "tooth": "26", "amount": "250.00", "status": "pending"},
        {"text": "Extração do terceiro molar", "tooth": "18", "amount": "380.00", "status": "approved"},
        {"text": "Limpeza e profilaxia", "tooth": "", "amount": "180.00", "status": "completed"},
    ]
    data = dict(submission_key=str(uuid.uuid4()), customer=patient.pk, professional=pro.pk,
                evaluation_date=visit.starts_at.date().isoformat(), version=0,
                chief_complaint="Sensibilidade ao frio no lado esquerdo há duas semanas.",
                findings="Lesões cariosas em 26 e 46. Gengiva saudável. Terceiro molar 18 semi-incluso.",
                medical_history="Nega alergias. Sem uso contínuo de medicamentos.",
                systemic_flags=[], dental_flags=["Bruxismo"],
                goals=json.dumps([{"text": "Eliminar sensibilidade e tratar lesões cariosas"}]),
                treatment_plan=json.dumps(plan), odontogram_json=json.dumps(odontogram))
    form = AssessmentForm(data, user=doctor, assessment=None, finalizing=False)
    if not form.is_valid():
        raise RuntimeError("Avaliação odontológica fictícia inválida: " + form.errors.as_json())
    return save_assessment(form=form, user=doctor, assessment_id=None, finalize=False)


def physio_assessment(tenant, patient, pro, doctor, visit):
    from healthcare.assessment_forms import AssessmentForm
    from healthcare.assessment_services import save_assessment
    data = {
        "submission_key": str(uuid.uuid4()), "customer": patient.pk, "professional": pro.pk,
        "evaluation_date": visit.starts_at.date().isoformat(), "version": 0,
        "chief_complaint": "Dor lombar ao ficar sentado por longos períodos, há três meses.",
        "body_findings": json.dumps({
            "lower_back": {"pain": 7, "condition": "pain", "note": "Piora ao fim do dia"},
            "knee_right": {"pain": 4, "condition": "pain", "note": "Ao subir escadas"},
            "shoulder_left": {"pain": 3, "condition": "pain", "note": "Leve, ao elevar o braço"},
        }),
        "goals": json.dumps([{"text": "Reduzir a dor lombar para 2/10", "achieved": False},
                             {"text": "Voltar a caminhar 30 minutos sem dor", "achieved": False}]),
        "treatment_plan": json.dumps([{"text": "Fortalecimento de core", "frequency": "2x semana"},
                                      {"text": "Mobilidade lombar e alongamentos", "frequency": "diário"},
                                      {"text": "Orientação postural no trabalho", "frequency": "1x"}]),
    }
    form = AssessmentForm(data, user=doctor, assessment=None, finalizing=False)
    if not form.is_valid():
        raise RuntimeError("Avaliação de fisioterapia fictícia inválida: " + form.errors.as_json())
    return save_assessment(form=form, user=doctor, assessment_id=None, finalize=False)


def output_image(name, content, width):
    with Image.open(io.BytesIO(content)) as source:
        resized = source.resize((width, round(source.height * width / source.width)), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        resized.convert("RGB").save(buffer, format="WEBP", quality=82, method=6)
    data = buffer.getvalue()
    print("APPLANNER_IMAGE_START " + name, flush=True)
    encoded = base64.b64encode(data).decode()
    for offset in range(0, len(encoded), 8192):
        print("APPLANNER_IMAGE_DATA " + encoded[offset:offset + 8192], flush=True)
    print("APPLANNER_IMAGE_END " + name + " " + hashlib.sha256(data).hexdigest(), flush=True)


if __name__ == "__main__":
    main()
