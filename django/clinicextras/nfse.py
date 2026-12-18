"""NFS-e da clínica para o paciente, pelo Emissor Nacional (mesma integração usada pela plataforma)."""
import base64
from types import SimpleNamespace

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from lxml import etree

from core.audit import append_audit
from core.crypto import decrypt_text, encrypt_text
from .models import ClinicFiscalSettings, ClinicInvoice


def _fernet():
    return Fernet(settings.FIELD_ENCRYPTION_KEY.encode())


def adapter(config):
    """Objeto no formato esperado pelo cliente nacional (certificado e CNPJ da clínica)."""
    return SimpleNamespace(document=config.document, certificate_encrypted=config.certificate_encrypted,
                           certificate_password_encrypted=config.certificate_password_encrypted)


def save_certificate(config, upload, password):
    from billing.nfse_national import FiscalError, certificate_data
    raw = upload.read(200_001)
    if not raw or len(raw) > 200_000:
        raise ValidationError("Envie o certificado A1 da clínica (.pfx/.p12).")
    try:
        _key, cert, _chain = certificate_data(raw, password, config.document)
    except FiscalError as exc:
        raise ValidationError(str(exc)) from exc
    config.certificate_encrypted = encrypt_text(base64.b64encode(raw).decode())
    config.certificate_password_encrypted = encrypt_text(password or "")
    config.certificate_expires_at = cert.not_valid_after_utc
    config.save()
    return config


def build_dps(invoice, config):
    from signxml import XMLSigner, methods
    from cryptography.hazmat.primitives import serialization
    from billing.nfse_national import NS, FiscalError, credentials, dps_schema, digits
    key, cert, _ = credentials(adapter(config))
    root = etree.Element("{%s}DPS" % NS, nsmap={None: NS}, versao="1.01")
    ident = f"DPS{config.municipality_code}2{config.document}{config.series:05d}{invoice.pk:015d}"

    def node(parent, name, value=None):
        element = etree.SubElement(parent, "{%s}%s" % (NS, name))
        if value is not None:
            element.text = str(value)
        return element

    inf = node(root, "infDPS")
    inf.set("Id", ident)
    for name, value in [("tpAmb", 1 if config.environment == "production" else 2),
                        ("dhEmi", timezone.localtime(timezone.now()).isoformat(timespec="seconds")),
                        ("verAplic", "ApPlanner_1.0"), ("serie", config.series), ("nDPS", invoice.pk),
                        ("dCompet", invoice.service_date.isoformat()), ("tpEmit", 1), ("cLocEmi", config.municipality_code)]:
        node(inf, name, value)
    prest = node(inf, "prest")
    node(prest, "CNPJ", config.document)
    reg = node(prest, "regTrib")
    node(reg, "opSimpNac", config.regime)
    if config.regime == ClinicFiscalSettings.Regime.SIMPLES:
        node(reg, "regApTribSN", 1)
    node(reg, "regEspTrib", 0)
    patient = invoice.customer
    cpf = digits(getattr(patient, "cpf", "") or "") if patient else ""
    if patient and len(cpf) == 11:
        toma = node(inf, "toma")
        node(toma, "CPF", cpf)
        node(toma, "xNome", patient.name[:150])
    serv = node(inf, "serv")
    loc = node(serv, "locPrest")
    node(loc, "cLocPrestacao", config.municipality_code)
    code = node(serv, "cServ")
    node(code, "cTribNac", config.service_code)
    if config.municipal_service_code:
        node(code, "cTribMun", config.municipal_service_code)
    node(code, "xDescServ", invoice.description[:1000])
    valores = node(inf, "valores")
    node(node(valores, "vServPrest"), "vServ", f"{invoice.amount:.2f}")
    trib = node(valores, "trib")
    mun = node(trib, "tribMun")
    node(mun, "tribISSQN", 1)
    node(mun, "tpRetISSQN", 1)
    node(node(trib, "totTrib"), "indTotTrib", 0)
    signed = XMLSigner(method=methods.enveloped, signature_algorithm="rsa-sha256", digest_algorithm="sha256",
                       c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315").sign(
        root, key=key, cert=cert.public_bytes(serialization.Encoding.PEM), reference_uri="#" + ident)
    try:
        dps_schema().assertValid(signed)
    except etree.DocumentInvalid as exc:
        raise FiscalError("Os dados da nota não atendem ao leiaute nacional. Revise o cadastro fiscal e o código do serviço.") from exc
    return ident, etree.tostring(signed, encoding="utf-8", xml_declaration=True)


def emit(invoice, user):
    """Emite (ou consulta antes de reemitir) a NFS-e. Nunca gera duas DPS para a mesma nota."""
    from billing.danfse import render_danfse
    from billing.nfse_national import FiscalError, NationalClient, invoice_xml
    config = ClinicFiscalSettings.objects.filter(tenant=invoice.tenant).first()
    if not config or not config.certificate_encrypted:
        raise ValidationError("Complete os dados fiscais e o certificado da clínica.")
    try:
        with transaction.atomic():
            invoice = ClinicInvoice.objects.select_for_update().get(pk=invoice.pk)
            if invoice.status == ClinicInvoice.Status.AUTHORIZED:
                return invoice
            if not invoice.signed_dps_encrypted:
                ident, xml = build_dps(invoice, config)
                invoice.dps_id, invoice.issuer_document, invoice.environment = ident, config.document, config.environment
                invoice.signed_dps_encrypted = encrypt_text(base64.b64encode(xml).decode())
                invoice.save(update_fields=["dps_id", "issuer_document", "environment", "signed_dps_encrypted"])
            xml = base64.b64decode(decrypt_text(invoice.signed_dps_encrypted))
        client = NationalClient(adapter(config), invoice.environment)
        found = client.lookup(invoice.dps_id)
        result = client.invoice(found["chaveAcesso"]) if found and found.get("chaveAcesso") else client.submit(xml)
        row = SimpleNamespace(dps_id=invoice.dps_id, issuer_document=invoice.issuer_document, fiscal_environment=invoice.environment,
                              amount=invoice.amount, signed_dps_encrypted=invoice.signed_dps_encrypted)
        key, number, authorized = invoice_xml(result, row)
        try:
            pdf = render_danfse(authorized)
        except FiscalError:
            pdf = b""
        invoice.access_key, invoice.number = key, number
        invoice.xml_encrypted = _fernet().encrypt(authorized)
        invoice.pdf_encrypted = _fernet().encrypt(pdf) if pdf else b""
        invoice.status, invoice.error = ClinicInvoice.Status.AUTHORIZED, ""
        invoice.save(update_fields=["access_key", "number", "xml_encrypted", "pdf_encrypted", "status", "error"])
        append_audit(tenant=invoice.tenant, user=user, action="clinic.nfse.authorized", entity_type="ClinicInvoice",
                     entity_id=invoice.pk, after={"number": number, "environment": invoice.environment})
    except FiscalError as exc:
        invoice.status, invoice.error = ClinicInvoice.Status.ERROR, str(exc)[:500]
        invoice.save(update_fields=["status", "error"])
    return invoice


def file_bytes(invoice, kind):
    data = bytes(invoice.pdf_encrypted if kind == "pdf" else invoice.xml_encrypted)
    return _fernet().decrypt(data) if data else b""
