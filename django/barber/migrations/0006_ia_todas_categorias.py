from django.db import migrations, models


def keep_current_users(apps, schema_editor):
    """Nada se perde: toda barbearia/salão que já existia (e quem já usou a IA) continua com a IA liberada,
    como antes. O módulo pago vale para as novas empresas e as demais categorias. Registros já existentes
    não são alterados (get_or_create)."""
    AIRun = apps.get_model("barber", "AIRun")
    AIAllowance = apps.get_model("barber", "AIAllowance")
    Tenant = apps.get_model("tenants", "Tenant")
    ids = set(AIRun.objects.values_list("tenant_id", flat=True).distinct())
    for tenant_id, category in Tenant.objects.values_list("pk", "category"):
        text = (category or "").lower()
        if "barb" in text or "sal" in text:
            ids.add(tenant_id)
    for tenant_id in ids:
        AIAllowance.objects.get_or_create(tenant_id=tenant_id, defaults={
            "enabled": True, "note": "Liberada antes de a IA virar módulo pago"})


class Migration(migrations.Migration):
    dependencies = [("barber", "0005_assistente_ia"), ("tenants", "0013_businessgroup_groupcompany_grouproyalty_and_more")]

    operations = [
        migrations.AddField(
            model_name="aiallowance", name="monthly_tokens",
            field=models.PositiveIntegerField(blank=True, help_text="Vazio = padrão da plataforma.", null=True,
                                              verbose_name="Tokens por mês")),
        migrations.AlterField(
            model_name="aiallowance", name="monthly_limit",
            field=models.PositiveIntegerField(blank=True, help_text="Opcional. Vazio = sem limite de análises, só de tokens.",
                                              null=True, verbose_name="Análises por mês")),
        migrations.AlterField(
            model_name="airun", name="feature",
            field=models.CharField(choices=[("customer", "Ficha inteligente do cliente"), ("day", "Roteiro do dia"),
                                            ("week", "Diagnóstico do negócio"), ("caption", "Legenda para Instagram"),
                                            ("plan", "Planejamento do mês")], max_length=12)),
        migrations.RunPython(keep_current_users, migrations.RunPython.noop),
    ]
