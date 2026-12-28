import uuid
from django.conf import settings
from django.db import models
from core.models import TimeStampedModel
from operations.telemetry import trace_id


class Notification(models.Model):
    class Channel(models.TextChoices):
        EMAIL="email","E-mail"
        WHATSAPP="whatsapp","WhatsApp"
        SMS="sms","SMS"
        PUSH="push","Push"
        INTERNAL="internal","Interna"

    class Status(models.TextChoices):
        QUEUED="queued","Na fila"
        SENT="sent","Enviada"
        FAILED="failed","Falhou"
        CANCELLED="cancelled","Cancelada"
        SKIPPED="skipped","Ignorada"

    trace_id=models.UUIDField(default=trace_id,db_index=True)
    manual_retry_count=models.PositiveSmallIntegerField(default=0)
    last_manual_retry_at=models.DateTimeField(null=True,blank=True)
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="notifications")
    customer=models.ForeignKey("scheduling.Customer",null=True,blank=True,on_delete=models.SET_NULL,related_name="notifications")
    channel=models.CharField(max_length=16,choices=Channel.choices)
    template_key=models.CharField(max_length=100,blank=True)
    destination=models.CharField(max_length=190,blank=True)
    payload=models.JSONField(default=dict,blank=True)
    status=models.CharField(max_length=16,choices=Status.choices,default=Status.QUEUED,db_index=True)
    provider_reference=models.CharField(max_length=190,blank=True)
    scheduled_at=models.DateTimeField(null=True,blank=True,db_index=True)
    sent_at=models.DateTimeField(null=True,blank=True)
    delivered_at=models.DateTimeField(null=True,blank=True)
    clicked_at=models.DateTimeField(null=True,blank=True)
    error_message=models.CharField(max_length=500,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[models.Index(fields=["status","scheduled_at"])]


class UserNotification(models.Model):
    class Severity(models.TextChoices):
        INFO="info","Informação"
        SUCCESS="success","Sucesso"
        WARNING="warning","Aviso"
        DANGER="danger","Crítico"

    tenant=models.ForeignKey("tenants.Tenant",null=True,blank=True,on_delete=models.CASCADE,related_name="user_notifications")
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name="notifications")
    type=models.CharField(max_length=60)
    title=models.CharField(max_length=190)
    message=models.CharField(max_length=500)
    action_url=models.CharField(max_length=255,blank=True)
    severity=models.CharField(max_length=12,choices=Severity.choices,default=Severity.INFO)
    read_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[models.Index(fields=["user","read_at","created_at"])]


class CustomerCampaign(TimeStampedModel):
    class Type(models.TextChoices):
        RETURN="return","Retorno"
        IDLE="idle","Ocioso"
        INACTIVE="inactive","Inativo"
        BIRTHDAY="birthday","Aniversário"
        PROMOTION="promotion","Promoção"

    class Channel(models.TextChoices):
        EMAIL="email","E-mail"
        WHATSAPP="whatsapp","WhatsApp"

    class Status(models.TextChoices):
        DRAFT="draft","Rascunho"
        QUEUED="queued","Na fila"
        RUNNING="running","Executando"
        COMPLETED="completed","Concluída"
        CANCELLED="cancelled","Cancelada"

    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="campaigns")
    name=models.CharField(max_length=150)
    type=models.CharField(max_length=16,choices=Type.choices)
    channel=models.CharField(max_length=16,choices=Channel.choices)
    status=models.CharField(max_length=16,choices=Status.choices,default=Status.DRAFT,db_index=True)
    message=models.TextField()
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL,related_name="customer_campaigns")


class CampaignRecipient(models.Model):
    class Status(models.TextChoices):
        QUEUED="queued","Na fila"
        SENT="sent","Enviado"
        DELIVERED="delivered","Entregue"
        CLICKED="clicked","Clicado"
        CONVERTED="converted","Convertido"
        FAILED="failed","Falhou"
        OPTED_OUT="opted_out","Descadastrado"

    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="campaign_recipients")
    campaign=models.ForeignKey(CustomerCampaign,on_delete=models.CASCADE,related_name="recipients")
    customer=models.ForeignKey("scheduling.Customer",on_delete=models.CASCADE,related_name="campaign_recipients")
    status=models.CharField(max_length=16,choices=Status.choices,default=Status.QUEUED,db_index=True)
    sent_at=models.DateTimeField(null=True,blank=True)
    converted_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["campaign","customer"],name="uq_campaign_customer")]
        indexes=[models.Index(fields=["tenant","status"])]


class RevenueAttribution(models.Model):
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="revenue_attributions")
    campaign_recipient=models.ForeignKey(CampaignRecipient,on_delete=models.CASCADE,related_name="attributions")
    appointment=models.OneToOneField("scheduling.Appointment",on_delete=models.CASCADE,related_name="revenue_attribution")
    amount=models.DecimalField(max_digits=12,decimal_places=2,default=0)
    attributed_at=models.DateTimeField()


class MarketingLead(TimeStampedModel):
    class Status(models.TextChoices):
        ACTIVE="active","Ativo"
        UNSUBSCRIBED="unsubscribed","Descadastrado"
        BOUNCED="bounced","Bounce"

    class Source(models.TextChoices):
        MANUAL="manual","Manual"
        LIST="list","Lista"
        CSV="csv","CSV"

    name=models.CharField(max_length=160)
    email=models.EmailField(unique=True)
    status=models.CharField(max_length=16,choices=Status.choices,default=Status.ACTIVE,db_index=True)
    source=models.CharField(max_length=12,choices=Source.choices,default=Source.MANUAL)
    unsubscribe_token=models.CharField(max_length=64,unique=True)
    consent_at=models.DateTimeField(null=True,blank=True)
    unsubscribed_at=models.DateTimeField(null=True,blank=True)


class MarketingCampaign(TimeStampedModel):
    class Status(models.TextChoices):
        QUEUED="queued","Na fila"
        SENDING="sending","Enviando"
        COMPLETED="completed","Concluída"
        CANCELLED="cancelled","Cancelada"

    subject=models.CharField(max_length=190)
    body=models.TextField()
    image=models.ImageField(upload_to="marketing/",blank=True)
    image_url=models.URLField(max_length=700,blank=True)
    image_alt=models.CharField(max_length=190,blank=True)
    card_link_url=models.URLField(max_length=700,blank=True)
    active=models.BooleanField(default=True)
    deleted_at=models.DateTimeField(null=True,blank=True)
    source_campaign=models.ForeignKey("self",null=True,blank=True,on_delete=models.SET_NULL,related_name="resends")
    resend_number=models.PositiveIntegerField(default=0)
    resent_at=models.DateTimeField(null=True,blank=True)
    status=models.CharField(max_length=16,choices=Status.choices,default=Status.QUEUED,db_index=True)
    total_count=models.PositiveIntegerField(default=0)
    sent_count=models.PositiveIntegerField(default=0)
    failed_count=models.PositiveIntegerField(default=0)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="marketing_campaigns")
    queued_at=models.DateTimeField(null=True,blank=True)
    completed_at=models.DateTimeField(null=True,blank=True)


class MarketingDelivery(TimeStampedModel):
    class Status(models.TextChoices):
        QUEUED="queued","Na fila"
        SENT="sent","Enviado"
        FAILED="failed","Falhou"
        SKIPPED="skipped","Ignorado"

    campaign=models.ForeignKey(MarketingCampaign,on_delete=models.CASCADE,related_name="deliveries")
    lead=models.ForeignKey(MarketingLead,on_delete=models.CASCADE,related_name="deliveries")
    status=models.CharField(max_length=16,choices=Status.choices,default=Status.QUEUED,db_index=True)
    error_message=models.CharField(max_length=500,blank=True)
    sent_at=models.DateTimeField(null=True,blank=True)
    opened_at=models.DateTimeField(null=True,blank=True)
    clicked_at=models.DateTimeField(null=True,blank=True)
    tracking_token=models.UUIDField(default=uuid.uuid4,unique=True,editable=False)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["campaign","lead"],name="uq_marketing_delivery")]
        indexes=[models.Index(fields=["campaign","status"])]


class WhatsAppConversation(TimeStampedModel):
    class Status(models.TextChoices):
        BOT="bot","Bot"
        WAITING_HUMAN="waiting_human","Aguardando humano"
        HUMAN="human","Humano"
        CLOSED="closed","Fechada"

    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="whatsapp_conversations")
    customer=models.ForeignKey("scheduling.Customer",null=True,blank=True,on_delete=models.SET_NULL,related_name="whatsapp_conversations")
    appointment=models.ForeignKey("scheduling.Appointment",null=True,blank=True,on_delete=models.SET_NULL,related_name="whatsapp_conversations")
    wa_id=models.CharField(max_length=32)
    contact_name=models.CharField(max_length=150,blank=True)
    status=models.CharField(max_length=20,choices=Status.choices,default=Status.BOT,db_index=True)
    bot_state=models.CharField(max_length=80,default="welcome")
    flow_context_encrypted=models.TextField(blank=True)
    flow_wait_kind=models.CharField(max_length=20,blank=True)
    flow_wake_at=models.DateTimeField(null=True,blank=True)
    flow_revision=models.CharField(max_length=40,blank=True)
    flow_last_error=models.CharField(max_length=300,blank=True)
    assigned_to=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL,related_name="whatsapp_conversations")
    context=models.JSONField(default=dict,blank=True)
    last_message_at=models.DateTimeField()
    
    class Meta:
        constraints=[models.UniqueConstraint(fields=["tenant","wa_id"],name="uq_wa_conversation")]
        indexes=[models.Index(fields=["tenant","status","last_message_at"],name="comm_wa_inbox_idx")]


class TenantWhatsAppConnection(models.Model):
    tenant=models.OneToOneField("tenants.Tenant",on_delete=models.CASCADE,related_name="whatsapp_qr_connection")
    enabled=models.BooleanField(default=False)
    updated_at=models.DateTimeField(auto_now=True)


class ChatbotFlow(TimeStampedModel):
    tenant=models.OneToOneField("tenants.Tenant",on_delete=models.CASCADE,related_name="chatbot_flow")
    enabled=models.BooleanField(default=False)
    greeting=models.CharField(max_length=1000,default="Olá! Como podemos ajudar?")
    fallback=models.CharField(max_length=1000,default="Vou encaminhar sua mensagem para nossa equipe.")
    handoff=models.CharField(max_length=1000,default="Vou chamar um atendente para ajudar você.")
    rules=models.JSONField(default=list,blank=True)
    graph=models.JSONField(default=dict,blank=True)
    ai_enabled=models.BooleanField(default=True)


class MasterWhatsAppConversation(TimeStampedModel):
    sales_lead=models.ForeignKey("commercial.Lead",null=True,blank=True,on_delete=models.SET_NULL,related_name="whatsapp_conversations")
    """Central da plataforma, independente das conversas WhatsApp dos tenants."""
    wa_id=models.CharField(max_length=80,unique=True)
    contact_name=models.CharField(max_length=150,blank=True)
    tenant=models.ForeignKey("tenants.Tenant",null=True,blank=True,on_delete=models.SET_NULL,related_name="master_whatsapp_conversations")
    last_message_at=models.DateTimeField()
    human_handoff=models.BooleanField(default=False)
    flow_state=models.CharField(max_length=80,blank=True)
    flow_context_encrypted=models.TextField(blank=True)
    flow_wait_kind=models.CharField(max_length=20,blank=True)
    flow_wake_at=models.DateTimeField(null=True,blank=True)
    flow_revision=models.CharField(max_length=40,blank=True)
    flow_last_error=models.CharField(max_length=300,blank=True)

    class Meta:
        ordering=["-last_message_at"]


class MasterWhatsAppMessage(models.Model):
    conversation=models.ForeignKey(MasterWhatsAppConversation,on_delete=models.CASCADE,related_name="messages")
    provider_message_id=models.CharField(max_length=190,unique=True)
    direction=models.CharField(max_length=4,choices=[("in","Entrada"),("out","Saída")])
    body=models.TextField(blank=True)
    sent_by=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL)
    created_at=models.DateTimeField(auto_now_add=True)
    recipient_jid=models.CharField(max_length=80,blank=True)
    delivery_status=models.CharField(max_length=12,choices=[
        ("sent","Enviada"),("delivered","Entregue"),("read","Lida"),
    ],default="sent")
    delivered_at=models.DateTimeField(null=True,blank=True)
    read_at=models.DateTimeField(null=True,blank=True)
    flow_processed_at=models.DateTimeField(null=True,blank=True)
    attachment=models.FileField(upload_to="master-whatsapp/",blank=True)
    attachment_mime=models.CharField(max_length=60,blank=True)
    attachment_name=models.CharField(max_length=120,blank=True)

    class Meta:
        ordering=["id"]


class MasterWhatsAppFlow(models.Model):
    """One platform-only chatbot, independent of tenant Cloud API flows."""
    enabled=models.BooleanField(default=False)
    greeting=models.CharField(max_length=1000,default="Olá! Como podemos ajudar sua empresa?")
    fallback=models.CharField(max_length=1000,default="Não entendi. Conte com outras palavras ou escreva atendimento.")
    handoff=models.CharField(max_length=1000,default="Vou encaminhar você para nosso atendimento humano.")
    steps=models.JSONField(default=list,blank=True)
    graph=models.JSONField(default=dict,blank=True)
    integrations_encrypted=models.TextField(blank=True)
    ai_key_encrypted=models.TextField(blank=True)
    ai_model=models.CharField(max_length=80,blank=True)
    ai_enabled=models.BooleanField(default=False)
    updated_at=models.DateTimeField(auto_now=True)


class MasterWhatsAppDeliveryEvent(models.Model):
    """Durable receipts, including those received before the send response is stored."""
    provider_message_id=models.CharField(max_length=190)
    recipient_jid=models.CharField(max_length=80)
    status=models.CharField(max_length=12)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[models.UniqueConstraint(
            fields=["provider_message_id","recipient_jid","status"],name="master_wa_receipt_unique",
        )]


class WhatsAppMessage(models.Model):
    class Direction(models.TextChoices):
        IN="in","Entrada"
        OUT="out","Saída"

    class SenderType(models.TextChoices):
        CUSTOMER="customer","Cliente"
        BOT="bot","Bot"
        USER="user","Usuário"
        SYSTEM="system","Sistema"

    class Status(models.TextChoices):
        RECEIVED="received","Recebida"
        QUEUED="queued","Na fila"
        SENT="sent","Enviada"
        DELIVERED="delivered","Entregue"
        READ="read","Lida"
        FAILED="failed","Falhou"

    conversation=models.ForeignKey(WhatsAppConversation,on_delete=models.CASCADE,related_name="messages")
    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.CASCADE,related_name="whatsapp_messages")
    provider_message_id=models.CharField(max_length=190,null=True,blank=True,unique=True)
    direction=models.CharField(max_length=4,choices=Direction.choices)
    sender_type=models.CharField(max_length=12,choices=SenderType.choices)
    user=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL,related_name="whatsapp_messages")
    message_type=models.CharField(max_length=30,default="text")
    body=models.TextField(blank=True)
    status=models.CharField(max_length=16,choices=Status.choices)
    error_message=models.CharField(max_length=500,blank=True)
    flow_processed_at=models.DateTimeField(null=True,blank=True)
    chatbot_transport=models.CharField(max_length=8,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    sent_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        indexes=[models.Index(fields=["conversation","id"],name="comm_wa_message_idx")]


class MarketingCampaignReferrer(models.Model):
    campaign=models.OneToOneField(MarketingCampaign,primary_key=True,on_delete=models.CASCADE,related_name="referrer")
    referrer_user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name="referred_marketing_campaigns")
    created_at=models.DateTimeField(auto_now_add=True)


class MasterFlowDelivery(models.Model):
    conversation=models.ForeignKey(MasterWhatsAppConversation,on_delete=models.CASCADE,related_name='flow_deliveries')
    event_key=models.CharField(max_length=120,unique=True)
    body=models.CharField(max_length=4096)
    status=models.CharField(max_length=12,default='queued',db_index=True)
    attempts=models.PositiveSmallIntegerField(default=0)
    last_error=models.CharField(max_length=200,blank=True)
    next_attempt_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    sent_at=models.DateTimeField(null=True,blank=True)


class TenantFlowDelivery(models.Model):
    conversation=models.ForeignKey(WhatsAppConversation,on_delete=models.CASCADE,related_name='flow_deliveries')
    event_key=models.CharField(max_length=120,unique=True)
    transport=models.CharField(max_length=8,choices=[('qr','QR'),('cloud','Cloud API')])
    body=models.CharField(max_length=4096)
    status=models.CharField(max_length=12,default='queued',db_index=True)
    attempts=models.PositiveSmallIntegerField(default=0)
    last_error=models.CharField(max_length=200,blank=True)
    next_attempt_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    sent_at=models.DateTimeField(null=True,blank=True)

from .mobile_models import DeliveryProviderSettings,TenantDeliverySettings,CustomerDeliveryConsent,PushSubscription,PushDelivery,SMSDispatch  # noqa: F401,E402

from .birthday_models import BirthdaySettings, BirthdayDelivery  # noqa: F401,E402


class WhatsAppDeliveryLog(models.Model):
    """Cada mensagem enviada pelo WhatsApp da empresa: conferência do texto e recibos de entrega e leitura."""
    class Status(models.TextChoices):
        BLOCKED = "blocked", "Bloqueada antes do envio"
        SENT = "sent", "Enviada ao WhatsApp"
        SERVER = "server", "Recebida pelo WhatsApp"
        DELIVERED = "delivered", "Entregue no celular"
        READ = "read", "Lida"
        FAILED = "failed", "Falhou"
        CORRUPTED = "corrupted", "Texto diferente do enviado"

    RANK = {"blocked": 0, "sent": 1, "server": 2, "delivered": 3, "read": 4, "failed": 5, "corrupted": 5}

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="whatsapp_deliveries")
    provider_message_id = models.CharField(max_length=190, blank=True)
    destination = models.CharField(max_length=40)
    purpose = models.CharField(max_length=40, blank=True)
    preview = models.CharField(max_length=140, blank=True)
    text_encrypted = models.TextField(blank=True)
    text_sha256 = models.CharField(max_length=64)
    length = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SENT, db_index=True)
    error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    server_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    resent_as = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "provider_message_id"], name="comm_wa_delivery_msg_idx"),
                   models.Index(fields=["tenant", "status", "created_at"], name="comm_wa_delivery_status_idx")]
from .seasonal_models import SeasonalCampaign, SeasonalDelivery  # noqa: F401,E402
