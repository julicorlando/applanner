"""Mensagem de Fim de Ano (Natal e Ano Novo) pelo WhatsApp da empresa.

Cuidados para a Meta não bloquear o número (WhatsApp conectado por QR code):
- só pacientes ativos que autorizaram mensagens (consent_marketing) e, por padrão,
  atendidos nos últimos 12 meses: quem conhece a empresa não denuncia como spam;
- um envio de cada vez, com intervalo aleatório (45 a 120 s) e teto diário: nada de rajada
  nem ritmo de robô; o que passar do teto continua no dia seguinte;
- só em horário comercial e com 2 a 5 versões do texto, alternadas, com o nome do paciente;
- um telefone recebe uma vez só, mesmo com vários pacientes no mesmo número;
- "responda SAIR" no fim e quem responde SAIR deixa de receber (tenant_whatsapp);
- pausa sozinha se a sessão do WhatsApp cair ou se as últimas entregas falharem.
"""
import random
from datetime import datetime, time, timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from billing.entitlements import module_enabled
from core.audit import append_audit
from scheduling.models import Customer

from .birthdays import _tenant, can_configure, can_connect_whatsapp, local_now
from .models import Notification, TenantWhatsAppConnection, WhatsAppConversation, WhatsAppMessage
from .phone import whatsapp_number
from .seasonal_models import SeasonalCampaign, SeasonalDelivery

TEMPLATE_KEY = "seasonal_greeting"
FAILURE_STREAK = 5
BAD_STATES = {"close", "closed", "logged_out", "loggedout", "disconnected", "qr", "banned"}

DEFAULTS = {
    SeasonalCampaign.Kind.CHRISTMAS: [
        "Olá, {nome}! A equipe {empresa} deseja a você e à sua família um Feliz Natal, com muita paz, saúde e alegria. Obrigado pela confiança neste ano!",
        "{nome}, que o seu Natal seja leve e cheio de bons momentos ao lado de quem você ama. Um abraço de toda a equipe {empresa}!",
        "Oi, {nome}! Passando para desejar um Natal abençoado e agradecer por estar com a gente em 2026. Boas festas! Equipe {empresa}",
    ],
    SeasonalCampaign.Kind.NEW_YEAR: [
        "Olá, {nome}! A equipe {empresa} deseja um Feliz Ano Novo, com saúde, sorrisos e muitas conquistas. Obrigado por fazer parte do nosso ano!",
        "{nome}, que 2027 chegue com saúde e muitos motivos para sorrir. Um feliz Ano Novo para você e sua família! Equipe {empresa}",
        "Oi, {nome}! Obrigado pela confiança em 2026. Que o novo ano traga paz, saúde e boas notícias. Abraço da equipe {empresa}!",
    ],
}
OPT_OUT = [
    "Se preferir não receber mensagens como esta, responda SAIR.",
    "Não quer mais receber estas mensagens? É só responder SAIR.",
    "Para não receber mais mensagens assim, responda SAIR.",
]


def default_messages(kind):
    return "\n---\n".join(DEFAULTS[kind])


def default_send_date(kind, today):
    target = today.replace(month=12, day=24 if kind == SeasonalCampaign.Kind.CHRISTMAS else 31)
    return max(today, target)


def render_text(campaign, customer, index=None):
    variants = campaign.variations() or DEFAULTS[campaign.kind]
    pick = (customer.pk or 0) % len(variants) if index is None else index % len(variants)
    first = (customer.name or "").split()
    text = variants[pick].replace("{nome_completo}", customer.name or "cliente").replace(
        "{nome}", first[0].capitalize() if first else "cliente").replace("{empresa}", campaign.tenant.name).strip()
    if campaign.opt_out_line:
        text += "\n\n" + OPT_OUT[(customer.pk or 0) % len(OPT_OUT)]
    return text, pick


def recipients(campaign):
    qs = Customer.objects.filter(tenant_id=campaign.tenant_id, active=True, consent_marketing=True).exclude(phone="")
    if campaign.recent_months:
        since = timezone.now() - timedelta(days=30 * campaign.recent_months)
        qs = qs.filter(appointments__starts_at__gte=since, appointments__starts_at__lte=timezone.now())
    return qs.distinct()


def audience(campaign):
    """Pacientes que ainda vão receber (um por telefone)."""
    taken = set(Notification.objects.filter(seasonal_delivery__campaign=campaign).values_list("destination", flat=True))
    done = set(campaign.deliveries.values_list("customer_id", flat=True))
    out, seen = [], set(taken)
    for customer in recipients(campaign).order_by("pk").only("pk", "name", "phone", "tenant_id"):
        target = whatsapp_number(customer.phone)
        if customer.pk in done or not target or not 10 <= len(target) <= 15 or target in seen:
            continue
        seen.add(target)
        out.append((customer, target))
    return out


def counts(campaign):
    rows = Notification.objects.filter(seasonal_delivery__campaign=campaign)
    return {key: rows.filter(status=key).count() for key in ("queued", "sent", "failed", "skipped")}


def _window(campaign, now):
    return now.date() >= campaign.send_date and campaign.start_hour <= now.hour < campaign.end_hour


def _pause(campaign, reason):
    campaign.status = SeasonalCampaign.Status.PAUSED
    campaign.pause_reason = reason[:300]
    campaign.save(update_fields=["status", "pause_reason", "updated_at"])


def _failure_streak(campaign):
    last = list(campaign.deliveries.exclude(notification__isnull=True).exclude(
        notification__status__in=["queued", "skipped"]).order_by("-pk").values_list("notification__status", flat=True)[:FAILURE_STREAK])
    return len(last) == FAILURE_STREAK and all(s == "failed" for s in last)


@transaction.atomic
def tick(campaign_id):
    """Coloca no máximo uma mensagem na fila, no ritmo seguro. Roda a cada minuto."""
    campaign = SeasonalCampaign.objects.select_for_update().select_related("tenant").filter(
        pk=campaign_id, status=SeasonalCampaign.Status.SCHEDULED).first()
    if not campaign:
        return 0
    tenant = campaign.tenant
    if not module_enabled(tenant, "whatsapp") or not TenantWhatsAppConnection.objects.filter(tenant=tenant, enabled=True).exists():
        _pause(campaign, "O WhatsApp da empresa não está conectado.")
        return 0
    now = local_now(tenant)
    if not _window(campaign, now):
        return 0
    rows = Notification.objects.filter(seasonal_delivery__campaign=campaign)
    if rows.filter(status=Notification.Status.QUEUED).exists():
        return 0
    if _failure_streak(campaign):
        _pause(campaign, f"As últimas {FAILURE_STREAK} mensagens falharam. Confira o WhatsApp antes de continuar.")
        return 0
    from .tenant_whatsapp import live_state
    state = (live_state(tenant) or "").lower()
    if state in BAD_STATES:
        _pause(campaign, "A sessão do WhatsApp caiu no celular. Reconecte e depois clique em Continuar.")
        return 0
    if state not in {"connected", "open", "connecting"}:
        return 0  # gateway sem resposta: espera o próximo minuto
    midnight = timezone.make_aware(datetime.combine(now.date(), time.min), now.tzinfo)
    if campaign.deliveries.filter(created_at__gte=midnight).count() >= campaign.daily_limit:
        return 0
    pending = audience(campaign)
    if not pending:
        campaign.status = SeasonalCampaign.Status.DONE
        campaign.save(update_fields=["status", "updated_at"])
        return 0
    customer, target = pending[0]
    last = rows.order_by("-seasonal_delivery__pk").values_list("sent_at", "scheduled_at").first()
    gap = random.randint(campaign.min_gap_seconds, max(campaign.min_gap_seconds, campaign.max_gap_seconds))
    base = (last[0] or last[1]) if last else None
    when = max(timezone.now(), base + timedelta(seconds=gap)) if base else timezone.now()
    text, pick = render_text(campaign, customer)
    notice = Notification.objects.create(
        tenant=tenant, customer=customer, channel=Notification.Channel.WHATSAPP, template_key=TEMPLATE_KEY,
        destination=target, scheduled_at=when,
        payload={"text": text, "campaign_id": campaign.pk, "subject": campaign.get_kind_display()})
    SeasonalDelivery.objects.create(campaign=campaign, customer=customer, notification=notice, variation=pick)
    return 1


def queue_all():
    ids = SeasonalCampaign.objects.filter(status=SeasonalCampaign.Status.SCHEDULED).values_list("pk", flat=True)
    return sum(tick(pk) for pk in ids)


def validate(notification):
    """Na hora de enviar: a campanha continua ativa e o paciente continua autorizando?"""
    row = SeasonalDelivery.objects.select_related("campaign__tenant", "customer").filter(notification=notification).first()
    ok = (row and row.campaign.tenant_id == notification.tenant_id and row.customer.active and row.customer.consent_marketing
          and whatsapp_number(row.customer.phone) == notification.destination)
    if ok and row.campaign.status == SeasonalCampaign.Status.SCHEDULED and _window(row.campaign, local_now(row.campaign.tenant)):
        return row
    notification.status = Notification.Status.SKIPPED
    notification.save(update_fields=["status"])
    if ok and row.campaign.status in {SeasonalCampaign.Status.PAUSED, SeasonalCampaign.Status.SCHEDULED}:
        row.delete()  # pausou ou saiu do horário: o paciente volta para a fila e recebe depois
    return None


def send(notification, row):
    from .tenant_whatsapp import gateway
    tenant = row.campaign.tenant
    body = notification.payload["text"]
    sent = gateway(tenant, "POST", "send", {"to": notification.destination, "text": body,
                                            "idempotencyKey": f"seasonal_{row.campaign_id}_{row.customer_id}"})
    conversation, _ = WhatsAppConversation.objects.get_or_create(
        tenant=tenant, wa_id=notification.destination,
        defaults={"customer": row.customer, "contact_name": row.customer.name, "last_message_at": timezone.now()})
    WhatsAppMessage.objects.get_or_create(tenant=tenant, provider_message_id=sent["id"], defaults={
        "conversation": conversation, "direction": "out", "sender_type": "system", "message_type": "text",
        "body": body, "status": "sent", "sent_at": timezone.now()})
    return sent["id"]


# ---------------------------------------------------------------- telas

class CampaignForm(forms.ModelForm):
    class Meta:
        model = SeasonalCampaign
        fields = ["messages", "opt_out_line", "send_date", "start_hour", "end_hour", "daily_limit",
                  "min_gap_seconds", "max_gap_seconds", "recent_months"]
        widgets = {"messages": forms.Textarea(attrs={"rows": 12}), "send_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def clean_messages(self):
        import re
        value = self.cleaned_data["messages"]
        parts = [p.strip() for p in value.replace("\r\n", "\n").split("\n---") if p.strip(" -\n")]
        if not parts:
            raise forms.ValidationError("Escreva pelo menos uma versão da mensagem.")
        if any(len(p) > 700 for p in parts):
            raise forms.ValidationError("Cada versão pode ter até 700 caracteres. Mensagem curta é lida e não parece propaganda.")
        unknown = sorted(set(re.findall(r"\{[^{}]*\}", value)) - {"{nome}", "{nome_completo}", "{empresa}"})
        if unknown:
            raise forms.ValidationError("Variável desconhecida: " + ", ".join(unknown) + ". Use {nome}, {nome_completo} ou {empresa}.")
        if re.search(r"https?://|www\.", value, re.I):
            raise forms.ValidationError("Tire os links: mensagem de felicitação com link é o que mais é denunciada como spam.")
        return value

    def clean(self):
        data = super().clean()
        start, end = data.get("start_hour"), data.get("end_hour")
        if start is not None and end is not None and not 8 <= start < end <= 21:
            self.add_error("end_hour", "Envie entre 8h e 21h, com o fim depois do começo.")
        low, high = data.get("min_gap_seconds"), data.get("max_gap_seconds")
        if low is not None and low < 30:
            self.add_error("min_gap_seconds", "Use pelo menos 30 segundos entre uma mensagem e outra.")
        if low is not None and high is not None and high < low + 15:
            self.add_error("max_gap_seconds", "O máximo precisa ser pelo menos 15 s maior que o mínimo, para o ritmo variar.")
        limit = data.get("daily_limit")
        if limit is not None and not 1 <= limit <= 250:
            self.add_error("daily_limit", "Escolha entre 1 e 250 por dia. Número que nunca enviou em quantidade deve começar com 50 a 80.")
        return data


def _guard(request):
    tenant = _tenant(request.user)
    if not can_configure(request.user):
        raise PermissionDenied("A gestão cria as mensagens de Fim de Ano (ou a recepção, se o gestor liberar).")
    return tenant


@login_required
@never_cache
def campaigns(request):
    tenant = _guard(request)
    today = local_now(tenant).date()
    if request.method == "POST":
        kind = request.POST.get("kind")
        if kind not in SeasonalCampaign.Kind.values:
            raise PermissionDenied
        campaign, created = SeasonalCampaign.objects.get_or_create(
            tenant=tenant, kind=kind, year=today.year,
            defaults={"messages": default_messages(kind), "send_date": default_send_date(kind, today), "created_by": request.user})
        if created:
            append_audit(tenant=tenant, user=request.user, request=request, action="clinic.seasonal.created",
                         entity_type="SeasonalCampaign", entity_id=campaign.pk, after={"kind": kind})
        return redirect("clinic-seasonal-detail", pk=campaign.pk)
    rows = list(SeasonalCampaign.objects.filter(tenant=tenant).order_by("-year", "kind"))
    for row in rows:
        row.stats = counts(row)
    existing = {(r.kind, r.year) for r in rows}
    options = [(k, label) for k, label in SeasonalCampaign.Kind.choices if (k, today.year) not in existing]
    return render(request, "communications/seasonal_list.html", {"rows": rows, "options": options, "year": today.year,
                                                                  **_connection(request, tenant)})


def _connection(request, tenant):
    connected = module_enabled(tenant, "whatsapp") and TenantWhatsAppConnection.objects.filter(tenant=tenant, enabled=True).exists()
    return {"connected": connected, "can_connect": can_connect_whatsapp(request.user)}


@login_required
@never_cache
def detail(request, pk):
    tenant = _guard(request)
    campaign = get_object_or_404(SeasonalCampaign.objects.select_related("tenant"), pk=pk, tenant=tenant)
    editable = campaign.status in {SeasonalCampaign.Status.DRAFT, SeasonalCampaign.Status.PAUSED}
    form = CampaignForm(request.POST if request.method == "POST" and request.POST.get("action") in {"save", "start"} else None,
                        instance=campaign)
    info = _connection(request, tenant)
    if request.method == "POST":
        action = request.POST.get("action")
        before = campaign.status
        if action in {"save", "start"} and editable:
            if not form.is_valid():
                messages.error(request, "Confira os campos destacados.")
                return _render_detail(request, campaign, form, editable, info)
            form.save()
            if action == "start":
                if not info["connected"]:
                    messages.error(request, "Conecte o WhatsApp da empresa antes de começar o envio.")
                    return redirect("clinic-seasonal-detail", pk=campaign.pk)
                if not audience(campaign):
                    messages.error(request, "Nenhum paciente apto a receber (ativo, com autorização de mensagens e telefone válido).")
                    return redirect("clinic-seasonal-detail", pk=campaign.pk)
                campaign.status = SeasonalCampaign.Status.SCHEDULED
                campaign.pause_reason = ""
                campaign.scheduled_at = timezone.now()
                campaign.save(update_fields=["status", "pause_reason", "scheduled_at", "updated_at"])
                messages.success(request, "Envio programado. As mensagens saem uma a uma, no ritmo seguro, a partir do dia e hora escolhidos.")
            else:
                messages.success(request, "Mensagem salva.")
        elif action == "pause" and campaign.status == SeasonalCampaign.Status.SCHEDULED:
            _pause(campaign, "Pausada pela equipe.")
            messages.success(request, "Envio pausado. Quem ainda não recebeu continua na fila.")
        elif action == "resume" and campaign.status == SeasonalCampaign.Status.PAUSED:
            if not info["connected"]:
                messages.error(request, "Conecte o WhatsApp da empresa antes de continuar.")
                return redirect("clinic-seasonal-detail", pk=campaign.pk)
            campaign.status = SeasonalCampaign.Status.SCHEDULED
            campaign.pause_reason = ""
            campaign.save(update_fields=["status", "pause_reason", "updated_at"])
            messages.success(request, "Envio retomado.")
        elif action == "cancel" and campaign.status in {SeasonalCampaign.Status.DRAFT, SeasonalCampaign.Status.SCHEDULED, SeasonalCampaign.Status.PAUSED}:
            campaign.status = SeasonalCampaign.Status.CANCELLED
            campaign.save(update_fields=["status", "updated_at"])
            Notification.objects.filter(seasonal_delivery__campaign=campaign, status=Notification.Status.QUEUED).update(
                status=Notification.Status.SKIPPED)
            messages.success(request, "Envio cancelado. Nenhuma outra mensagem desta campanha será enviada.")
        elif action == "test":
            return _test_send(request, campaign, info)
        else:
            raise PermissionDenied
        if campaign.status != before:
            append_audit(tenant=tenant, user=request.user, request=request, action=f"clinic.seasonal.{action}",
                         entity_type="SeasonalCampaign", entity_id=campaign.pk, before={"status": before}, after={"status": campaign.status})
        return redirect("clinic-seasonal-detail", pk=campaign.pk)
    return _render_detail(request, campaign, form, editable, info)


def _test_send(request, campaign, info):
    target = whatsapp_number(request.POST.get("phone", ""))
    if not info["connected"] or not target or not 10 <= len(target) <= 15:
        messages.error(request, "Informe um número de WhatsApp válido (com DDD) e confira se o WhatsApp está conectado.")
        return redirect("clinic-seasonal-detail", pk=campaign.pk)
    from .tenant_whatsapp import gateway
    sample = Customer(pk=random.randint(1, 999), name=request.user.get_full_name() or request.user.first_name or "Maria")
    text, _ = render_text(campaign, sample)
    try:
        gateway(campaign.tenant, "POST", "send", {"to": target, "text": "[Teste] " + text,
                                                  "idempotencyKey": f"seasonal_test_{campaign.pk}_{target}_{timezone.now():%Y%m%d%H%M}"})
    except ValueError as exc:
        messages.error(request, f"O teste não saiu: {exc}")
    else:
        messages.success(request, "Teste enviado. Confira como a mensagem chegou no seu WhatsApp.")
    return redirect("clinic-seasonal-detail", pk=campaign.pk)


def _render_detail(request, campaign, form, editable, info):
    pending = audience(campaign)
    sample = Customer(pk=1, name="Maria Souza Lima")
    previews = []
    for index, _ in enumerate(campaign.variations() or [""]):
        text, _ = render_text(campaign, sample, index)
        previews.append(text)
    stats = counts(campaign)
    remaining = len(pending)
    per_day = max(1, min(campaign.daily_limit, (campaign.end_hour - campaign.start_hour) * 3600 // max(60, campaign.min_gap_seconds)))
    days = -(-remaining // per_day) if remaining else 0
    recent = Notification.objects.filter(seasonal_delivery__campaign=campaign).select_related("customer").order_by("-created_at")[:50]
    return render(request, "communications/seasonal_detail.html", {
        "campaign": campaign, "form": form, "editable": editable, "previews": previews, "stats": stats,
        "remaining": remaining, "days": days, "per_day": per_day, "recent": recent, **info})
