from decimal import Decimal
import secrets

from django import forms
from django.db.models import Q
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied,ValidationError
from django.shortcuts import get_object_or_404,redirect,render

from accounts.permissions import require_any_capability
from billing.segment_access import require_feature
from core.barber_reception import is_barber_reception, today_start, unit_customers
from core.unit_scope import selected_unit

from scheduling.models import Customer,Professional
from tenants.models import Tenant,Unit
from .models import CashSession,FinancialTransaction,Product,ProfessionalCommission,Sale
from .services import cancel_sale,close_cash_session,create_sale,open_cash_session,pay_commission


@login_required
def summary(request):
    require_any_capability(request.user,"finance.manage")
    if request.user.role=="reception":
        raise PermissionDenied("A recepção visualiza somente a receita líquida do dia no painel.")
    tenant=_tenant(request)
    from django.db.models import Sum
    from django.utils import timezone
    now=timezone.localtime()
    start=now.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    transactions=FinancialTransaction.objects.filter(tenant=tenant,status=FinancialTransaction.Status.PAID,paid_at__gte=start)
    gross=transactions.filter(type=FinancialTransaction.Type.INCOME).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    expenses=transactions.filter(type=FinancialTransaction.Type.EXPENSE).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    return render(request,"finance/summary.html",{"tenant":tenant,"gross":gross,"expenses":expenses,
        "net":gross-expenses,"transactions":transactions.select_related("category").order_by("-paid_at")[:100],
        "month":start.strftime("%m/%Y")})


def _tenant(request):
    if request.user.tenant_id:
        require_feature(request.user.tenant,"products" if request.path.startswith("/app/financeiro/pdv/") else "finance")
        return request.user.tenant
    if request.user.is_superuser:
        tid=request.session.get("portal_tenant_id")
        if tid:
            return Tenant.objects.filter(pk=tid).first()
    raise PermissionDenied("Selecione uma empresa.")


class SaleForm(forms.Form):
    idempotency_key=forms.CharField(required=False,widget=forms.HiddenInput)
    product=forms.ModelChoiceField(queryset=Product.objects.none(),label="Produto")
    quantity=forms.DecimalField(min_value=Decimal("0.001"),decimal_places=3,max_digits=12,initial=1)
    unit_price=forms.DecimalField(required=False,min_value=0,decimal_places=2,max_digits=12,label="Preço unitário")
    item_discount=forms.DecimalField(required=False,min_value=0,decimal_places=2,max_digits=12,initial=0,label="Desconto do item")
    sale_discount=forms.DecimalField(required=False,min_value=0,decimal_places=2,max_digits=12,initial=0,label="Desconto da venda")
    payment_method=forms.CharField(max_length=40,label="Pagamento")
    customer=forms.ModelChoiceField(queryset=Customer.objects.none(),required=False,label="Cliente")
    professional=forms.ModelChoiceField(queryset=Professional.objects.none(),required=False,label="Profissional")
    unit=forms.ModelChoiceField(queryset=Unit.objects.none(),required=False,label="Unidade")
    def __init__(self,*args,tenant=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["product"].queryset=Product.objects.filter(tenant=tenant,active=True,kind="retail").order_by("name")
        self.fields["customer"].queryset=Customer.objects.filter(tenant=tenant,active=True).order_by("name")
        self.fields["professional"].queryset=Professional.objects.filter(tenant=tenant,active=True).order_by("name")
        self.fields["unit"].queryset=Unit.objects.filter(tenant=tenant,active=True).order_by("name")


class CashOpenForm(forms.Form):
    unit=forms.ModelChoiceField(queryset=Unit.objects.none(),required=False)
    opening_amount=forms.DecimalField(min_value=0,decimal_places=2,max_digits=12,initial=0,label="Valor inicial")
    notes=forms.CharField(required=False,widget=forms.Textarea(attrs={"rows":2}))
    def __init__(self,*args,tenant=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["unit"].queryset=Unit.objects.filter(tenant=tenant,active=True)


@login_required
def pos(request):
    front_desk = is_barber_reception(request.user)
    if not front_desk:
        require_any_capability(request.user,"finance.manage")
    tenant=_tenant(request)
    unit = selected_unit(request, tenant) if front_desk else None
    form=SaleForm(
        request.POST or None,tenant=tenant,
        initial={"idempotency_key":"sale-"+secrets.token_urlsafe(24)} if request.method!="POST" else None,
    )
    sales = Sale.objects.filter(tenant=tenant)
    if front_desk:
        form.fields["unit"].queryset = Unit.objects.filter(pk=unit.pk)
        form.fields["unit"].initial = unit
        form.fields["unit"].disabled = True
        form.fields["customer"].queryset = unit_customers(form.fields["customer"].queryset, unit)
        form.fields["professional"].queryset = form.fields["professional"].queryset.filter(unit=unit)
        form.fields["product"].queryset = form.fields["product"].queryset.filter(Q(unit=unit) | Q(unit__isnull=True))
        for field in ("unit_price", "item_discount", "sale_discount"):
            form.fields.pop(field)
        sales = sales.filter(unit=unit, created_at__gte=today_start(tenant))
    if request.method=="POST" and form.is_valid():
        d=form.cleaned_data
        try:
            sale=create_sale(
                tenant=tenant,user=request.user,
                items=[{"product_id":d["product"].pk,"quantity":d["quantity"],
                        "unit_price":d["unit_price"] if d.get("unit_price") is not None else d["product"].sale_price,
                        "discount":d.get("item_discount") or 0}],
                payment_method=d["payment_method"],unit=d["unit"],
                customer=d["customer"],professional=d["professional"],
                discount=d.get("sale_discount") or 0,
                idempotency_key=d.get("idempotency_key") or "sale-"+secrets.token_urlsafe(24),
            )
            messages.success(request,f"Venda #{sale.pk} concluída.")
            return redirect("finance-pos")
        except ValidationError as exc: form.add_error(None,exc)
    return render(request,"finance/pos.html",{
        "form":form,"sales":sales.select_related("customer","professional").order_by("-created_at")[:80],
        "barber_front_desk":front_desk,
    })


@login_required
def sale_cancel(request,pk):
    require_any_capability(request.user,"finance.manage")
    if request.user.role=="reception":
        raise PermissionDenied("Cancelamentos de vendas exigem autorização da gestão.")
    if request.method!="POST": raise PermissionDenied
    tenant=_tenant(request)
    sale=get_object_or_404(Sale,pk=pk,tenant=tenant)
    try:
        cancel_sale(sale=sale,user=request.user,reason=request.POST.get("reason","Cancelamento operacional"))
        messages.success(request,"Venda cancelada e estoque estornado.")
    except ValidationError as exc: messages.error(request,str(exc))
    return redirect("finance-pos")


@login_required
def cash(request):
    front_desk = is_barber_reception(request.user)
    if not front_desk:
        require_any_capability(request.user,"finance.manage")
        if request.user.role=="reception":
            raise PermissionDenied("A recepção não possui acesso à gestão do caixa.")
    tenant=_tenant(request)
    from healthcare.navigation import dental_workspace
    if request.method=="GET" and dental_workspace(tenant):
        return redirect("clinic-cash-panel")  # clínica odontológica: um só caixa, o Caixa do dia
    from .advanced_services import move_cash,cash_balance
    unit=selected_unit(request,tenant)
    open_session=CashSession.objects.filter(tenant=tenant,unit=unit,status=CashSession.Status.OPEN).select_related("unit","opened_by").first()
    form=CashOpenForm(request.POST or None,tenant=tenant)
    history = CashSession.objects.filter(tenant=tenant)
    if front_desk:
        form.fields["unit"].queryset = Unit.objects.filter(pk=unit.pk)
        form.fields["unit"].initial = unit
        form.fields["unit"].disabled = True
        history = history.filter(unit=unit, opened_at__gte=today_start(tenant))
    if request.method=="POST":
        action=request.POST.get("action")
        if front_desk and action not in {"open", "close"}:
            raise PermissionDenied("A recepção pode abrir e fechar o caixa do dia.")
        try:
            if action=="open" and form.is_valid():
                opened=open_cash_session(tenant=tenant,user=request.user,**form.cleaned_data)
                if opened.unit_id:
                    request.session[f"operation_unit_{tenant.pk}"]=opened.unit_id
                messages.success(request,"Caixa aberto.")
            elif action=="movement" and open_session:
                move_cash(session=open_session,user=request.user,kind=request.POST.get("kind"),amount=request.POST.get("amount"),reason=request.POST.get("reason", ""),key=request.POST.get("key", ""))
                messages.success(request,"Movimento de dinheiro registrado.")
            elif action=="close" and open_session:
                amount = request.POST.get("closing_amount")
                if front_desk:
                    amount = forms.DecimalField(min_value=0, max_digits=12, decimal_places=2).clean(amount)
                close_cash_session(session=open_session,user=request.user,closing_amount=amount,notes=request.POST.get("notes",""))
                messages.success(request,"Caixa fechado e conferido.")
        except (ValidationError,ValueError) as exc: messages.error(request,str(exc))
        return redirect("finance-cash")
    return render(request,"finance/cash.html",{
        "session":open_session,"form":form,"cash_balance":cash_balance(open_session) if open_session else None,"movement_key":secrets.token_urlsafe(24),
        "history":history.select_related("unit").order_by("-opened_at")[:50], "barber_front_desk":front_desk,
    })


@login_required
def commissions(request):
    require_any_capability(request.user,"finance.manage")
    if request.user.role=="reception":
        raise PermissionDenied("A recepção não possui acesso às comissões.")
    tenant=_tenant(request)
    if request.method=="POST":
        row=get_object_or_404(ProfessionalCommission,pk=request.POST.get("commission"),tenant=tenant)
        try:
            pay_commission(commission=row,user=request.user)
            messages.success(request,"Comissão marcada como paga e despesa registrada.")
        except ValidationError as exc: messages.error(request,str(exc))
        return redirect("finance-commissions")
    return render(request,"finance/commissions.html",{
        "rows":ProfessionalCommission.objects.filter(tenant=tenant).select_related("professional").order_by("-created_at")[:200]
    })
