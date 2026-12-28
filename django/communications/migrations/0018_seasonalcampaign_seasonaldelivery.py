# Mensagens de Fim de Ano: só cria tabelas novas (nenhum dado existente é alterado).
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("communications", "0017_whatsappdeliverylog"),
        ("scheduling", "0031_professional_is_manager"),
        ("tenants", "0013_businessgroup_groupcompany_grouproyalty_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SeasonalCampaign",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("kind", models.CharField(choices=[("natal", "Natal"), ("ano_novo", "Ano Novo")], max_length=12, verbose_name="Ocasião")),
                ("year", models.PositiveSmallIntegerField(verbose_name="Ano")),
                ("messages", models.TextField(help_text="Escreva de 2 a 5 versões da mensagem, separadas por uma linha com ---. O sistema alterna as versões para os textos não saírem todos iguais.", verbose_name="Mensagens")),
                ("opt_out_line", models.BooleanField(default=True, verbose_name='Incluir "responda SAIR" no final')),
                ("send_date", models.DateField(verbose_name="Dia do envio")),
                ("start_hour", models.PositiveSmallIntegerField(default=9, verbose_name="Começar às")),
                ("end_hour", models.PositiveSmallIntegerField(default=19, verbose_name="Parar às")),
                ("daily_limit", models.PositiveSmallIntegerField(default=80, verbose_name="Máximo por dia")),
                ("min_gap_seconds", models.PositiveSmallIntegerField(default=45, verbose_name="Intervalo mínimo (segundos)")),
                ("max_gap_seconds", models.PositiveSmallIntegerField(default=120, verbose_name="Intervalo máximo (segundos)")),
                ("recent_months", models.PositiveSmallIntegerField(default=12, help_text="Quem conhece a empresa e tem atendimento recente quase não denuncia. 0 = todos com autorização.", verbose_name="Só quem foi atendido nos últimos (meses)")),
                ("status", models.CharField(choices=[("draft", "Rascunho"), ("scheduled", "Enviando"), ("paused", "Pausada"), ("done", "Concluída"), ("cancelled", "Cancelada")], default="draft", max_length=12)),
                ("pause_reason", models.CharField(blank=True, max_length=300)),
                ("scheduled_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="seasonal_campaigns", to="tenants.tenant")),
            ],
            options={"ordering": ["-year", "kind"]},
        ),
        migrations.CreateModel(
            name="SeasonalDelivery",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("variation", models.PositiveSmallIntegerField(default=0)),
                ("campaign", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="deliveries", to="communications.seasonalcampaign")),
                ("customer", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="seasonal_deliveries", to="scheduling.customer")),
                ("notification", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="seasonal_delivery", to="communications.notification")),
            ],
        ),
        migrations.AddConstraint(
            model_name="seasonalcampaign",
            constraint=models.UniqueConstraint(fields=("tenant", "kind", "year"), name="unique_seasonal_campaign_per_year"),
        ),
        migrations.AddConstraint(
            model_name="seasonaldelivery",
            constraint=models.UniqueConstraint(fields=("campaign", "customer"), name="unique_seasonal_delivery"),
        ),
    ]
