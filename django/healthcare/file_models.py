from django.conf import settings
from django.db import models


class PatientFile(models.Model):
    """Imagem ou exame anexado ao prontuário do paciente, já convertido e criptografado."""
    class Kind(models.TextChoices):
        XRAY="xray","Radiografia"
        PHOTO="photo","Foto clínica"
        EXAM="exam","Exame / laudo"
        DOCUMENT="document","Documento"

    tenant=models.ForeignKey("tenants.Tenant",on_delete=models.PROTECT,related_name="patient_files")
    customer=models.ForeignKey("scheduling.Customer",on_delete=models.PROTECT,related_name="clinical_files")
    kind=models.CharField("Tipo",max_length=10,choices=Kind.choices,default=Kind.PHOTO)
    title=models.CharField("Descrição",max_length=120,blank=True)
    taken_on=models.DateField("Data do exame",null=True,blank=True)
    filename=models.CharField(max_length=140)
    mime_type=models.CharField(max_length=40)
    content_encrypted=models.BinaryField()
    thumbnail_encrypted=models.BinaryField(default=bytes,blank=True)
    size=models.PositiveIntegerField()
    original_size=models.PositiveIntegerField()
    width=models.PositiveIntegerField(default=0)
    height=models.PositiveIntegerField(default=0)
    sha256=models.CharField(max_length=64)
    uploaded_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="patient_files_uploaded")
    created_at=models.DateTimeField(auto_now_add=True)
    removed_at=models.DateTimeField(null=True,blank=True)
    removed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name="+")
    removed_reason=models.CharField(max_length=300,blank=True)

    class Meta:
        ordering=["-taken_on","-created_at","-pk"]
        indexes=[models.Index(fields=["tenant","customer","removed_at"],name="hc_patientfile_idx")]

    @property
    def is_image(self):
        return self.mime_type.startswith("image/")
