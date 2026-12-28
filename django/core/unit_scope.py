from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from tenants.models import Unit
from .barber_reception import assigned_unit, is_barber_reception


OVERVIEW_ROLES = {"owner", "manager", "tenant-admin", "barber-manager", "arena-manager", "auto-manager"}


def _overview_key(tenant):
    return f"operation_unit_all_{tenant.pk}"


def can_view_all_units(user, tenant):
    """Managers of a company with more than one active unit may read every unit at once."""
    if not (tenant and user and user.is_authenticated) or is_barber_reception(user):
        return False
    if not (user.is_superuser or user.role in OVERVIEW_ROLES):
        return False
    return tenant.units.filter(active=True).count() > 1


def view_unit(request, tenant):
    """Unit for read-only screens. None means "Todas as unidades" (manager overview).

    Screens that write (cash, forms) keep using selected_unit, which always returns a real unit.
    """
    request.unit_overview_supported = True
    if can_view_all_units(request.user, tenant):
        raw = request.GET.get("unit") or None
        if raw == "all":
            request.session[_overview_key(tenant)] = True
            request.unit_overview = True
            return None
        if raw is None and request.session.get(_overview_key(tenant)):
            request.unit_overview = True
            return None
    return selected_unit(request, tenant)


def selected_unit(request,tenant):
    if is_barber_reception(request.user):
        unit = assigned_unit(request.user)
        if unit is None or unit.tenant_id != tenant.pk:
            raise PermissionDenied("Peça à gestão para vincular sua conta a uma unidade ativa.")
        raw = request.GET.get("unit")
        if raw and raw != str(unit.pk):
            raise PermissionDenied("A recepção acessa apenas sua unidade.")
        return unit
    key=f"operation_unit_{tenant.pk}"
    raw=request.GET.get("unit")
    if raw is not None:
        if not raw.isdigit():
            raw=None
        else:
            unit=get_object_or_404(Unit,tenant=tenant,active=True,pk=int(raw))
            request.session[key]=unit.pk
            request.session.pop(_overview_key(tenant),None)
            return unit
    stored=request.session.get(key)
    return (Unit.objects.filter(tenant=tenant,active=True,pk=stored).first()
            or tenant.units.filter(active=True).order_by("-is_primary","name").first())


def scope_queryset(qs,unit):
    if unit is None:
        return qs
    names={field.name for field in qs.model._meta.fields}
    if qs.model==Unit:
        return qs.filter(pk=unit.pk)
    if "unit" in names:
        if qs.model._meta.label_lower=="scheduling.service":
            from django.db.models import Q
            return qs.filter(Q(unit=unit)|Q(unit__isnull=True))
        return qs.filter(unit=unit)
    for relation in ("professional","court"):
        if relation in names:
            related=qs.model._meta.get_field(relation).related_model
            if any(field.name=="unit" for field in related._meta.fields):
                return qs.filter(**{f"{relation}__unit":unit})
    return qs


def operation_unit_context(request):
    tenant=getattr(request,"tenant",None)
    if (not tenant or not request.user.is_authenticated or not request.path.startswith("/app/")
            or getattr(request.resolver_match,"url_name",None)=="tenant-branding"):
        return {}
    if is_barber_reception(request.user):
        unit = assigned_unit(request.user)
        return {"operation_units": [unit] if unit else [], "operation_selected_unit": unit}
    return {"operation_units":tenant.units.filter(active=True).order_by("-is_primary","name"),
            "operation_selected_unit":selected_unit(request,tenant),
            "operation_overview_supported":bool(getattr(request,"unit_overview_supported",False)
                                                and can_view_all_units(request.user,tenant)),
            "operation_all_units":bool(getattr(request,"unit_overview",False))}
