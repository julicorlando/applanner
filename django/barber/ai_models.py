"""Assistente IA (todas as categorias): provedores (Master), liberação e cota de tokens por empresa, histórico."""
from django.conf import settings
from django.db import models

from core.models import TimeStampedModel


class AIProvider(TimeStampedModel):
    class Kind(models.TextChoices):
        OLLAMA = "ollama", "Ollama (servidor próprio, gratuito)"
        GEMINI = "gemini", "Google Gemini"
        OPENAI = "openai", "OpenAI ou compatível (Groq, OpenRouter…)"

    tenant = models.ForeignKey("tenants.Tenant", null=True, blank=True, on_delete=models.CASCADE,
                               related_name="ai_providers", help_text="Vazio = provedor geral da plataforma.")
    kind = models.CharField("Provedor", max_length=12, choices=Kind.choices, default=Kind.OLLAMA)
    base_url = models.CharField("URL base", max_length=255, blank=True,
                                help_text="Ollama: http://ollama:11434. OpenAI compatível: https://api.groq.com/openai")
    model = models.CharField("Modelo", max_length=120, default="qwen2.5:3b")
    api_key_encrypted = models.TextField(blank=True, editable=False)
    active = models.BooleanField("Ativo", default=True)
    priority = models.PositiveSmallIntegerField("Ordem", default=10)

    class Meta:
        ordering = ["priority", "pk"]

    def __str__(self):
        return f"{self.get_kind_display()} · {self.model}"

    def set_key(self, value):
        from core.crypto import encrypt_text
        self.api_key_encrypted = encrypt_text(value) if value else ""

    @property
    def api_key(self):
        from core.crypto import decrypt_text
        return decrypt_text(self.api_key_encrypted) if self.api_key_encrypted else ""


class AIAllowance(TimeStampedModel):
    """Decisão do Master para uma empresa. Sem registro, vale o módulo pago "ai-assistant"."""
    tenant = models.OneToOneField("tenants.Tenant", on_delete=models.CASCADE, related_name="ai_allowance")
    enabled = models.BooleanField("IA liberada", default=True)
    monthly_tokens = models.PositiveIntegerField("Tokens por mês", null=True, blank=True,
                                                 help_text="Vazio = padrão da plataforma.")
    monthly_limit = models.PositiveIntegerField("Análises por mês", null=True, blank=True,
                                                help_text="Opcional. Vazio = sem limite de análises, só de tokens.")
    note = models.CharField("Observação", max_length=200, blank=True)


class AIRun(models.Model):
    class Feature(models.TextChoices):
        CUSTOMER = "customer", "Ficha inteligente do cliente"
        DAY = "day", "Roteiro do dia"
        WEEK = "week", "Diagnóstico do negócio"
        CAPTION = "caption", "Legenda para Instagram"
        PLAN = "plan", "Planejamento do mês"
        MASTER_PLATFORM = "m-platform", "Resumo da plataforma"
        MASTER_COMPANY = "m-company", "Análise de empresa"
        MASTER_PROMO = "m-promo", "Divulgação do ApPlanner"

    class Status(models.TextChoices):
        QUEUED = "queued", "Na fila"
        RUNNING = "running", "Analisando"
        DONE = "done", "Pronto"
        FAILED = "failed", "Falhou"

    # Vazio = análise feita pelo próprio Master; não entra na cota de nenhuma empresa.
    tenant = models.ForeignKey("tenants.Tenant", null=True, blank=True, on_delete=models.CASCADE, related_name="ai_runs")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    feature = models.CharField(max_length=12, choices=Feature.choices)
    subject = models.CharField(max_length=60, blank=True, help_text="Cliente, profissional ou data analisados.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    facts = models.TextField(blank=True)
    output = models.TextField(blank=True)
    provider = models.CharField(max_length=20, blank=True)
    model = models.CharField(max_length=120, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "feature", "subject", "created_at"])]
