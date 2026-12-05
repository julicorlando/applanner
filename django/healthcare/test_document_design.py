from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from . import test_clinical_security as fixtures
from .document_models import DocumentDesign
from .document_pdf import render_document
from .document_services import clinic_letterhead


def banner(color=(124, 58, 237), size=(1240, 200)):
    stream = BytesIO()
    Image.new('RGB', size, color).save(stream, 'PNG')
    return SimpleUploadedFile('banner.png', stream.getvalue(), content_type='image/png')


class DocumentDesignTests(TestCase):
    def create(self, **kwargs):
        return fixtures.ClinicalSecurityTests.create(self, **kwargs)

    def setUp(self):
        fixtures.ClinicalSecurityTests.setUp(self)
        self.tenant.category = 'odontologia'
        self.tenant.save()

    def test_only_managers_open_the_design_page(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse('clinical-document-design')).status_code, 403)
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get(reverse('clinical-document-design')).status_code, 403)
        self.client.force_login(self.owner)
        page = self.client.get(reverse('clinical-document-design'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'Banner do cabeçalho')
        self.assertEqual(page.headers.get('X-Frame-Options'), 'SAMEORIGIN')

    def test_manager_saves_banners_and_letterhead_uses_them(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse('clinical-document-design'), {
            'action': 'save', 'color': '#0e7490', 'header_layout': 'banner', 'header_banner': banner(),
            'footer_layout': 'banner_contacts', 'footer_banner': banner((219, 39, 119), (1240, 120)),
            'footer_text': 'Responsável técnico: Dra. Teste', 'font': 'serif', 'watermark': '', 'color_bars': 'on'})
        self.assertEqual(response.status_code, 302)
        design = DocumentDesign.objects.get(tenant=self.tenant)
        self.assertEqual(design.header_layout, 'banner')
        letterhead = clinic_letterhead(self.tenant)
        self.assertEqual(letterhead['primary_color'], '#0e7490')
        self.assertTrue(letterhead['design']['header_banner'].startswith(b'\x89PNG'))
        self.assertTrue(letterhead['design']['footer_banner'])
        self.assertFalse(letterhead['design']['watermark'])

    def test_banner_layout_requires_an_image(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse('clinical-document-design'), {
            'action': 'save', 'header_layout': 'banner', 'footer_layout': 'contacts', 'font': 'sans'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(DocumentDesign.objects.exists())
        self.assertContains(response, 'Envie a imagem do banner do cabeçalho')

    def test_preview_returns_pdf_without_saving(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse('clinical-document-design'), {
            'action': 'preview', 'header_layout': 'left', 'footer_layout': 'banner', 'footer_banner': banner(),
            'font': 'sans', 'color_bars': 'on', 'watermark': 'on'})
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))
        self.assertFalse(DocumentDesign.objects.exists())
        sample = self.client.get(reverse('clinical-document-design-sample'))
        self.assertTrue(sample.content.startswith(b'%PDF'))

    def test_every_layout_renders(self):
        raw = banner().read()
        base = dict(kind='certificate', title='Atestado', body='Texto do atestado.',
                    patient={'name': 'Paciente'}, professional={'name': 'Dra. Teste', 'council': 'CRO', 'number': '1', 'jurisdiction': 'PE'},
                    issued_at=__import__('datetime').date(2026, 12, 3), verification_url='https://applanner.com.br/validar/x/')
        for header in ('center', 'left', 'banner', 'name'):
            for footer in ('contacts', 'banner', 'banner_contacts'):
                for font in ('sans', 'serif'):
                    clinic = {'name': 'Clínica', 'design': {'header': header, 'footer': footer, 'font': font, 'footer_text': 'Extra',
                                                            'header_banner': raw, 'footer_banner': raw}}
                    self.assertTrue(render_document(clinic=clinic, **base).startswith(b'%PDF'))


class InstagramHandleTests(TestCase):
    def test_link_becomes_profile_name(self):
        from .document_pdf import instagram_handle
        self.assertEqual(instagram_handle('https://www.instagram.com/duarteodonto.saude.estetica/'), 'duarteodonto.saude.estetica')
        self.assertEqual(instagram_handle('@julicorlando'), 'julicorlando')
        self.assertEqual(instagram_handle('instagram.com/perfil?hl=pt-br'), 'perfil')
        self.assertEqual(instagram_handle(''), '')
