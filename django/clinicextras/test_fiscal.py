from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12
from cryptography.x509.oid import NameOID
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from healthcare import test_dental_assessments as dental

from . import features
from .icp import save_certificate as save_icp, sign_document_pdf
from .models import ClinicFiscalSettings, ClinicInvoice
from .nfse import build_dps, emit, save_certificate as save_clinic_certificate

CNPJ = "11222333000181"


def pfx(password=b"senha123", cnpj=None):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DRA TESTE:12345678909")])
    now = timezone.now()
    builder = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
               .not_valid_after(now + timedelta(days=365)))
    if cnpj:
        other = x509.OtherName(x509.ObjectIdentifier("2.16.76.1.3.3"), bytes([4, len(cnpj)]) + cnpj.encode())
        builder = builder.add_extension(x509.SubjectAlternativeName([other]), critical=False)
    cert = builder.sign(key, hashes.SHA256())
    return pkcs12.serialize_key_and_certificates(b"teste", key, cert, None, BestAvailableEncryption(password))


class FiscalTests(TestCase):
    create = dental.DentalAssessmentTests.create

    def setUp(self):
        dental.DentalAssessmentTests.setUp(self)

    def test_document_pdf_signed_with_icp_only_when_enabled(self):
        from healthcare.document_pdf import render_document
        pdf = render_document(kind="certificate", title="Atestado", body="Texto.", clinic={"name": "Clínica"}, patient={"name": "P"},
                              professional={"name": "Dra", "council": "CRO", "number": "1", "jurisdiction": "PE"},
                              issued_at=timezone.localdate(), icp=True)
        save_icp(tenant=self.tenant, professional=self.professional, user=self.doctor,
                 upload=SimpleUploadedFile("cert.pfx", pfx()), password="senha123")
        self.assertEqual(sign_document_pdf(self.tenant, self.professional, pdf), pdf)  # recurso desligado
        features.save(self.tenant, self.owner, {"assinatura_icp": True})
        self.tenant.refresh_from_db()
        signed = sign_document_pdf(self.tenant, self.professional, pdf)
        self.assertIn(b"/ByteRange", signed)
        self.assertGreater(len(signed), len(pdf))
        from pypdf import PdfReader
        self.assertEqual(len(PdfReader(BytesIO(signed)).pages), 1)

    def test_wrong_password_refused(self):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            save_icp(tenant=self.tenant, professional=self.professional, user=self.doctor,
                     upload=SimpleUploadedFile("cert.pfx", pfx()), password="errada")

    def test_clinic_dps_is_valid_against_national_schema(self):
        config = ClinicFiscalSettings.objects.create(tenant=self.tenant, document=CNPJ, legal_name="Clínica Teste LTDA",
                                                     municipality_code="2611606", service_code="041201")
        save_clinic_certificate(config, SimpleUploadedFile("c.pfx", pfx(cnpj=CNPJ)), "senha123")
        self.patient.cpf = "12345678909"
        self.patient.save()
        invoice = ClinicInvoice.objects.create(tenant=self.tenant, customer=self.patient, amount=Decimal("150.00"),
                                               description="Restauração", service_date=timezone.localdate(),
                                               environment="homologation", created_by=self.owner)
        ident, xml = build_dps(invoice, config)
        self.assertIn(b"<CPF>12345678909</CPF>", xml)
        self.assertTrue(ident.startswith("DPS2611606"))
        from billing.nfse_national import FiscalError
        with patch("billing.nfse_national.NationalClient.lookup", side_effect=FiscalError("Emissor indisponível", uncertain=True)):
            result = emit(invoice, self.owner)
        self.assertEqual(result.status, "error")
        self.assertTrue(result.signed_dps_encrypted)  # mesma DPS na próxima tentativa
