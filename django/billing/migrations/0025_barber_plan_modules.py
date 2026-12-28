from django.db import migrations


def include_barber_modules(apps, schema_editor):
    plan_model = apps.get_model("billing", "Plan")
    module_model = apps.get_model("billing", "Module")
    link_model = apps.get_model("billing", "PlanModule")
    db = schema_editor.connection.alias
    plan = plan_model.objects.using(db).filter(slug="segment-barbearia-salao").first()
    if plan is None:
        return
    slugs = ("finance", "products", "stock", "packages", "loyalty", "waitlist",
             "behavior", "whatsapp")
    for module_id in module_model.objects.using(db).filter(slug__in=slugs).values_list("pk", flat=True):
        link_model.objects.using(db).update_or_create(
            plan_id=plan.pk, module_id=module_id, defaults={"enabled": True},
        )


class Migration(migrations.Migration):
    dependencies = [("billing", "0024_alter_modulerequest_quantity")]
    operations = [migrations.RunPython(include_barber_modules, migrations.RunPython.noop)]
