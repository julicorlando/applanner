"""Integridade das mensagens do WhatsApp da empresa.

1. Antes de enviar: o texto é conferido (variável sem preencher, acento quebrado, texto vazio/longo demais).
2. No envio: o gateway devolve o SHA-256 do texto que recebeu; se não bater com o enviado, a mensagem é marcada.
3. Depois: os recibos do WhatsApp atualizam o andamento (recebida pelo WhatsApp → entregue no celular → lida, ou falhou).
"""
import hashlib
import re
from datetime import timedelta

from django.utils import timezone

PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]{1,30}\}|\{\{.*?\}\}|%\([a-z_]+\)s")
MOJIBAKE = re.compile(r"Ã[\u0080-¿]|Â[\u0080-¿]|â€|�")
LEAK = re.compile(r"(^|\s)(None|null|undefined|NaN)(\s|[.,!?]|$)")
PENDING_AFTER = timedelta(hours=2)


def digest(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def problems(text):
    found = []
    if not isinstance(text, str) or not text.strip():
        return ["texto vazio"]
    if len(text) > 4096:
        found.append("texto acima de 4096 caracteres")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        found.append("caracteres inválidos")
    match = PLACEHOLDER.search(text)
    if match:
        found.append(f"variável sem preencher {match.group(0)}")
    if MOJIBAKE.search(text):
        found.append("acentuação quebrada")
    match = LEAK.search(text)
    if match:
        found.append(f"valor vazio no texto ({match.group(2)})")
    return found


def purpose_of(payload):
    key = str((payload or {}).get("idempotencyKey") or "")
    return (key.split("_", 1)[0] if "_" in key else "")[:40] or "mensagem"


def _encrypt(text):
    from core.crypto import encrypt_text
    return encrypt_text(text or "")


def record_blocked(tenant, payload, reasons):
    from .models import WhatsAppDeliveryLog
    text = (payload or {}).get("text") or ""
    return WhatsAppDeliveryLog.objects.create(
        tenant=tenant, destination=str((payload or {}).get("to") or "")[:40], purpose=purpose_of(payload),
        preview=text[:140], text_encrypted=_encrypt(text), text_sha256=digest(text), length=len(text),
        status="blocked", error=("; ".join(reasons))[:300])


def record_sent(tenant, payload, result):
    from .models import WhatsAppDeliveryLog
    text = (payload or {}).get("text") or ""
    local = digest(text)
    remote = str((result or {}).get("sha256") or "")
    status, error = "sent", ""
    if remote and remote != local:
        status, error = "corrupted", "O texto que chegou ao WhatsApp é diferente do texto gerado pelo sistema."
    return WhatsAppDeliveryLog.objects.create(
        tenant=tenant, provider_message_id=str((result or {}).get("id") or "")[:190],
        destination=str((payload or {}).get("to") or "")[:40], purpose=purpose_of(payload), preview=text[:140],
        text_encrypted=_encrypt(text), text_sha256=local, length=len(text), status=status, error=error)


def record_failed(tenant, payload, message):
    from .models import WhatsAppDeliveryLog
    text = (payload or {}).get("text") or ""
    return WhatsAppDeliveryLog.objects.create(
        tenant=tenant, destination=str((payload or {}).get("to") or "")[:40], purpose=purpose_of(payload),
        preview=text[:140], text_encrypted=_encrypt(text), text_sha256=digest(text), length=len(text),
        status="failed", error=str(message)[:300])


def apply_receipt(tenant, message_id, status):
    """Avança o andamento; nunca volta atrás (lida não vira entregue)."""
    from .models import WhatsAppDeliveryLog
    now = timezone.now()
    for row in WhatsAppDeliveryLog.objects.filter(tenant=tenant, provider_message_id=message_id):
        if status == "failed":
            if row.status not in {"delivered", "read"}:
                row.status, row.error = "failed", "O WhatsApp informou falha na entrega."
            row.save(update_fields=["status", "error"])
            continue
        if row.status == "corrupted":
            continue
        field = {"server": "server_at", "delivered": "delivered_at", "read": "read_at"}[status]
        updates = []
        if not getattr(row, field):
            setattr(row, field, now)
            updates.append(field)
        if status in {"delivered", "read"} and not row.server_at:
            row.server_at = now
            updates.append("server_at")
        if status == "read" and not row.delivered_at:
            row.delivered_at = now
            updates.append("delivered_at")
        if WhatsAppDeliveryLog.RANK.get(status, 0) > WhatsAppDeliveryLog.RANK.get(row.status, 0):
            row.status = status
            updates.append("status")
        if updates:
            row.save(update_fields=list(dict.fromkeys(updates)))


def unconfirmed(qs, now=None):
    now = now or timezone.now()
    return qs.filter(status__in=["sent", "server"], created_at__lt=now - PENDING_AFTER)


def summary(tenant, days=7):
    from .models import WhatsAppDeliveryLog
    since = timezone.now() - timedelta(days=days)
    rows = WhatsAppDeliveryLog.objects.filter(tenant=tenant, created_at__gte=since)
    total = rows.exclude(status="blocked").count()
    delivered = rows.filter(status__in=["delivered", "read"]).count()
    return {
        "total": total, "delivered": delivered, "read": rows.filter(status="read").count(),
        "failed": rows.filter(status__in=["failed", "corrupted"]).count(), "blocked": rows.filter(status="blocked").count(),
        "unconfirmed": unconfirmed(rows).count(),
        "rate": round(100 * delivered / total) if total else None,
    }
