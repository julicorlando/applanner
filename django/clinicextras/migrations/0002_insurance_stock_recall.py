import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("clinicextras", "0001_initial"),
        ("finance", "0020_expense_category"),
        ("scheduling", "0001_initial"),
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="InsurancePlan",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120, verbose_name="Nome do convênio")),
                ("ans_code", models.CharField(blank=True, max_length=20, verbose_name="Registro ANS (opcional)")),
                ("payment_days", models.PositiveSmallIntegerField(default=30, verbose_name="Prazo de pagamento (dias)")),
                ("contact", models.CharField(blank=True, max_length=200, verbose_name="Contato / portal")),
                ("active", models.BooleanField(default=True, verbose_name="Ativo")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="insurance_plans", to="tenants.tenant")),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="InsuranceProcedure",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(blank=True, max_length=20, verbose_name="Código (TUSS)")),
                ("name", models.CharField(max_length=160, verbose_name="Procedimento")),
                ("price", models.DecimalField(decimal_places=2, max_digits=10, verbose_name="Valor pago pelo convênio (R$)")),
                ("plan", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="procedures", to="clinicextras.insuranceplan")),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="InsuranceGuide",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.CharField(blank=True, max_length=40, verbose_name="Número da guia")),
                ("card_number", models.CharField(blank=True, max_length=40, verbose_name="Carteirinha do paciente")),
                ("issued_on", models.DateField(verbose_name="Data do atendimento")),
                ("status", models.CharField(choices=[("open", "Em preparação"), ("sent", "Enviada ao convênio"), ("paid", "Paga"), ("partial", "Paga com glosa"), ("denied", "Glosada")], db_index=True, default="open", max_length=10)),
                ("sent_on", models.DateField(blank=True, null=True)),
                ("paid_on", models.DateField(blank=True, null=True)),
                ("paid_amount", models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ("notes", models.CharField(blank=True, max_length=300, verbose_name="Observação")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("customer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="insurance_guides", to="scheduling.customer")),
                ("plan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="guides", to="clinicextras.insuranceplan")),
                ("professional", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="scheduling.professional")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="insurance_guides", to="tenants.tenant")),
            ],
            options={"ordering": ["-issued_on", "-pk"]},
        ),
        migrations.CreateModel(
            name="InsuranceGuideItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("procedure", models.CharField(max_length=180)),
                ("tooth", models.CharField(blank=True, max_length=20, verbose_name="Dente/região")),
                ("amount", models.DecimalField(decimal_places=2, max_digits=10)),
                ("glosa_amount", models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                ("glosa_reason", models.CharField(blank=True, max_length=200)),
                ("guide", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="items", to="clinicextras.insuranceguide")),
            ],
        ),
        migrations.CreateModel(
            name="ProcedureMaterial",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("procedure", models.CharField(max_length=120, verbose_name="Procedimento contém")),
                ("quantity", models.DecimalField(decimal_places=3, max_digits=10, verbose_name="Quantidade por procedimento")),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="procedure_rules", to="finance.product")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="procedure_materials", to="tenants.tenant")),
            ],
            options={"ordering": ["procedure"]},
        ),
        migrations.CreateModel(
            name="StockConsumption",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("evolution_id", models.PositiveBigIntegerField()),
                ("quantity", models.DecimalField(decimal_places=3, max_digits=10)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("product", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="finance.product")),
                ("rule", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="consumptions", to="clinicextras.procedurematerial")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="tenants.tenant")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("rule", "evolution_id"), name="cx_consumption_once")]},
        ),
        migrations.CreateModel(
            name="RecallDelivery",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("last_visit", models.DateField()),
                ("status", models.CharField(default="queued", max_length=12)),
                ("manual", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("customer", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="recall_deliveries", to="scheduling.customer")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="tenants.tenant")),
            ],
            options={"ordering": ["-created_at"], "constraints": [models.UniqueConstraint(fields=("tenant", "customer", "last_visit"), name="cx_recall_once")]},
        ),
    ]
