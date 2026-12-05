import secrets

from django.conf import settings
from django.db import models


def _token():
    return secrets.token_urlsafe(18)


class Bill(models.Model):
    """Conta a pagar (futura ou recorrente). Ao pagar, vira despesa no caixa da clínica."""
    class Recurrence(models.TextChoices):
        NONE = "none", "Não se repete"
        MONTHLY = "monthly", "Todo mês"
        YEARLY = "yearly", "Todo ano"

    class Status(models.TextChoices):
        OPEN = "open", "A pagar"
        PAID = "paid", "Paga"
        CANCELLED = "cancelled", "Cancelada"

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="clinic_bills")
    description = models.CharField("Descrição", max_length=160)
    category = models.CharField("Tipo de despesa", max_length=20, default="general")
    professional = models.ForeignKey("scheduling.Professional", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    amount = models.DecimalField("Valor (R$)", max_digits=12, decimal_places=2)
    due_date = models.DateField("Vencimento")
    recurrence = models.CharField("Repetição", max_length=10, choices=Recurrence.choices, default=Recurrence.NONE)
    notes = models.CharField("Observação", max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    paid_on = models.DateField(null=True, blank=True)
    expense = models.ForeignKey("finance.ClinicExpense", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    previous = models.OneToOneField("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="next_bill")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_date", "pk"]
        indexes = [models.Index(fields=["tenant", "status", "due_date"], name="cx_bill_due_idx")]


class RepassRule(models.Model):
    """Percentual do dentista sobre o valor pago; o resto fica com a clínica."""
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="repass_rules")
    professional = models.ForeignKey("scheduling.Professional", on_delete=models.CASCADE, related_name="repass_rules")
    dentist_percent = models.DecimalField("Percentual do dentista (%)", max_digits=5, decimal_places=2)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "professional"], name="cx_repass_unique")]


class PaymentLink(models.Model):
    """Link público com QR Code Pix (BR Code) para o paciente pagar; a recepção confirma o recebimento."""
    class Status(models.TextChoices):
        OPEN = "open", "Aguardando pagamento"
        PAID = "paid", "Pago"
        CANCELLED = "cancelled", "Cancelado"

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="payment_links")
    customer = models.ForeignKey("scheduling.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="payment_links")
    description = models.CharField("Descrição", max_length=120)
    amount = models.DecimalField("Valor (R$)", max_digits=12, decimal_places=2)
    token = models.CharField(max_length=40, unique=True, default=_token)
    txid = models.CharField(max_length=25)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]


class InsurancePlan(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="insurance_plans")
    name = models.CharField("Nome do convênio", max_length=120)
    ans_code = models.CharField("Registro ANS (opcional)", max_length=20, blank=True)
    payment_days = models.PositiveSmallIntegerField("Prazo de pagamento (dias)", default=30)
    contact = models.CharField("Contato / portal", max_length=200, blank=True)
    active = models.BooleanField("Ativo", default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class InsuranceProcedure(models.Model):
    plan = models.ForeignKey(InsurancePlan, on_delete=models.CASCADE, related_name="procedures")
    code = models.CharField("Código (TUSS)", max_length=20, blank=True)
    name = models.CharField("Procedimento", max_length=160)
    price = models.DecimalField("Valor pago pelo convênio (R$)", max_digits=10, decimal_places=2)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.code + ' · ' if self.code else ''}{self.name}"


class InsuranceGuide(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Em preparação"
        SENT = "sent", "Enviada ao convênio"
        PAID = "paid", "Paga"
        PARTIAL = "partial", "Paga com glosa"
        DENIED = "denied", "Glosada"

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="insurance_guides")
    plan = models.ForeignKey(InsurancePlan, on_delete=models.PROTECT, related_name="guides")
    customer = models.ForeignKey("scheduling.Customer", on_delete=models.PROTECT, related_name="insurance_guides")
    professional = models.ForeignKey("scheduling.Professional", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    number = models.CharField("Número da guia", max_length=40, blank=True)
    card_number = models.CharField("Carteirinha do paciente", max_length=40, blank=True)
    issued_on = models.DateField("Data do atendimento")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    sent_on = models.DateField(null=True, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    notes = models.CharField("Observação", max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issued_on", "-pk"]

    @property
    def total(self):
        return sum((i.amount for i in self.items.all()), 0)

    @property
    def glosa(self):
        return sum((i.glosa_amount for i in self.items.all()), 0)


class InsuranceGuideItem(models.Model):
    guide = models.ForeignKey(InsuranceGuide, on_delete=models.CASCADE, related_name="items")
    procedure = models.CharField(max_length=180)
    tooth = models.CharField("Dente/região", max_length=20, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    glosa_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    glosa_reason = models.CharField(max_length=200, blank=True)


class ProcedureMaterial(models.Model):
    """Baixa automática: procedimento (texto contido) consome X do material."""
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="procedure_materials")
    procedure = models.CharField("Procedimento contém", max_length=120)
    product = models.ForeignKey("finance.Product", on_delete=models.CASCADE, related_name="procedure_rules")
    quantity = models.DecimalField("Quantidade por procedimento", max_digits=10, decimal_places=3)

    class Meta:
        ordering = ["procedure"]


class StockConsumption(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="+")
    rule = models.ForeignKey(ProcedureMaterial, on_delete=models.SET_NULL, null=True, related_name="consumptions")
    product = models.ForeignKey("finance.Product", on_delete=models.CASCADE, related_name="+")
    evolution_id = models.PositiveBigIntegerField()
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["rule", "evolution_id"], name="cx_consumption_once")]


class RecallDelivery(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="+")
    customer = models.ForeignKey("scheduling.Customer", on_delete=models.CASCADE, related_name="recall_deliveries")
    last_visit = models.DateField()
    status = models.CharField(max_length=12, default="queued")
    manual = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "customer", "last_visit"], name="cx_recall_once")]


class ConsentTemplate(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="consent_templates")
    title = models.CharField("Título", max_length=120)
    text = models.TextField("Texto do termo")
    active = models.BooleanField("Ativo", default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title"]


class SignedConsent(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey("scheduling.Customer", on_delete=models.PROTECT, related_name="signed_consents")
    template = models.ForeignKey(ConsentTemplate, on_delete=models.SET_NULL, null=True, related_name="+")
    title = models.CharField(max_length=120)
    signer_name = models.CharField(max_length=160)
    file = models.OneToOneField("healthcare.PatientFile", on_delete=models.PROTECT, related_name="consent")
    text_sha256 = models.CharField(max_length=64)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    collected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    signed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-signed_at"]


class PerioChart(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey("scheduling.Customer", on_delete=models.PROTECT, related_name="perio_charts")
    professional = models.ForeignKey("scheduling.Professional", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    exam_date = models.DateField()
    data = models.JSONField(default=dict)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-exam_date", "-pk"]


class OrthoVisit(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey("scheduling.Customer", on_delete=models.PROTECT, related_name="ortho_visits")
    professional = models.ForeignKey("scheduling.Professional", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    visit_date = models.DateField("Data")
    upper_arch = models.CharField("Arco superior", max_length=80, blank=True)
    lower_arch = models.CharField("Arco inferior", max_length=80, blank=True)
    elastics = models.CharField("Elásticos", max_length=120, blank=True)
    brackets = models.CharField("Braquetes / colagens", max_length=160, blank=True)
    next_step = models.CharField("Próximo passo", max_length=200, blank=True)
    notes = models.TextField("Observações", blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-visit_date", "-pk"]


class ProfessionalCertificate(models.Model):
    """Certificado ICP-Brasil A1 do dentista, criptografado, para assinar os documentos emitidos."""
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="+")
    professional = models.OneToOneField("scheduling.Professional", on_delete=models.CASCADE, related_name="icp_certificate")
    pfx_encrypted = models.TextField()
    password_encrypted = models.TextField()
    subject = models.CharField(max_length=255)
    issuer = models.CharField(max_length=255)
    valid_until = models.DateTimeField()
    active = models.BooleanField(default=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now=True)


class ClinicFiscalSettings(models.Model):
    class Regime(models.IntegerChoices):
        NOT_SIMPLES = 1, "Não optante do Simples Nacional"
        MEI = 2, "MEI"
        SIMPLES = 3, "Simples Nacional (ME/EPP)"

    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.CASCADE, related_name="clinic_fiscal")
    environment = models.CharField("Ambiente", max_length=16, choices=[("homologation", "Homologação — teste, sem validade fiscal"), ("production", "Produção")], default="homologation")
    document = models.CharField("CNPJ da clínica", max_length=14)
    legal_name = models.CharField("Razão social", max_length=150)
    municipality_code = models.CharField("Código IBGE do município", max_length=7)
    regime = models.PositiveSmallIntegerField("Regime tributário", choices=Regime.choices, default=Regime.SIMPLES)
    service_code = models.CharField("Código de tributação nacional (cTribNac)", max_length=6)
    municipal_service_code = models.CharField("Código municipal (opcional)", max_length=3, blank=True)
    service_description = models.CharField("Descrição padrão do serviço", max_length=600, default="Serviços odontológicos")
    series = models.PositiveIntegerField("Série da DPS", default=1)
    certificate_encrypted = models.TextField(blank=True)
    certificate_password_encrypted = models.TextField(blank=True)
    certificate_expires_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class ClinicInvoice(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Aguardando emissão"
        AUTHORIZED = "authorized", "Autorizada"
        ERROR = "error", "Com erro"

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="clinic_invoices")
    customer = models.ForeignKey("scheduling.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="clinic_invoices")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    description = models.CharField(max_length=600)
    service_date = models.DateField()
    environment = models.CharField(max_length=16)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    dps_id = models.CharField(max_length=60, blank=True)
    signed_dps_encrypted = models.TextField(blank=True)
    issuer_document = models.CharField(max_length=14, blank=True)
    access_key = models.CharField(max_length=50, blank=True)
    number = models.CharField(max_length=80, blank=True)
    xml_encrypted = models.BinaryField(default=bytes, blank=True)
    pdf_encrypted = models.BinaryField(default=bytes, blank=True)
    error = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class Supplier(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="suppliers")
    name = models.CharField("Nome", max_length=120)
    phone = models.CharField("WhatsApp/telefone", max_length=30, blank=True)
    email = models.EmailField("E-mail", blank=True)
    notes = models.CharField("Observação", max_length=300, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Em montagem"
        SENT = "sent", "Pedido feito"
        RECEIVED = "received", "Recebido"
        CANCELLED = "cancelled", "Cancelado"

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="purchase_orders")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    expected_date = models.DateField("Previsão de entrega", null=True, blank=True)
    notes = models.CharField("Observação", max_length=300, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    bill = models.ForeignKey(Bill, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def total(self):
        return sum((i.quantity * i.unit_cost for i in self.items.all()), 0)


class PurchaseOrderItem(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("finance.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    @property
    def subtotal(self):
        return self.quantity * self.unit_cost
