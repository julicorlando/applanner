"""Ligar e desligar, num clique, as automações que falam com o cliente pelo WhatsApp da empresa:
o fluxo de chatbot e as mensagens de retorno (retorno automático da clínica e convites de retorno)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.audit import append_audit

from .models import ChatbotFlow, TenantWhatsAppConnection

MANAGERS = {"owner", "manager", "tenant-admin", "barber-manager", "arena-manager", "auto-manager"}


def can_toggle(user):
    return bool(user.is_superuser or getattr(user, "role", "") in MANAGERS)


def _connected(tenant):
    return TenantWhatsAppConnection.objects.filter(tenant=tenant, enabled=True).exists()


def _recall_available(tenant):
    try:
        from clinicextras import features
        return features.enabled(tenant, "recall")
    except Exception:
        return False


def _return_available(tenant, user):
    from accounts.permissions import has_capability
    return bool(user.is_superuser or has_capability(user, "engagement.manage"))


def switches(tenant, user):
    """Automações disponíveis para a empresa, com o estado atual de cada uma."""
    rows = []
    flow = ChatbotFlow.objects.filter(tenant=tenant).first()
    rows.append({
        "key": "chatbot", "label": "Fluxo de chatbot",
        "help": "Responde sozinho as mensagens que os clientes mandam, seguindo o fluxo montado.",
        "on": bool(flow and flow.enabled), "url": reverse("tenant-whatsapp-chatbot"),
    })
    if _recall_available(tenant):
        from clinicextras.recall import config
        rows.append({
            "key": "recall", "label": "Mensagens de retorno (pacientes)",
            "help": "Chama de volta quem está há meses sem consulta e sem horário marcado.",
            "on": config(tenant)["auto"], "url": reverse("extras-recall"),
        })
    if _return_available(tenant, user):
        from engagement.models import ReturnMessagingSettings
        row = ReturnMessagingSettings.objects.filter(tenant=tenant).first()
        rows.append({
            "key": "return", "label": "Convites de retorno (clientes)",
            "help": "Convida para voltar quem passou do tempo habitual entre uma visita e outra.",
            "on": bool(row and row.enabled), "url": reverse("engagement-intelligence"),
        })
    return rows


def set_state(tenant, key, on):
    """Liga/desliga sem mexer em nenhuma outra configuração (textos, fluxo, limites ficam como estão)."""
    from tenants.models import Tenant
    if key == "chatbot":
        flow, _ = ChatbotFlow.objects.get_or_create(tenant=tenant)
        if flow.enabled != on:
            flow.enabled = on
            # save(update_fields) também atualiza updated_at: mensagens antigas não são respondidas ao religar.
            flow.save(update_fields=["enabled", "updated_at"])
        return
    if key == "recall":
        with transaction.atomic():
            locked = Tenant.objects.select_for_update().get(pk=tenant.pk)
            from clinicextras.recall import config
            stored = {**config(locked), **((locked.metadata or {}).get("recall") or {}), "auto": on}
            locked.metadata = {**(locked.metadata or {}), "recall": stored}
            locked.save(update_fields=["metadata"])
        return
    if key == "return":
        from engagement.models import ReturnMessagingSettings
        row, _ = ReturnMessagingSettings.objects.get_or_create(tenant=tenant)
        if row.enabled != on:
            row.enabled = on
            row.save(update_fields=["enabled", "updated_at"])
        return
    raise PermissionDenied


@login_required
@require_POST
def toggle(request):
    from .tenant_whatsapp import _management
    tenant = _management(request)
    if tenant is None:
        raise PermissionDenied("Selecione uma empresa antes.")
    if not can_toggle(request.user):
        raise PermissionDenied("Somente a gestão da empresa liga ou desliga as automações.")
    key = request.POST.get("key")
    available = {row["key"]: row for row in switches(tenant, request.user)}
    if key not in available:
        raise PermissionDenied
    on = request.POST.get("state") == "on"
    target = request.POST.get("next") or reverse("tenant-whatsapp-settings")
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        target = reverse("tenant-whatsapp-settings")
    label = available[key]["label"]
    if on and not _connected(tenant):
        messages.error(request, f"Conecte o WhatsApp da empresa antes de ativar: {label}.")
        return redirect(target)
    before = available[key]["on"]
    set_state(tenant, key, on)
    append_audit(tenant=tenant, user=request.user, request=request, action=f"whatsapp.automation.{key}",
                 entity_type="WhatsAppAutomation", entity_id=None, before={"on": before}, after={"on": on})
    messages.success(request, f"{label}: {'ativado' if on else 'desativado'}.")
    return redirect(target)
