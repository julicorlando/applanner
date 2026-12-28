"""Clinic operations reuse the company financial ledger and cash sessions."""
from django.conf import settings
from django.db import models
from core.models import TimeStampedModel


class ClinicPaymentMethod(TimeStampedModel):
    tenant=models.ForeignKey('tenants.Tenant',on_delete=models.CASCADE)
    name=models.CharField(max_length=60)
    kind=models.CharField(max_length=12,choices=[('cash','Dinheiro'),('pix','Pix'),('card','Cartão')])
    active=models.BooleanField(default=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['tenant','name'],name='uq_clinic_payment_name')]
    def __str__(self): return self.name


class ClinicCharge(TimeStampedModel):
    professional=models.ForeignKey('scheduling.Professional',on_delete=models.PROTECT,null=True,blank=True,related_name='clinical_charges')
    tenant=models.ForeignKey('tenants.Tenant',on_delete=models.PROTECT)
    unit=models.ForeignKey('tenants.Unit',null=True,blank=True,on_delete=models.PROTECT)
    customer=models.ForeignKey('scheduling.Customer',on_delete=models.PROTECT)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    description=models.CharField(max_length=190)
    amount=models.DecimalField(max_digits=12,decimal_places=2)
    request_id=models.UUIDField()
    class Meta:
        constraints=[models.UniqueConstraint(fields=['tenant','request_id'],name='uq_clinic_charge_request')]


    @property
    def balance(self):
        return self.amount-self.received_total


class ClinicInstallment(models.Model):
    charge=models.ForeignKey(ClinicCharge,on_delete=models.PROTECT,related_name='installments')
    number=models.PositiveSmallIntegerField()
    amount=models.DecimalField(max_digits=12,decimal_places=2)
    due_at=models.DateField()
    pending_transaction=models.OneToOneField('finance.FinancialTransaction',on_delete=models.PROTECT)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['charge','number'],name='uq_clinic_installment')]
    @property
    def remaining(self):
        from django.db.models import Sum
        paid=getattr(self,'received_sum',None)
        return self.amount-(paid if paid is not None else self.receipts.aggregate(v=Sum('amount'))['v'] or 0)


class ClinicReceipt(TimeStampedModel):
    installment=models.ForeignKey(ClinicInstallment,on_delete=models.PROTECT,related_name='receipts')
    session=models.ForeignKey('finance.CashSession',on_delete=models.PROTECT,related_name='clinical_receipts')
    method=models.ForeignKey(ClinicPaymentMethod,on_delete=models.PROTECT)
    method_name=models.CharField(max_length=60)
    amount=models.DecimalField(max_digits=12,decimal_places=2)
    transaction=models.OneToOneField('finance.FinancialTransaction',on_delete=models.PROTECT)
    recorded_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    request_id=models.UUIDField(unique=True)


class ClinicExpense(TimeStampedModel):
    review_status=models.CharField(max_length=12,default='pending',db_default='pending',choices=[('pending','Aguardando validação'),('approved','Validada'),('questioned','Requer esclarecimento')])
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='reviewed_clinic_expenses')
    reviewed_at=models.DateTimeField(null=True,blank=True)
    review_note=models.CharField(max_length=500,blank=True,db_default='')
    method=models.ForeignKey(ClinicPaymentMethod,on_delete=models.PROTECT)
    method_name=models.CharField(max_length=60)
    session=models.ForeignKey('finance.CashSession',on_delete=models.PROTECT,related_name='clinical_expenses')
    transaction=models.OneToOneField('finance.FinancialTransaction',on_delete=models.PROTECT)
    recorded_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    invoice_number=models.CharField(max_length=80,blank=True)
    items=models.TextField(max_length=3000,blank=True)
    receipt_encrypted=models.BinaryField(blank=True,default=bytes)
    receipt_mime=models.CharField(max_length=30,blank=True)
    request_id=models.UUIDField(unique=True)
    # Despesa de um profissional: fica no caixa da clínica, marcada para ele no fechamento.
    professional=models.ForeignKey('scheduling.Professional',on_delete=models.PROTECT,null=True,blank=True,related_name='clinic_expenses')
    class Category(models.TextChoices):
        GENERAL='general','Despesa geral'
        PROSTHETIST='prosthetist','Pagamento do protético'
        SUPPLIES='supplies','Material odontológico'
        OTHER='other','Outra despesa'
    category=models.CharField(max_length=20,choices=Category.choices,default=Category.GENERAL,db_default=Category.GENERAL)


class ClinicCashClosing(models.Model):
    session=models.OneToOneField('finance.CashSession',on_delete=models.PROTECT,related_name='clinical_closing')
    summary=models.JSONField()


class ClinicCashEntry(TimeStampedModel):
    """One line of the daily cash sheet: patient, professional, amount split and payment method."""
    class Status(models.TextChoices):
        PAID="paid","Recebido"
        OPEN="open","Em aberto"
        CANCELLED="cancelled","Cancelado"
    session=models.ForeignKey('finance.CashSession',on_delete=models.PROTECT,related_name='clinical_entries')
    number=models.PositiveIntegerField()
    customer=models.ForeignKey('scheduling.Customer',on_delete=models.PROTECT,related_name='cash_entries')
    professional=models.ForeignKey('scheduling.Professional',on_delete=models.PROTECT,null=True,blank=True,related_name='cash_entries')
    professional_name=models.CharField(max_length=120)
    dentist_amount=models.DecimalField(max_digits=12,decimal_places=2,default=0)
    clinic_amount=models.DecimalField(max_digits=12,decimal_places=2,default=0)
    other_amount=models.DecimalField(max_digits=12,decimal_places=2,default=0)
    total=models.DecimalField(max_digits=12,decimal_places=2)
    method=models.ForeignKey(ClinicPaymentMethod,on_delete=models.PROTECT,null=True,blank=True)
    method_name=models.CharField(max_length=60,blank=True)
    status=models.CharField(max_length=12,choices=Status.choices,default=Status.PAID)
    notes=models.CharField(max_length=300,blank=True)
    transaction=models.OneToOneField('finance.FinancialTransaction',on_delete=models.PROTECT,related_name='clinic_cash_entry')
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='clinic_cash_entries')
    request_id=models.UUIDField(unique=True)

    class Meta:
        ordering=['number']
        constraints=[models.UniqueConstraint(fields=['session','number'],name='uq_clinic_cash_entry_number')]


class ClinicCashCorrection(models.Model):
    """Manager authorization to change a closed daily cash report; every change stays in the audit trail."""
    class Status(models.TextChoices):
        REQUESTED="requested","Aguardando gestor"
        APPROVED="approved","Liberada para correção"
        REJECTED="rejected","Recusada"
        DONE="done","Concluída"
    session=models.ForeignKey('finance.CashSession',on_delete=models.PROTECT,related_name='clinical_corrections')
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='+')
    reason=models.CharField(max_length=500)
    status=models.CharField(max_length=12,choices=Status.choices,default=Status.REQUESTED)
    decided_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    decided_at=models.DateTimeField(null=True,blank=True)
    decision_note=models.CharField(max_length=500,blank=True)
    finished_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering=['-created_at','-pk']


class ClinicCashEntryRemoval(models.Model):
    """Front desk asks to delete a cash line; the clinic's manager approves or declines."""
    class Status(models.TextChoices):
        REQUESTED="requested","Aguardando gestor"
        APPROVED="approved","Apagado"
        REJECTED="rejected","Recusado"
    entry=models.ForeignKey(ClinicCashEntry,on_delete=models.PROTECT,related_name='removal_requests')
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='+')
    reason=models.CharField(max_length=300)
    status=models.CharField(max_length=12,choices=Status.choices,default=Status.REQUESTED,db_index=True)
    decided_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    decided_at=models.DateTimeField(null=True,blank=True)
    decision_note=models.CharField(max_length=300,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering=['-created_at','-pk']
        constraints=[models.UniqueConstraint(fields=['entry'],condition=models.Q(status='requested'),name='uq_clinic_cash_removal_pending')]


class ClinicCashWithdrawal(models.Model):
    """Retirada de caixa (sangria): dinheiro que só sai da gaveta (levado, depositado). Não é gasto: não gera
    lançamento financeiro, não entra em despesas nem no resultado, mas sai do dinheiro esperado na gaveta."""
    class Destination(models.TextChoices):
        BANK="bank","Depósito no banco"
        PARTNER="partner","Retirada do profissional ou sócio"
        OTHER="other","Outro"
    session=models.ForeignKey('finance.CashSession',on_delete=models.PROTECT,related_name='clinical_withdrawals')
    amount=models.DecimalField(max_digits=12,decimal_places=2)
    method=models.ForeignKey(ClinicPaymentMethod,on_delete=models.PROTECT)
    method_name=models.CharField(max_length=60)
    withdrawn_by=models.CharField(max_length=120)
    destination=models.CharField(max_length=12,choices=Destination.choices)
    notes=models.CharField(max_length=500,blank=True)
    recorded_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='clinic_withdrawals')
    occurred_at=models.DateTimeField()
    created_at=models.DateTimeField(auto_now_add=True)
    request_id=models.UUIDField(unique=True)
    converted_from=models.OneToOneField(ClinicExpense,null=True,blank=True,on_delete=models.PROTECT,related_name='converted_to')
    cancelled_at=models.DateTimeField(null=True,blank=True)
    cancelled_by=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.PROTECT,related_name='+')
    cancel_reason=models.CharField(max_length=300,blank=True)
    professional=models.ForeignKey('scheduling.Professional',on_delete=models.PROTECT,null=True,blank=True,related_name='clinic_withdrawals')

    class Meta:
        indexes=[models.Index(fields=['session','cancelled_at'],name='finance_withdraw_session_idx')]


class ClinicCashMerge(models.Model):
    """Caixas por profissional de um dia unificados no caixa da clínica. Guarda o que saiu de cada caixa
    (ids das linhas, despesas, retiradas e recebimentos), para conferência e para desfazer se preciso."""
    target=models.ForeignKey('finance.CashSession',on_delete=models.PROTECT,related_name='merges_in')
    source=models.OneToOneField('finance.CashSession',on_delete=models.PROTECT,related_name='merged_out')
    moved=models.JSONField()
    merged_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='+')
    created_at=models.DateTimeField(auto_now_add=True)
