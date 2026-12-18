from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models


class UserManager(BaseUserManager):
    use_in_migrations=True

    def create_user(self,email,password=None,**extra_fields):
        if not email:
            raise ValueError("O e-mail é obrigatório.")
        email=self.normalize_email(email).lower()
        user=self.model(email=email,**extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self,email,password=None,**extra_fields):
        extra_fields.setdefault("is_staff",True)
        extra_fields.setdefault("is_superuser",True)
        extra_fields.setdefault("is_active",True)
        return self.create_user(email,password,**extra_fields)


class User(AbstractUser):
    username=None
    tenant=models.ForeignKey("tenants.Tenant",null=True,blank=True,on_delete=models.CASCADE,related_name="users")
    reception_unit=models.ForeignKey(
        "tenants.Unit", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="reception_users", verbose_name="Unidade da recepção",
    )
    email=models.EmailField(unique=True)
    role=models.CharField(max_length=60,default="user",db_index=True)
    must_change_password=models.BooleanField(default=False)
    locale=models.CharField(max_length=10,default="pt-br")
    session_version=models.PositiveIntegerField(default=1)
    email_verified_at=models.DateTimeField(null=True,blank=True)
    password_changed_at=models.DateTimeField(null=True,blank=True)
    two_factor_secret_encrypted=models.TextField(blank=True)
    two_factor_enabled_at=models.DateTimeField(null=True,blank=True)
    two_factor_last_step=models.BigIntegerField(default=0)
    deleted_at=models.DateTimeField(null=True,blank=True,db_index=True)
    marketing_consent=models.BooleanField(default=False)
    marketing_consent_at=models.DateTimeField(null=True,blank=True)

    USERNAME_FIELD="email"
    REQUIRED_FIELDS=[]

    objects=UserManager()

    @property
    def two_factor_enabled(self):
        return bool(self.two_factor_secret_encrypted and self.two_factor_enabled_at)

    def __str__(self):
        return self.email


class RecoveryCode(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="recovery_codes")
    code_hash=models.CharField(max_length=64)
    created_at=models.DateTimeField(auto_now_add=True)
    used_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        indexes=[models.Index(fields=["user","used_at"])]


class TrustedDevice(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="trusted_devices")
    selector=models.CharField(max_length=64,unique=True)
    verifier_hash=models.CharField(max_length=64)
    label=models.CharField(max_length=180,blank=True)
    user_agent=models.CharField(max_length=500,blank=True)
    ip_address=models.GenericIPAddressField(null=True,blank=True)
    session_version=models.PositiveIntegerField()
    expires_at=models.DateTimeField(db_index=True)
    last_used_at=models.DateTimeField(null=True,blank=True)
    revoked_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[models.Index(fields=["user","expires_at"])]


class Capability(models.Model):
    slug=models.CharField(max_length=120,unique=True)
    name=models.CharField(max_length=150)

    def __str__(self):
        return self.name


class PlatformRole(models.Model):
    slug=models.CharField(max_length=60,unique=True)
    name=models.CharField(max_length=100)
    capabilities=models.ManyToManyField(Capability,through="RoleCapability",related_name="roles",blank=True)

    def __str__(self):
        return self.name


class RoleCapability(models.Model):
    role=models.ForeignKey(PlatformRole,on_delete=models.CASCADE,related_name="capability_links")
    capability=models.ForeignKey(Capability,on_delete=models.CASCADE,related_name="role_links")

    class Meta:
        constraints=[models.UniqueConstraint(fields=["role","capability"],name="uq_role_capability")]


class UserRole(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="role_links")
    role=models.ForeignKey(PlatformRole,on_delete=models.CASCADE,related_name="user_links")

    class Meta:
        constraints=[models.UniqueConstraint(fields=["user","role"],name="uq_user_platform_role")]


class LoginHistory(models.Model):
    user=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name="login_history")
    email=models.EmailField()
    successful=models.BooleanField()
    ip_address=models.GenericIPAddressField(null=True,blank=True)
    user_agent=models.CharField(max_length=500,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[
            models.Index(fields=["user","created_at"]),
            models.Index(fields=["email","created_at"]),
        ]


class LoginAudit(models.Model):
    tenant=models.ForeignKey("tenants.Tenant",null=True,blank=True,on_delete=models.SET_NULL,related_name="login_audit")
    user=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name="login_audit")
    email_attempted=models.EmailField()
    event_type=models.CharField(max_length=40)
    result=models.CharField(max_length=20)
    ip_address=models.GenericIPAddressField(null=True,blank=True)
    user_agent=models.CharField(max_length=500,blank=True)
    device_info=models.CharField(max_length=255,blank=True)
    failure_reason_code=models.CharField(max_length=60,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[
            models.Index(fields=["created_at","result"],name="accounts_login_audit_idx"),
            models.Index(fields=["email_attempted","created_at"],name="accounts_login_email_idx"),
        ]


class SecurityEvent(models.Model):
    class Severity(models.TextChoices):
        LOW="low","Baixa"
        MEDIUM="medium","Média"
        HIGH="high","Alta"
        CRITICAL="critical","Crítica"

    tenant=models.ForeignKey("tenants.Tenant",null=True,blank=True,on_delete=models.SET_NULL,related_name="security_events")
    user=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name="security_events")
    event_type=models.CharField(max_length=80,db_index=True)
    severity=models.CharField(max_length=12,choices=Severity.choices)
    ip_address=models.GenericIPAddressField(null=True,blank=True)
    user_agent=models.CharField(max_length=500,blank=True)
    metadata=models.JSONField(default=dict,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[models.Index(fields=["tenant","created_at"],name="accounts_security_tenant_idx")]


class UserBlock(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="blocks")
    tenant=models.ForeignKey("tenants.Tenant",null=True,blank=True,on_delete=models.SET_NULL,related_name="user_blocks")
    reason_code=models.CharField(max_length=40)
    reason_text=models.CharField(max_length=500,blank=True)
    blocked_by=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name="user_blocks_created")
    blocked_at=models.DateTimeField()
    expires_at=models.DateTimeField(null=True,blank=True)
    unblocked_by=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL,related_name="user_blocks_removed")
    unblocked_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        indexes=[models.Index(fields=["user","unblocked_at"],name="accounts_user_block_idx")]


class EmailVerificationToken(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="email_verification_tokens")
    token_hash=models.CharField(max_length=64,unique=True)
    expires_at=models.DateTimeField(db_index=True)
    used_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[models.Index(fields=["user","expires_at"])]


class PasswordResetToken(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="password_reset_tokens")
    token_hash=models.CharField(max_length=64,unique=True)
    expires_at=models.DateTimeField(db_index=True)
    used_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes=[models.Index(fields=["user","expires_at"])]


class PersonalAPIToken(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="api_tokens")
    name=models.CharField(max_length=100)
    prefix=models.CharField(max_length=16)
    secret_hash=models.CharField(max_length=64,unique=True)
    scopes=models.JSONField(default=list)
    tenant=models.ForeignKey("tenants.Tenant",null=True,blank=True,on_delete=models.CASCADE)
    session_version=models.PositiveIntegerField()
    created_at=models.DateTimeField(auto_now_add=True)
    expires_at=models.DateTimeField()
    last_used_at=models.DateTimeField(null=True,blank=True)
    revoked_at=models.DateTimeField(null=True,blank=True)

    class Meta:
        ordering=["-created_at"]
