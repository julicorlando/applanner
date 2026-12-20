"""Assistente de IA (barbearias e salões) e a tela do Master que controla provedores e cotas."""
from datetime import date

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from core.barber_reception import is_barber_business
from scheduling.models import Customer, Professional
from tenants.models import Tenant

from . import ai_facts
from .ai_models import AIAllowance, AIProvider, AIRun
from .ai_service import AIUnavailable, start, status

MANAGERS = {"owner", "manager", "tenant-admin", "barber-manager"}


def _context(request):
    from core.portal import _tenant
    tenant = _tenant(request)
    if not tenant or not is_barber_business(tenant):
        raise PermissionDenied("O assistente de IA é para barbearias e salões.")
    user = request.user
    own = None
    if not user.is_superuser and user.role == "professional":
        own = Professional.objects.filter(tenant=tenant, user=user, active=True).first()
        if own is None:
            raise PermissionDenied
    elif not user.is_superuser and user.role not in MANAGERS | {"reception"}:
        raise PermissionDenied
    return tenant, own


def _customers(request, tenant, own):
    from core.portal import _tenant_queryset
    qs = _tenant_queryset(Customer, tenant, request.user).filter(tenant=tenant, active=True)
    if own:
        qs = qs.filter(appointments__professional=own).distinct()
    return qs


@login_required
@never_cache
def assistant(request):
    tenant, own = _context(request)
    pros = [own] if own else list(Professional.objects.filter(tenant=tenant, active=True).order_by("name"))
    recent = AIRun.objects.filter(tenant=tenant, status=AIRun.Status.DONE)
    if own:
        recent = recent.filter(user=request.user)
    return render(request, "barber/assistant.html", {
        "tenant": tenant, "professionals": pros, "own": own, "ai": status(tenant),
        "can_week": request.user.is_superuser or request.user.role in MANAGERS,
        "today": timezone.localdate(), "recent": recent[:8],
        "customers_url": "/app/agenda/clientes-rapido/" if not own else "",
        "own_customers": list(_customers(request, tenant, own).order_by("name").values("pk", "name")[:1500]) if own else [],
    })


@login_required
@require_POST
def run_start(request):
    tenant, own = _context(request)
    feature = request.POST.get("feature")
    refresh = request.POST.get("refresh") == "1"
    try:
        if feature == "customer":
            customer = get_object_or_404(_customers(request, tenant, own), pk=request.POST.get("customer"))
            facts, subject = ai_facts.customer_facts(tenant, customer), f"c{customer.pk}"
        elif feature == "day":
            day = date.fromisoformat(request.POST.get("date") or timezone.localdate().isoformat())
            pro = own
            if not own and request.POST.get("professional"):
                pro = get_object_or_404(Professional, tenant=tenant, pk=request.POST.get("professional"))
            facts, subject = ai_facts.day_facts(tenant, day, pro), f"d{day:%Y%m%d}-{pro.pk if pro else 'all'}"
        elif feature == "week":
            if own or not (request.user.is_superuser or request.user.role in MANAGERS):
                raise PermissionDenied
            facts, subject = ai_facts.week_facts(tenant), f"w{timezone.localdate():%Y%m%d}"
        else:
            return JsonResponse({"error": "Escolha uma análise."}, status=400)
        run = start(tenant, request.user, feature, subject, facts, refresh=refresh)
    except AIUnavailable as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    except ValueError:
        return JsonResponse({"error": "Data inválida."}, status=400)
    return JsonResponse(_payload(run))


def _payload(run):
    return {"id": run.pk, "status": run.status, "output": run.output, "error": run.error,
            "feature": run.get_feature_display(), "facts": run.facts,
            "created": timezone.localtime(run.created_at).strftime("%d/%m %H:%M")}


@login_required
@never_cache
def run_status(request, pk):
    tenant, own = _context(request)
    runs = AIRun.objects.filter(tenant=tenant)
    if own:
        runs = runs.filter(user=request.user)
    return JsonResponse(_payload(get_object_or_404(runs, pk=pk)))


# ---------------- Master ----------------
class ProviderForm(forms.ModelForm):
    api_key = forms.CharField(label="Chave de API", required=False, widget=forms.PasswordInput(render_value=False),
                              help_text="Deixe em branco para manter a atual. Ollama não precisa de chave.")

    class Meta:
        model = AIProvider
        fields = ["tenant", "kind", "base_url", "model", "priority", "active"]
        labels = {"tenant": "Empresa (vazio = todas)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tenant"].queryset = Tenant.objects.filter(deleted_at__isnull=True).order_by("name")
        self.fields["tenant"].required = False

    def save(self, commit=True):
        row = super().save(commit=False)
        if self.cleaned_data.get("api_key"):
            row.set_key(self.cleaned_data["api_key"])
        if commit:
            row.save()
        return row


def _require_master(request):
    if not request.user.is_superuser or getattr(request, "support_actor", None):
        raise PermissionDenied


@login_required
@never_cache
def master_ai(request):
    _require_master(request)
    action = request.POST.get("action") if request.method == "POST" else ""
    editing = AIProvider.objects.filter(pk=request.GET.get("provedor") or request.POST.get("provider_id") or 0).first()
    form = ProviderForm(request.POST if action == "provider" else None, instance=editing)
    if action == "provider" and form.is_valid():
        form.save()
        messages.success(request, "Provedor de IA salvo.")
        return redirect("master-ai")
    if action == "test":
        from .ai_client import AIProviderError, generate
        provider = get_object_or_404(AIProvider, pk=request.POST.get("provider_id"))
        try:
            result = generate(provider, "Responda em português.", "Diga apenas: IA funcionando.", max_tokens=20)
            messages.success(request, f"{provider}: “{result.text.strip()[:80]}”")
        except AIProviderError as exc:
            messages.error(request, f"{provider}: {exc}")
        return redirect("master-ai")
    if action == "pull":
        from .tasks import pull_ollama_model
        provider = get_object_or_404(AIProvider, pk=request.POST.get("provider_id"), kind="ollama")
        pull_ollama_model.delay(provider.pk)
        messages.success(request, f"Download do modelo {provider.model} iniciado. Leva alguns minutos; depois use Testar.")
        return redirect("master-ai")
    if action == "delete":
        AIProvider.objects.filter(pk=request.POST.get("provider_id")).delete()
        messages.success(request, "Provedor removido.")
        return redirect("master-ai")
    if action == "allowance":
        tenant = get_object_or_404(Tenant, pk=request.POST.get("tenant_id"))
        raw = (request.POST.get("monthly_limit") or "").strip()
        AIAllowance.objects.update_or_create(tenant=tenant, defaults={
            "enabled": request.POST.get("enabled") == "1",
            "monthly_limit": int(raw) if raw.isdigit() else None})
        messages.success(request, f"IA de {tenant.name} atualizada.")
        return redirect("master-ai")
    start_month = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    tenants = [t for t in Tenant.objects.filter(deleted_at__isnull=True).annotate(
        ai_used=Count("ai_runs", filter=Q(ai_runs__created_at__gte=start_month) & ~Q(ai_runs__status="failed"))
    ).order_by("name") if is_barber_business(t)]
    allowances = {a.tenant_id: a for a in AIAllowance.objects.all()}
    from django.conf import settings
    rows = [{"tenant": t, "used": t.ai_used, "allow": allowances.get(t.pk)} for t in tenants]
    from .ai_service import ensure_global_provider
    ensure_global_provider()
    return render(request, "barber/master_ai.html", {
        "providers": AIProvider.objects.select_related("tenant").order_by("tenant_id", "priority", "pk"),
        "form": form, "editing": editing, "rows": rows, "default_limit": settings.AI_DEFAULT_MONTHLY_LIMIT,
        "failed": AIRun.objects.filter(status="failed").select_related("tenant")[:10],
    })
