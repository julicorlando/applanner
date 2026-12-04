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
