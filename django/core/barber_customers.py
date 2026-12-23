"""Busca e cadastro rápido de clientes na tela de agendamento (layout Barber & Salão).

Usa o mesmo escopo e as mesmas permissões do cadastro de clientes do portal:
a recepção da barbearia só vê e cadastra clientes da própria unidade.
"""
import json

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from accounts.permissions import require_any_capability
from scheduling.models import Customer

from .portal import MODULE_CAPABILITIES, _require_tenant, _role_resource_write, _tenant_queryset
from .unit_scope import selected_unit

LIMIT = 3000


def _row(customer, last_visit=None):
    return {"id": customer.pk, "name": customer.name, "phone": customer.phone or "",
            "last": last_visit.date().isoformat() if last_visit else ""}


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def customers(request):
    require_any_capability(request.user, MODULE_CAPABILITIES["agenda"])
    tenant = _require_tenant(request)
    if tenant is None:
        raise PermissionDenied
    scope = _tenant_queryset(Customer, tenant, request.user).filter(tenant=tenant)
    if request.method == "GET":
        rows = (scope.filter(active=True).annotate(last_visit=Max("appointments__starts_at"))
                .order_by("-last_visit", "name")[:LIMIT])
        return JsonResponse({"results": [_row(row, row.last_visit) for row in rows]})

    if not _role_resource_write(request.user, "agenda", "clientes"):
        raise PermissionDenied("Seu acesso não permite cadastrar clientes.")
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        data = {}
    name, phone = str(data.get("name") or "").strip(), str(data.get("phone") or "").strip()
    unit = selected_unit(request, tenant)
    with transaction.atomic():
        locked = type(tenant).objects.select_for_update().get(pk=tenant.pk)
        customer = Customer(tenant=locked, name=name, phone=phone, registered_by=request.user,
                            registered_unit=unit if getattr(unit, "tenant_id", None) == tenant.pk else None)
        if data.get("birth_date"):
            customer.birth_date = data["birth_date"]
        try:
            customer.full_clean()
        except ValidationError as error:
            from scheduling.customer_identity import identity_matches, whatsapp_number
            digits = whatsapp_number(phone) if phone else ""
            existing = identity_matches(tenant, digits)[0].filter(pk__in=scope.values("pk")).first() if digits else None
            if existing:
                return JsonResponse({"customer": _row(existing), "existing": True})
            messages = [message for values in getattr(error, "message_dict", {"": error.messages}).values() for message in values]
            return JsonResponse({"error": " ".join(messages) or "Confira o nome e o telefone."}, status=400)
        customer.save()
    return JsonResponse({"customer": _row(customer), "existing": False}, status=201)
