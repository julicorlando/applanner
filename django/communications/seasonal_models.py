"""Mensagens de Fim de Ano (Natal e Ano Novo) enviadas pelo WhatsApp da empresa, no ritmo seguro."""
from django.conf import settings
from django.db import models

from core.models import TimeStampedModel


class SeasonalCampaign(TimeStampedModel):
    class Kind(models.TextChoices):
        CHRISTMAS = "natal", "Natal"
        NEW_YEAR = "ano_novo", "Ano Novo"

    class Status(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        SCHEDULED = "scheduled", "Enviando"
        PAUSED = "paused", "Pausada"
        DONE = "done", "Concluída"
        CANCELLED = "cancelled", "Cancelada"

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.CASCADE, related_name="seasonal_campaigns")
    kind = models.CharField("Ocasião", max_length=12, choices=Kind.choices)
    year = models.PositiveSmallIntegerField("Ano")
    messages = models.TextField(
        "Mensagens",
        help_text="Escreva de 2 a 5 versões da mensagem, separadas por uma linha com ---. "
                  "O sistema alterna as versões para os textos não saírem todos iguais.")
    opt_out_line = models.BooleanField("Incluir \"responda SAIR\" no final", default=True)
    send_date = models.DateField("Dia do envio")
    start_hour = models.PositiveSmallIntegerField("Começar às", default=9)
    end_hour = models.PositiveSmallIntegerField("Parar às", default=19)
    daily_limit = models.PositiveSmallIntegerField("Máximo por dia", default=80)
    min_gap_seconds = models.PositiveSmallIntegerField("Intervalo mínimo (segundos)", default=45)
    max_gap_seconds = models.PositiveSmallIntegerField("Intervalo máximo (segundos)", default=120)
    recent_months = models.PositiveSmallIntegerField(
        "Só quem foi atendido nos últimos (meses)", default=12,
        help_text="Quem conhece a empresa e tem atendimento recente quase não denuncia. 0 = todos com autorização.")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    pause_reason = models.CharField(max_length=300, blank=True)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "kind", "year"], name="unique_seasonal_campaign_per_year")]
        ordering = ["-year", "kind"]

    def __str__(self):
        return f"{self.get_kind_display()} {self.year} · {self.tenant}"

    def variations(self):
        return [part.strip() for part in self.messages.replace("\r\n", "\n").split("\n---") if part.strip(" -\n")]


class SeasonalDelivery(TimeStampedModel):
    campaign = models.ForeignKey(SeasonalCampaign, on_delete=models.CASCADE, related_name="deliveries")
    customer = models.ForeignKey("scheduling.Customer", on_delete=models.CASCADE, related_name="seasonal_deliveries")
    notification = models.OneToOneField("communications.Notification", null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="seasonal_delivery")
    variation = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["campaign", "customer"], name="unique_seasonal_delivery")]
