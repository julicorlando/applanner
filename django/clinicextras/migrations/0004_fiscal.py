import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("clinicextras", "0003_clinical"),
        ("scheduling", "0001_initial"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProfessionalCertificate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("pfx_encrypted", models.TextField()),
                ("password_encrypted", models.TextField()),
                ("subject", models.CharField(max_length=255)),
                ("issuer", models.CharField(max_length=255)),
                ("valid_until", models.DateTimeField()),
                ("active", models.BooleanField(default=True)),
                ("uploaded_at", models.DateTimeField(auto_now=True)),
                ("professional", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="icp_certificate", to="scheduling.professional")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="tenants.tenant")),
                ("uploaded_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="ClinicFiscalSettings",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("environment", models.CharField(choices=[("homologation", "Homologação — teste, sem validade fiscal"), ("production", "Produção")], default="homologation", max_length=16, verbose_name="Ambiente")),
                ("document", models.CharField(max_length=14, verbose_name="CNPJ da clínica")),
                ("legal_name", models.CharField(max_length=150, verbose_name="Razão social")),
                ("municipality_code", models.CharField(max_length=7, verbose_name="Código IBGE do município")),
                ("regime", models.PositiveSmallIntegerField(choices=[(1, "Não optante do Simples Nacional"), (2, "MEI"), (3, "Simples Nacional (ME/EPP)")], default=3, verbose_name="Regime tributário")),
                ("service_code", models.CharField(max_length=6, verbose_name="Código de tributação nacional (cTribNac)")),
                ("municipal_service_code", models.CharField(blank=True, max_length=3, verbose_name="Código municipal (opcional)")),
                ("service_description", models.CharField(default="Serviços odontológicos", max_length=600, verbose_name="Descrição padrão do serviço")),
                ("series", models.PositiveIntegerField(default=1, verbose_name="Série da DPS")),
                ("certificate_encrypted", models.TextField(blank=True)),
                ("certificate_password_encrypted", models.TextField(blank=True)),
                ("certificate_expires_at", models.DateTimeField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("tenant", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="clinic_fiscal", to="tenants.tenant")),
            ],
        ),
        migrations.CreateModel(
            name="ClinicInvoice",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("amount", models.DecimalField(decimal_places=2, max_digits=12)),
                ("description", models.CharField(max_length=600)),
                ("service_date", models.DateField()),
                ("environment", models.CharField(max_length=16)),
                ("status", models.CharField(choices=[("pending", "Aguardando emissão"), ("authorized", "Autorizada"), ("error", "Com erro")], db_index=True, default="pending", max_length=12)),
                ("dps_id", models.CharField(blank=True, max_length=60)),
                ("signed_dps_encrypted", models.TextField(blank=True)),
                ("issuer_document", models.CharField(blank=True, max_length=14)),
                ("access_key", models.CharField(blank=True, max_length=50)),
                ("number", models.CharField(blank=True, max_length=80)),
                ("xml_encrypted", models.BinaryField(blank=True, default=bytes)),
                ("pdf_encrypted", models.BinaryField(blank=True, default=bytes)),
                ("error", models.CharField(blank=True, max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("customer", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="clinic_invoices", to="scheduling.customer")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="clinic_invoices", to="tenants.tenant")),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]
