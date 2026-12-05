from django.test import TestCase
from django.urls import reverse


class HomeLivePreviewTests(TestCase):
    def test_public_home_labels_real_product_capture_as_demonstration(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "homepage-agenda-20261020")
        self.assertContains(response, "dados fictícios de demonstração")
        self.assertContains(response, 'width="1440" height="1000"')
        self.assertNotContains(response, "home-live-preview.")

    def test_home_shows_clinic_section_with_synthetic_real_screens(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'id="clinicas"')
        self.assertContains(response, "clinic-odonto-prontuario-20261205")
        self.assertContains(response, "clinic-fisio-mapa-celular-20261205")
        self.assertContains(response, "Pacientes, profissionais e valores são fictícios.")
        self.assertContains(response, 'role="tablist"')
