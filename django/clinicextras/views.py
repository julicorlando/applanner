import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from dateutil.relativedelta import relativedelta
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from core.audit import append_audit
from . import features
from .common import clinic_tenant
from .models import Bill, PaymentLink, RepassRule


def _money(raw):
    try:
        value = Decimal(str(raw).replace(".", "").replace(",", ".") if "," in str(raw) else str(raw)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise ValidationError("Valor inválido.")
    if value <= 0:
        raise ValidationError("O valor deve ser maior que zero.")
    return value


# ---------------------------------------------------------------- Recursos da clínica

@login_required
@never_cache
def feature_settings(request):
    tenant = clinic_tenant(request, managers_only=True)
    if request.method == "POST":
        features.save(tenant, request.user, {key: request.POST.get(key) == "on" for key in features.KEYS}, request=request)
        messages.success(request, "Recursos atualizados.")
        return redirect("extras-features")
    flags = features.current(tenant)
    groups = {}
    for key, label, description, group, route in features.FEATURES:
        groups.setdefault(group, []).append({"key": key, "label": label, "description": description, "on": flags[key],
                                             "url": reverse(route) if route and flags[key] else ""})
    return render(request, "clinicextras/features.html", {"groups": groups})


@login_required
@never_cache
def hub(request):
    tenant = clinic_tenant(request)
    return render(request, "clinicextras/hub.html", {"links": features.enabled_links(tenant),
                                                    "manager": features.is_manager(request.user)})


# ---------------------------------------------------------------- Contas a pagar

class BillForm(forms.ModelForm):
    class Meta:
        model = Bill
        fields = ["description", "amount", "due_date", "recurrence", "category", "professional", "notes"]
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        from finance.clinic_models import ClinicExpense
        from scheduling.models import Professional
        self.fields["category"] = forms.ChoiceField(label="Tipo de despesa", choices=ClinicExpense.Category.choices, initial="general")
        self.fields["professional"].queryset = Professional.objects.filter(tenant=tenant, active=True).order_by("name")
        self.fields["professional"].required = False
        self.fields["professional"].empty_label = "Despesa geral da clínica"
        self.fields["professional"].label = "De qual profissional (opcional)"
        self.fields["amount"].min_value = Decimal("0.01")


def bills_due_soon(tenant, days=7):
    if not features.enabled(tenant, "contas_pagar"):
        return []
    limit = timezone.localdate() + relativedelta(days=days)
    return list(Bill.objects.filter(tenant=tenant, status=Bill.Status.OPEN, due_date__lte=limit).order_by("due_date")[:20])


@transaction.atomic
def pay_bill(*, bill, user, method, paid_on, unit=None):
    from finance.clinic_services import expense
    bill = Bill.objects.select_for_update().get(pk=bill.pk)
    if bill.status != Bill.Status.OPEN:
        raise ValidationError("Esta conta não está em aberto.")
    row = expense(user=user, unit=unit, description=bill.description, amount=bill.amount, method=method, invoice="",
                  items=bill.notes, image=None, request_id=uuid.uuid5(uuid.NAMESPACE_URL, f"applanner-bill-{bill.pk}"),
                  professional=bill.professional, day=paid_on, category=bill.category)
    bill.status = Bill.Status.PAID
    bill.paid_on = paid_on
    bill.expense = row
    bill.save(update_fields=["status", "paid_on", "expense"])
    if bill.recurrence != Bill.Recurrence.NONE and not Bill.objects.filter(previous=bill).exists():
        step = relativedelta(months=1) if bill.recurrence == Bill.Recurrence.MONTHLY else relativedelta(years=1)
        Bill.objects.create(tenant=bill.tenant, description=bill.description, category=bill.category, professional=bill.professional,
                            amount=bill.amount, due_date=bill.due_date + step, recurrence=bill.recurrence, notes=bill.notes,
                            previous=bill, created_by=user)
    append_audit(tenant=bill.tenant, user=user, action="clinic.bill.paid", entity_type="Bill", entity_id=bill.pk,
                 after={"expense": row.pk, "amount": str(bill.amount), "paid_on": paid_on.isoformat()})
    return bill


@login_required
@never_cache
def bills(request):
    tenant = clinic_tenant(request, feature="contas_pagar", permission="despesas")
    from finance.clinic_models import ClinicPaymentMethod
    form = BillForm(request.POST if request.POST.get("action") == "create" else None, tenant=tenant)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create":
                if form.is_valid():
                    bill = form.save(commit=False)
                    bill.tenant = tenant
                    bill.created_by = request.user
                    bill.save()
                    append_audit(tenant=tenant, user=request.user, request=request, action="clinic.bill.created",
                                 entity_type="Bill", entity_id=bill.pk, after={"amount": str(bill.amount)})
                    messages.success(request, "Conta cadastrada.")
                    return redirect("extras-bills")
            else:
                bill = get_object_or_404(Bill, pk=request.POST.get("bill") or 0, tenant=tenant)
                if action == "pay":
                    method = get_object_or_404(ClinicPaymentMethod, pk=request.POST.get("method") or 0, tenant=tenant, active=True)
                    paid_on = date.fromisoformat(request.POST.get("paid_on") or timezone.localdate().isoformat())
                    from core.unit_scope import selected_unit
                    pay_bill(bill=bill, user=request.user, method=method, paid_on=paid_on, unit=selected_unit(request, tenant))
                    messages.success(request, f"Conta paga e lançada como despesa no caixa de {paid_on:%d/%m/%Y}.")
                elif action == "cancel":
                    if bill.status != Bill.Status.OPEN:
                        raise ValidationError("Só contas em aberto podem ser canceladas.")
                    bill.status = Bill.Status.CANCELLED
                    bill.save(update_fields=["status"])
                    append_audit(tenant=tenant, user=request.user, request=request, action="clinic.bill.cancelled",
                                 entity_type="Bill", entity_id=bill.pk)
                    messages.success(request, "Conta cancelada.")
                else:
                    raise PermissionDenied
                return redirect("extras-bills")
        except ValueError:
            messages.error(request, "Data inválida.")
            return redirect("extras-bills")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("extras-bills")
    today = timezone.localdate()
    view = request.GET.get("ver", "abertas")
    rows = Bill.objects.filter(tenant=tenant).select_related("professional")
    rows = rows.filter(status=Bill.Status.OPEN) if view == "abertas" else rows.filter(status=Bill.Status.PAID).order_by("-paid_on", "-pk")
    rows = list(rows[:300])
    for row in rows:
        row.overdue = row.status == "open" and row.due_date < today
        row.soon = row.status == "open" and today <= row.due_date <= today + relativedelta(days=7)
    open_rows = Bill.objects.filter(tenant=tenant, status=Bill.Status.OPEN)
    return render(request, "clinicextras/bills.html", {
        "form": form, "rows": rows, "view": view, "today": today,
        "methods": ClinicPaymentMethod.objects.filter(tenant=tenant, active=True).order_by("name"),
        "total_open": sum((b.amount for b in open_rows), Decimal("0")),
        "total_overdue": sum((b.amount for b in open_rows if b.due_date < today), Decimal("0")),
    })


# ---------------------------------------------------------------- Repasse automático

@login_required
@never_cache
def repasse(request):
    tenant = clinic_tenant(request, feature="repasse", managers_only=True)
    from scheduling.models import Professional
    professionals = list(Professional.objects.filter(tenant=tenant, active=True).order_by("name"))
    rules = {r.professional_id: r for r in RepassRule.objects.filter(tenant=tenant)}
    if request.method == "POST":
        changed = {}
        try:
            with transaction.atomic():
                for professional in professionals:
                    raw = (request.POST.get(f"p{professional.pk}") or "").strip().replace(",", ".")
                    if not raw:
                        RepassRule.objects.filter(tenant=tenant, professional=professional).delete()
                        continue
                    value = Decimal(raw).quantize(Decimal("0.01"))
                    if not Decimal("0") <= value <= Decimal("100"):
                        raise ValidationError(f"Percentual de {professional.name} deve ficar entre 0 e 100.")
                    RepassRule.objects.update_or_create(tenant=tenant, professional=professional, defaults={"dentist_percent": value})
                    changed[professional.pk] = str(value)
        except (InvalidOperation, ValidationError) as exc:
            messages.error(request, " ".join(getattr(exc, "messages", ["Percentual inválido."])))
            return redirect("extras-repasse")
        append_audit(tenant=tenant, user=request.user, request=request, action="clinic.repass.updated",
                     entity_type="Tenant", entity_id=tenant.pk, after=changed)
        messages.success(request, "Percentuais salvos. Ao lançar um pagamento, informe o total e o sistema divide.")
        return redirect("extras-repasse")
    for professional in professionals:
        professional.rule = rules.get(professional.pk)
    return render(request, "clinicextras/repasse.html", {"professionals": professionals})


def repasse_map(tenant):
    if not features.enabled(tenant, "repasse"):
        return {}
    return {str(r.professional_id): float(r.dentist_percent) for r in RepassRule.objects.filter(tenant=tenant)}


# ---------------------------------------------------------------- Cobrança por link Pix

class PixSettingsForm(forms.Form):
    key_kind = forms.ChoiceField(label="Tipo da chave Pix", choices=[])
    key = forms.CharField(label="Chave Pix da clínica", max_length=77)
    name = forms.CharField(label="Nome do recebedor (como no banco)", max_length=60)
    city = forms.CharField(label="Cidade", max_length=40)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .pix import KEY_KINDS
        self.fields["key_kind"].choices = KEY_KINDS

    def clean(self):
        from .pix import validate_key
        data = super().clean()
        if data.get("key") and data.get("key_kind") and not validate_key(data["key"], data["key_kind"]):
            self.add_error("key", "Chave inválida para o tipo escolhido.")
        return data


def pix_settings(tenant):
    return (tenant.metadata or {}).get("pix_link") or {}


def public_link(row):
    base = (getattr(settings, "PUBLIC_BASE_URL", "") or "https://applanner.com.br").rstrip("/")
    return base + reverse("extras-pix-public", args=[row.token])


def create_link(*, tenant, user, amount, description, customer=None):
    config = pix_settings(tenant)
    if not config.get("key"):
        raise ValidationError("Cadastre a chave Pix da clínica antes de gerar links.")
    row = PaymentLink.objects.create(tenant=tenant, customer=customer, description=description[:120] or "Pagamento",
                                     amount=_money(amount), created_by=user, txid=uuid.uuid4().hex[:20].upper())
    append_audit(tenant=tenant, user=user, action="clinic.payment_link.created", entity_type="PaymentLink", entity_id=row.pk,
                 after={"amount": str(row.amount), "customer": customer.pk if customer else None})
    return row


def whatsapp_url(row):
    from urllib.parse import quote
    from communications.phone import whatsapp_number
    phone = whatsapp_number(row.customer.phone) if row.customer and row.customer.phone else ""
    amount = f"{row.amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    text = (f"Olá{', ' + row.customer.name.split()[0] if row.customer else ''}! Segue o link para pagamento de "
            f"{row.description} (R$ {amount}) na {row.tenant.name} pelo Pix: {public_link(row)}")
    return f"https://wa.me/{phone}?text={quote(text)}" if phone else f"https://wa.me/?text={quote(text)}"


@login_required
@never_cache
def payment_links(request):
    tenant = clinic_tenant(request, feature="cobranca_link", permission="caixa")
    manager = features.is_manager(request.user)
    config = pix_settings(tenant)
    settings_form = PixSettingsForm(request.POST if request.POST.get("action") == "settings" else None,
                                    initial=config or {"name": tenant.name, "city": ""})
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "settings":
                if not manager:
                    raise PermissionDenied
                if settings_form.is_valid():
                    from tenants.models import Tenant
                    with transaction.atomic():
                        locked = Tenant.objects.select_for_update().get(pk=tenant.pk)
                        locked.metadata = {**(locked.metadata or {}), "pix_link": settings_form.cleaned_data}
                        locked.save(update_fields=["metadata"])
                    append_audit(tenant=tenant, user=request.user, request=request, action="clinic.pix_link.settings",
                                 entity_type="Tenant", entity_id=tenant.pk, after={"key_kind": settings_form.cleaned_data["key_kind"]})
                    messages.success(request, "Chave Pix salva.")
                    return redirect("extras-payment-links")
            elif action == "create":
                customer = None
                if request.POST.get("customer"):
                    from healthcare.patient_record import shared_patients
                    customer = get_object_or_404(shared_patients(request.user), pk=request.POST["customer"], tenant=tenant)
                row = create_link(tenant=tenant, user=request.user, amount=request.POST.get("amount", ""),
                                  description=request.POST.get("description", ""), customer=customer)
                messages.success(request, "Link criado. Envie pelo WhatsApp ou copie o link.")
                return redirect(reverse("extras-payment-links") + f"#link-{row.pk}")
            elif action in {"paid", "cancel"}:
                row = get_object_or_404(PaymentLink, pk=request.POST.get("link") or 0, tenant=tenant, status=PaymentLink.Status.OPEN)
                row.status = PaymentLink.Status.PAID if action == "paid" else PaymentLink.Status.CANCELLED
                row.paid_at = timezone.now() if action == "paid" else None
                row.confirmed_by = request.user
                row.save(update_fields=["status", "paid_at", "confirmed_by"])
                append_audit(tenant=tenant, user=request.user, request=request, action=f"clinic.payment_link.{action}",
                             entity_type="PaymentLink", entity_id=row.pk)
                if action == "paid" and row.customer_id:
                    messages.success(request, "Pagamento confirmado. Lance agora no caixa, com a divisão dentista/clínica.")
                    return redirect(reverse("dental-patient-record", args=[row.customer_id]) + "#receber")
                messages.success(request, "Pagamento confirmado." if action == "paid" else "Link cancelado.")
            else:
                raise PermissionDenied
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("extras-payment-links")
    rows = list(PaymentLink.objects.filter(tenant=tenant).select_related("customer")[:200])
    for row in rows:
        row.public_url = public_link(row)
        row.whatsapp = whatsapp_url(row)
    customer = None
    if request.GET.get("paciente"):
        from healthcare.patient_record import shared_patients
        customer = shared_patients(request.user).filter(pk=request.GET["paciente"], tenant=tenant).first()
    return render(request, "clinicextras/payment_links.html", {
        "rows": rows, "settings_form": settings_form, "configured": bool(config.get("key")), "manager": manager,
        "customer": customer, "prefill_amount": request.GET.get("valor", ""), "prefill_description": request.GET.get("descricao", ""),
    })


def pix_public(request, token):
    from .pix import brcode, qr_svg
    row = PaymentLink.objects.select_related("tenant").filter(token=token).first()
    if not row:
        raise Http404
    config = pix_settings(row.tenant)
    code = ""
    if row.status == PaymentLink.Status.OPEN and config.get("key"):
        code = brcode(key=config["key"], kind=config.get("key_kind", "random"), name=config.get("name") or row.tenant.name,
                      city=config.get("city") or "", amount=row.amount, txid=row.txid, description=row.description)
    response = render(request, "clinicextras/pix_public.html", {"row": row, "code": code, "qr": qr_svg(code) if code else ""})
    response["Cache-Control"] = "no-store"
    response["X-Robots-Tag"] = "noindex"
    return response
