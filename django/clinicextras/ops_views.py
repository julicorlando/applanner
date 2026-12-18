from datetime import date
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from core.audit import append_audit
from . import features
from .common import clinic_tenant
from .models import InsuranceGuide, InsuranceGuideItem, InsurancePlan, InsuranceProcedure, ProcedureMaterial


def _dec(raw, places="0.01", allow_zero=False):
    text = str(raw or "").strip()
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        value = Decimal(text).quantize(Decimal(places))
    except (InvalidOperation, ValueError):
        raise ValidationError("Número inválido.")
    if value < 0 or (value == 0 and not allow_zero):
        raise ValidationError("Informe um valor maior que zero.")
    return value


def _patients(request, tenant):
    from healthcare.patient_record import shared_patients
    return shared_patients(request.user).filter(tenant=tenant)


# ---------------------------------------------------------------- Convênios

class PlanForm(forms.ModelForm):
    class Meta:
        model = InsurancePlan
        fields = ["name", "ans_code", "payment_days", "contact", "active"]


@login_required
@never_cache
def insurance(request):
    tenant = clinic_tenant(request, feature="convenios", permission="caixa")
    manager = features.is_manager(request.user)
    form = PlanForm(request.POST if request.POST.get("action") == "plan" else None)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "plan":
                if not manager:
                    raise PermissionDenied
                if form.is_valid():
                    plan = form.save(commit=False)
                    plan.tenant = tenant
                    plan.save()
                    messages.success(request, "Convênio cadastrado. Agora inclua os procedimentos e valores.")
                    return redirect(reverse("extras-insurance-plan", args=[plan.pk]))
            elif action == "guide":
                plan = get_object_or_404(InsurancePlan, pk=request.POST.get("plan") or 0, tenant=tenant, active=True)
                patient = get_object_or_404(_patients(request, tenant), pk=request.POST.get("customer") or 0)
                guide = InsuranceGuide.objects.create(
                    tenant=tenant, plan=plan, customer=patient, number=request.POST.get("number", "")[:40],
                    card_number=request.POST.get("card_number", "")[:40], created_by=request.user,
                    issued_on=date.fromisoformat(request.POST.get("issued_on") or timezone.localdate().isoformat()))
                append_audit(tenant=tenant, user=request.user, request=request, action="clinic.insurance.guide_created",
                             entity_type="InsuranceGuide", entity_id=guide.pk)
                return redirect(reverse("extras-insurance-guide", args=[guide.pk]))
            else:
                raise PermissionDenied
        except ValueError:
            messages.error(request, "Data inválida.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        if action != "plan":
            return redirect("extras-insurance")
    status = request.GET.get("situacao", "")
    guides = InsuranceGuide.objects.filter(tenant=tenant).select_related("plan", "customer").prefetch_related("items")
    if status:
        guides = guides.filter(status=status)
    guides = list(guides[:300])
    plans = list(InsurancePlan.objects.filter(tenant=tenant))
    receivable = sum((g.total - g.glosa for g in InsuranceGuide.objects.filter(tenant=tenant, status="sent").prefetch_related("items")), Decimal("0"))
    return render(request, "clinicextras/insurance.html", {
        "plans": plans, "guides": guides, "form": form, "manager": manager, "status": status,
        "statuses": InsuranceGuide.Status.choices, "receivable": receivable, "today": timezone.localdate(),
        "patients": _patients(request, tenant).filter(active=True).order_by("name").values("pk", "name")[:2000],
        "preselect": request.GET.get("paciente", ""),
    })


@login_required
@never_cache
def insurance_plan(request, pk):
    tenant = clinic_tenant(request, feature="convenios", managers_only=True)
    plan = get_object_or_404(InsurancePlan, pk=pk, tenant=tenant)
    form = PlanForm(request.POST if request.POST.get("action") == "plan" else None, instance=plan)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "plan" and form.is_valid():
                form.save()
                messages.success(request, "Convênio atualizado.")
            elif action == "procedure":
                name = " ".join((request.POST.get("name") or "").split())[:160]
                if not name:
                    raise ValidationError("Informe o procedimento.")
                InsuranceProcedure.objects.create(plan=plan, name=name, code=(request.POST.get("code") or "")[:20],
                                                  price=_dec(request.POST.get("price")))
                messages.success(request, "Procedimento incluído na tabela.")
            elif action == "procedure-delete":
                InsuranceProcedure.objects.filter(plan=plan, pk=request.POST.get("procedure") or 0).delete()
            elif action != "plan":
                raise PermissionDenied
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        if action != "plan" or form.is_valid():
            return redirect(reverse("extras-insurance-plan", args=[plan.pk]))
    return render(request, "clinicextras/insurance_plan.html", {"plan": plan, "form": form, "procedures": plan.procedures.all()})


def _refresh_status(guide):
    total, glosa = guide.total, guide.glosa
    if guide.status in {"paid", "partial", "denied"}:
        guide.status = "denied" if total and glosa >= total else "partial" if glosa else "paid"
        guide.save(update_fields=["status"])


@login_required
@never_cache
def insurance_guide(request, pk):
    tenant = clinic_tenant(request, feature="convenios", permission="caixa")
    guide = get_object_or_404(InsuranceGuide.objects.select_related("plan", "customer"), pk=pk, tenant=tenant)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            with transaction.atomic():
                if action == "item":
                    if guide.status != "open":
                        raise ValidationError("A guia já foi enviada; não dá para incluir procedimentos.")
                    procedure = InsuranceProcedure.objects.filter(plan=guide.plan, pk=request.POST.get("procedure") or 0).first()
                    name = str(procedure) if procedure else " ".join((request.POST.get("name") or "").split())[:180]
                    if not name:
                        raise ValidationError("Escolha um procedimento da tabela ou digite um.")
                    amount = procedure.price if procedure and not request.POST.get("amount") else _dec(request.POST.get("amount"))
                    InsuranceGuideItem.objects.create(guide=guide, procedure=name, tooth=(request.POST.get("tooth") or "")[:20], amount=amount)
                elif action == "item-delete":
                    if guide.status != "open":
                        raise ValidationError("A guia já foi enviada.")
                    guide.items.filter(pk=request.POST.get("item") or 0).delete()
                elif action == "send":
                    if not guide.items.exists():
                        raise ValidationError("Inclua ao menos um procedimento antes de enviar.")
                    guide.status, guide.sent_on = "sent", timezone.localdate()
                    guide.number = (request.POST.get("number") or guide.number)[:40]
                    guide.save(update_fields=["status", "sent_on", "number"])
                elif action == "pay":
                    if guide.status not in {"sent", "paid", "partial", "denied"}:
                        raise ValidationError("Envie a guia antes de registrar o pagamento.")
                    for item in guide.items.all():
                        raw = request.POST.get(f"glosa_{item.pk}") or "0"
                        item.glosa_amount = min(_dec(raw, allow_zero=True), item.amount)
                        item.glosa_reason = (request.POST.get(f"motivo_{item.pk}") or "")[:200]
                        item.save(update_fields=["glosa_amount", "glosa_reason"])
                    guide.paid_on = date.fromisoformat(request.POST.get("paid_on") or timezone.localdate().isoformat())
                    guide.status = "paid"
                    guide.paid_amount = guide.total - guide.glosa
                    guide.save(update_fields=["paid_on", "status", "paid_amount"])
                    _refresh_status(guide)
                    messages.success(request, "Pagamento do convênio registrado.")
                else:
                    raise PermissionDenied
            append_audit(tenant=tenant, user=request.user, request=request, action=f"clinic.insurance.guide_{action}",
                         entity_type="InsuranceGuide", entity_id=guide.pk)
        except ValueError:
            messages.error(request, "Data inválida.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect(reverse("extras-insurance-guide", args=[guide.pk]))
    return render(request, "clinicextras/insurance_guide.html", {
        "guide": guide, "items": guide.items.all(), "procedures": guide.plan.procedures.all(), "today": timezone.localdate()})


# ---------------------------------------------------------------- Estoque

@login_required
@never_cache
def stock(request):
    tenant = clinic_tenant(request, feature="estoque")
    from finance.models import Product
    from .stock import move
    manager = features.is_manager(request.user)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "material":
                if not manager:
                    raise PermissionDenied
                name = " ".join((request.POST.get("name") or "").split())[:150]
                if not name:
                    raise ValidationError("Informe o nome do material.")
                product = Product.objects.create(tenant=tenant, kind="internal", name=name, sale_price=0,
                                                 unit_label=(request.POST.get("unit_label") or "un")[:20],
                                                 minimum_stock=_dec(request.POST.get("minimum") or "0", "0.001", True),
                                                 cost_price=_dec(request.POST.get("cost") or "0", "0.01", True), category="Odontologia")
                if request.POST.get("initial"):
                    move(tenant=tenant, product=product, quantity=_dec(request.POST["initial"], "0.001"), user=request.user,
                         kind="entry", reason="Saldo inicial")
                messages.success(request, "Material cadastrado.")
            elif action in {"entry", "out", "adjust"}:
                product = get_object_or_404(Product, pk=request.POST.get("product") or 0, tenant=tenant, kind="internal")
                move(tenant=tenant, product=product, quantity=_dec(request.POST.get("quantity"), "0.001", action == "adjust"),
                     user=request.user, kind=action, reason=(request.POST.get("reason") or "")[:300])
                messages.success(request, "Estoque atualizado.")
            elif action == "rule":
                if not manager:
                    raise PermissionDenied
                product = get_object_or_404(Product, pk=request.POST.get("product") or 0, tenant=tenant, kind="internal")
                procedure = " ".join((request.POST.get("procedure") or "").split())[:120]
                if len(procedure) < 3:
                    raise ValidationError("Informe o procedimento (ex.: restauração).")
                ProcedureMaterial.objects.create(tenant=tenant, product=product, procedure=procedure,
                                                 quantity=_dec(request.POST.get("quantity"), "0.001"))
                messages.success(request, "Baixa automática configurada.")
            elif action == "rule-delete":
                if not manager:
                    raise PermissionDenied
                ProcedureMaterial.objects.filter(tenant=tenant, pk=request.POST.get("rule") or 0).delete()
            else:
                raise PermissionDenied
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("extras-stock")
    products = list(Product.objects.filter(tenant=tenant, kind="internal", active=True).order_by("name"))
    for p in products:
        p.low = p.stock <= p.minimum_stock
    return render(request, "clinicextras/stock.html", {
        "products": products, "low": [p for p in products if p.low], "manager": manager,
        "rules": ProcedureMaterial.objects.filter(tenant=tenant).select_related("product"),
    })


# ---------------------------------------------------------------- Retorno automático

@login_required
@never_cache
def recall(request):
    tenant = clinic_tenant(request, feature="recall")
    from . import recall as service
    manager = features.is_manager(request.user)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "settings":
            if not manager:
                raise PermissionDenied
            try:
                months = int(request.POST.get("months") or 6)
                hour = int(request.POST.get("hour") or 10)
                limit = int(request.POST.get("daily_limit") or 30)
                if not (1 <= months <= 36 and 7 <= hour <= 19 and 1 <= limit <= 200):
                    raise ValueError
            except ValueError:
                messages.error(request, "Revise os valores: meses de 1 a 36, hora de 7 a 19 e limite de 1 a 200.")
                return redirect("extras-recall")
            message = (request.POST.get("message") or service.DEFAULT_MESSAGE).strip()[:1000]
            from tenants.models import Tenant
            with transaction.atomic():
                locked = Tenant.objects.select_for_update().get(pk=tenant.pk)
                locked.metadata = {**(locked.metadata or {}), "recall": {
                    "months": months, "hour": hour, "daily_limit": limit, "message": message,
                    "auto": request.POST.get("auto") == "on", "consent_only": request.POST.get("consent_only") == "on"}}
                locked.save(update_fields=["metadata"])
            messages.success(request, "Retorno automático configurado.")
        elif action == "send":
            patient = next((c for c in service.candidates(tenant) if str(c.pk) == request.POST.get("customer")), None)
            if not patient:
                messages.error(request, "Paciente não está mais na lista de retorno.")
            else:
                result = service.send(tenant, patient, manual=True)
                if result.status == "sent":
                    messages.success(request, f"Mensagem de retorno enviada para {patient.name}.")
                else:
                    messages.error(request, "Não foi possível enviar agora. Confira se o WhatsApp da clínica está conectado.")
        else:
            raise PermissionDenied
        return redirect("extras-recall")
    cfg = service.config(tenant)
    return render(request, "clinicextras/recall.html", {
        "cfg": cfg, "rows": service.candidates(tenant), "manager": manager, "variables": service.VARIABLES,
        "hours": range(7, 20),
    })
