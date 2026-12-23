"""Orçamentos, portfólio e ficha de saúde dos estúdios de tatuagem."""
import json
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import TimeStampedModel
from scheduling.patient_fields import EncryptedPatientField

DEFAULT_CONSENT = (
    "Declaro que respondi à ficha de saúde com informações verdadeiras e completas.\n"
    "Estou ciente de que a tatuagem é permanente, que o resultado varia conforme a pele e a cicatrização, "
    "e que podem ocorrer dor, vermelhidão, inchaço, reação alérgica ou infecção.\n"
    "Aprovei o desenho, o tamanho e o local do corpo antes do início do procedimento.\n"
    "Comprometo-me a seguir as orientações de cuidados e a procurar atendimento de saúde e avisar o estúdio "
    "em caso de reação fora do esperado."
)
DEFAULT_AFTERCARE = (
    "Siga o tempo de uso do curativo indicado pelo seu tatuador.\n"
    "Lave com água corrente e sabonete neutro, com as mãos limpas, e seque sem esfregar.\n"
    "Use somente a pomada ou o hidratante que o estúdio orientou.\n"
    "Evite sol, piscina, mar e banheira até cicatrizar.\n"
    "Não coce e não retire as casquinhas.\n"
    "Procure atendimento de saúde se houver febre, pus, dor forte ou vermelhidão que aumenta."
)


def new_token():
    return secrets.token_urlsafe(24)


class StudioSettings(TimeStampedModel):
    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.CASCADE, related_name="tattoo_settings")
    quotes_enabled = models.BooleanField("Receber pedidos de orçamento pela página", default=True)
    consent_text = models.TextField("Termo de consentimento", default=DEFAULT_CONSENT, max_length=8000)
    aftercare_text = models.TextField("Cuidados depois da sessão", default=DEFAULT_AFTERCARE, max_length=8000)

    @classmethod
    def for_tenant(cls, tenant):
        return cls.objects.get_or_create(tenant=tenant)[0]


class Style(models.TextChoices):
    FINE_LINE = "fine_line", "Fine line"
    BLACKWORK = "blackwork", "Blackwork"
    OLD_SCHOOL = "old_school", "Old school"
    REALISM = "realism", "Realismo"
    LETTERING = "lettering", "Lettering"
    GEOMETRIC = "geometric", "Geométrico"
    ORIENTAL = "oriental", "Oriental"
    WATERCOLOR = "watercolor", "Aquarela"
    OTHER = "other", "Outro / não sei"


class TattooQuote(TimeStampedModel):
    class Status(models.TextChoices):
        NEW = "new", "Novo"
        ANSWERED = "answered", "Respondido"
        ACCEPTED = "accepted", "Aceito"
        SCHEDULED = "scheduled", "Agendado"
        DECLINED = "declined", "Não fechado"

    class Size(models.TextChoices):
        XS = "xs", "Até 5 cm"
        S = "s", "5 a 10 cm"
        M = "m", "10 a 20 cm"
        L = "l", "Mais de 20 cm"
        XL = "xl", "Fechamento"

    class Color(models.TextChoices):
        BLACK = "black", "Preto e cinza"
        COLOR = "color", "Colorida"
        UNSURE = "unsure", "Ainda não sei"

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="tattoo_quotes")
    unit = models.ForeignKey("tenants.Unit", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    customer = models.ForeignKey("scheduling.Customer", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="tattoo_quotes")
    professional = models.ForeignKey("scheduling.Professional", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="tattoo_quotes", verbose_name="Tatuador")
    token = models.CharField(max_length=48, unique=True, default=new_token, editable=False)
    name = models.CharField("Nome", max_length=150)
    phone = models.CharField("WhatsApp com DDD", max_length=32)
    email = models.EmailField("E-mail", blank=True)
    idea = models.TextField("Sua ideia", max_length=2000)
    body_area = models.CharField("Local do corpo", max_length=80)
    size = models.CharField("Tamanho aproximado", max_length=4, choices=Size.choices)
    style = models.CharField("Estilo", max_length=16, choices=Style.choices, default=Style.OTHER)
    color = models.CharField("Cor", max_length=8, choices=Color.choices, default=Color.UNSURE)
    is_coverup = models.BooleanField("É cobertura de outra tatuagem", default=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW)

    price = models.DecimalField("Valor total", max_digits=10, decimal_places=2, null=True, blank=True)
    sessions = models.PositiveSmallIntegerField("Sessões previstas", null=True, blank=True)
    session_minutes = models.PositiveSmallIntegerField("Duração de cada sessão (minutos)", null=True, blank=True)
    deposit = models.DecimalField("Sinal para reservar", max_digits=10, decimal_places=2, null=True, blank=True)
    deposit_received_at = models.DateTimeField(null=True, blank=True)
    reply = models.TextField("Mensagem para o cliente", max_length=2000, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    appointments = models.ManyToManyField("scheduling.Appointment", blank=True, related_name="tattoo_quotes")

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["tenant", "status", "-created_at"], name="tattoo_quote_inbox_idx")]

    def __str__(self):
        return f"{self.name} · {self.body_area}"


class QuoteReference(models.Model):
    quote = models.ForeignKey(TattooQuote, on_delete=models.CASCADE, related_name="references")
    # /media/private/ nunca é servido diretamente: a imagem só sai pelas telas autorizadas.
    image = models.ImageField(upload_to="private/tattoo/references/")

    class Meta:
        ordering = ["pk"]


class PortfolioItem(TimeStampedModel):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="tattoo_portfolio")
    professional = models.ForeignKey("scheduling.Professional", null=True, blank=True, on_delete=models.CASCADE,
                                     related_name="tattoo_portfolio", verbose_name="Tatuador")
    image = models.ImageField("Foto", upload_to="tattoo/portfolio/")
    title = models.CharField("Título", max_length=120)
    style = models.CharField("Estilo", max_length=16, choices=Style.choices, default=Style.OTHER)
    active = models.BooleanField("Mostrar na página", default=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.title


class HealthForm(TimeStampedModel):
    """Ficha de saúde e termo, respondidos pelo cliente em um link individual.

    As respostas ficam criptografadas; o texto do termo é guardado como estava na assinatura.
    """

    LINK_DAYS = 30
    QUESTIONS = (
        ("allergy", "Tem alergia a tinta, látex, pomada, anestésico ou outro produto?"),
        ("medication", "Usa algum remédio contínuo ou que altera a coagulação do sangue?"),
        ("bleeding", "Tem problema de coagulação ou sangra com facilidade?"),
        ("diabetes", "Tem diabetes?"),
        ("heart", "Tem problema no coração, pressão alta ou epilepsia?"),
        ("skin", "Tem queloide, psoríase, dermatite ou ferida no local da tatuagem?"),
        ("pregnancy", "Está grávida ou amamentando?"),
        ("recent", "Bebeu álcool ou usou outra substância nas últimas 24 horas?"),
        ("other", "Existe outra condição de saúde que o tatuador precisa saber?"),
    )

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="tattoo_health_forms")
    customer = models.ForeignKey("scheduling.Customer", on_delete=models.CASCADE, related_name="tattoo_health_forms")
    professional = models.ForeignKey("scheduling.Professional", null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    quote = models.ForeignKey(TattooQuote, null=True, blank=True, on_delete=models.SET_NULL, related_name="health_forms")
    token = models.CharField(max_length=48, unique=True, default=new_token, editable=False)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    expires_at = models.DateTimeField()
    answers_encrypted = EncryptedPatientField(blank=True, default="")
    consent_text = models.TextField(blank=True)
    signer_name = models.CharField(max_length=150, blank=True)
    signed_at = models.DateTimeField(null=True, blank=True)
    signed_ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timedelta(days=self.LINK_DAYS)
        super().save(*args, **kwargs)

    @property
    def expired(self):
        return not self.signed_at and self.expires_at <= timezone.now()

    @property
    def answers(self):
        return json.loads(self.answers_encrypted) if self.answers_encrypted else {}

    @answers.setter
    def answers(self, value):
        self.answers_encrypted = json.dumps(value, ensure_ascii=False)
