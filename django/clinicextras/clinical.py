"""Prontuário opcional: termo de consentimento assinado na tela, periograma e ficha de ortodontia."""
import base64
import hashlib
from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from PIL import Image, UnidentifiedImageError

from core.audit import append_audit
from . import features
from .common import clinic_tenant
from .models import ConsentTemplate, OrthoVisit, PerioChart, SignedConsent

UPPER = [18, 17, 16, 15, 14, 13, 12, 11, 21, 22, 23, 24, 25, 26, 27, 28]
LOWER = [48, 47, 46, 45, 44, 43, 42, 41, 31, 32, 33, 34, 35, 36, 37, 38]
READY_TEXT = (
    "Eu, {nome}, CPF {cpf}, declaro que fui informado(a) de forma clara pelo(a) cirurgião(ã)-dentista sobre o diagnóstico, "
    "o tratamento proposto, as alternativas possíveis, os riscos, os benefícios, o tempo estimado e os cuidados necessários.\n\n"
    "Tive a oportunidade de fazer perguntas, que foram respondidas de forma satisfatória. Estou ciente de que o resultado "
    "depende também da minha colaboração, do comparecimento às consultas e dos cuidados recomendados.\n\n"
    "Autorizo a realização do tratamento, o registro de imagens e exames no meu prontuário e o uso dos meus dados pela "
    "{clinica} somente para o meu atendimento, conforme a Lei Geral de Proteção de Dados (LGPD).\n\n"
    "{cidade_data}"
)


def _patient(request, tenant, pk):
    from finance.reception_permissions import require
    from healthcare.patient_record import shared_patients
    require(request.user, "prontuarios")
    return get_object_or_404(shared_patients(request.user), pk=pk, tenant=tenant)


def _fill(text, tenant, patient):
    from healthcare.document_services import format_cpf
    today = timezone.localdate()
    months = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
    unit = tenant.units.filter(active=True).order_by("-is_primary", "name").first()
    city = (unit.city if unit else "") or ""
    when = f"{today.day:02d} de {months[today.month - 1]} de {today.year}"
    return (text.replace("{nome}", patient.name).replace("{cpf}", format_cpf(patient.cpf) or "não informado")
            .replace("{clinica}", tenant.name).replace("{data}", today.strftime("%d/%m/%Y"))
            .replace("{cidade_data}", f"{city + ', ' if city else ''}{when}."))


def record_context(user, tenant, patient):
    """Dados das seções opcionais do prontuário (vazio quando os recursos estão desligados)."""
    flags = features.current(tenant)
    context = {"consent_on": flags["termos"], "perio_on": flags["periograma"], "ortho_on": flags["ortodontia"]}
    if flags["termos"]:
        context["signed_consents"] = list(SignedConsent.objects.filter(tenant=tenant, customer=patient).select_related("file")[:30])
        context["consent_templates"] = list(ConsentTemplate.objects.filter(tenant=tenant, active=True))
    if flags["periograma"]:
        charts = list(PerioChart.objects.filter(tenant=tenant, customer=patient)[:10])
        for chart in charts:
            chart.summary = perio_summary(chart.data)
        context["perio_charts"] = charts
    if flags["ortodontia"]:
        context["ortho_visits"] = list(OrthoVisit.objects.filter(tenant=tenant, customer=patient)[:40])
        context["today_iso"] = timezone.localdate().isoformat()
    return context


# ---------------------------------------------------------------- Termos

@login_required
@never_cache
def consent_templates(request):
    tenant = clinic_tenant(request, feature="termos", managers_only=True)
    if request.method == "POST":
        action = request.POST.get("action")
        if action in {"create", "ready"}:
            title = " ".join((request.POST.get("title") or "Termo de consentimento para tratamento odontológico").split())[:120]
            text = READY_TEXT if action == "ready" else (request.POST.get("text") or "").strip()
            if len(text) < 20:
                messages.error(request, "Escreva o texto do termo.")
            else:
                ConsentTemplate.objects.create(tenant=tenant, title=title, text=text[:20000])
                messages.success(request, "Modelo de termo salvo.")
        elif action in {"update", "toggle"}:
            row = get_object_or_404(ConsentTemplate, pk=request.POST.get("template") or 0, tenant=tenant)
            if action == "toggle":
                row.active = not row.active
            else:
                row.title = " ".join((request.POST.get("title") or row.title).split())[:120]
                row.text = (request.POST.get("text") or row.text).strip()[:20000]
            row.save()
            messages.success(request, "Modelo atualizado.")
        else:
            raise PermissionDenied
        return redirect("extras-consent-templates")
    return render(request, "clinicextras/consent_templates.html", {"rows": ConsentTemplate.objects.filter(tenant=tenant)})


def _signature_png(data_url):
    prefix = "data:image/png;base64,"
    if not data_url or not data_url.startswith(prefix) or len(data_url) > 900_000:
        raise ValidationError("Assinatura inválida. Peça para o paciente assinar no quadro.")
    raw = base64.b64decode(data_url[len(prefix):], validate=True)
    try:
        with Image.open(BytesIO(raw)) as picture:
            if picture.format != "PNG" or picture.width > 2400 or picture.height > 1200:
                raise ValidationError("Assinatura inválida.")
            gray = picture.convert("RGBA")
            alpha_or_dark = sum(1 for r, g, b, a in gray.getdata() if a > 40 and (r + g + b) < 600)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValidationError("Assinatura inválida.") from exc
    if alpha_or_dark < 80:
        raise ValidationError("A assinatura está em branco. Peça para o paciente assinar no quadro.")
    return raw


def consent_pdf(*, tenant, title, text, patient, signer_name, signature, signed_at, ip, digest):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image as PDFImage, Paragraph, SimpleDocTemplate, Spacer
    from healthcare.pdf_styles import clinical_pdf_styles
    base = clinical_pdf_styles()["Normal"]
    body = ParagraphStyle("cbody", parent=base, fontSize=11, leading=16, spaceAfter=8)
    head = ParagraphStyle("chead", parent=base, fontName="ClinicalVera-Bold", fontSize=14, leading=18, alignment=1, spaceAfter=14)
    small = ParagraphStyle("csmall", parent=base, fontSize=8, leading=11, textColor="#4b5563")
    out = BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=56, rightMargin=56, topMargin=56, bottomMargin=56, title=title)
    story = [Paragraph(escape(tenant.name), small), Spacer(1, 6), Paragraph(escape(title.upper()), head)]
    for block in text.split("\n"):
        story.append(Paragraph(escape(block) or "&nbsp;", body))
    picture = Image.open(BytesIO(signature)).convert("RGBA")
    width = 220
    height = width * picture.height / picture.width
    if height > 90:
        height, width = 90, 90 * picture.width / picture.height
    png = BytesIO()
    picture.save(png, "PNG")
    png.seek(0)
    story += [Spacer(1, 18), PDFImage(ImageReader(png), width=width, height=height), Paragraph("_" * 48, body),
              Paragraph(f"<b>{escape(signer_name)}</b>" + (f" · CPF {escape(patient.cpf)}" if patient.cpf else ""), body),
              Spacer(1, 10),
              Paragraph(escape(f"Assinado eletronicamente na tela em {timezone.localtime(signed_at):%d/%m/%Y às %H:%M}"
                               f"{' · IP ' + ip if ip else ''} · paciente: {patient.name}."), small),
              Paragraph(escape(f"Código de integridade do texto (SHA-256): {digest}"), small)]
    doc.build(story)
    return out.getvalue()


@login_required
@never_cache
def consent_sign(request, pk):
    tenant = clinic_tenant(request, feature="termos")
    patient = _patient(request, tenant, pk)
    template = get_object_or_404(ConsentTemplate, pk=request.GET.get("modelo") or request.POST.get("template") or 0, tenant=tenant, active=True)
    text = _fill(template.text, tenant, patient)
    if request.method == "POST":
        try:
            if request.POST.get("agree") != "on":
                raise ValidationError("O paciente precisa marcar que leu e concorda.")
            signer = " ".join((request.POST.get("signer_name") or patient.name).split())[:160]
            if request.POST.get("text_sha256") != hashlib.sha256(text.encode()).hexdigest():
                raise ValidationError("O texto do termo mudou enquanto estava aberto. Abra de novo.")
            signature = _signature_png(request.POST.get("signature", ""))
            now = timezone.now()
            ip = (request.META.get("REMOTE_ADDR") or "")[:45] or None
            digest = hashlib.sha256(text.encode()).hexdigest()
            pdf = consent_pdf(tenant=tenant, title=template.title, text=text, patient=patient, signer_name=signer,
                              signature=signature, signed_at=now, ip=ip or "", digest=digest)
            with transaction.atomic():
                from cryptography.fernet import Fernet
                from django.conf import settings
                from healthcare.file_models import PatientFile
                cipher = Fernet(settings.FIELD_ENCRYPTION_KEY.encode())
                stored = PatientFile.objects.create(
                    tenant=tenant, customer=patient, kind="document", title=f"{template.title} (assinado)"[:120],
                    taken_on=timezone.localdate(), filename=f"termo-assinado-{patient.pk}.pdf", mime_type="application/pdf",
                    content_encrypted=cipher.encrypt(pdf), size=len(pdf), original_size=len(pdf),
                    sha256=hashlib.sha256(pdf).hexdigest(), uploaded_by=request.user)
                row = SignedConsent.objects.create(tenant=tenant, customer=patient, template=template, title=template.title,
                                                   signer_name=signer, file=stored, text_sha256=digest, ip_address=ip,
                                                   collected_by=request.user)
            append_audit(tenant=tenant, user=request.user, request=request, action="clinic.consent.signed",
                         entity_type="SignedConsent", entity_id=row.pk, after={"customer": patient.pk, "sha256": digest})
            messages.success(request, "Termo assinado e guardado no prontuário (Imagens e exames).")
            return redirect(reverse("dental-patient-record", args=[patient.pk]) + "#termos")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
    return render(request, "clinicextras/consent_sign.html", {
        "patient": patient, "template": template, "text": text, "text_sha256": hashlib.sha256(text.encode()).hexdigest()})


# ---------------------------------------------------------------- Periograma

def perio_summary(data):
    sites = bleeding = deep = 0
    total = 0
    for tooth in (data or {}).values():
        for side in ("v", "l"):
            for i, value in enumerate(tooth.get(side) or []):
                if value is None:
                    continue
                sites += 1
                total += value
                deep += value >= 4
                bleeding += bool((tooth.get("b" + side) or [0, 0, 0])[i])
    return {"sites": sites, "bleeding_pct": round(100 * bleeding / sites) if sites else 0, "deep": deep,
            "mean": round(total / sites, 1) if sites else 0}


def _int(raw, low, high):
    raw = (raw or "").strip()
    if raw == "":
        return None
    value = int(raw)
    if not low <= value <= high:
        raise ValueError
    return value


@login_required
@never_cache
def perio(request, pk):
    tenant = clinic_tenant(request, feature="periograma")
    patient = _patient(request, tenant, pk)
    if request.method == "POST":
        try:
            data = {}
            for tooth in UPPER + LOWER:
                entry = {"v": [_int(request.POST.get(f"v_{tooth}_{i}"), 0, 20) for i in range(3)],
                         "l": [_int(request.POST.get(f"l_{tooth}_{i}"), 0, 20) for i in range(3)],
                         "bv": [1 if request.POST.get(f"bv_{tooth}_{i}") else 0 for i in range(3)],
                         "bl": [1 if request.POST.get(f"bl_{tooth}_{i}") else 0 for i in range(3)],
                         "mob": _int(request.POST.get(f"mob_{tooth}"), 0, 3),
                         "absent": bool(request.POST.get(f"abs_{tooth}"))}
                if entry["absent"] or any(v is not None for v in entry["v"] + entry["l"]) or entry["mob"] is not None:
                    data[str(tooth)] = entry
            if not data:
                raise ValidationError("Preencha ao menos um dente.")
            exam = date.fromisoformat(request.POST.get("exam_date") or timezone.localdate().isoformat())
            from healthcare.patient_record import _default_professional
            row = PerioChart.objects.create(tenant=tenant, customer=patient, exam_date=exam, data=data,
                                            notes=(request.POST.get("notes") or "")[:4000], created_by=request.user,
                                            professional_id=_default_professional(request.user, patient, True))
            append_audit(tenant=tenant, user=request.user, request=request, action="clinic.perio.saved",
                         entity_type="PerioChart", entity_id=row.pk)
            messages.success(request, "Periograma salvo no prontuário.")
            return redirect(reverse("dental-patient-record", args=[patient.pk]) + "#periograma")
        except ValueError:
            messages.error(request, "Revise os números: profundidade de 0 a 20 mm e mobilidade de 0 a 3.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
    chart = None
    if request.GET.get("ver"):
        chart = get_object_or_404(PerioChart, pk=request.GET["ver"], tenant=tenant, customer=patient)
    base = chart.data if chart else {}
    def rows(teeth):
        return [{"tooth": t, **(base.get(str(t)) or {"v": [None] * 3, "l": [None] * 3, "bv": [0] * 3, "bl": [0] * 3, "mob": None, "absent": False}),
                "sites": range(3)} for t in teeth]
    return render(request, "clinicextras/perio.html", {
        "patient": patient, "chart": chart, "upper": rows(UPPER), "lower": rows(LOWER),
        "summary": perio_summary(base) if chart else None, "today_iso": timezone.localdate().isoformat()})


# ---------------------------------------------------------------- Ortodontia

@login_required
@never_cache
def ortho(request, pk):
    tenant = clinic_tenant(request, feature="ortodontia")
    patient = _patient(request, tenant, pk)
    if request.method != "POST":
        return redirect(reverse("dental-patient-record", args=[patient.pk]) + "#ortodontia")
    try:
        visit = date.fromisoformat(request.POST.get("visit_date") or timezone.localdate().isoformat())
        if visit > timezone.localdate():
            raise ValidationError("A data não pode ser futura.")
        fields = {k: (request.POST.get(k) or "").strip()[:200] for k in ("upper_arch", "lower_arch", "elastics", "brackets", "next_step")}
        notes = (request.POST.get("notes") or "").strip()[:4000]
        if not any(fields.values()) and not notes:
            raise ValidationError("Preencha ao menos um campo da manutenção.")
        from healthcare.patient_record import _default_professional
        row = OrthoVisit.objects.create(tenant=tenant, customer=patient, visit_date=visit, notes=notes, created_by=request.user,
                                        professional_id=_default_professional(request.user, patient, True), **fields)
        append_audit(tenant=tenant, user=request.user, request=request, action="clinic.ortho.saved",
                     entity_type="OrthoVisit", entity_id=row.pk)
        messages.success(request, "Manutenção ortodôntica registrada.")
    except ValueError:
        messages.error(request, "Data inválida.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect(reverse("dental-patient-record", args=[patient.pk]) + "#ortodontia")
