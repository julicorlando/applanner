from datetime import timedelta
from decimal import Decimal
import hashlib
from secrets import token_hex

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model,login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404,redirect,render
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.utils.formats import number_format
from django.utils.text import slugify

from accounts.models import PlatformRole,UserRole
from tenants.models import Tenant,Unit,TenantOnboarding
from .models import Module,ModuleRequest,Plan,Subscription,SubscriptionHistory,TenantModuleAddon,PixCharge,Payment,PaymentGateway
from .payment_services import create_platform_subscription,create_platform_pix_charge,platform_provider
from .module_services import cancel_module_addon,module_monthly_price,request_module
from .barber_plan import (
    ADDITIONAL_UNIT_MONTHLY_PRICE, ADDITIONAL_UNIT_PRICE_KEY, CATEGORY_PLANS,
    TATTOO_PLAN_SLUG, UNIT_PLAN_SLUGS, included_unit_pricing, start_barber_unit_billing,
)
from commercial.models import Proposal
from applanner.transactional_email import account_values,queue_email

User=get_user_model()


def _price(plan,cycle):
    from .commercial_pricing import cycle_price
    return cycle_price(plan,cycle)


def _unique_slug(name):
    base=slugify(name)[:100] or "empresa"
    slug=base
    index=2
    while Tenant.objects.filter(slug=slug).exists():
        suffix=f"-{index}"
        slug=(base[:120-len(suffix)]+suffix)
        index+=1
    return slug


SEGMENT_CATEGORIES={"barbearia":{"barbearia","salao"},"tatuagem":{"tatuagem"},"arena":{"arena"},"auto":{"auto"},"saude":{"clinica"},"fisioterapia":{"clinica"},"physiotherapy":{"clinica"}}


def is_physiotherapy_plan(plan):
    return bool(plan and (
        "fisio" in (plan.slug or "").lower()
        or "fisio" in (plan.name or "").lower()
        or "physiotherap" in (plan.slug or "").lower()
        or "physiotherap" in (plan.name or "").lower()
    ))


def healthcare_plan_allowed(plan):
    if not plan or plan.slug=="segment-medico":
        return False
    segments=set((plan.features or {}).get("segments", []))
    return bool(segments & {"saude","fisioterapia","physiotherapy"}) or is_physiotherapy_plan(plan)


def plan_categories(plan,choices):
    segments=(plan.features or {}).get("segments")
    allowed=None if segments is None else set().union(*(SEGMENT_CATEGORIES.get(segment,set()) for segment in segments))
    if allowed is not None and is_physiotherapy_plan(plan):
        allowed.add("clinica")
    return [(key,label) for key,label in choices if not key or allowed is None or key in allowed]


class SignupForm(forms.Form):
    price_quote=forms.CharField(required=False,widget=forms.HiddenInput)
    proposal_token=forms.CharField(required=False,max_length=32,widget=forms.HiddenInput)
    plan=forms.ModelChoiceField(queryset=Plan.objects.none(),label="Plano")
    billing_cycle=forms.ChoiceField(choices=Subscription.BillingCycle.choices,label="Ciclo")
    payment_method=forms.ChoiceField(
        choices=[("card","Cartão · assinatura automática"),("pix","Pix · pagamento por ciclo")],
        required=False,initial="card",label="Como deseja pagar",
    )
    business_name=forms.CharField(max_length=150,label="Nome do negócio")
    postal_code=forms.CharField(max_length=10,label="CEP da empresa",
        help_text="Usaremos o CEP para posicionar sua unidade no Explorar e mostrar sua empresa para clientes próximos.")
    category=forms.CharField(max_length=60,label="Segmento",widget=forms.Select(choices=[
        ("","Selecione"),("barbearia","Barbearia"),("salao","Salão de beleza"),
        ("tatuagem","Estúdio de tatuagem"),("estetica","Estética"),("auto","Lava-jato e automotivo"),
        ("arena","Arena e quadras"),
        ("servicos","Outros serviços"),
    ]))
    owner_name=forms.CharField(max_length=150,label="Seu nome")
    email=forms.EmailField(label="E-mail")
    payment_email=forms.EmailField(required=False,label="E-mail de quem pagará (se diferente)",
        help_text="Preencha somente se outra pessoa for responsável pelo pagamento.")
    phone=forms.CharField(max_length=32,required=False,label="Telefone")
    password=forms.CharField(widget=forms.PasswordInput,label="Senha")
    password_confirm=forms.CharField(widget=forms.PasswordInput,label="Confirmar senha")

    def __init__(self,*args,selected_plan=None,**kwargs):
        super().__init__(*args,**kwargs)
        from contenthub.models import PlatformHomepage
        platform=PlatformHomepage.objects.filter(pk=1).first()
        medical_available=bool(platform and platform.medical_segment_visible and Plan.objects.filter(
            slug="segment-medico",active=True,public_visible=True
        ).exists())
        # Fisioterapia e outros planos de saude independem da vitrine do plano medico.
        other_health_available=any(
            healthcare_plan_allowed(candidate)
            for candidate in Plan.objects.filter(
                active=True,public_visible=True,is_custom=False
            ).exclude(slug="segment-medico")
        )
        if medical_available or other_health_available:
            self.fields["category"].widget.choices=[
                *self.fields["category"].widget.choices,("clinica","Médico / Clínica")
            ]
        self.fields["plan"].queryset=Plan.objects.filter(
            active=True,public_visible=True,is_custom=False
        ).order_by("sort_order","name")
        self.category_options=list(self.fields["category"].widget.choices)
        if selected_plan:
            self.fields["plan"].initial=selected_plan
            self.fields["category"].widget.choices=plan_categories(selected_plan,self.category_options)

    def clean_postal_code(self):
        import re
        value=re.sub(r"\D","",self.cleaned_data["postal_code"])
        if len(value)!=8:
            raise forms.ValidationError("Informe um CEP brasileiro com 8 dígitos.")
        return value

    def clean_email(self):
        email=self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("Já existe uma conta com este e-mail.")
        return email

    def clean(self):
        data=super().clean()
        plan=data.get("plan")
        token=data.get("proposal_token")
        if token:
            proposal=Proposal.objects.filter(public_token=token,status=Proposal.Status.CONVERTED,
                tenant__isnull=True).first()
            if (not proposal or not plan or proposal.plan_id!=plan.pk
                or proposal.expires_at and proposal.expires_at<=timezone.now()
                or proposal.final_price<=0):
                self.add_error("plan","A proposta não está disponível para este plano. Solicite um novo link ao Comercial.")
            elif data.get("billing_cycle")!=Subscription.BillingCycle.MONTHLY:
                self.add_error("billing_cycle","Esta proposta é mensal. Escolha o ciclo mensal.")
            elif proposal.customer_email and proposal.customer_email.lower()!=str(data.get("email") or "").lower():
                self.add_error("email","Use o e-mail indicado na proposta.")
            else:
                current=set(plan.module_links.filter(enabled=True,module__active=True).values_list("module__name",flat=True))
                if current!=set(proposal.modules or []):
                    self.add_error("plan","O catálogo deste plano mudou. Solicite a atualização da proposta.")
        if data.get("price_quote") and plan and data.get("billing_cycle") and not token:
            from django.core import signing
            from .commercial_pricing import quote_payload
            try:
                quoted=signing.loads(data["price_quote"],salt="subscription-offer",max_age=3600)
                if quoted!=quote_payload(plan,data["billing_cycle"]):
                    raise signing.BadSignature("Condições alteradas")
            except signing.BadSignature:
                self.add_error("plan","As condições do plano mudaram ou a cotação expirou. Confira os valores atualizados antes de continuar.")
        category=(data.get("category") or "").lower()
        if category=="clinica":
            from contenthub.models import PlatformHomepage
            platform=PlatformHomepage.objects.filter(pk=1).first()
            medical_visible=bool(platform and platform.medical_segment_visible)
            # A restricao de lancamento vale somente para o plano medico, nao
            # para Fisioterapia ou outro plano ativo com segmento saude.
            is_other_health_plan=bool(
                plan and plan.slug!="segment-medico"
                and healthcare_plan_allowed(plan)
                and plan.active and plan.public_visible and not plan.is_custom
            )
            if not is_other_health_plan and (
                not medical_visible or not Plan.objects.filter(
                    slug="segment-medico",active=True,public_visible=True
                ).exists()
            ):
                self.add_error("category","O segmento Médico / Clínica ainda não está disponível.")
        if plan and category in CATEGORY_PLANS:
            expected = CATEGORY_PLANS[category]
            label = "Estúdio de Tatuagem" if expected == TATTOO_PLAN_SLUG else "Barbearia / Salão"
            if plan.slug == expected:
                if not Module.objects.filter(slug="multiunit", active=True, per_unit_billing=True).exists():
                    self.add_error("plan", f"O plano {label} está temporariamente indisponível.")
            elif not token and self.fields["plan"].queryset.filter(slug=expected).exists():
                self.add_error("plan", f"Selecione {label} para conferir as condições e continuar.")
        if plan and category:
            segment={"barbearia":"barbearia","salao":"barbearia","tatuagem":"tatuagem","auto":"auto",
                     "arena":"arena","clinica":"saude"}.get(category)
            if "segments" in (plan.features or {}) and segment not in plan.features["segments"] and not (
                segment=="saude" and (is_physiotherapy_plan(plan) or bool(set(plan.features["segments"]) & {"fisioterapia","physiotherapy"}))
            ):
                self.add_error("plan","Este plano não inclui o segmento selecionado. Escolha outro plano ou solicite uma proposta personalizada.")
        password=data.get("password") or ""
        if password and password!=data.get("password_confirm"):
            self.add_error("password_confirm","As senhas não conferem.")
        if password:
            try:
                validate_password(password)
            except ValidationError as exc:
                self.add_error("password",exc)
        return data


def plans(request):
    from contenthub.models import PlatformHomepage
    platform=PlatformHomepage.objects.filter(pk=1).first()
    medical_visible=bool(platform and platform.medical_segment_visible)
    rows=Plan.objects.filter(
        active=True,public_visible=True,is_custom=False
    )
    if not medical_visible:
        rows=rows.exclude(slug="segment-medico")
    rows=rows.prefetch_related("module_links__module").order_by("sort_order","name")
    cards=[]
    for plan in rows:
        modules=[
            link.module for link in plan.module_links.all()
            if link.enabled and link.module.active
        ]
        from .commercial_pricing import offer
        cards.append({"plan":plan,"modules":modules,"offer":offer(plan,"monthly")})
    medical=Plan.objects.filter(slug="segment-medico").first() if medical_visible else None
    catalog={module.pk:module for card in cards for module in card["modules"]}
    comparison=[{"label":module.name,"values":["Incluído" if module in card["modules"] else "Não incluído" for card in cards]}
                for module in sorted(catalog.values(),key=lambda item:(item.sort_order,item.name))]
    arena_cards=["arena" in (card["plan"].features or {}).get("segments",[]) for card in cards]
    def arena_limit(plan,key):
        value=(plan.features or {}).get(key)
        if value==0 and not isinstance(value,bool):
            return "Sem limite"
        return str(value) if value is not None else "Consultar"
    comparison.append({"label":"Profissionais","values":["Não se aplica" if arena else str((card["plan"].features or {}).get("professionals","Consultar")) for card,arena in zip(cards,arena_cards)]})
    if any(arena_cards):
        for key,label in (("courts","Quadras"),("reservations","Reservas por mês")):
            comparison.append({"label":label,"values":[arena_limit(card["plan"],key) if arena else "Não se aplica" for card,arena in zip(cards,arena_cards)]})
    comparison.append({"label":"Unidades","values":[str((card["plan"].features or {}).get("units","Consultar")) for card in cards]})
    for cycle,label in (("quarterly","Trimestral"),("semiannual","Semestral"),("annual","Anual")):
        comparison.append({"label":f"Ciclo {label.lower()}","values":[f"R$ {number_format(_price(card['plan'],cycle),decimal_pos=2)}" for card in cards]})
    return render(request,"billing/plans.html",{"cards":cards,"medical_plan":medical,"comparison":comparison})


class CustomPlanForm(forms.Form):
    name=forms.CharField(max_length=160,label="Seu nome")
    business_type=forms.CharField(max_length=100,label="Tipo de negócio")
    email=forms.EmailField(label="E-mail")
    phone=forms.CharField(max_length=30,label="Telefone")
    modules=forms.ModelMultipleChoiceField(queryset=Module.objects.none(),widget=forms.CheckboxSelectMultiple,label="Funções desejadas")
    consent=forms.BooleanField(label="Autorizo o contato para receber uma proposta do ApPlanner")

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["modules"].queryset=Module.objects.filter(active=True).order_by("sort_order","name")


def custom_plan(request):
    from commercial.models import Lead
    from growth.attribution import acquisition_context,capture_attribution,record_acquisition

    capture_attribution(request)
    form=CustomPlanForm(request.POST or None)
    if request.method=="POST" and form.is_valid():
        data=form.cleaned_data
        context=acquisition_context(request)
        Lead.objects.create(
            name=data["name"],business_type=data["business_type"],
            email=data["email"],phone=data["phone"],
            source=(context.get("source") or "organic")[:80],
            source_medium=(context.get("medium") or "")[:80],
            source_campaign=(context.get("campaign") or "")[:120],
            referrer_user_id=request.session.get("referral_user_id") or None,
            consent_granted=True,
            consent_at=timezone.now(),consent_version="custom_plan_v1",
            consent_purpose="Contato comercial para proposta de plano personalizado",
            notes="Módulos solicitados: "+", ".join(module.name for module in data["modules"]),
        )
        record_acquisition(request,"Lead",segment=data["business_type"])
        messages.success(request,"Recebemos sua seleção. Nossa equipe entrará em contato para montar sua proposta.")
        return redirect("billing-custom-plan")
    return render(request,"billing/custom_plan.html",{"form":form})


def signup(request):
    from growth.attribution import acquisition_context,capture_attribution,record_acquisition
    capture_attribution(request)
    plan_id=request.POST.get("plan") if request.method=="POST" else request.GET.get("plan")
    plan_id=plan_id if plan_id and plan_id.isascii() and plan_id.isdigit() and len(plan_id)<=19 and int(plan_id)<=2**63-1 else None
    selected=Plan.objects.filter(
        pk=plan_id,active=True,public_visible=True,is_custom=False
    ).first() if plan_id else None
    proposal=Proposal.objects.filter(public_token=request.GET.get("proposal", "")[:32],
        status=Proposal.Status.CONVERTED,tenant__isnull=True).first() if request.GET.get("proposal") else None
    form=SignupForm(request.POST or None,selected_plan=selected)
    from .commercial_pricing import offer,quote_payload
    from django.core import signing
    plan_conditions=[{"id":str(plan.pk),"name":plan.name,"days":plan.trial_days,"withoutCard":plan.trial_without_card,
        "barber_plan": plan.slug in UNIT_PLAN_SLUGS,
        "additional_unit_monthly_price": ADDITIONAL_UNIT_MONTHLY_PRICE if plan.slug in UNIT_PLAN_SLUGS else None,
        "included_units":(plan.features or {}).get("units",1),"included_professionals":"Não se aplica" if "arena" in (plan.features or {}).get("segments",[]) else (plan.features or {}).get("professionals"),
        "quotes":{cycle:signing.dumps(quote_payload(plan,cycle),salt="subscription-offer") for cycle,_ in Subscription.BillingCycle.choices},
        "offers":{cycle:{"amount":str(offer(plan,cycle)["amount"]),"regular":str(offer(plan,cycle)["regular"]),"months":offer(plan,cycle)["promotion_months"],"saving":str(offer(plan,cycle)["saving"])} for cycle,_ in Subscription.BillingCycle.choices},
        "categories":[{"value":value,"label":label} for value,label in plan_categories(plan,form.category_options)],
        "prices":{cycle:number_format(_price(plan,cycle),decimal_pos=2) for cycle,_ in Subscription.BillingCycle.choices}}
        for plan in form.fields["plan"].queryset]
    if proposal:
        for condition in plan_conditions:
            if condition["id"]==str(proposal.plan_id):
                condition["offers"]["monthly"]={"amount":str(proposal.final_price),"regular":str(proposal.final_price),"months":0,"saving":"0"}
    if request.method!="POST" and request.GET.get("proposal"):
        form.fields["proposal_token"].initial=request.GET["proposal"][:32]
    if request.method=="POST" and form.is_valid():
        data=form.cleaned_data
        plan=data["plan"]
        cycle=data["billing_cycle"]
        now=timezone.now()
        trial_days=int(plan.trial_days or 0)
        trial_end=now+timedelta(days=trial_days) if trial_days else None
        selected_offer=offer(plan,cycle,now)
        contracted=selected_offer["amount"]
        regular=selected_offer["regular"]
        with transaction.atomic():
            proposal=None
            if data.get("proposal_token"):
                proposal=Proposal.objects.select_for_update().filter(
                    public_token=data["proposal_token"],status=Proposal.Status.CONVERTED,
                    tenant__isnull=True,plan=plan,
                ).first()
                if not proposal:
                    form.add_error("plan","Esta proposta já foi contratada ou expirou.")
                    return render(request,"billing/signup.html",{"form":form,"selected_plan":selected,"plan_conditions":plan_conditions})
                contracted=proposal.final_price
                regular=contracted
                selected_offer={"promotion_months":0}
            slug=_unique_slug(data["business_name"])
            tenant=Tenant.objects.create(
                name=data["business_name"],slug=slug,public_slug=slug,
                email=data["email"],phone=data["phone"],category=data["category"],
                status=Tenant.Status.TRIAL if trial_days else Tenant.Status.ACTIVE,
                public_enabled=False,public_booking_enabled=True,
            )
            unit=Unit.objects.create(
                tenant=tenant,name=data["business_name"],is_primary=True,
                postal_code=data["postal_code"],
                email=data["email"],phone=data["phone"],active=True,
            )
            TenantOnboarding.objects.create(tenant=tenant,required=True)
            user=User.objects.create_user(
                email=data["email"],password=data["password"],tenant=tenant,
                first_name=data["owner_name"],role="owner",is_active=True,
            )
            queue_email(tenant,user.email,"account_created",
                account_values(user,base_url=request.build_absolute_uri("/")))
            tenant_admin=PlatformRole.objects.filter(slug="tenant-admin").first()
            if tenant_admin:
                UserRole.objects.get_or_create(user=user,role=tenant_admin)
            snapshot = {
                "base": str(contracted), "regular_base": str(regular), "cycle": cycle,
                "promotion_months": selected_offer["promotion_months"], "features": plan.features,
            }
            if CATEGORY_PLANS.get(data["category"]) == plan.slug:
                snapshot[ADDITIONAL_UNIT_PRICE_KEY] = ADDITIONAL_UNIT_MONTHLY_PRICE
            subscription=Subscription.objects.create(
                tenant=tenant,plan=plan,billing_cycle=cycle,
                contracted_price=contracted,base_contracted_price=contracted,addon_contracted_price=0,
                regular_base_price=regular,commercial_snapshot=snapshot,
                status=Subscription.Status.TRIAL if trial_days else Subscription.Status.PAST_DUE,
                started_at=now,trial_started_at=now if trial_days else None,
                trial_ends_at=trial_end,trial_days_snapshot=trial_days,
                next_billing_at=trial_end or now,
                payment_method=data.get("payment_method") or "card",
            )
            start_barber_unit_billing(subscription)
            if selected_offer["promotion_months"]:
                from dateutil.relativedelta import relativedelta
                from .models import SubscriptionPriceChange
                subscription.promotion_ends_at=(trial_end or now)+relativedelta(months=selected_offer["promotion_months"])
                subscription.save(update_fields=["promotion_ends_at"])
                SubscriptionPriceChange.objects.create(subscription=subscription,new_base_price=regular,effective_at=subscription.promotion_ends_at,reason="promotion")
            if proposal:
                proposal.tenant=tenant
                proposal.save(update_fields=["tenant","updated_at"])
            record_acquisition(request,"CompleteRegistration",tenant=tenant,user=user,segment=data["category"])
            context=acquisition_context(request)
            from commercial.models import Lead
            referrer_id=request.session.get("referral_user_id")
            lead=Lead.objects.create(
                name=data["owner_name"],phone=data["phone"] or "",email=data["email"],
                business_type=data["category"],estimated_value=contracted,
                source=(context.get("source") or "organic")[:80],
                source_medium=(context.get("medium") or "")[:80],
                source_campaign=(context.get("campaign") or "")[:120],
                status=Lead.Status.CONVERTED,
                referrer_user_id=referrer_id if referrer_id else None,
                converted_tenant=tenant,
                consent_granted=True,consent_version="signup_v1",
                consent_purpose="Cadastro e contratação do ApPlanner",
                consent_at=now,
            )
            from engagement.referrals import create_referral_reward_from_signup
            create_referral_reward_from_signup(request,tenant)
            transaction.on_commit(lambda unit_id=unit.pk: __import__(
                "tenants.tasks",fromlist=["geocode_unit_from_postal_code"]
            ).geocode_unit_from_postal_code.delay(unit_id))
        for key in ("referral_code","referral_campaign_id","referral_user_id"):
            request.session.pop(key,None)
        login(request,user,backend="django.contrib.auth.backends.ModelBackend")
        request.session["session_version"]=user.session_version

        needs_payment=(not plan.trial_without_card) or not trial_days
        if needs_payment:
            try:
                payer_email=data.get("payment_email") or user.email
                if data.get("payment_method")=="pix":
                    create_platform_pix_charge(subscription=subscription,payer_email=payer_email)
                    return redirect("billing-subscription-pix")
                remote=create_platform_subscription(
                    subscription=subscription,payer_email=payer_email,
                    back_url=request.build_absolute_uri("/billing/assinatura/"),
                    idempotency_key="signup-"+hashlib.sha256(
                        f"{tenant.pk}|{subscription.pk}|{cycle}|{payer_email}".encode()
                    ).hexdigest()[:56],
                )
                if remote.get("init_point"):
                    return redirect(remote["init_point"])
            except (RuntimeError,ValueError) as exc:
                messages.warning(
                    request,
                    "Conta criada, mas a cobrança ainda não pôde ser iniciada: "+str(exc),
                )
        messages.success(request,"Conta criada. Bem-vindo ao ApPlanner.")
        return redirect("tenant-onboarding")
    return render(request,"billing/signup.html",{"form":form,"selected_plan":selected,"proposal":proposal,"plan_conditions":plan_conditions})


@login_required
def subscription_status(request):
    from .access import eligible_for_payment
    from billing.entitlements import professional_capacity
    from billing.segment_access import segment_enabled
    subscription=(
        Subscription.objects.filter(tenant=request.user.tenant)
        .select_related("plan").order_by("-started_at","-pk").first()
        if request.user.tenant_id else None
    )
    pix_charge=(PixCharge.objects.select_related("payment").filter(
        subscription=subscription,payment__status=Payment.Status.PENDING,
        expires_at__gt=timezone.now(),
    ).order_by("-created_at").first() if subscription else None)
    from operations.models import SupportTicket
    pending_deletion=(SupportTicket.objects.filter(tenant_id=request.user.tenant_id,
        category="account_deletion").exclude(status__in=[SupportTicket.Status.CLOSED,SupportTicket.Status.RESOLVED])
        .order_by("-created_at").first() if request.user.tenant_id else None)

    current_breakdown=None
    payment_history=[]
    if subscription:
        from .breakdown import subscription_charge_breakdown
        current_breakdown=subscription_charge_breakdown(subscription)
        months=current_breakdown["months"]
        catalog_price=_price(subscription.plan,subscription.billing_cycle)
        current_breakdown["catalog_price"]=str(catalog_price)
        current_breakdown["different_catalog_price"]=Decimal(current_breakdown["plan"]["amount"])!=catalog_price

        payment_history=list(
            Payment.objects.filter(
                tenant=subscription.tenant,subscription=subscription,
                purpose="subscription",status=Payment.Status.PAID,
            ).select_related("fiscal_document_request").order_by("-paid_at","-created_at")[:36]
        )
        method_labels={
            "pix":"Pix","card_recurring":"Cartão recorrente",
            "card":"Cartão","subscription":"Assinatura",
        }
        for payment in payment_history:
            moment=payment.paid_at or payment.updated_at
            payment.reference_month=timezone.localtime(moment).date().replace(day=1)
            payment.charge_breakdown=(payment.metadata or {}).get("breakdown") or current_breakdown
            payment.method_label=method_labels.get(
                (payment.metadata or {}).get("method"),
                "Pagamento da assinatura",
            )
            payment.fiscal_request=getattr(payment,"fiscal_document_request",None)

    return render(request,"billing/subscription_status.html",{
        "subscription_payment_required":eligible_for_payment(subscription),
        "can_configure_card":bool(subscription and subscription.payment_method=="card" and not subscription.provider_subscription_id and subscription.status in {"trial","active","past_due"}),
        "can_change_payment_method":bool(subscription and request.user.role=="owner" and subscription.status in {"trial","active","past_due"}),
        "price_changes":subscription.price_changes.exclude(status="cancelled").order_by("effective_at") if subscription else [],
        "barber_unit_price": included_unit_pricing(subscription),
        "unit_usage":{"used":request.user.tenant.units.filter(active=True).count(),"included":(subscription.plan.features or {}).get("units",1),"multiunit":__import__("billing.entitlements",fromlist=["module_enabled"]).module_enabled(request.user.tenant,"multiunit")} if subscription and request.user.tenant_id else None,
        "subscription":subscription,"pix_charge":pix_charge,
        "has_pending_pix":bool(subscription and PixCharge.objects.filter(subscription=subscription,payment__purpose="subscription",payment__status=Payment.Status.PENDING).exists()),
        "professional_capacity":professional_capacity(request.user.tenant,subscription) if request.user.tenant_id and not segment_enabled(request.user.tenant,"arena") else None,
        "pending_deletion":pending_deletion,
        "can_manage":request.user.tenant_id and request.user.role=="owner",
        "can_request_nfe":request.user.tenant_id and request.user.role in {"owner","manager","tenant-admin"},
        "current_breakdown":current_breakdown,
        "payment_history":payment_history,
    })


@login_required
@require_POST
def subscription_payment_method(request):
    if not request.user.tenant_id or request.user.role!="owner":
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Somente o titular pode alterar a forma de pagamento da assinatura.")
    from .payment_method import change_payment_method
    try:
        subscription=change_payment_method(tenant_id=request.user.tenant_id,method=request.POST.get("payment_method"),
            expected_version=int(request.POST.get("payment_method_version","-1")))
    except (RuntimeError,ValueError) as exc:
        messages.error(request,"Não foi possível alterar a forma de pagamento: "+str(exc))
        return redirect("billing-subscription-status")
    if subscription.payment_method=="card":
        messages.success(request,"Cartão selecionado. Configure a autorização no pagamento seguro para ativar a cobrança automática. O período já pago será preservado.")
    else:
        messages.success(request,"Pix selecionado. Os próximos ciclos serão pagos manualmente. O período já pago foi preservado.")
    return redirect("billing-subscription-status")


@login_required
@require_POST
def cancel_platform_subscription(request):
    if not request.user.tenant_id or request.user.role!="owner":
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Somente o titular pode cancelar a assinatura.")
    if not request.user.check_password(request.POST.get("password", "")):
        messages.error(request,"Senha incorreta. A assinatura não foi alterada.")
        return redirect("billing-subscription-status")
    with transaction.atomic():
        subscription=(Subscription.objects.select_for_update().filter(tenant_id=request.user.tenant_id)
                      .order_by("-started_at","-pk").first())
        if not subscription or subscription.status==Subscription.Status.CANCELLED:
            messages.info(request,"Esta assinatura já está cancelada.")
            return redirect("billing-subscription-status")
        if subscription.provider_subscription_id:
            gateway=PaymentGateway.objects.filter(provider="mercadopago",active=True,
                last_test_status=PaymentGateway.TestStatus.VALIDATED).first()
            if not gateway:
                messages.error(request,"Conexão do provedor de cobrança indisponível. Abra um chamado antes de cancelar.")
                return redirect("billing-subscription-status")
            try:
                remote=platform_provider(gateway).cancel_subscription(subscription.provider_subscription_id)
                if remote.get("status") not in {"canceled","cancelled"}:
                    raise RuntimeError("Cancelamento não confirmado pelo provedor de cobrança.")
            except (RuntimeError,ValueError):
                messages.error(request,"O provedor de cobrança não confirmou o cancelamento. Sua assinatura não foi alterada; contate o suporte.")
                return redirect("billing-subscription-status")
        previous=subscription.status
        subscription.status=Subscription.Status.CANCELLED
        subscription.cancelled_at=timezone.now()
        subscription.next_billing_at=None
        subscription.provider_checkout_url=""
        subscription.save(update_fields=["status","cancelled_at","next_billing_at","provider_checkout_url","updated_at"])
        SubscriptionHistory.objects.create(subscription=subscription,tenant=subscription.tenant,
            from_plan=subscription.plan,to_plan=subscription.plan,from_status=previous,
            to_status=subscription.status,reason="Cancelamento solicitado pelo titular")
    messages.success(request,"Assinatura cancelada. Os pagamentos anteriores e seus dados permanecem registrados.")
    return redirect("billing-subscription-status")


@login_required
@require_POST
def request_account_deletion(request):
    if not request.user.tenant_id or request.user.role!="owner":
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Somente o titular pode solicitar a exclusão da conta da empresa.")
    if not request.user.check_password(request.POST.get("password", "")):
        messages.error(request,"Senha incorreta. Nenhuma solicitação foi criada.")
        return redirect("billing-subscription-status")
    from operations.models import BillingSupportRequest,SupportTicket
    from operations.triage import classify_priority
    with transaction.atomic():
        pending=SupportTicket.objects.select_for_update().filter(tenant_id=request.user.tenant_id,
            category="account_deletion").exclude(status__in=[SupportTicket.Status.CLOSED,SupportTicket.Status.RESOLVED]).first()
        if pending:
            BillingSupportRequest.objects.get_or_create(
                ticket=pending,
                defaults={
                    "tenant":request.user.tenant,
                    "user":request.user,
                    "request_type":BillingSupportRequest.RequestType.ACCOUNT_DELETION,
                    "status":BillingSupportRequest.Status.PENDING,
                },
            )
            messages.info(request,f"Solicitação em análise: {pending.protocol}.")
        else:
            ticket=SupportTicket.objects.create(protocol="EX-"+token_hex(8).upper(),
                tenant=request.user.tenant,user=request.user,category="account_deletion",
                subject="Solicitação de exclusão de conta e dados",
                description=(request.POST.get("reason") or "Titular solicitou exclusão da conta.")[:2000],
                priority=classify_priority("privacidade","Solicitação de exclusão de conta",""))
            BillingSupportRequest.objects.create(
                tenant=request.user.tenant,user=request.user,ticket=ticket,
                request_type=BillingSupportRequest.RequestType.ACCOUNT_DELETION,
                status=BillingSupportRequest.Status.PENDING,
            )
            messages.success(request,f"Pedido {ticket.protocol} recebido. A equipe analisará dados, pagamentos e obrigações de conservação antes de concluir a exclusão.")
    return redirect("billing-subscription-status")


@login_required
def subscription_pix(request):
    if not request.user.tenant_id or request.user.role not in {"owner","manager","tenant-admin","reception"}:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Somente o responsável pode iniciar o pagamento da assinatura.")
    subscription=Subscription.objects.filter(tenant=request.user.tenant).order_by("-started_at","-pk").first()
    from .access import eligible_for_payment
    if not eligible_for_payment(subscription):
        messages.error(request,"Não há cobrança pendente para esta assinatura.")
        return redirect("billing-subscription-status")
    if request.method=="POST":
        try:
            payer_email=forms.EmailField().clean(request.POST.get("payment_email") or request.user.email)
            create_platform_pix_charge(subscription=subscription,payer_email=payer_email)
        except (RuntimeError,ValueError,ValidationError) as exc:
            messages.error(request,"Não foi possível gerar o Pix: "+str(exc))
            return redirect("billing-subscription-status")
        return redirect("billing-subscription-pix")
    charge=PixCharge.objects.select_related("payment").filter(
        subscription=subscription,payment__status=Payment.Status.PENDING,
        expires_at__gt=timezone.now(),
    ).order_by("-created_at").first()
    if not charge:
        return redirect("billing-subscription-status")
    return render(request,"billing/subscription_pix.html",{"charge":charge,"subscription":subscription})


@login_required
@require_POST
def subscription_pix_refresh(request):
    if not request.user.tenant_id or request.user.role not in {"owner","manager","tenant-admin","reception"}:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Somente o responsável pode verificar o pagamento da assinatura.")
    subscription=Subscription.objects.filter(tenant_id=request.user.tenant_id).order_by("-started_at","-pk").first()
    charge=PixCharge.objects.filter(tenant_id=request.user.tenant_id,subscription=subscription,
        payment__status=Payment.Status.PENDING,payment__purpose="subscription").order_by("-created_at").first()
    if not charge:
        messages.info(request,"Não há Pix pendente para verificar.")
    else:
        try:
            from .pix_reconciliation import reconcile_pix_charge
            if reconcile_pix_charge(charge.pk):
                messages.success(request,"Pix confirmado pelo Mercado Pago. Seu plano e pagamento foram atualizados.")
            else:
                messages.info(request,"O Mercado Pago ainda não confirmou este Pix. Aguarde e verifique novamente; não é necessário pagar de novo.")
        except (RuntimeError,ValueError) as exc:
            messages.error(request,"Não foi possível consultar o Pix agora: "+str(exc))
    return redirect("billing-subscription-status")


@login_required
def subscription_checkout(request):
    if request.method!="POST":
        return redirect("billing-subscription-status")
    if not request.user.tenant_id or request.user.role not in {"owner","manager"}:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Somente o responsável pode iniciar o pagamento da assinatura.")
    subscription=Subscription.objects.filter(tenant=request.user.tenant).order_by("-started_at","-pk").first()
    from .access import eligible_for_payment
    if not eligible_for_payment(subscription) and not (subscription and subscription.payment_method=="card" and subscription.status=="active" and not subscription.provider_subscription_id):
        messages.error(request,"Não há cobrança pendente para esta assinatura.")
        return redirect("billing-subscription-status")
    if PixCharge.objects.filter(subscription=subscription,payment__purpose="subscription",payment__status=Payment.Status.PENDING,expires_at__gt=timezone.now()).exists():
        messages.info(request,"Já existe um Pix pendente. Confira o código antes de iniciar outra cobrança.")
        return redirect("billing-subscription-pix")
    if subscription.provider_subscription_id:
        if subscription.provider_checkout_url.startswith("https://"):
            return redirect(subscription.provider_checkout_url)
        messages.info(request,"Já existe uma autorização de cobrança iniciada. Entre em contato com o suporte se precisar de um novo link.")
        return redirect("billing-subscription-status")
    try:
        payer_email=forms.EmailField().clean(request.POST.get("payment_email") or request.user.email)
        remote=create_platform_subscription(
            subscription=subscription,payer_email=payer_email,
            back_url=request.build_absolute_uri("/billing/assinatura/"),
            idempotency_key=f"customer-checkout-{subscription.pk}-v{subscription.payment_method_version}-"+hashlib.sha256(payer_email.encode()).hexdigest()[:16],
        )
    except (RuntimeError,ValueError,ValidationError) as exc:
        messages.error(request,"Não foi possível iniciar o pagamento: "+str(exc))
        return redirect("billing-subscription-status")
    url=remote.get("init_point") or ""
    if url.startswith("https://"):
        return redirect(url)
    messages.error(request,"O provedor não disponibilizou um link seguro de pagamento.")
    return redirect("billing-subscription-status")


@login_required
def subscription_modules(request):
    if not request.user.tenant_id:
        messages.error(request,"Selecione uma empresa.")
        return redirect("billing-subscription-status")
    tenant=request.user.tenant
    subscription=Subscription.objects.filter(tenant=tenant).select_related("plan").order_by("-started_at","-pk").first()
    if not subscription:
        messages.error(request,"Assinatura não encontrada.")
        return redirect("billing-subscription-status")
    if request.method=="POST":
        action=request.POST.get("action")
        try:
            if action=="request":
                module=get_object_or_404(Module,pk=request.POST.get("module"),active=True)
                row=request_module(tenant=tenant,module=module,user=request.user,note=request.POST.get("note",""),quantity=int(request.POST.get("quantity","1")))
                messages.success(request,f"Solicitação de {row.module.name} enviada ao Master.")
            elif action=="cancel":
                addon=get_object_or_404(TenantModuleAddon,pk=request.POST.get("addon"),tenant=tenant)
                cancel_module_addon(addon=addon,user=request.user)
                messages.success(request,"Módulo adicional cancelado e assinatura atualizada.")
            else:
                raise ValidationError("Ação inválida.")
        except (ValidationError,RuntimeError,ValueError) as exc:
            messages.error(request,str(exc))
        return redirect("billing-subscription-modules")

    plan_module_ids=set(
        subscription.plan.module_links.filter(enabled=True).values_list("module_id",flat=True)
    )
    active_ids=set(
        TenantModuleAddon.objects.filter(
            tenant=tenant,status=TenantModuleAddon.Status.ACTIVE
        ).values_list("module_id",flat=True)
    )
    pending_ids=set(
        ModuleRequest.objects.filter(
            tenant=tenant,status__in=[
                ModuleRequest.Status.PENDING,ModuleRequest.Status.APPROVED,
                ModuleRequest.Status.AWAITING_PAYMENT,ModuleRequest.Status.PAYMENT_FAILED,
            ]
        ).values_list("module_id",flat=True)
    )
    repeatable_ids=set(Module.objects.filter(slug__in=["professional-extra","dental-professional-extra"]).values_list("pk",flat=True))
    blocked_ids=(plan_module_ids|active_ids)-repeatable_ids
    available=list(Module.objects.filter(
        active=True,addon_sellable=True
    ).exclude(pk__in=blocked_ids|pending_ids).order_by("sort_order","name"))
    for module in available:
        module.current_monthly_price=module_monthly_price(module,tenant)
        from .breakdown import subscription_charge_breakdown,CYCLE_MONTHS
        module.projected_cycle_total=(Decimal(subscription_charge_breakdown(subscription)["total"])+module.current_monthly_price*CYCLE_MONTHS[subscription.billing_cycle]).quantize(Decimal("0.01"))
        module.current_unit_count=tenant.units.filter(active=True).count() if module.per_unit_billing else None
        if module.slug=="professional-extra":
            active_extra=TenantModuleAddon.objects.filter(
                tenant=tenant,module=module,status=TenantModuleAddon.Status.ACTIVE
            ).first()
            module.current_extra_quantity=active_extra.quantity if active_extra else 0
    from core.public_identity import verification_status
    return render(request,"billing/modules.html",{
        "verification":verification_status(tenant),
        "subscription":subscription,"available":available,
        "barber_unit_price": included_unit_pricing(subscription),
        "requests":ModuleRequest.objects.filter(tenant=tenant).select_related("module").order_by("-created_at")[:100],
        "active_addons":TenantModuleAddon.objects.filter(
            tenant=tenant,status=TenantModuleAddon.Status.ACTIVE
        ).select_related("module").order_by("module__name"),
    })
