from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("healthcare", "0029_patient_files")]

    operations = [
        migrations.AddField(
            model_name="clinicalissueddocument",
            name="attendance_date",
            field=models.DateField(blank=True, null=True, verbose_name="Data do atendimento"),
        ),
    ]
