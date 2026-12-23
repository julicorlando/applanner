import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def seed(apps, schema_editor):
    from contenthub.help_seed import ARTICLES
    Article = apps.get_model("contenthub", "HelpArticle")
    for data in ARTICLES:
        Article.objects.update_or_create(slug=data["slug"], defaults={k: v for k, v in data.items() if k != "slug"})


class Migration(migrations.Migration):
    dependencies = [
        ("contenthub", "0005_platformhomepage_favicon_platformhomepage_logo_dark_and_more"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="HelpArticle",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("slug", models.SlugField(max_length=120, unique=True)),
                ("title", models.CharField(max_length=160, verbose_name="Pergunta / título")),
                ("summary", models.CharField(max_length=260, verbose_name="Resumo")),
                ("keywords", models.TextField(blank=True, help_text="Separe por vírgula. Ex.: sangria, retirada, tirar dinheiro", verbose_name="Palavras-chave e sinônimos")),
                ("steps", models.TextField(help_text="Um passo por linha.", verbose_name="Passo a passo")),
                ("tip", models.CharField(blank=True, max_length=300, verbose_name="Dica")),
                ("url_name", models.CharField(blank=True, help_text="Rota sem parâmetros, ex.: clinic-cash-panel", max_length=80, verbose_name="Tela (nome da rota)")),
                ("url_label", models.CharField(blank=True, max_length=60, verbose_name="Texto do botão")),
                ("contexts", models.TextField(blank=True, help_text="Um início de endereço por linha, ex.: /app/clinica/financeiro/", verbose_name="Telas onde sugerir")),
                ("audience", models.CharField(choices=[("all", "Todas as empresas"), ("clinic", "Clínicas (saúde)"), ("dental", "Clínicas odontológicas")], default="all", max_length=12, verbose_name="Público")),
                ("managers_only", models.BooleanField(default=False, verbose_name="Somente gestor")),
                ("sort_order", models.PositiveSmallIntegerField(default=100, verbose_name="Ordem")),
                ("active", models.BooleanField(default=True, verbose_name="Ativo")),
                ("views", models.PositiveIntegerField(default=0, verbose_name="Visualizações")),
                ("helpful_yes", models.PositiveIntegerField(default=0, verbose_name="Resolveu")),
                ("helpful_no", models.PositiveIntegerField(default=0, verbose_name="Não resolveu")),
            ],
            options={"ordering": ["sort_order", "title"]},
        ),
        migrations.CreateModel(
            name="HelpQuestion",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("question", models.CharField(max_length=300, verbose_name="Pergunta")),
                ("path", models.CharField(blank=True, max_length=255, verbose_name="Tela")),
                ("source", models.CharField(choices=[("search", "Busca"), ("ai", "IA escolheu o tutorial"), ("none", "Sem resposta")], default="search", max_length=8, verbose_name="Origem")),
                ("helpful", models.BooleanField(blank=True, null=True, verbose_name="Resolveu")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("article", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="questions", to="contenthub.helparticle")),
                ("tenant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="help_questions", to="tenants.tenant")),
                ("user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="help_questions", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at"], "indexes": [models.Index(fields=["source", "created_at"], name="content_helpq_source_idx")]},
        ),
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
