import base64, hashlib, json, re
from urllib.parse import urlsplit
from datetime import timedelta
from zoneinfo import ZoneInfo
import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from celery import shared_task
from core.crypto import decrypt_json, encrypt_text, decrypt_text
from .models import Notification
from .mobile_models import (
    DeliveryProviderSettings,
    TenantDeliverySettings,
    CustomerDeliveryConsent,
    PushSubscription,
    PushDelivery,
    SMSDispatch,
)
from .phone import whatsapp_number


TRUSTED_PUSH_HOSTS = {
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "web.push.apple.com",
}


def validate_subscription(data):
    try:
        endpoint = data["endpoint"]
        url = urlsplit(endpoint)
        if (
            len(endpoint) > 4096
            or url.scheme != "https"
            or url.username
            or url.password
            or url.fragment
            or url.port not in (None, 443)
            or not (
                url.hostname in TRUSTED_PUSH_HOSTS
                or (url.hostname or "").endswith(".notify.windows.com")
            )
        ):
            raise ValueError
        keys = data["keys"]
        for key, size in [("auth", 16), ("p256dh", 65)]:
            raw = str(keys[key])
            if not re.fullmatch(r"[A-Za-z0-9_-]{10,200}={0,2}", raw):
                raise ValueError
            decoded = base64.urlsafe_b64decode(raw + "=" * ((4 - len(raw) % 4) % 4))
            if len(decoded) != size:
                raise ValueError
        if (
            base64.urlsafe_b64decode(
                str(keys["p256dh"]) + "=" * ((4 - len(str(keys["p256dh"])) % 4) % 4)
            )[0]
            != 4
        ):
            raise ValueError
        from cryptography.hazmat.primitives.asymmetric import ec

        ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(),
            base64.urlsafe_b64decode(
                str(keys["p256dh"]) + "=" * ((4 - len(str(keys["p256dh"])) % 4) % 4)
            ),
        )
        return {
            "endpoint": endpoint,
            "keys": {"auth": keys["auth"], "p256dh": keys["p256dh"]},
        }
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValidationError(
            "Inscrição de notificações inválida ou provedor não permitido."
        ) from None


def phone_digest(customer):
    return salted_hmac(
        "customer-sms-consent",
        f"{customer.tenant_id}:{customer.pk}:{whatsapp_number(customer.phone)}",
        algorithm="sha256",
    ).hexdigest()


def initialize_vapid(config):
    if config.vapid_private_encrypted:
        return
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization

    key = ec.generate_private_key(ec.SECP256R1())
    config.vapid_private_encrypted = encrypt_text(
        base64.urlsafe_b64encode(
            key.private_bytes(
                serialization.Encoding.DER,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        .decode()
        .rstrip("=")
    )
    config.vapid_public_key = (
        base64.urlsafe_b64encode(
            key.public_key().public_bytes(
                serialization.Encoding.X962,
                serialization.PublicFormat.UncompressedPoint,
            )
        )
        .decode()
        .rstrip("=")
    )


def queue_push(subscription, key, payload):
    digest = hashlib.sha256(key.encode()).hexdigest()
    row, created = PushDelivery.objects.get_or_create(
        subscription=subscription, key=digest, defaults={"payload": payload}
    )
    if created:
        def dispatch():
            try:
                send_push.apply_async(args=(row.pk,), retry=False, ignore_result=True)
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning(
                    "Fila Push indisponível; entrega preservada para reconciliação (%s).", type(exc).__name__)
        transaction.on_commit(dispatch)
    return row


class NoRedirectSession(requests.Session):
    def post(self, url, *args, **kwargs):
        parsed = urlsplit(url)
        if not (
            parsed.hostname in TRUSTED_PUSH_HOSTS
            or (parsed.hostname or "").endswith(".notify.windows.com")
        ):
            raise ValidationError("Destino Push não permitido.")
        kwargs["allow_redirects"] = False
        return super().post(url, *args, **kwargs)


@shared_task
def send_push(pk):
    with transaction.atomic():
        row = (
            PushDelivery.objects.select_for_update()
            .select_related("subscription")
            .filter(pk=pk)
            .first()
        )
        if not row or row.status != "queued":
            return
        config = DeliveryProviderSettings.objects.filter(
            pk=1, push_enabled=True
        ).first()
        if (
            not config
            or not config.vapid_private_encrypted
            or not row.subscription.active
            or not subscription_is_current(row.subscription)
            or row.created_at < timezone.now() - timedelta(days=1)
        ):
            row.status = "expired"
            row.save(update_fields=["status", "updated_at"])
            return
        row.attempts += 1
        try:
            from pywebpush import webpush

            info = validate_subscription(
                decrypt_json(row.subscription.payload_encrypted)
            )
            response = webpush(
                subscription_info=info,
                data=json.dumps(row.payload),
                vapid_private_key=decrypt_text(config.vapid_private_encrypted),
                vapid_claims={"sub": "mailto:" + config.contact_email},
                ttl=3600,
                timeout=10,
                requests_session=NoRedirectSession(),
            )
            if not 200 <= response.status_code < 300:
                raise ValueError
        except Exception as exc:
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if code in (404, 410):
                row.subscription.active = False
                row.subscription.save(update_fields=["active", "updated_at"])
                row.status = "expired"
            elif row.attempts >= 3:
                row.status = "failed"
            # Queue sweep retries eligible failures, without surfacing endpoint or payload in logs.
        else:
            row.status = "sent"
            row.sent_at = timezone.now()
        row.save(update_fields=["status", "attempts", "sent_at", "updated_at"])


@shared_task
def process_push_queue():
    ids = list(
        PushDelivery.objects.filter(status="queued", attempts__lt=3)
        .order_by("created_at")
        .values_list("pk", flat=True)[:100]
    )
    for pk in ids:
        send_push.delay(pk)
    return len(ids)


def customer_sms_allowed(customer):
    config = DeliveryProviderSettings.objects.filter(pk=1, sms_enabled=True).first()
    local = TenantDeliverySettings.objects.filter(
        tenant=customer.tenant, sms_enabled=True, sms_monthly_limit__gt=0
    ).first()
    consent = CustomerDeliveryConsent.objects.filter(
        tenant=customer.tenant,
        customer=customer,
        sms_consent_at__isnull=False,
        phone_digest=phone_digest(customer),
    ).first()
    return config and local and consent


@transaction.atomic
def queue_sms(appointment, event):
    customer = appointment.customer
    if not customer_sms_allowed(customer):
        return None
    local = TenantDeliverySettings.objects.select_for_update().get(
        tenant=appointment.tenant
    )
    day = timezone.now().astimezone(
        ZoneInfo(appointment.tenant.timezone or "America/Recife")
    )
    first = day.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if (
        SMSDispatch.objects.filter(
            tenant=appointment.tenant, created_at__gte=first
        ).count()
        >= local.sms_monthly_limit
    ):
        return None
    key = hashlib.sha256(
        f"{appointment.pk}:{event}:{appointment.starts_at.isoformat()}".encode()
    ).hexdigest()
    dispatch, created = SMSDispatch.objects.get_or_create(
        tenant=appointment.tenant, key=key
    )
    if not created:
        return None
    url = (
        settings.PUBLIC_BASE_URL.rstrip("/")
        + f"/p/{appointment.tenant.public_slug or appointment.tenant.slug}/cliente/"
    )
    notice = Notification.objects.create(
        tenant=appointment.tenant,
        customer=customer,
        channel="sms",
        template_key="booking_sms",
        destination="+" + whatsapp_number(customer.phone),
        payload={
            "text": f"ApPlanner: sua reserva foi atualizada. Consulte seus horarios: {url}",
            "appointment_id": appointment.pk,
        },
    )
    dispatch.notification = notice
    dispatch.save(update_fields=["notification", "updated_at"])
    from .tasks import send_notification

    transaction.on_commit(lambda: send_notification.delay(notice.pk))
    return notice


def send_sms(notification):
    dispatch = (
        SMSDispatch.objects.select_for_update()
        .filter(notification=notification)
        .first()
    )
    if (
        not dispatch
        or not notification.customer_id
        or not customer_sms_allowed(notification.customer)
    ):
        notification.status = "skipped"
        return ""
    if dispatch.state != "queued":
        notification.status = "failed"
        return ""
    config = DeliveryProviderSettings.objects.get(pk=1)
    if (
        not re.fullmatch(r"AC[a-fA-F0-9]{32}", config.twilio_account_sid)
        or not re.fullmatch(r"\+[1-9]\d{9,14}", config.sms_from)
        or not re.fullmatch(r"\+[1-9]\d{9,14}", notification.destination)
    ):
        notification.status = "failed"
        dispatch.state = "failed"
        dispatch.save(update_fields=["state", "updated_at"])
        return ""
    # An uncertain SMS response is never automatically submitted again (avoids duplicated charges).
    dispatch.state = "sending"
    dispatch.save(update_fields=["state", "updated_at"])
    try:
        response = requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{config.twilio_account_sid}/Messages.json",
            auth=(
                config.twilio_account_sid,
                decrypt_text(config.twilio_token_encrypted),
            ),
            data={
                "To": notification.destination,
                "From": config.sms_from,
                "Body": str(notification.payload.get("text", ""))[:1000],
            },
            timeout=15,
            allow_redirects=False,
        )
        if not 200 <= response.status_code < 300:
            raise ValueError
        sid = response.json().get("sid", "")
        if not re.fullmatch(r"SM[a-fA-F0-9]{32}", sid):
            raise ValueError
    except Exception:
        dispatch.state = "unknown"
        notification.status = "failed"
        notification.error_message = "Resposta do SMS indeterminada. Confira o provedor antes de qualquer reenvio."
        dispatch.save(update_fields=["state", "updated_at"])
        return ""
    dispatch.state = "accepted"
    dispatch.save(update_fields=["state", "updated_at"])
    return sid


def subscription_is_current(subscription):
    if subscription.tenant_id and (subscription.tenant.deleted_at or subscription.tenant.archived_at or
                                    subscription.tenant.status not in {"trial", "active"}):
        return False
    if subscription.user_id:
        user = subscription.user
        return bool(user.is_active and not user.deleted_at and (
            (user.is_superuser and subscription.tenant_id is None) or
            (user.tenant_id is not None and user.tenant_id == subscription.tenant_id)))
    return bool(subscription.customer_id and subscription.customer.active and
                subscription.customer.tenant_id == subscription.tenant_id)


def booking_staff(tenant):
    from accounts.models import User
    from accounts.permissions import has_capability
    roles = {"owner", "manager", "tenant-admin", "barber-manager", "auto-manager", "arena-manager", "reception"}
    return [user.pk for user in User.objects.filter(tenant=tenant, is_active=True,
            deleted_at__isnull=True, role__in=roles)
            if has_capability(user, "agenda.manage") or has_capability(user, "arena.manage")]


@transaction.atomic
def appointment_event(appointment, created=False):
    event = f"appointment:{appointment.pk}:{appointment.status}:{appointment.professional_id}:{appointment.starts_at.isoformat()}"
    key = hashlib.sha256(event.encode()).hexdigest()
    from django.db.models import Q
    staff_ids = booking_staff(appointment.tenant)
    professional = appointment.professional
    if professional and professional.user_id and professional.user.tenant_id == appointment.tenant_id:
        staff_ids.append(professional.user_id)
    match = Q(customer=appointment.customer) | Q(user_id__in=staff_ids)
    for sub in PushSubscription.objects.filter(active=True, tenant=appointment.tenant).filter(match):
        if not subscription_is_current(sub):
            continue
        if sub.user_id:
            local_day = appointment.starts_at.astimezone(ZoneInfo(appointment.tenant.timezone or "America/Recife")).date().isoformat()
            url = "/app/calendario/?mode=day&date=" + local_day + (
                f"&unit={appointment.unit_id}" if appointment.unit_id else "")
            title = "Novo agendamento" if created else "Agendamento cancelado" if appointment.status == "cancelled" else "Agenda atualizada"
        else:
            url = f"/p/{appointment.tenant.public_slug or appointment.tenant.slug}/cliente/"
            title = "ApPlanner · seu agendamento"
        queue_push(sub, key, {
            "title": title, "body": "Sua agenda foi atualizada. Abra o aplicativo para conferir.",
            "url": url, "tag": key,
        })
    if appointment.status in {"confirmed", "cancelled"}:
        queue_sms(appointment, appointment.status)
    # Recovery holds (barbearia) are temporary until the customer accepts; they are not bookings yet.
    recovery_hold = appointment.notes.startswith("Reserva temporária de recuperação")
    if created and appointment.source in ONLINE_SOURCES and appointment.status in {"pending", "confirmed"} and not recovery_hold:
        notify_staff_new_booking(appointment, staff_ids)


ONLINE_SOURCES = {"public": "pelo site", "professional_link": "pelo link do profissional",
                  "whatsapp": "pelo WhatsApp", "campaign": "por campanha", "api": "pela integração"}


def notify_staff_new_booking(appointment, staff_ids):
    """Bell notice for online bookings. The device push above already alerts the phone."""
    from .models import UserNotification
    tz = ZoneInfo(appointment.tenant.timezone or "America/Recife")
    start = appointment.starts_at.astimezone(tz)
    origin = ONLINE_SOURCES.get(appointment.source, "online")
    if appointment.booking_device:
        origin += " · " + appointment.get_booking_device_display()
    message = f"{start:%d/%m %H:%M} · {appointment.service.name} · {appointment.customer_display_name} ({origin})"
    url = "/app/calendario/?mode=day&date=" + start.date().isoformat() + (
        f"&unit={appointment.unit_id}" if appointment.unit_id else "")
    for user_id in dict.fromkeys(staff_ids):
        notice = UserNotification(tenant=appointment.tenant, user_id=user_id, type="appointment_online",
                                  title="Novo agendamento online", message=message[:500], action_url=url)
        notice._skip_push = True
        notice.save()


def arena_event(reservation, created=False):
    event = f"arena:{reservation.pk}:{reservation.status}:{reservation.court_id}:{reservation.starts_at.isoformat()}"
    for sub in PushSubscription.objects.filter(active=True, tenant=reservation.tenant,
                                               user_id__in=booking_staff(reservation.tenant)):
        if subscription_is_current(sub):
            queue_push(sub, event, {
                "title": "Nova reserva" if created else "Reserva atualizada",
                "body": "A agenda de quadras foi atualizada. Abra o aplicativo para conferir.",
                "url": "/app/calendario/?mode=day&unit=" + str(reservation.court.unit_id or ""),
                "tag": hashlib.sha256(event.encode()).hexdigest(),
            })


@shared_task
def reconcile_sms_delivery():
    config = DeliveryProviderSettings.objects.filter(pk=1, sms_enabled=True).first()
    if not config:
        return 0
    rows = SMSDispatch.objects.filter(
        state="accepted",
        notification__delivered_at__isnull=True,
        created_at__gte=timezone.now() - timedelta(days=7),
    ).select_related("notification")[:100]
    count = 0
    for row in rows:
        sid = row.notification.provider_reference
        if not re.fullmatch(r"SM[a-fA-F0-9]{32}", sid):
            continue
        try:
            response = requests.get(
                f"https://api.twilio.com/2010-04-01/Accounts/{config.twilio_account_sid}/Messages/{sid}.json",
                auth=(
                    config.twilio_account_sid,
                    decrypt_text(config.twilio_token_encrypted),
                ),
                timeout=10,
                allow_redirects=False,
            )
            if response.status_code != 200:
                continue
            data = response.json()
            if data.get("sid") != sid:
                continue
            if data.get("status") == "delivered":
                Notification.objects.filter(pk=row.notification_id).update(
                    delivered_at=timezone.now()
                )
                row.state = "delivered"
            elif data.get("status") in {"failed", "undelivered"}:
                Notification.objects.filter(pk=row.notification_id).update(
                    status="failed",
                    error_message="O provedor informou falha na entrega do SMS.",
                )
                row.state = "failed"
            else:
                continue
            row.save(update_fields=["state", "updated_at"])
            count += 1
        except Exception:
            continue
    return count
