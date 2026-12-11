from django.db import migrations


def seed(apps, schema_editor):
    from contenthub.help_seed import ARTICLES
    Article = apps.get_model("contenthub", "HelpArticle")
    for data in ARTICLES:
        if data["slug"] == "design-documentos":
            Article.objects.update_or_create(slug=data["slug"], defaults={k: v for k, v in data.items() if k != "slug"})


class Migration(migrations.Migration):
    dependencies = [("contenthub", "0006_help_center")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
