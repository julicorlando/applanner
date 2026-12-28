from django.test import TestCase
from django.urls import reverse

from scheduling.models import Customer

from . import test_dental_assessments as dental
from .patient_suggest import search


class PatientSuggestTests(TestCase):
    create = dental.DentalAssessmentTests.create

    def setUp(self):
        dental.DentalAssessmentTests.setUp(self)
        for name in ("Julia Souza", "Juliana Lima", "Juliano Alves", "Julio Prado", "Ana Júlia Rocha", "Marcos Jullo"):
            Customer.objects.create(tenant=self.tenant, name=name, phone="81999991234")
        Customer.objects.create(tenant=self.tenant, name="Julieta Inativa", active=False)
        Customer.objects.create(tenant=self.other, name="Juliana De Outra Clinica")
        self.url = reverse("patient-suggestions")

    def names(self, user, query, **kw):
        return [row["name"] for row in search(user, query, **kw)]

    def test_typing_first_letters_suggests_names_starting_with_them_first(self):
        names = self.names(self.reception, "Jul")
        self.assertCountEqual(names[:4], ["Julia Souza", "Juliana Lima", "Juliano Alves", "Julio Prado"])
        self.assertIn("Ana Júlia Rocha", names)  # sem acento também encontra
        self.assertIn("Marcos Jullo", names)  # qualquer palavra do nome
        self.assertNotIn("Julieta Inativa", names)
        self.assertNotIn("Juliana De Outra Clinica", names)
        self.assertIn("Julieta Inativa", self.names(self.reception, "Jul", include_inactive=True))

    def test_any_word_of_the_name_matches_but_not_the_middle_of_a_word(self):
        self.assertIn("Juliano Alves", self.names(self.reception, "alv"))
        self.assertNotIn("Juliano Alves", self.names(self.reception, "lia"))

    def test_short_query_returns_nothing_and_phone_is_masked(self):
        self.assertEqual(search(self.reception, "J"), [])
        row = search(self.reception, "Julia S")[0]
        self.assertEqual(row["phone"], "•••• 1234")

    def test_endpoint_respects_login_and_links_to_record(self):
        self.assertEqual(self.client.get(self.url, {"q": "Jul"}).status_code, 302)
        self.client.force_login(self.owner)
        data = self.client.get(self.url, {"q": "Jul"}).json()["results"]
        self.assertTrue(data)
        self.assertEqual(data[0]["url"], reverse("dental-patient-record", args=[data[0]["id"]]))

    def test_dentist_only_sees_own_patients(self):
        self.assertEqual(self.names(self.doctor, "Jul"), [])


class DentalMenuWithoutDuplicatesTests(TestCase):
    create = dental.DentalAssessmentTests.create

    def setUp(self):
        dental.DentalAssessmentTests.setUp(self)

    def titles(self, user):
        from django.test import RequestFactory
        from django.urls import resolve
        from .navigation import shell_context
        path = reverse("dental-assessments")
        request = RequestFactory().get(path)
        request.user = user
        request.session = {}
        request.resolver_match = resolve(path)
        menu = shell_context(user, request)["physio_menu"]
        return [item["title"] for item in menu], [item["title"] for item in menu if item["active"]]

    def test_patients_and_record_are_one_entry(self):
        self.assertIn("Pacientes e prontuário", self.titles(self.owner)[0])
        for user in (self.owner, self.reception, self.doctor):
            with self.subTest(role=user.role):
                titles, active = self.titles(user)
                self.assertEqual(len(titles), len(set(titles)))
                if "Pacientes e prontuário" in titles:
                    self.assertNotIn("Pacientes", titles)
                    self.assertNotIn("Prontuário", titles)
                    self.assertEqual(active, ["Pacientes e prontuário"])
                if "Recepção" in titles:
                    self.assertNotIn("Atendimentos", titles)
