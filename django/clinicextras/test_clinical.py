import base64
import hashlib
from io import BytesIO

from django.test import TestCase
from django.urls import reverse
from PIL import Image, ImageDraw

from healthcare import test_dental_assessments as dental
from healthcare.file_models import PatientFile

from . import features
from .clinical import READY_TEXT, _fill
from .models import ConsentTemplate, OrthoVisit, PerioChart, SignedConsent


def signature():
    picture = Image.new("RGBA", (900, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(picture)
    draw.line([(50, 200), (300, 80), (500, 220), (850, 60)], fill=(15, 23, 42, 255), width=6)
    out = BytesIO()
    picture.save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


class ClinicalExtrasTests(TestCase):
    create = dental.DentalAssessmentTests.create

    def setUp(self):
        dental.DentalAssessmentTests.setUp(self)
        self.record = reverse("dental-patient-record", args=[self.patient.pk])

    def test_sections_hidden_when_off(self):
        self.client.force_login(self.doctor)
        page = self.client.get(self.record)
        self.assertNotContains(page, 'id="periograma"')
        self.assertEqual(self.client.get(reverse("extras-perio", args=[self.patient.pk])).status_code, 403)

    def test_consent_signed_on_screen_becomes_pdf_in_record(self):
        features.save(self.tenant, self.owner, {"termos": True})
        template = ConsentTemplate.objects.create(tenant=self.tenant, title="Termo geral", text=READY_TEXT)
        self.client.force_login(self.doctor)
        url = reverse("extras-consent-sign", args=[self.patient.pk]) + f"?modelo={template.pk}"
        self.assertContains(self.client.get(url), self.patient.name)
        text = _fill(template.text, self.tenant, self.patient)
        data = {"template": template.pk, "text_sha256": hashlib.sha256(text.encode()).hexdigest(), "signature": signature(),
                "signer_name": self.patient.name}
        self.client.post(url, data)
        self.assertFalse(SignedConsent.objects.exists())  # sem marcar "li e concordo"
        self.client.post(url, {**data, "agree": "on"})
        row = SignedConsent.objects.get()
        self.assertEqual(row.file.mime_type, "application/pdf")
        self.assertTrue(PatientFile.objects.filter(customer=self.patient, kind="document").exists())
        self.assertContains(self.client.get(self.record), "Termo geral")

    def test_blank_signature_refused(self):
        features.save(self.tenant, self.owner, {"termos": True})
        template = ConsentTemplate.objects.create(tenant=self.tenant, title="T", text="Texto do termo de teste para assinar.")
        blank = BytesIO()
        Image.new("RGBA", (900, 300), (0, 0, 0, 0)).save(blank, "PNG")
        self.client.force_login(self.doctor)
        text = _fill(template.text, self.tenant, self.patient)
        self.client.post(reverse("extras-consent-sign", args=[self.patient.pk]), {
            "template": template.pk, "agree": "on", "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "signature": "data:image/png;base64," + base64.b64encode(blank.getvalue()).decode()})
        self.assertFalse(SignedConsent.objects.exists())

    def test_perio_and_ortho_saved(self):
        features.save(self.tenant, self.owner, {"periograma": True, "ortodontia": True})
        self.client.force_login(self.doctor)
        self.client.post(reverse("extras-perio", args=[self.patient.pk]), {"v_16_0": "3", "v_16_1": "5", "bv_16_1": "on", "mob_16": "1"})
        chart = PerioChart.objects.get()
        self.assertEqual(chart.data["16"]["v"], [3, 5, None])
        self.client.post(reverse("extras-ortho", args=[self.patient.pk]), {"upper_arch": "0.016 NiTi", "elastics": "classe II"})
        self.assertEqual(OrthoVisit.objects.get().upper_arch, "0.016 NiTi")
        page = self.client.get(self.record)
        self.assertContains(page, "bolsas ≥ 4 mm: 1")
        self.assertContains(page, "0.016 NiTi")
