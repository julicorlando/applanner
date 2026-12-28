from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image, ImageFilter

from . import test_dental_assessments as dental
from .file_models import PatientFile
from .patient_files import content, convert_image


def photo(size=(4000, 3000)):
    picture = Image.effect_noise(size, 40).convert("RGB").filter(ImageFilter.GaussianBlur(2))
    stream = BytesIO()
    picture.save(stream, "JPEG", quality=95)
    return stream.getvalue()


class PatientFileTests(TestCase):
    create = dental.DentalAssessmentTests.create

    def setUp(self):
        dental.DentalAssessmentTests.setUp(self)
        self.client.force_login(self.doctor)
        self.url = reverse("dental-patient-record", args=[self.patient.pk])

    def upload(self, raw, name="foto.jpg", kind="photo", **extra):
        return self.client.post(self.url, {"action": "files-upload", "kind": kind, "title": "Sorriso",
                                           "files": [SimpleUploadedFile(name, raw, content_type="image/jpeg")], **extra})

    def test_photo_is_converted_smaller_resized_and_without_metadata(self):
        raw = photo()
        self.assertEqual(self.upload(raw).status_code, 302)
        row = PatientFile.objects.get()
        self.assertLess(row.size, row.original_size)
        self.assertLessEqual(max(row.width, row.height), 2400)
        data = content(row)
        with Image.open(BytesIO(data)) as saved:
            self.assertFalse(saved.getexif())
        self.assertNotIn(data[:16], bytes(row.content_encrypted)[:16])  # criptografado no banco
        self.assertTrue(content(row, thumbnail=True))

    def test_view_thumbnail_and_page_listing(self):
        self.upload(photo((800, 600)))
        row = PatientFile.objects.get()
        page = self.client.get(self.url)
        self.assertContains(page, "Imagens e exames")
        self.assertContains(page, reverse("dental-patient-file-thumb", args=[self.patient.pk, row.pk]))
        full = self.client.get(reverse("dental-patient-file", args=[self.patient.pk, row.pk]))
        self.assertEqual(full.status_code, 200)
        self.assertIn(full["Content-Type"], {"image/webp", "image/jpeg"})

    def test_invalid_file_is_refused_and_removal_needs_reason(self):
        response = self.upload(b"nao sou imagem", name="x.jpg")
        self.assertFalse(PatientFile.objects.exists())
        self.upload(photo((640, 480)))
        row = PatientFile.objects.get()
        self.client.post(self.url, {"action": "file-remove", "file": row.pk, "reason": ""})
        row.refresh_from_db()
        self.assertIsNone(row.removed_at)
        self.client.post(self.url, {"action": "file-remove", "file": row.pk, "reason": "Paciente errado"})
        row.refresh_from_db()
        self.assertIsNotNone(row.removed_at)
        self.assertEqual(self.client.get(reverse("dental-patient-file", args=[self.patient.pk, row.pk])).status_code, 404)
        self.assertEqual(response.status_code, 302)

    def test_sixteen_bit_radiograph_becomes_8bit_grayscale(self):
        gradient = Image.linear_gradient("L").resize((1200, 900)).convert("I").point(lambda v: v * 256)
        stream = BytesIO()
        gradient.save(stream, "TIFF")
        data, mime, _, width, height, _ = convert_image(stream.getvalue(), "xray")
        with Image.open(BytesIO(data)) as saved:
            self.assertIn(saved.mode, {"L", "RGB"})
        self.assertEqual((width, height), (1200, 900))
