from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0019_unified_clinic_cash")]

    operations = [
        migrations.AddField(
            model_name="clinicexpense", name="category",
            field=models.CharField(choices=[("general", "Despesa geral"), ("prosthetist", "Pagamento do protético"),
                                            ("supplies", "Material odontológico"), ("other", "Outra despesa")],
                                   db_default="general", default="general", max_length=20)),
    ]
