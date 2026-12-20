from django.conf import settings
from django.db import models
from django.utils import timezone
from core.models import TimeStampedModel
from .patient_fields import EncryptedPatientField, normalize_cpf, cpf_fingerprint


class Customer(TimeStampedModel):
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="customers")
    registered_unit=models.ForeignKey(
        "tenants.Unit", null=True, blank=True, editable=False, on_delete=models.SET_NULL,
        related_name="registered_customers",
    )
    name=models.CharField(max_length=150)
    phone=models.CharField(max_length=32,blank=True)
    email=models.EmailField(blank=True)
    birth_date=models.DateField(null=True,blank=True)
    registered_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,related_name='registered_patients',editable=False)
    cpf=EncryptedPatientField('CPF', blank=True, max_length=14)
    cpf_hash=models.CharField(max_length=64, blank=True, default='', editable=False)
    postal_code=EncryptedPatientField('CEP', blank=True, max_length=9)
    street=EncryptedPatientField('Logradouro', blank=True, max_length=180)
    address_number=EncryptedPatientField('Número', blank=True, max_length=20)
    address_complement=EncryptedPatientField('Complemento', blank=True, max_length=120)
    district=EncryptedPatientField('Bairro', blank=True, max_length=100)
    city=EncryptedPatientField('Cidade', blank=True, max_length=100)
    state=models.CharField('UF', max_length=2, blank=True)
    preferences=models.CharField(max_length=1000,blank=True)
    consent_marketing=models.BooleanField(default=False)
    active=models.BooleanField(default=True)

    def clean(self):
        super().clean()
        self.cpf=normalize_cpf(self.cpf)
        self.cpf_hash=cpf_fingerprint(self.cpf)
        if self.birth_date and self.birth_date > timezone.localdate():
            from django.core.exceptions import ValidationError
            raise ValidationError({'birth_date':'A data de nascimento não pode estar no futuro.'})
        from .customer_identity import contact_values,identity_matches
        from billing.entitlements import is_healthcare_tenant
        from django.core.exceptions import ValidationError
        if not (self.phone or "").strip() and self.tenant_id and is_healthcare_tenant(self.tenant):
            # Walk-in clinical patients may have no contact yet. Public bookings
            # still require a phone through contact_values/resolve_customer.
            from django.core.validators import validate_email
            self.name=(self.name or "").strip()
            self.phone=""
            self.email=(self.email or "").strip().lower()
            if not 2<=len(self.name)<=150:
                raise ValidationError({"name":"Informe o nome completo do paciente."})
            if self.email:
                validate_email(self.email)
        else:
            self.name,self.phone,self.email=contact_values(self.name,self.phone,self.email)
        if self.tenant_id:
            phones,emails=identity_matches(self.tenant,self.phone,self.email)
            # Clinics register families that share one phone (child with the mother's number).
            shared_phone_ok=is_healthcare_tenant(self.tenant)
            if (self.phone and not shared_phone_ok and phones.exclude(pk=self.pk).exists()) or emails.exclude(pk=self.pk).exists():
                raise ValidationError("Este telefone ou e-mail já pertence a um cliente da empresa. Use o cadastro existente para preservar o histórico.")

    @property
    def full_address(self):
        return ', '.join(value for value in [self.street,self.address_number,self.address_complement,self.district,self.city,self.state,self.postal_code] if value)

    def save(self, *args, **kwargs):
        self.cpf=normalize_cpf(self.cpf)
        self.cpf_hash=cpf_fingerprint(self.cpf)
        if kwargs.get('update_fields') and 'cpf' in kwargs['update_fields']:
            kwargs['update_fields']=set(kwargs['update_fields']) | {'cpf_hash'}
        super().save(*args, **kwargs)

    class Meta:
        constraints=[models.UniqueConstraint(fields=['tenant','cpf_hash'],condition=~models.Q(cpf_hash=''),name='uq_patient_tenant_cpf')]
        indexes=[
            models.Index(fields=["tenant","name"]),
            models.Index(fields=["tenant","phone"]),
        ]

    def __str__(self):
        return self.name


class Service(TimeStampedModel):
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="services")
    unit=models.ForeignKey("tenants.Unit",null=True,blank=True,on_delete=models.PROTECT,related_name="services")
    name=models.CharField(max_length=150)
    description=models.TextField(blank=True)
    duration_minutes=models.PositiveSmallIntegerField()
    price=models.DecimalField(max_digits=10,decimal_places=2,default=0)
    active=models.BooleanField(default=True)

    def clean(self):
        super().clean()
        if self.unit_id and self.tenant_id and self.unit.tenant_id!=self.tenant_id:
            from django.core.exceptions import ValidationError
            raise ValidationError({"unit":"A unidade deve pertencer à mesma empresa."})

    def __str__(self):
        return self.name


class ProfessionalQuerySet(models.QuerySet):
    def for_unit(self, unit):
        """Equipe de uma unidade: os profissionais dela e o gestor que atende em todas."""
        if unit is None:
            return self
        unit_id = getattr(unit, "pk", unit)
        return self.filter(models.Q(unit_id=unit_id) | models.Q(is_manager=True))

    def _guard_capacity_writes(self, fields, objs=None):
        if not {"active", "tenant", "tenant_id", "user", "user_id"}.intersection(fields):
            return
        from billing.entitlements import is_dental_tenant
        from tenants.models import Tenant
        tenants = ({obj.tenant_id for obj in objs} if objs is not None
                   else set(self.values_list("tenant_id", flat=True)))
        if any(is_dental_tenant(tenant) for tenant in Tenant.objects.filter(pk__in=tenants)):
            from django.core.exceptions import ValidationError
            raise ValidationError("Altere profissionais odontológicos individualmente para validar as vagas contratadas.")

    def update(self, **kwargs):
        self._guard_capacity_writes(kwargs)
        destination=kwargs.get("tenant_id", getattr(kwargs.get("tenant"),"pk",None))
        if destination:
            from billing.entitlements import is_dental_tenant
            from tenants.models import Tenant
            from django.core.exceptions import ValidationError
            if is_dental_tenant(Tenant.objects.get(pk=destination)):
                raise ValidationError("Transfira profissionais individualmente para validar as vagas.")
        return super().update(**kwargs)

    def bulk_create(self, objs, **kwargs):
        objs=list(objs)
        self._guard_capacity_writes({"tenant"}, objs)
        return super().bulk_create(objs, **kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        objs=list(objs)
        self._guard_capacity_writes(fields, objs)
        self.filter(pk__in=[obj.pk for obj in objs])._guard_capacity_writes(fields)
        return super().bulk_update(objs, fields, batch_size=batch_size)


class Professional(TimeStampedModel):
    objects=ProfessionalQuerySet.as_manager()
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="professionals")
    unit=models.ForeignKey("tenants.Unit",null=True,blank=True,on_delete=models.SET_NULL,related_name="professionals")
    user=models.OneToOneField(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL)
    name=models.CharField(max_length=150)
    public_slug=models.SlugField(max_length=120,null=True,blank=True)
    public_short_code=models.CharField(max_length=16,unique=True,null=True,blank=True,editable=False)
    email=models.EmailField(blank=True)
    phone=models.CharField(max_length=32,blank=True)
    specialty=models.CharField(max_length=150,blank=True)
    photo=models.ImageField(upload_to="professionals/",blank=True)
    commission_percent=models.DecimalField(max_digits=5,decimal_places=2,null=True,blank=True)
    active=models.BooleanField(default=True)
    services=models.ManyToManyField(Service,through="ProfessionalService",related_name="professionals",blank=True)
    services_restricted=models.BooleanField(default=False)
    is_manager=models.BooleanField("Gestor que também atende",default=False,
        help_text="Atende em todas as unidades e não ocupa vaga de profissional do plano.")

    def works_in(self, unit):
        return self.is_manager or not self.unit_id or unit is None or self.unit_id == getattr(unit, "pk", unit)

    def clean(self):
        super().clean()
        from billing.entitlements import validate_manager_professional, validate_professional_capacity
        validate_manager_professional(self)
        validate_professional_capacity(self)
        if self.unit_id and self.tenant_id and self.unit.tenant_id!=self.tenant_id:
            from django.core.exceptions import ValidationError
            raise ValidationError({"unit":"A unidade deve pertencer à mesma empresa."})

    def save(self, *args, **kwargs):
        from core.public_identity import assign_short_code
        from billing.entitlements import is_dental_tenant, validate_professional_capacity
        from django.db import transaction
        from tenants.models import Tenant
        assign_short_code(self, kwargs)
        # Serialize dentist creation/reactivation per clinic, including direct ORM
        # writes. Existing active records remain editable even above the allowance.
        if self.tenant_id and is_dental_tenant(self.tenant):
            with transaction.atomic(using=kwargs.get("using")):
                Tenant.objects.select_for_update().get(pk=self.tenant_id)
                validate_professional_capacity(self)
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["tenant","public_slug"],name="uq_professional_public_slug"),
        ]

    def __str__(self):
        return self.name


class ProfessionalService(models.Model):
    professional=models.ForeignKey(Professional,on_delete=models.CASCADE)
    service=models.ForeignKey(Service,on_delete=models.CASCADE)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["professional","service"],name="uq_professional_service"),
        ]


class ProfessionalAvailability(TimeStampedModel):
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="professional_availability")
    professional=models.ForeignKey(Professional,on_delete=models.CASCADE,related_name="availability")
    weekday=models.PositiveSmallIntegerField()
    start_time=models.TimeField()
    end_time=models.TimeField()
    active=models.BooleanField(default=True)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["professional","weekday"],name="uq_professional_availability_day"),
            models.CheckConstraint(condition=models.Q(weekday__gte=1,weekday__lte=7),name="availability_weekday_iso"),
            models.CheckConstraint(condition=models.Q(end_time__gt=models.F("start_time")),name="availability_end_after_start"),
        ]


class ProfessionalBreak(TimeStampedModel):
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="professional_breaks")
    professional=models.ForeignKey(Professional,on_delete=models.CASCADE,related_name="breaks")
    weekday=models.PositiveSmallIntegerField()
    start_time=models.TimeField()
    end_time=models.TimeField()
    label=models.CharField(max_length=100,blank=True)
    active=models.BooleanField(default=True)

    class Meta:
        indexes=[models.Index(fields=["tenant","professional","weekday","active"])]
        constraints=[
            models.CheckConstraint(condition=models.Q(weekday__gte=1,weekday__lte=7),name="break_weekday_iso"),
            models.CheckConstraint(condition=models.Q(end_time__gt=models.F("start_time")),name="break_end_after_start"),
        ]


class ProfessionalTimeOff(TimeStampedModel):
    class Type(models.TextChoices):
        BREAK="break","Intervalo"
        DAY_OFF="day_off","Folga"
        VACATION="vacation","Férias"
        MEETING="meeting","Reunião"
        PERSONAL="personal","Pessoal"
        OTHER="other","Outro"

    class Status(models.TextChoices):
        ACTIVE="active","Ativo"
        CANCELLED="cancelled","Cancelado"

    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="professional_time_off")
    professional=models.ForeignKey(Professional,on_delete=models.CASCADE,related_name="time_off")
    type=models.CharField(max_length=20,choices=Type.choices,default=Type.OTHER)
    starts_at=models.DateTimeField()
    ends_at=models.DateTimeField()
    reason=models.CharField(max_length=255,blank=True)
    status=models.CharField(max_length=16,choices=Status.choices,default=Status.ACTIVE)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="created_time_off")

    class Meta:
        indexes=[models.Index(fields=["tenant","professional","status","starts_at","ends_at"])]
        constraints=[
            models.CheckConstraint(condition=models.Q(ends_at__gt=models.F("starts_at")),name="timeoff_end_after_start"),
        ]


class TenantScheduleSettings(models.Model):
    tenant=models.OneToOneField("tenants.Tenant",primary_key=True,on_delete=models.CASCADE,related_name="schedule_settings")
    minimum_notice_minutes=models.PositiveIntegerField(default=30)
    maximum_days_ahead=models.PositiveSmallIntegerField(default=90)
    slot_interval_minutes=models.PositiveSmallIntegerField(default=15)
    buffer_minutes=models.PositiveSmallIntegerField(default=0)
    customer_can_cancel=models.BooleanField(default=True)
    customer_can_reschedule=models.BooleanField(default=True)
    cancel_notice_minutes=models.PositiveIntegerField(default=120)
    reminder_24h_enabled=models.BooleanField(default=True)
    reminder_2h_enabled=models.BooleanField(default=True)
    allow_pay_on_site=models.BooleanField(default=True,verbose_name="Permitir pagamento na unidade")
    allow_partial_payment=models.BooleanField(default=False,verbose_name="Permitir sinal por Pix no agendamento")
    allow_full_payment=models.BooleanField(default=False,verbose_name="Permitir pagamento total por Pix no agendamento")
    online_booking_payments_enabled=models.BooleanField(default=False,
        verbose_name="Ativar cobrança online ao agendar")
    card_booking_payments_enabled=models.BooleanField(default=False,verbose_name="Permitir cartão antecipado tokenizado")
    deposit_percent=models.PositiveSmallIntegerField(default=30,verbose_name="Percentual do sinal")
    updated_at=models.DateTimeField(auto_now=True)


class Appointment(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING="pending","Pendente"
        CONFIRMED="confirmed","Confirmado"
        WAITING="waiting","Aguardando"
        IN_PROGRESS="in_progress","Em atendimento"
        COMPLETED="completed","Concluído"
        CANCELLED="cancelled","Cancelado"
        NO_SHOW="no_show","Faltou"

    class Source(models.TextChoices):
        PUBLIC="public","Público"
        PROFESSIONAL_LINK="professional_link","Link profissional"
        INTERNAL="internal","Interno"
        WHATSAPP="whatsapp","WhatsApp"
        CAMPAIGN="campaign","Campanha"
        API="api","API"
        WALK_IN="walk_in","Avulso"

    class BookingPayment(models.TextChoices):
        ON_SITE="on_site","Na unidade"
        PARTIAL="partial","Sinal por Pix"
        FULL="full","Total por Pix"

    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="appointments")
    unit=models.ForeignKey(
        "tenants.Unit",null=True,blank=True,on_delete=models.SET_NULL,related_name="appointments"
    )
    customer=models.ForeignKey(Customer,on_delete=models.PROTECT,related_name="appointments")
    vehicle=models.ForeignKey("auto.Vehicle",null=True,blank=True,on_delete=models.SET_NULL,related_name="appointments")
    professional=models.ForeignKey(Professional,null=True,blank=True,on_delete=models.SET_NULL,related_name="appointments")
    service=models.ForeignKey(Service,on_delete=models.PROTECT,related_name="appointments")
    service_price_snapshot=models.DecimalField(max_digits=10,decimal_places=2,null=True,blank=True)
    customer_name_snapshot=models.CharField(max_length=160,blank=True,editable=False)
    starts_at=models.DateTimeField(db_index=True)
    ends_at=models.DateTimeField()
    status=models.CharField(max_length=20,choices=Status.choices,default=Status.PENDING,db_index=True)
    source=models.CharField(max_length=24,choices=Source.choices,default=Source.INTERNAL)
    booking_payment=models.CharField(max_length=12,choices=BookingPayment.choices,
        default=BookingPayment.ON_SITE,verbose_name="Pagamento do agendamento")
    booking_payment_amount=models.DecimalField(max_digits=10,decimal_places=2,null=True,blank=True,
        verbose_name="Valor solicitado no agendamento")
    notes=models.TextField(blank=True)
    customer_manage_token_hash=models.CharField(max_length=64,null=True,blank=True,unique=True)
    customer_manage_token_encrypted=models.TextField(blank=True)
    idempotency_key=models.CharField(max_length=100,blank=True)
    idempotency_fingerprint=models.CharField(max_length=64,blank=True)
    customer_confirmed_at=models.DateTimeField(null=True,blank=True)
    checked_in_at=models.DateTimeField(null=True,blank=True)
    service_started_at=models.DateTimeField(null=True,blank=True)
    service_completed_at=models.DateTimeField(null=True,blank=True)
    reminder_24h_sent_at=models.DateTimeField(null=True,blank=True)
    reminder_2h_sent_at=models.DateTimeField(null=True,blank=True)
    class BookingDevice(models.TextChoices):
        IOS="ios","iPhone/iPad (iOS)"
        ANDROID="android","Android"
        DESKTOP="desktop","Computador"

    booking_device=models.CharField("Dispositivo do agendamento",max_length=12,choices=BookingDevice.choices,
                                    blank=True,default="",editable=False)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL)

    @property
    def customer_display_name(self):
        # The submitted name is retained for audit; operational screens use the
        # same canonical customer as return intelligence and the editing form.
        return self.customer.name if self.customer_id else self.customer_name_snapshot or "Cliente a definir"

    @property
    def customer_name_differs(self):
        return bool(self.customer_id and self.customer_name_snapshot.strip()
                    and self.customer_name_snapshot.strip() != self.customer.name.strip())

    def save(self,*args,**kwargs):
        if self._state.adding and not self.customer_name_snapshot and self.customer_id:
            self.customer_name_snapshot=self.customer.name
        if self._state.adding and not self.booking_device:
            from core.request_device import current_device
            self.booking_device=current_device()
        from django.db import transaction
        staged = self.service_id and self.service.stages.exists()
        if staged:
            if not self.unit_id and self.professional_id:
                self.unit_id=self.professional.unit_id
                if kwargs.get('update_fields') is not None:
                    kwargs['update_fields']=set(kwargs['update_fields'])|{'unit'}
            with transaction.atomic():
                if self.unit_id:
                    from tenants.models import Unit
                    Unit.objects.select_for_update().get(pk=self.unit_id,tenant_id=self.tenant_id)
                if self.professional_id:
                    Professional.objects.select_for_update().get(pk=self.professional_id,tenant_id=self.tenant_id)
                previous=type(self).objects.filter(pk=self.pk).values('starts_at','ends_at','professional_id','service_id').first() if self.pk else None
                changed=previous is None or any(previous[k]!=getattr(self,k) for k in previous)
                if changed and self.status not in ['cancelled','no_show']:
                    from .availability import AvailabilityService
                    from django.core.exceptions import ValidationError
                    if not self.professional_id or not AvailabilityService().is_available(self.tenant,self.professional,
                        self.starts_at,self.ends_at,exclude_appointment_id=self.pk,public_rules=False,service=self.service):
                        raise ValidationError('Etapas, profissional ou recurso indisponível neste horário.')
                super().save(*args,**kwargs)
        else:
            super().save(*args,**kwargs)

    def __str__(self):
        if not self.customer_id or not self.starts_at:
            return "Novo agendamento"
        starts_at=timezone.localtime(self.starts_at) if timezone.is_aware(self.starts_at) else self.starts_at
        return f"{self.customer_display_name} — {starts_at:%d/%m/%Y %H:%M}"

    def clean(self):
        super().clean()
        if self.unit_id and self.unit.tenant_id!=self.tenant_id:
            from django.core.exceptions import ValidationError
            raise ValidationError({"unit":"A unidade deve pertencer à mesma empresa do agendamento."})
        if self.professional_id and self.unit_id and not self.professional.works_in(self.unit_id):
            from django.core.exceptions import ValidationError
            raise ValidationError({"professional":"O profissional não pertence à unidade selecionada."})
        if self.vehicle_id and self.customer_id and (
            self.vehicle.customer_id!=self.customer_id or self.vehicle.tenant_id!=self.tenant_id
        ):
            from django.core.exceptions import ValidationError
            raise ValidationError({"vehicle":"O veículo deve pertencer ao cliente e à empresa do agendamento."})

    class Meta:
        indexes=[
            models.Index(fields=["tenant","starts_at"]),
            models.Index(fields=["tenant","status","starts_at"]),
            models.Index(fields=["tenant","unit","starts_at"],name="sched_appt_unit_start_idx"),
        ]
        constraints=[
            models.CheckConstraint(condition=models.Q(ends_at__gt=models.F("starts_at")),name="appointment_end_after_start"),
            models.UniqueConstraint(
                fields=["tenant","idempotency_key"],
                condition=~models.Q(idempotency_key=""),
                name="uq_appointment_idempotency",
            ),
        ]


class AppointmentSettlement(models.Model):
    appointment=models.OneToOneField(Appointment,on_delete=models.PROTECT,related_name="settlement")
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE)
    professional=models.ForeignKey(Professional,on_delete=models.PROTECT)
    attended=models.BooleanField()
    payment_method=models.CharField(max_length=40,blank=True)
    sale=models.OneToOneField("finance.Sale",null=True,blank=True,on_delete=models.PROTECT)
    settled_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    created_at=models.DateTimeField(auto_now_add=True)


class AppointmentRating(models.Model):
    appointment=models.OneToOneField(Appointment,on_delete=models.CASCADE,related_name="rating")
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE)
    professional=models.ForeignKey(Professional,on_delete=models.PROTECT)
    score=models.PositiveSmallIntegerField()
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.CheckConstraint(condition=models.Q(score__gte=1,score__lte=5),name="appointment_rating_1_5")]
        indexes=[models.Index(fields=["tenant","professional","created_at"])]


class AppointmentRescheduleHistory(models.Model):
    class ActorType(models.TextChoices):
        CUSTOMER="customer","Cliente"
        USER="user","Usuário"

    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="reschedule_history")
    appointment=models.ForeignKey(Appointment,on_delete=models.CASCADE,related_name="reschedule_history")
    old_professional=models.ForeignKey(Professional,null=True,blank=True,on_delete=models.SET_NULL,related_name="+")
    new_professional=models.ForeignKey(Professional,null=True,blank=True,on_delete=models.SET_NULL,related_name="+")
    old_starts_at=models.DateTimeField()
    old_ends_at=models.DateTimeField()
    new_starts_at=models.DateTimeField()
    new_ends_at=models.DateTimeField()
    reason=models.CharField(max_length=255,blank=True)
    actor_type=models.CharField(max_length=16,choices=ActorType.choices)
    actor_user=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[models.Index(fields=["tenant","appointment","created_at"])]


class AppointmentReminderLog(models.Model):
    class Channel(models.TextChoices):
        EMAIL="email","E-mail"
        WHATSAPP="whatsapp","WhatsApp"

    class Status(models.TextChoices):
        QUEUED="queued","Na fila"
        SENT="sent","Enviado"
        FAILED="failed","Falhou"
        SKIPPED="skipped","Ignorado"

    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="appointment_reminders")
    appointment=models.ForeignKey(Appointment,on_delete=models.CASCADE,related_name="reminder_logs")
    reminder_key=models.CharField(max_length=30)
    channel=models.CharField(max_length=16,choices=Channel.choices)
    status=models.CharField(max_length=16,choices=Status.choices,default=Status.QUEUED)
    error_message=models.CharField(max_length=500,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    sent_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["appointment","reminder_key","channel"],name="uq_appointment_reminder"),
        ]
        indexes=[models.Index(fields=["tenant","status","created_at"])]


class CustomerAccessChallenge(models.Model):
    import uuid as _uuid
    id = models.UUIDField(primary_key=True,default=_uuid.uuid4,editable=False)
    tenant = models.ForeignKey('tenants.Tenant',on_delete=models.CASCADE)
    customer = models.ForeignKey(Customer,null=True,blank=True,on_delete=models.CASCADE)
    code_digest = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    used_at = models.DateTimeField(null=True,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AppointmentWorkNote(models.Model):
    technical_encrypted = models.TextField(blank=True)

    @property
    def technical(self):
        from core.crypto import decrypt_json
        return decrypt_json(self.technical_encrypted) if self.technical_encrypted else {}

    @property
    def technical_display(self):
        labels={'cut_style':'Corte / máquina / degradê','beard':'Barba e acabamento',
            'color_formula':'Fórmula de coloração','products':'Produtos utilizados',
            'processing_minutes':'Pausa (minutos)','preferences':'Preferências e cuidados','result':'Resultado'}
        return [(labels[k],v) for k,v in self.technical.items() if k in labels and v not in (None,'')]

    tenant = models.ForeignKey('tenants.Tenant',on_delete=models.PROTECT)
    appointment = models.ForeignKey(Appointment,on_delete=models.PROTECT,related_name='work_notes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    text = models.TextField(max_length=4000)
    photo = models.ImageField(upload_to='private/worknotes/',blank=True)
    photo_consent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class AppointmentBundle(models.Model):
    tenant = models.ForeignKey('tenants.Tenant',on_delete=models.PROTECT)
    unit = models.ForeignKey('tenants.Unit',on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=100)
    fingerprint = models.CharField(max_length=64)
    appointments = models.ManyToManyField(Appointment,related_name='bundles')
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant','idempotency_key'],name='uq_appointment_bundle_key')]


class CustomerImportBatch(TimeStampedModel):
    """Private staging for external customer CSV/XLSX files; source is cleared after apply."""
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="customer_imports")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    source_name = models.CharField(max_length=160)
    file_hash = models.CharField(max_length=64)
    payload_encrypted = models.TextField(blank=True)
    mapping = models.JSONField(default=dict)
    report = models.JSONField(default=dict)
    state = models.CharField(max_length=16, default="preview", choices=[("preview", "Prévia"), ("applied", "Importada")])
    expires_at = models.DateTimeField()
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "file_hash"], name="uq_customer_import_file")]
