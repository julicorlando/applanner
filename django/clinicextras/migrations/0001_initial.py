import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import clinicextras.models


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        ("tenants", "0001_initial"),
        ("scheduling", "0001_initial"),
        ("finance", "0020_expense_category"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Bill",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("description", models.CharField(max_length=160, verbose_name="Descrição")),
                ("category", models.CharField(default="general", max_length=20, verbose_name="Tipo de despesa")),
                ("amount", models.DecimalField(decimal_places=2, max_digits=12, verbose_name="Valor (R$)")),
                ("due_date", models.DateField(verbose_name="Vencimento")),
                ("recurrence", models.CharField(choices=[("none", "Não se repete"), ("monthly", "Todo mês"), ("yearly", "Todo ano")], default="none", max_length=10, verbose_name="Repetição")),
                ("notes", models.CharField(blank=True, max_length=300, verbose_name="Observação")),
                ("status", models.CharField(choices=[("open", "A pagar"), ("paid", "Paga"), ("cancelled", "Cancelada")], db_index=True, default="open", max_length=10)),
                ("paid_on", models.DateField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("expense", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="finance.clinicexpense")),
                ("previous", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="next_bill", to="clinicextras.bill")),
                ("professional", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="scheduling.professional")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="clinic_bills", to="tenants.tenant")),
            ],
            options={"ordering": ["due_date", "pk"], "indexes": [models.Index(fields=["tenant", "status", "due_date"], name="cx_bill_due_idx")]},
        ),
        migrations.CreateModel(
            name="RepassRule",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("dentist_percent", models.DecimalField(decimal_places=2, max_digits=5, verbose_name="Percentual do dentista (%)")),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("professional", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="repass_rules", to="scheduling.professional")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="repass_rules", to="tenants.tenant")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("tenant", "professional"), name="cx_repass_unique")]},
        ),
        migrations.CreateModel(
            name="PaymentLink",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("description", models.CharField(max_length=120, verbose_name="Descrição")),
                ("amount", models.DecimalField(decimal_places=2, max_digits=12, verbose_name="Valor (R$)")),
                ("token", models.CharField(default=clinicextras.models._token, max_length=40, unique=True)),
                ("txid", models.CharField(max_length=25)),
                ("status", models.CharField(choices=[("open", "Aguardando pagamento"), ("paid", "Pago"), ("cancelled", "Cancelado")], db_index=True, default="open", max_length=10)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("paid_at", models.DateTimeField(blank=True, null=True)),
                ("confirmed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("customer", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="payment_links", to="scheduling.customer")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="payment_links", to="tenants.tenant")),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]
