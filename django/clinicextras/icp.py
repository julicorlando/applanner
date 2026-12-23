"""Assinatura digital ICP-Brasil (certificado A1) dos documentos emitidos pelo dentista (PAdES)."""
import base64
import os
import tempfile
from io import BytesIO

from cryptography import x509
from cryptography.hazmat.primitives.serialization import pkcs12
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.crypto import decrypt_text, encrypt_text
from . import features


def _cn(name):
    try:
        return name.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[0].value
    except (IndexError, ValueError):
        return name.rfc4514_string()


def read_certificate(raw, password):
    try:
        key, cert, _chain = pkcs12.load_key_and_certificates(raw, password.encode() if password else None)
    except Exception as exc:
        raise ValidationError("Não foi possível abrir o certificado. Confira o arquivo .pfx/.p12 e a senha.") from exc
    if key is None or cert is None:
        raise ValidationError("O arquivo não contém a chave do certificado A1.")
    now = timezone.now()
    if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
        raise ValidationError("Este certificado está vencido ou ainda não é válido.")
    return {"subject": _cn(cert.subject)[:255], "issuer": _cn(cert.issuer)[:255], "valid_until": cert.not_valid_after_utc}


def save_certificate(*, tenant, professional, user, upload, password):
    from .models import ProfessionalCertificate
    raw = upload.read(200_001)
    if len(raw) > 200_000 or not raw:
        raise ValidationError("Envie o arquivo do certificado A1 (.pfx ou .p12).")
    info = read_certificate(raw, password)
    row, _ = ProfessionalCertificate.objects.update_or_create(
        professional=professional,
        defaults={"tenant": tenant, "pfx_encrypted": encrypt_text(base64.b64encode(raw).decode()),
                  "password_encrypted": encrypt_text(password or ""), "uploaded_by": user, "active": True, **info})
    return row


def certificate_for(tenant, professional):
    if not professional or not features.enabled(tenant, "assinatura_icp"):
        return None
    from .models import ProfessionalCertificate
    row = ProfessionalCertificate.objects.filter(professional=professional, active=True).first()
    if not row or row.valid_until <= timezone.now():
        return None
    return row


def sign_pdf(pdf, row, *, reason="Documento clínico assinado digitalmente", location=""):
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers
    raw = base64.b64decode(decrypt_text(row.pfx_encrypted))
    password = decrypt_text(row.password_encrypted)
    with tempfile.TemporaryDirectory(prefix="applanner-icp-") as folder:
        path = os.path.join(folder, "cert.pfx")
        with open(path, "wb") as handle:
            handle.write(raw)
        os.chmod(path, 0o600)
        signer = signers.SimpleSigner.load_pkcs12(path, passphrase=password.encode() if password else None)
    if signer is None:
        raise ValidationError("O certificado digital não pôde ser carregado. Cadastre-o novamente.")
    meta = signers.PdfSignatureMetadata(field_name="AssinaturaICPBrasil", reason=reason, location=location or None,
                                        md_algorithm="sha256", subfilter=fields.SigSeedSubFilter.PADES)
    out = signers.sign_pdf(IncrementalPdfFileWriter(BytesIO(pdf)), meta, signer=signer)
    return out.getvalue()


def sign_document_pdf(tenant, professional, pdf):
    row = certificate_for(tenant, professional)
    if not row:
        return pdf
    try:
        return sign_pdf(pdf, row)
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError("Não foi possível assinar com o certificado ICP-Brasil. Verifique o certificado ou desative-o.") from exc
