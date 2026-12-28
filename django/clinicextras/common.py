from django.core.exceptions import PermissionDenied

from . import features

STAFF = {"owner", "tenant-admin", "manager", "professional", "healthcare", "reception"}


def clinic_tenant(request, feature=None, permission=None, managers_only=False):
    """Usuário da clínica, recurso ligado e (para a recepção) a permissão correspondente."""
    user = request.user
    if not user.is_authenticated or not user.is_active or not user.tenant_id or user.role not in STAFF:
        raise PermissionDenied
    tenant = user.tenant
    from billing.entitlements import is_healthcare_tenant
    if not is_healthcare_tenant(tenant) or tenant.archived_at or tenant.deleted_at:
        raise PermissionDenied
    if managers_only and not features.is_manager(user):
        raise PermissionDenied("Somente o gestor acessa esta configuração.")
    if feature:
        features.require(tenant, feature)
    if permission:
        from finance.reception_permissions import require
        require(user, permission)
    return tenant
