from datetime import date

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from core.audit import append_audit
from . import features
from .common import clinic_tenant
from .models import ClinicFiscalSettings, ClinicInvoice, ProfessionalCertificate
from .ops_views import _dec


class FiscalForm(forms.ModelForm):
    class Meta:
        model = ClinicFiscalSettings
        fields = ["environment", "document", "legal_name", "municipality_code", "regime", "service_code",
                  "municipal_service_code", "service_description", "series"]
        help_texts = {"service_code": "Confirme com a contabilidade (ex.: odontologia).",
                      "municipality_code": "7 dígitos, ex.: Recife 2611606."}

    def clean_document(self):
        from billing.nfse_national import digits, valid_document
        value = digits(self.cleaned_data["document"])
        if len(value) != 14 or not valid_document(value):
            raise forms.ValidationError("CNPJ inválido.")
        return value

    def clean(self):
        data = super().clean()
        import re
        if data.get("municipality_code") and not re.fullmatch(r"\d{7}", data["municipality_code"]):
            self.add_error("municipality_code", "Use os 7 dígitos do código IBGE.")
        if data.get("service_code") and not re.fullmatch(r"\d{6}", data["service_code"]):
            self.add_error("service_code", "Use os 6 dígitos do código de tributação nacional.")
        return data


@login_required
@never_cache
def nfse(request):
    tenant = clinic_tenant(request, feature="nfse", permission="caixa")
    manager = features.is_manager(request.user)
    config = ClinicFiscalSettings.objects.filter(tenant=tenant).first()
    form = FiscalForm(request.POST if request.POST.get("action") == "settings" else None, instance=config or ClinicFiscalSettings(tenant=tenant))
    if request.method == "POST":
        action = request.POST.get("action")
        from .nfse import emit, save_certificate
        try:
            if action == "settings":
                if not manager:
                    raise PermissionDenied
                if form.is_valid():
                    form.save()
                    messages.success(request, "Dados fiscais salvos.")
                    return redirect("extras-nfse")
            elif action == "certificate":
                if not manager or not config:
                    raise PermissionDenied
                save_certificate(config, request.FILES.get("certificate"), request.POST.get("password", ""))
                append_audit(tenant=tenant, user=request.user, request=request, action="clinic.nfse.certificate", entity_type="Tenant", entity_id=tenant.pk)
                messages.success(request, "Certificado da clínica salvo.")
                return redirect("extras-nfse")
            elif action == "emit":
                if not config or not config.certificate_encrypted:
                    raise ValidationError("Complete os dados fiscais e o certificado antes de emitir.")
                customer = None
                if request.POST.get("customer"):
                    from healthcare.patient_record import shared_patients
                    customer = get_object_or_404(shared_patients(request.user), pk=request.POST["customer"], tenant=tenant)
                invoice = ClinicInvoice.objects.create(
                    tenant=tenant, customer=customer, amount=_dec(request.POST.get("amount")), environment=config.environment,
                    description=(request.POST.get("description") or config.service_description).strip()[:600],
                    service_date=date.fromisoformat(request.POST.get("service_date") or timezone.localdate().isoformat()),
                    created_by=request.user)
                invoice = emit(invoice, request.user)
                if invoice.status == "authorized":
                    messages.success(request, f"NFS-e nº {invoice.number} autorizada.")
                else:
                    messages.error(request, invoice.error or "Não foi possível emitir agora.")
                return redirect("extras-nfse")
            elif action == "retry":
                invoice = get_object_or_404(ClinicInvoice, pk=request.POST.get("invoice") or 0, tenant=tenant)
                invoice = emit(invoice, request.user)
                (messages.success if invoice.status == "authorized" else messages.error)(
                    request, f"NFS-e nº {invoice.number} autorizada." if invoice.status == "authorized" else invoice.error)
                return redirect("extras-nfse")
            else:
                raise PermissionDenied
        except ValueError:
            messages.error(request, "Data inválida.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        if action != "settings":
            return redirect("extras-nfse")
    from healthcare.patient_record import shared_patients
    return render(request, "clinicextras/nfse.html", {
        "config": config, "form": form, "manager": manager, "today": timezone.localdate(),
        "rows": ClinicInvoice.objects.filter(tenant=tenant).select_related("customer")[:200],
        "patients": shared_patients(request.user).filter(tenant=tenant, active=True).order_by("name").values("pk", "name")[:2000],
        "preselect": request.GET.get("paciente", ""), "prefill_amount": request.GET.get("valor", ""),
    })


@login_required
@never_cache
def nfse_file(request, pk, kind):
    tenant = clinic_tenant(request, feature="nfse", permission="caixa")
    invoice = get_object_or_404(ClinicInvoice, pk=pk, tenant=tenant, status="authorized")
    from .nfse import file_bytes
    data = file_bytes(invoice, kind)
    if kind not in {"pdf", "xml"} or not data:
        raise Http404
    response = HttpResponse(data, content_type="application/pdf" if kind == "pdf" else "application/xml")
    response["Content-Disposition"] = f'attachment; filename="NFSe-{invoice.number}.{kind}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@never_cache
def icp(request):
    tenant = clinic_tenant(request, feature="assinatura_icp")
    from scheduling.models import Professional
    own = Professional.objects.filter(tenant=tenant, user=request.user, active=True).first()
    if request.method == "POST":
        try:
            if not own:
                raise PermissionDenied("Somente o próprio profissional cadastra o certificado dele.")
            if request.POST.get("action") == "remove":
                ProfessionalCertificate.objects.filter(professional=own).update(active=False)
                messages.success(request, "Certificado desativado. Os próximos documentos saem sem assinatura ICP-Brasil.")
            else:
                if request.POST.get("authorize") != "on":
                    raise ValidationError("Confirme que o certificado é seu e autoriza o uso para assinar seus documentos.")
                from .icp import save_certificate
                row = save_certificate(tenant=tenant, professional=own, user=request.user, upload=request.FILES.get("certificate"),
                                       password=request.POST.get("password", ""))
                append_audit(tenant=tenant, user=request.user, request=request, action="clinic.icp.certificate_saved",
                             entity_type="Professional", entity_id=own.pk, after={"valid_until": row.valid_until.isoformat()})
                messages.success(request, "Certificado salvo. Seus próximos documentos emitidos saem assinados digitalmente.")
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
        return redirect("extras-icp")
    mine = ProfessionalCertificate.objects.filter(professional=own).first() if own else None
    team = ProfessionalCertificate.objects.filter(tenant=tenant).select_related("professional") if features.is_manager(request.user) else []
    return render(request, "clinicextras/icp.html", {"own": own, "mine": mine, "team": team, "now": timezone.now()})
