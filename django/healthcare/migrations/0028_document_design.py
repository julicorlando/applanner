import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import healthcare.document_models


class Migration(migrations.Migration):
    dependencies = [
        ("healthcare", "0027_note_void"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DocumentDesign",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("color", models.CharField(blank=True, max_length=7, verbose_name="Cor principal")),
                ("header_layout", models.CharField(choices=[("center", "Logo centralizada"), ("left", "Logo à esquerda com nome e contatos"), ("banner", "Banner (imagem) no cabeçalho"), ("name", "Só o nome da clínica")], default="center", max_length=12, verbose_name="Cabeçalho")),
                ("header_banner", models.ImageField(blank=True, upload_to=healthcare.document_models._design_upload, verbose_name="Banner do cabeçalho")),
                ("footer_layout", models.CharField(choices=[("contacts", "Contatos e endereço"), ("banner_contacts", "Banner + contatos e endereço"), ("banner", "Só o banner (imagem)")], default="contacts", max_length=16, verbose_name="Rodapé")),
                ("footer_banner", models.ImageField(blank=True, upload_to=healthcare.document_models._design_upload, verbose_name="Banner do rodapé")),
                ("footer_text", models.CharField(blank=True, max_length=160, verbose_name="Texto extra no rodapé")),
                ("font", models.CharField(choices=[("sans", "Moderna (sem serifa)"), ("serif", "Clássica (com serifa)")], default="sans", max_length=8, verbose_name="Letra")),
                ("watermark", models.BooleanField(default=True, verbose_name="Logo de fundo (marca d'água)")),
                ("color_bars", models.BooleanField(default=True, verbose_name="Faixas coloridas no topo e na base")),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("tenant", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="document_design", to="tenants.tenant")),
                ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
