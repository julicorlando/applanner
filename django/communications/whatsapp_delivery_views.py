from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache

from core.audit import append_audit
from .models import WhatsAppDeliveryLog
from .tenant_whatsapp import _management, gateway
from .whatsapp_integrity import PENDING_AFTER, summary, unconfirmed

FILTERS = {"": "Todas", "problemas": "Com problema", "pendentes": "Sem confirmação", "entregues": "Entregues", "lidas": "Lidas"}


@login_required
@never_cache
def deliveries(request):
    tenant = _management(request)
    if tenant is None:
        return redirect("portal-home")
    if request.method == "POST" and request.POST.get("action") == "resend":
        row = get_object_or_404(WhatsAppDeliveryLog, pk=request.POST.get("log") or 0, tenant=tenant)
        if row.resent_as_id or row.status in {"delivered", "read", "blocked"}:
            messages.error(request, "Esta mensagem não precisa ou não pode ser reenviada.")
        else:
            from core.crypto import decrypt_text
            text = decrypt_text(row.text_encrypted) if row.text_encrypted else ""
            try:
                gateway(tenant, "POST", "send", {"to": row.destination, "text": text, "idempotencyKey": f"reenvio_{row.pk}"})
            except ValueError as exc:
                messages.error(request, f"Não foi possível reenviar: {exc}")
            else:
                new = WhatsAppDeliveryLog.objects.filter(tenant=tenant, purpose="reenvio").order_by("-pk").first()
                row.resent_as = new
                row.save(update_fields=["resent_as"])
                append_audit(tenant=tenant, user=request.user, request=request, action="whatsapp.delivery.resent",
                             entity_type="WhatsAppDeliveryLog", entity_id=row.pk)
                messages.success(request, "Mensagem reenviada. Acompanhe a entrega abaixo.")
        return redirect(request.get_full_path())
    view = request.GET.get("ver", "")
    rows = WhatsAppDeliveryLog.objects.filter(tenant=tenant)
    if view == "problemas":
        rows = rows.filter(status__in=["failed", "corrupted", "blocked"])
    elif view == "pendentes":
        rows = unconfirmed(rows)
    elif view == "entregues":
        rows = rows.filter(status__in=["delivered", "read"])
    elif view == "lidas":
        rows = rows.filter(status="read")
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    from django.utils import timezone
    limit = timezone.now() - PENDING_AFTER
    for row in page.object_list:
        row.waiting = row.status in {"sent", "server"} and row.created_at < limit
    return render(request, "communications/whatsapp_deliveries.html", {
        "page": page, "view": view, "filters": FILTERS, "stats": summary(tenant), "pending_hours": int(PENDING_AFTER.total_seconds() // 3600)})
