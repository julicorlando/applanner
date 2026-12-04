import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("healthcare", "0028_document_design"),
        ("scheduling", "0001_initial"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PatientFile",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("xray", "Radiografia"), ("photo", "Foto clínica"), ("exam", "Exame / laudo"), ("document", "Documento")], default="photo", max_length=10, verbose_name="Tipo")),
                ("title", models.CharField(blank=True, max_length=120, verbose_name="Descrição")),
                ("taken_on", models.DateField(blank=True, null=True, verbose_name="Data do exame")),
                ("filename", models.CharField(max_length=140)),
                ("mime_type", models.CharField(max_length=40)),
                ("content_encrypted", models.BinaryField()),
                ("thumbnail_encrypted", models.BinaryField(blank=True, default=bytes)),
                ("size", models.PositiveIntegerField()),
                ("original_size", models.PositiveIntegerField()),
                ("width", models.PositiveIntegerField(default=0)),
                ("height", models.PositiveIntegerField(default=0)),
                ("sha256", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("removed_at", models.DateTimeField(blank=True, null=True)),
                ("removed_reason", models.CharField(blank=True, max_length=300)),
                ("customer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="clinical_files", to="scheduling.customer")),
                ("removed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="patient_files", to="tenants.tenant")),
                ("uploaded_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="patient_files_uploaded", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-taken_on", "-created_at", "-pk"], "indexes": [models.Index(fields=["tenant", "customer", "removed_at"], name="hc_patientfile_idx")]},
        ),
    ]
