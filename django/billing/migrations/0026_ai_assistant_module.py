from django.db import migrations

DEFAULTS = {
    "name": "Assistente IA",
    "description": "Análises de clientes e da agenda, legendas para Instagram e planejamento do mês. "
                   "A cota mensal de tokens é definida pelo Master.",
    "addon_monthly_price": "29.90", "addon_sellable": True, "active": True, "sort_order": 5,
}


def create_module(apps, schema_editor):
    Module = apps.get_model("billing", "Module")
    Module.objects.get_or_create(slug="ai-assistant", defaults=DEFAULTS)


class Migration(migrations.Migration):
    dependencies = [("billing", "0025_barber_plan_modules")]
    operations = [migrations.RunPython(create_module, migrations.RunPython.noop)]
