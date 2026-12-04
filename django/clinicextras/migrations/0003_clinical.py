import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("clinicextras", "0002_insurance_stock_recall"),
        ("healthcare", "0029_patient_files"),
        ("scheduling", "0001_initial"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ConsentTemplate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=120, verbose_name="Título")),
                ("text", models.TextField(verbose_name="Texto do termo")),
                ("active", models.BooleanField(default=True, verbose_name="Ativo")),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="consent_templates", to="tenants.tenant")),
            ],
            options={"ordering": ["title"]},
        ),
        migrations.CreateModel(
            name="SignedConsent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=120)),
                ("signer_name", models.CharField(max_length=160)),
                ("text_sha256", models.CharField(max_length=64)),
                ("ip_address", models.GenericIPAddressField(blank=True, null=True)),
                ("signed_at", models.DateTimeField(auto_now_add=True)),
                ("collected_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("customer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="signed_consents", to="scheduling.customer")),
                ("file", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="consent", to="healthcare.patientfile")),
                ("template", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="clinicextras.consenttemplate")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="tenants.tenant")),
            ],
            options={"ordering": ["-signed_at"]},
        ),
        migrations.CreateModel(
            name="PerioChart",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("exam_date", models.DateField()),
                ("data", models.JSONField(default=dict)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("customer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="perio_charts", to="scheduling.customer")),
                ("professional", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="scheduling.professional")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="tenants.tenant")),
            ],
            options={"ordering": ["-exam_date", "-pk"]},
        ),
        migrations.CreateModel(
            name="OrthoVisit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("visit_date", models.DateField(verbose_name="Data")),
                ("upper_arch", models.CharField(blank=True, max_length=80, verbose_name="Arco superior")),
                ("lower_arch", models.CharField(blank=True, max_length=80, verbose_name="Arco inferior")),
                ("elastics", models.CharField(blank=True, max_length=120, verbose_name="Elásticos")),
                ("brackets", models.CharField(blank=True, max_length=160, verbose_name="Braquetes / colagens")),
                ("next_step", models.CharField(blank=True, max_length=200, verbose_name="Próximo passo")),
                ("notes", models.TextField(blank=True, verbose_name="Observações")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("customer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ortho_visits", to="scheduling.customer")),
                ("professional", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="scheduling.professional")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="tenants.tenant")),
            ],
            options={"ordering": ["-visit_date", "-pk"]},
        ),
    ]
