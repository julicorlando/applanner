import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("communications", "0016_birthdaysettings_birthdaydelivery"), ("tenants", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="WhatsAppDeliveryLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("provider_message_id", models.CharField(blank=True, max_length=190)),
                ("destination", models.CharField(max_length=40)),
                ("purpose", models.CharField(blank=True, max_length=40)),
                ("preview", models.CharField(blank=True, max_length=140)),
                ("text_encrypted", models.TextField(blank=True)),
                ("text_sha256", models.CharField(max_length=64)),
                ("length", models.PositiveIntegerField(default=0)),
                ("status", models.CharField(choices=[("blocked", "Bloqueada antes do envio"), ("sent", "Enviada ao WhatsApp"), ("server", "Recebida pelo WhatsApp"), ("delivered", "Entregue no celular"), ("read", "Lida"), ("failed", "Falhou"), ("corrupted", "Texto diferente do enviado")], db_index=True, default="sent", max_length=12)),
                ("error", models.CharField(blank=True, max_length=300)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("server_at", models.DateTimeField(blank=True, null=True)),
                ("delivered_at", models.DateTimeField(blank=True, null=True)),
                ("read_at", models.DateTimeField(blank=True, null=True)),
                ("resent_as", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="communications.whatsappdeliverylog")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="whatsapp_deliveries", to="tenants.tenant")),
            ],
            options={"ordering": ["-created_at"], "indexes": [models.Index(fields=["tenant", "provider_message_id"], name="comm_wa_delivery_msg_idx"), models.Index(fields=["tenant", "status", "created_at"], name="comm_wa_delivery_status_idx")]},
        ),
    ]
