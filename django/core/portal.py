from datetime import timedelta,datetime,date,time
import json
from decimal import Decimal
import secrets
from zoneinfo import ZoneInfo

from django import forms
from django.apps import apps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import FieldDoesNotExist, PermissionDenied, ValidationError
from django.db.models import Q
from django.db import transaction
from django.utils.formats import number_format
from django.forms import modelform_factory
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.permissions import has_capability,require_any_capability
from arena.services import ArenaReservationService
from billing.segment_access import require_segment,segment_enabled
from billing.entitlements import active_subscription,module_enabled,professional_capacity
from .barber_reception import is_barber_reception
from healthcare.services import create_record, read_record, assert_clinical_access


MODULE_CAPABILITIES = {
    "agenda":"agenda.manage",
    "financeiro":"finance.manage",
    "barbearia":"barber.manage",
    "arena":"arena.manage",
    "auto":"auto.manage",
    "relacionamento":"engagement.manage",
    "saude":"healthcare.manage",
    "suporte":"support.manage",
    "comunicacao":"communications.manage",
}

# Módulos do catálogo comercial ligados às telas existentes.
RESOURCE_ENTITLEMENTS={
    ("financeiro","lancamentos"):"finance",("financeiro","produtos"):"products",
    ("financeiro","pdv"):"products",("financeiro","caixa"):"finance",
    ("financeiro","comissoes"):"finance",
    ("relacionamento","inteligencia"):"behavior",
    ("relacionamento","pacotes"):"packages",
    ("relacionamento","pacotes-clientes"):"packages",
    ("relacionamento","recorrencias"):"packages",
    ("relacionamento","fidelidade"):"loyalty",
    ("relacionamento","espera"):"waitlist",
    ("relacionamento","dominios"):"custom-domain",
    ("comunicacao","whatsapp"):"whatsapp",
    ("agenda","unidades"):"multiunit",
    ("saude","prontuarios"):"medical_records",
    ("arena","turmas"):"sports_academy",
    ("arena","alunos"):"sports_academy",
    ("arena","reposicoes"):"sports_academy",
    ("arena","torneios"):"sports_tournaments",
}

CATALOG_LINKS={
    "products":("financeiro","produtos"),"stock":("financeiro","produtos"),
    "finance":("financeiro","lancamentos"),"behavior":("relacionamento","inteligencia"),
    "whatsapp":("comunicacao","whatsapp"),"multiunit":("agenda","unidades"),
    "medical_records":("saude","prontuarios"),"packages":("relacionamento","pacotes"),
    "loyalty":("relacionamento","fidelidade"),"waitlist":("relacionamento","espera"),
    "custom-domain":("relacionamento","dominios"),"sports_courts":("arena","quadras"),
    "sports_academy":("arena","turmas"),"sports_tournaments":("arena","torneios"),
}


RECEPTION_WRITE_RESOURCES={
    ("agenda","agendamentos"),("agenda","clientes"),("agenda","expedientes"),
    ("agenda","intervalos"),("agenda","folgas"),("financeiro","produtos"),
    ("financeiro","pdv"),("relacionamento","espera"),("barbearia","fila"),
    ("arena","espera-arena"),
}


def _role_resource_visible(user,module_slug,resource_slug):
    from .barber_reception import AGENDA_RESOURCES, is_barber_reception
    if is_barber_reception(user):
        return module_slug == "agenda" and resource_slug in AGENDA_RESOURCES
    return True


def _role_resource_write(user,module_slug,resource_slug):
    if user.is_superuser or user.role!="reception":
        return True
    return (module_slug,resource_slug) in RECEPTION_WRITE_RESOURCES


def _barber_unit_price(tenant, model):
    if model._meta.label_lower == "tenants.unit":
        from billing.barber_plan import included_unit_pricing
        return included_unit_pricing(active_subscription(tenant))
    return None


def _add_barber_unit_confirmation(form, price, user):
    if not (user.is_superuser or user.role in {"owner", "tenant-admin", "manager", "barber-manager"}):
        raise PermissionDenied("Somente a gestão pode alterar as unidades da barbearia.")
    from django.utils.formats import number_format
    monthly_price = number_format(price, decimal_pos=2, use_l10n=True)
    form.fields["confirm_unit_billing"] = forms.BooleanField(
        required=False,
        label=f"Confirmo o adicional de R$ {monthly_price} por mês para esta filial ativa",
        help_text="A primeira unidade ativa está incluída no plano. Confirme ao criar ou reativar uma filial adicional.",
    )


def _validate_barber_unit_activation(tenant, unit, form):
    active_units = tenant.units.filter(active=True)
    already_active = unit.pk and active_units.filter(pk=unit.pk).exists()
    if unit.active and not already_active and active_units.exists() and not form.cleaned_data["confirm_unit_billing"]:
        raise ValidationError("Confirme a cobrança mensal para ativar esta unidade adicional.")


def _unit_billing_notice(tenant,module_slug,resource_slug):
    if (module_slug,resource_slug)!=("agenda","unidades"):
        return ""
    from billing.barber_plan import included_unit_pricing
    from billing.models import TenantModuleAddon
    sub = active_subscription(tenant)
    if included_unit_pricing(sub) is not None:
        return "O plano inclui uma unidade ativa. A assinatura é atualizada ao ativar ou desativar filiais adicionais."
    addon=TenantModuleAddon.objects.filter(
        tenant=tenant,module__slug="multiunit",module__per_unit_billing=True,
        status=TenantModuleAddon.Status.ACTIVE,
    ).select_related("module").first()
    if not addon or addon.module.addon_monthly_price is None:
        return ""
    count=tenant.units.filter(active=True).count()
    unit_price=Decimal(addon.pricing_components[0]) if addon.pricing_components else addon.module.addon_monthly_price
    projected=(sub.contracted_price+unit_price*{"monthly":1,"quarterly":3,"semiannual":6,"annual":12}[sub.billing_cycle]) if sub and sub.contracted_price is not None else None
    preview=f" Ao adicionar uma unidade ativa, o total previsto será R$ {projected:.2f} por ciclo {sub.get_billing_cycle_display().lower()}." if projected is not None else ""
    return (
        f"O módulo Multiunidade é cobrado por unidade ativa: R$ "
        f"{unit_price:.2f} por unidade. "
        f"Atualmente há {count} unidade(s). Ao cadastrar, ativar, desativar ou remover uma unidade, "
        "o valor da assinatura será recalculado automaticamente."+preview
    )


def _feature_allowed(user,tenant,module_slug,resource_slug):
    if tenant and segment_enabled(tenant,"arena") and module_slug=="agenda" and resource_slug in {
        "agendamentos","profissionais","servicos","expedientes","intervalos","folgas",
    }:
        return False
    if user.is_superuser or not tenant or not active_subscription(tenant):
        return True
    entitlement=RESOURCE_ENTITLEMENTS.get((module_slug,resource_slug))
    if (module_slug,resource_slug)==("financeiro","produtos"):
        return module_enabled(tenant,"products") or module_enabled(tenant,"stock")
    return not entitlement or module_enabled(tenant,entitlement)

PORTAL_MODULES = {
    "agenda": {
        "capability":"agenda.manage",
        "title": "Agenda",
        "description": "Clientes, equipe, serviços e agendamentos.",
        "resources": {
            "agendamentos": {
                "model": "scheduling.Appointment",
                "title": "Agendamentos",
                "fields": ["unit","customer","vehicle","professional","service","starts_at","status","source","notes"],
                "columns": ["starts_at","unit","customer","vehicle","service","professional","reserved_products","status"],
                "order": "-starts_at",
                "special": "appointment",
            },
            "clientes": {
                "model": "scheduling.Customer",
                "title": "Clientes",
                "fields": ["name","phone","email","birth_date","cpf","postal_code","street","address_number","address_complement","district","city","state","consent_marketing","active"],
                "columns": ["name","phone","email","active"],
                "order": "name",
            },
            "profissionais": {
                "model": "scheduling.Professional",
                "title": "Profissionais",
                "fields": ["unit","name","public_slug","photo","email","phone","specialty","commission_percent","is_manager","active"],
                "columns": ["name","specialty","phone","active"],
                "order": "name",
            },
            "servicos": {
                "model": "scheduling.Service",
                "title": "Serviços",
                "fields": ["unit","name","description","duration_minutes","price","active"],
                "columns": ["name","duration_minutes","price","active"],
                "order": "name",
            },
            "unidades": {
                "model": "tenants.Unit",
                "title": "Unidades",
                "fields": [
                    "name","address","address_number","address_complement","district","city","state","postal_code",
                    "latitude","longitude","phone","whatsapp","email","instagram","facebook","tiktok","website",
                    "map_url","amenities","payment_methods","public_notes","is_primary","active"
                ],
                "columns": ["name","city","state","phone","is_primary","active"],
                "order": "-is_primary,name",
            },
            "horarios-unidades": {
                "model": "tenants.UnitBusinessHours",
                "title": "Horários das unidades",
                "fields": ["unit","weekday","opens_at","closes_at","closed","active"],
                "columns": ["unit","weekday","opens_at","closes_at","closed","active"],
                "order": "unit__name,weekday",
            },
            "expedientes": {
                "model": "scheduling.ProfessionalAvailability",
                "title": "Expedientes",
                "fields": ["professional","weekday","start_time","end_time","active"],
                "columns": ["professional","weekday","start_time","end_time","active"],
                "order": "professional__name,weekday,start_time",
            },
            "intervalos": {
                "model": "scheduling.ProfessionalBreak",
                "title": "Intervalos",
                "fields": ["professional","weekday","start_time","end_time","label","active"],
                "columns": ["professional","weekday","start_time","end_time","label","active"],
                "order": "professional__name,weekday,start_time",
            },
            "folgas": {
                "model": "scheduling.ProfessionalTimeOff",
                "title": "Folgas, férias e bloqueios",
                "fields": ["professional","type","starts_at","ends_at","reason","status"],
                "columns": ["professional","type","starts_at","ends_at","reason","status"],
                "order": "-starts_at",
            },
            "configuracao": {
                "model": "scheduling.TenantScheduleSettings",
                "title": "Configuração da agenda",
                "fields": ["minimum_notice_minutes","maximum_days_ahead","slot_interval_minutes","buffer_minutes","customer_can_cancel","customer_can_reschedule","cancel_notice_minutes","reminder_24h_enabled","reminder_2h_enabled","allow_pay_on_site","allow_partial_payment","allow_full_payment","card_booking_payments_enabled","deposit_percent"],
                "columns": ["minimum_notice_minutes","maximum_days_ahead","slot_interval_minutes","buffer_minutes","customer_can_cancel","customer_can_reschedule"],
                "order": "tenant_id",
            },
        },
    },
    "financeiro": {
        "capability":"finance.manage",
        "title": "Financeiro & Estoque",
        "description": "Receitas, despesas, produtos e estoque.",
        "resources": {
            "lancamentos": {
                "model": "finance.FinancialTransaction",
                "title": "Lançamentos",
                "fields": ["unit","category","type","description","amount","payment_method","competence_at","status","due_at"],
                "columns": ["unit","type","description","amount","status","due_at"],
                "order": "-created_at",
                "special": "financial_transaction",
            },
            "produtos": {
                "model": "finance.Product",
                "title": "Produtos",
                "fields": ["kind","unit","name","sku","code","category","description","cost_price","sale_price","stock","minimum_stock","unit_label","commission_type","commission_value","active"],
                "columns": ["name","sku","sale_price","stock","minimum_stock","active"],
                "order": "name",
            },
            "pdv": {
                "model": "finance.Sale",
                "title": "PDV / Vendas",
                "fields": [],
                "columns": ["id","customer","total","payment_method","status","created_at"],
                "order": "-created_at",
                "create": False,
                "edit": False,
                "custom_list": "finance_pos",
            },
            "caixa": {
                "model": "finance.CashSession",
                "title": "Caixa",
                "fields": [],
                "columns": ["unit","opening_amount","status","opened_at","closed_at"],
                "order": "-opened_at",
                "create": False,
                "edit": False,
                "custom_list": "finance_cash",
            },
            "comissoes": {
                "model": "finance.ProfessionalCommission",
                "title": "Comissões",
                "fields": [],
                "columns": ["professional","gross_amount","commission_amount","status","created_at"],
                "order": "-created_at",
                "create": False,
                "edit": False,
                "custom_list": "finance_commissions",
            },
        },
    },
    "barbearia": {
        "capability":"barber.manage",
        "title": "Barbearia & Salão",
        "description": "Fila e comandas do atendimento.",
        "resources": {
            "fila": {
                "model": "barber.BarberQueueEntry",
                "title": "Fila de atendimento",
                "fields": ["customer","customer_name","customer_phone","service","preferred_professional","assigned_professional","status","priority","notes"],
                "columns": ["customer_name","service","preferred_professional","assigned_professional","status","joined_at"],
                "order": "-priority,joined_at",
                "special": "barber_queue",
            },
            "comandas": {
                "model": "barber.BarberCommand",
                "title": "Comandas",
                "fields": [],
                "columns": ["customer","professional","status","total_amount","opened_at"],
                "order": "-opened_at",
                "custom_create": "barber_command",
                "edit": False,
                "detail": "barber_command",
            },
            "metas": {
                "model": "barber.ProfessionalGoal",
                "title": "Metas profissionais",
                "fields": ["professional","year","month","revenue_target","services_target","products_target","ticket_target"],
                "columns": ["professional","year","month","revenue_target","services_target","ticket_target"],
                "order": "-year,-month",
            },
            "remuneracao": {
                "model": "barber.ProfessionalCompensationModel",
                "title": "Remuneração",
                "fields": ["professional","model","monthly_rent","daily_rent","rent_due_day","service_commission_percent","notes"],
                "columns": ["professional","model","monthly_rent","daily_rent","service_commission_percent"],
                "order": "professional__name",
            },
        },
    },
    "arena": {
        "capability":"arena.manage",
        "title": "Arena & Quadras",
        "description": "Quadras, reservas, mensalistas, turmas e torneios.",
        "resources": {
            "quadras": {
                "model": "arena.Court",
                "title": "Quadras",
                "fields": ["unit","name","slug","description","surface","indoor","lighting","capacity","minimum_minutes","maximum_minutes","interval_minutes","active","sort_order"],
                "columns": ["name","surface","minimum_minutes","maximum_minutes","active"],
                "order": "sort_order,name",
            },
            "modalidades": {
                "model": "arena.Modality",
                "title": "Modalidades",
                "fields": ["name","description","active","sort_order"],
                "columns": ["name","description","active","sort_order"],
                "order": "sort_order,name",
            },
            "horarios-quadras": {
                "model": "arena.CourtHours",
                "title": "Horários das quadras",
                "fields": ["court","weekday","start_time","end_time","active"],
                "columns": ["court","weekday","start_time","end_time","active"],
                "order": "court__name,weekday,start_time",
            },
            "precos": {
                "model": "arena.PriceRule",
                "title": "Preços e regras",
                "fields": ["court","modality","weekday","start_time","end_time","price_per_hour","priority","active","rule_type","specific_date","valid_from","valid_to","minimum_duration_minutes","maximum_duration_minutes","label"],
                "columns": ["court","label","rule_type","weekday","price_per_hour","priority","active"],
                "order": "court__name,-priority",
            },
            "bloqueios": {
                "model": "arena.CourtBlock",
                "title": "Bloqueios de quadra",
                "fields": ["court","starts_at","ends_at","reason","status"],
                "columns": ["court","starts_at","ends_at","reason","status"],
                "order": "-starts_at",
            },
            "espera-arena": {
                "model": "arena.WaitlistEntry",
                "title": "Lista de espera da Arena",
                "fields": ["customer","court","modality","customer_name","customer_phone","customer_email","notify_email","notify_whatsapp","preferred_date","preferred_start","preferred_end","flexibility_minutes","duration_minutes","status","notes"],
                "columns": ["customer_name","court","modality","preferred_date","status","offer_expires_at"],
                "order": "preferred_date,created_at",
            },
            "configuracao-arena": {
                "model": "arena.ArenaSettings",
                "title": "Configuração da Arena",
                "fields": ["payment_deadline_minutes","waitlist_offer_minutes","allow_waitlist","allow_games","dynamic_pricing_enabled","dynamic_min_multiplier","dynamic_max_multiplier","reservation_reminder_enabled","reservation_reminder_hours","crm_return_enabled","crm_return_days","idle_slot_campaign_enabled","idle_slot_hours_before","public_rules","cancellation_policy"],
                "columns": ["allow_waitlist","allow_games","dynamic_pricing_enabled","reservation_reminder_enabled","crm_return_enabled"],
                "order": "tenant_id",
            },
            "reservas": {
                "model": "arena.Reservation",
                "title": "Reservas",
                "fields": [],
                "columns": ["starts_at","court","customer_name","duration_minutes","total_amount","status","payment_status"],
                "order": "-starts_at",
                "custom_create": "arena_reservation",
                "edit": False,
            },
            "mensalistas": {
                "model": "arena.Membership",
                "title": "Mensalistas",
                "fields": ["customer","court","modality","name","frequency","weekday","day_of_month","start_time","duration_minutes","monthly_amount","start_date","end_date","next_generation_date","generate_days_ahead","status","notes"],
                "columns": ["name","customer","court","frequency","monthly_amount","status"],
                "order": "name",
                "special": "arena_membership",
            },
            "turmas": {
                "model": "arena.SportsClass",
                "title": "Turmas / Escolinha",
                "fields": ["court","modality","teacher_name","name","level","weekday","start_time","duration_minutes","capacity","monthly_amount","status"],
                "columns": ["name","teacher_name","court","weekday","start_time","status"],
                "order": "name",
            },
            "jogos": {
                "model": "arena.Game",
                "title": "Jogos / Rachas",
                "fields": [],
                "columns": ["name","court","starts_at","max_players","status"],
                "order": "-starts_at",
                "create": False,
                "edit": False,
                "custom_list": "arena_games",
            },
            "alunos": {
                "model": "arena.ClassStudent",
                "title": "Alunos de turmas",
                "fields": ["sports_class","customer","responsible_name","responsible_phone","monthly_amount_override","billing_day","status","joined_at"],
                "columns": ["customer","sports_class","status","joined_at"],
                "order": "-joined_at",
            },
            "reposicoes": {
                "model": "arena.ClassMakeup",
                "title": "Reposições",
                "fields": ["student","original_class","original_date","replacement_class","replacement_date","status","notes"],
                "columns": ["student","original_class","original_date","replacement_class","replacement_date","status"],
                "order": "-original_date",
            },
            "torneios": {
                "model": "arena.Tournament",
                "title": "Torneios",
                "fields": ["modality","name","category","format","registration_amount","starts_on","ends_on","status"],
                "columns": ["name","category","format","starts_on","status"],
                "order": "-starts_on",
                "detail": "arena_tournament",
            },
            "comandas": {
                "model": "arena.ArenaCommand",
                "title": "Comandas Arena",
                "fields": [],
                "columns": ["public_id","customer","status","total","payment_status","opened_at"],
                "order": "-opened_at",
                "create": False,
                "edit": False,
                "custom_list": "arena_commands",
            },
        },
    },
    "auto": {
        "capability":"auto.manage",
        "title": "Automotivo",
        "description": "Veículos, boxes e ordens de serviço.",
        "resources": {
            "veiculos": {
                "model": "auto.Vehicle",
                "title": "Veículos",
                "fields": ["customer","plate","brand","model","year","color","notes","active"],
                "columns": ["plate","brand","model","customer","active"],
                "order": "plate",
            },
            "boxes": {
                "model": "auto.ServiceBay",
                "title": "Boxes / Vagas",
                "fields": ["name","bay_type","capacity","buffer_minutes","notes","active","sort_order"],
                "columns": ["name","bay_type","capacity","active"],
                "order": "sort_order,name",
            },
            "ordens": {
                "model": "auto.Job",
                "title": "Ordens de serviço",
                "fields": ["appointment","vehicle","bay","assigned_professional","status","odometer_in","fuel_level","keys_received","expected_ready_at","internal_notes","public_notes"],
                "columns": ["appointment","vehicle","bay","assigned_professional","status","expected_ready_at"],
                "order": "-created_at",
                "detail": "auto_job",
            },
            "orcamentos": {
                "model": "auto.Estimate",
                "title": "Orçamentos",
                "fields": [],
                "columns": ["job","status","total_amount","expires_at","created_at"],
                "order": "-created_at",
                "create": False,
                "edit": False,
            },
            "pacotes-veiculos": {
                "model": "auto.VehiclePackageLink",
                "title": "Pacotes vinculados a veículos",
                "fields": ["customer_package","vehicle"],
                "columns": ["customer_package","vehicle","created_at"],
                "order": "-created_at",
            },
            "mensalidades-veiculos": {
                "model": "auto.MembershipVehicleLink",
                "title": "Mensalidades vinculadas a veículos",
                "fields": ["membership","vehicle"],
                "columns": ["membership","vehicle","created_at"],
                "order": "-created_at",
            },
            "manutencoes": {
                "model": "auto.VehicleMaintenance",
                "title": "Histórico e manutenção",
                "fields": ["vehicle","source_job","title","performed_at","next_due_at","warranty_until","notes"],
                "columns": ["vehicle","title","performed_at","next_due_at","warranty_until"],
                "order": "-performed_at",
            },
            "crm": {
                "model": "auto.CRMEvent",
                "title": "CRM automotivo",
                "fields": ["vehicle","customer","event_type","due_at","status","channel","notified_at","notes"],
                "columns": ["vehicle","customer","event_type","due_at","status","channel"],
                "order": "due_at",
            },
            "materiais-servico": {
                "model": "auto.ServiceMaterial",
                "title": "Materiais por serviço",
                "fields": ["service","product","quantity"],
                "columns": ["service","product","quantity"],
                "order": "service__name,product__name",
            },
            "etapas-servico": {
                "model": "auto.ServiceStep",
                "title": "Etapas por serviço",
                "fields": ["service","name","step_type","expected_minutes","sort_order","active"],
                "columns": ["service","name","step_type","expected_minutes","active"],
                "order": "service__name,sort_order",
            },
            "configuracao-auto": {
                "model": "auto.AutoSettings",
                "title": "Configuração automotiva",
                "fields": ["public_enabled","slot_interval_minutes","default_buffer_minutes","require_checkin_photos","require_delivery_acceptance","crm_default_return_days","terms_text"],
                "columns": ["public_enabled","slot_interval_minutes","default_buffer_minutes","require_checkin_photos","require_delivery_acceptance","crm_default_return_days"],
                "order": "tenant_id",
            },
        },
    },
    "relacionamento": {
        "capability":"engagement.manage",
        "title": "Relacionamento",
        "description": "Pacotes, recorrência, fidelidade e lista de espera.",
        "resources": {
            "inteligencia": {
                "model": "engagement.BehaviorProfile",
                "title": "Inteligência de retorno",
                "fields": [],
                "columns": ["customer","last_visit_at","next_expected_date","avg_interval_days","visits_count","confidence_score"],
                "order": "next_expected_date,customer__name",
                "create": False,
                "edit": False,
                "custom_list": "engagement_intelligence",
            },
            "pacotes": {
                "model": "engagement.ServicePackage",
                "title": "Pacotes de serviços",
                "fields": ["name","description","price","validity_days","active","recurring"],
                "columns": ["name","price","validity_days","recurring","active"],
                "order": "name",
            },
            "pacotes-clientes": {
                "model": "engagement.CustomerPackage",
                "title": "Pacotes dos clientes",
                "fields": ["customer","package","expires_at","status","purchase_amount","external_reference"],
                "columns": ["customer","package","status","purchase_amount","expires_at"],
                "order": "-purchased_at",
                "special": "customer_package",
                "custom_list": "engagement_packages",
            },
            "recorrencias": {
                "model": "engagement.CustomerMembership",
                "title": "Recorrências",
                "fields": ["customer","package","cycle","recurring_amount","status","started_at","next_due_at","provider_subscription_id"],
                "columns": ["customer","package","cycle","recurring_amount","next_due_at","status"],
                "order": "next_due_at",
            },
            "fidelidade": {
                "model": "engagement.LoyaltyAccount",
                "title": "Fidelidade",
                "fields": [],
                "columns": ["customer","points","updated_at"],
                "order": "-points",
                "create": False,
                "edit": False,
                "custom_list": "engagement_loyalty",
            },
            "dominios": {
                "model": "engagement.TenantDomain",
                "title": "Domínios personalizados",
                "fields": [],
                "columns": ["domain","status","verified_at"],
                "order": "-created_at",
                "create": False,
                "edit": False,
                "custom_list": "engagement_domains",
            },
            "espera": {
                "model": "engagement.WaitlistEntry",
                "title": "Lista de espera",
                "fields": ["customer","service","professional","preferred_date","period","status","notes"],
                "columns": ["customer","service","professional","preferred_date","period","status"],
                "order": "preferred_date,created_at",
                "custom_list": "engagement_waitlist",
            },
        },
    },
    "saude": {
        "capability":"healthcare.manage",
        "title": "Saúde",
        "description": "Prontuário clínico criptografado.",
        "resources": {
            "prontuarios": {
                "model": "healthcare.MedicalRecordEntry",
                "title": "Prontuários",
                "fields": [],
                "columns": ["created_at","customer","professional","record_type","title"],
                "order": "-created_at",
                "custom_create": "medical_record",
                "edit": False,
                "detail": "medical_record",
            },
        },
    },
    "comunicacao": {
        "capability":"communications.manage",
        "title": "Comunicação",
        "description": "WhatsApp, atendimento humano e notificações.",
        "resources": {
            "whatsapp": {
                "model": "communications.WhatsAppConversation",
                "title": "WhatsApp",
                "fields": [],
                "columns": ["contact_name","wa_id","status","assigned_to","last_message_at"],
                "order": "-last_message_at",
                "create": False,
                "edit": False,
                "custom_list": "communications_inbox",
            },
            "notificacoes": {
                "model": "communications.UserNotification",
                "title": "Notificações",
                "fields": [],
                "columns": ["type","title","severity","read_at","created_at"],
                "order": "-created_at",
                "create": False,
                "edit": False,
                "custom_list": "communications_notifications",
            },
        },
    },
    "suporte": {
        "capability":"support.manage",
        "title": "Suporte",
        "description": "Chamados e acompanhamento.",
        "resources": {
            "chamados": {
                "model": "operations.SupportTicket",
                "title": "Chamados",
                "fields": ["category","subject","description","priority","status"],
                "columns": ["protocol","subject","category","priority","status","created_at"],
                "order": "-created_at",
                "special": "support_ticket",
                "detail": "support_ticket",
            },
        },
    },
}


def _field(model, name):
    try:
        return model._meta.get_field(name)
    except FieldDoesNotExist:
        return None


def _tenant(request):
    if not request.user.is_authenticated:
        return None
    if request.user.tenant_id:
        return request.user.tenant
    if request.user.is_superuser:
        tenant_id=request.session.get("portal_tenant_id")
        if tenant_id:
            Tenant=apps.get_model("tenants","Tenant")
            return Tenant.objects.filter(pk=tenant_id,deleted_at__isnull=True,archived_at__isnull=True).first()
    return None


def _require_tenant(request):
    tenant=_tenant(request)
    if tenant:
        return tenant
    if request.user.is_superuser:
        return None
    raise PermissionDenied("Seu usuário não está vinculado a uma empresa.")


def _require_module_access(user,module,tenant=None,module_slug=None,resource_slug=None):
    capability=module.get("capability")
    if capability:
        require_any_capability(user,capability)
    if module_slug=="saude":
        assert_clinical_access(user)
    if tenant and not user.is_superuser and module_slug in {"barbearia","arena","auto","saude"}:
        require_segment(tenant,{"barbearia":"barbearia","arena":"arena","auto":"auto","saude":"saude"}[module_slug])
    if resource_slug and not _feature_allowed(user,tenant,module_slug,resource_slug):
        raise PermissionDenied("Esta função não está incluída no plano da empresa.")


def _resource(module_slug, resource_slug):
    module=PORTAL_MODULES.get(module_slug)
    if not module:
        raise Http404
    resource=module["resources"].get(resource_slug)
    if not resource:
        raise Http404
    model=apps.get_model(resource["model"])
    return module,resource,model


def _tenant_queryset(model, tenant, user=None):
    from .barber_reception import assigned_unit, is_barber_reception, today_start, unit_customers
    if is_barber_reception(user):
        unit = assigned_unit(user)
        queryset = model.objects.filter(tenant=tenant)
        if not unit or unit.tenant_id != tenant.pk:
            return queryset.none()
        if model._meta.label_lower == "scheduling.customer":
            return unit_customers(queryset, unit)
        if model._meta.label_lower == "scheduling.appointment":
            return queryset.filter(unit=unit, starts_at__gte=today_start(tenant))

    from billing.entitlements import is_healthcare_tenant
    if user is not None and model._meta.label_lower=='scheduling.customer' and user.role in {'professional','healthcare'} and is_healthcare_tenant(tenant):
        from healthcare.patient_scope import patients_for
        return patients_for(user)
    qs=model.objects.all()
    if _field(model,"tenant"):
        qs=qs.filter(tenant=tenant)
    return qs


def _apply_order(qs, order):
    if not order:
        return qs
    fields=[part.strip() for part in order.split(",") if part.strip()]
    return qs.order_by(*fields)


def _scope_form(form, tenant):
    for form_field in form.fields.values():
        qs=getattr(form_field,"queryset",None)
        if qs is None:
            continue
        related=qs.model
        if _field(related,"tenant"):
            form_field.queryset=qs.filter(tenant=tenant)
        elif related._meta.label_lower=="tenants.unit":
            form_field.queryset=qs.filter(tenant=tenant)
        if related._meta.label_lower=="tenants.unit":
            form_field.label_from_instance=lambda unit: unit.name
    return form


def _widgets_for(model, fields):
    widgets={}
    for name in fields:
        field=_field(model,name)
        if not field:
            continue
        internal=field.get_internal_type()
        if internal=="DateTimeField":
            widgets[name]=forms.DateTimeInput(attrs={"type":"datetime-local"},format="%Y-%m-%dT%H:%M")
        elif internal=="DateField":
            widgets[name]=forms.DateInput(attrs={"type":"date"},format="%Y-%m-%d")
        elif internal=="TimeField":
            widgets[name]=forms.TimeInput(attrs={"type":"time"})
        elif internal=="TextField":
            widgets[name]=forms.Textarea(attrs={"rows":4})
    return widgets


def _model_form(model, resource, *args, tenant=None, unit=None, **kwargs):
    from core.labels import field_label
    from core.operation_forms import OperationModelForm
    fields=list(resource["fields"])
    if tenant and not segment_enabled(tenant,"auto") and "vehicle" in fields:
        fields.remove("vehicle")
    Form=modelform_factory(model,form=OperationModelForm,fields=fields,widgets=_widgets_for(model,fields))
    if model._meta.label_lower=="finance.product" and args and args[0] is not None and "kind" not in args[0]:
        data=args[0].copy(); data["kind"]=getattr(kwargs.get("instance"),"kind","retail")
        args=(data,*args[1:])
    form=Form(*args,tenant=tenant,**kwargs)
    if unit:
        from core.unit_scope import scope_queryset
        for name,field in form.fields.items():
            if getattr(field,"queryset",None) is not None:
                field.queryset=scope_queryset(field.queryset,unit)
        if "unit" in form.fields:
            form.fields["unit"].queryset=tenant.units.filter(pk=unit.pk,active=True)
            form.fields["unit"].initial=unit.pk
            form.fields["unit"].required=True
    if tenant and "unit" in form.fields and model._meta.label_lower in {
        "scheduling.appointment","finance.financialtransaction"
    }:
        units=list(tenant.units.filter(active=True).order_by("-is_primary","name"))
        if units:
            form.fields["unit"].required=True
            if not unit and not form.is_bound and not getattr(form.instance,"unit_id",None):
                form.fields["unit"].initial=units[0].pk
            form.fields["unit"].help_text="A unidade define a agenda e os indicadores financeiros deste lançamento."
    if model._meta.label_lower=="scheduling.professional" and "is_manager" in form.fields:
        from .barber_reception import is_barber_business
        if not tenant or not is_barber_business(tenant):
            del form.fields["is_manager"]
        else:
            form.fields["is_manager"].help_text=("Para o gestor que também atende: aparece na agenda e na página de agendamento "
                                                 "de todas as unidades e não ocupa vaga de profissional do plano.")
    if model._meta.label_lower=="scheduling.customer" and "phone" in form.fields:
        form.fields["phone"].required=True
        form.fields["phone"].label="Telefone com DDD"
        form.fields["phone"].help_text="Obrigatório. Use o telefone do cliente para manter seu histórico de atendimentos e retorno."
    for name,field in form.fields.items():
        if model._meta.label_lower=="scheduling.tenantschedulesettings":
            field.help_text={
                "slot_interval_minutes":"Define as opções exibidas ao cliente: 15 minutos gera horários como 09:00, 09:15 e 09:30.",
                "buffer_minutes":"Reserva uma pausa de segurança antes e depois do atendimento. Não altera a duração do serviço.",
                "cancel_notice_minutes":"Aplica-se ao cancelamento e à remarcação pelo cliente. Zero permite alterações até o início.",
            }.get(name,field.help_text)
        if _field(model,name):
            field.label=field_label(model,name)
        if model._meta.label_lower=="scheduling.customer" and name=="phone":
            field.label="Telefone com DDD"
        model_field=_field(model,name)
        if model_field and model_field.get_internal_type()=="DateTimeField":
            field.input_formats=["%Y-%m-%dT%H:%M","%Y-%m-%d %H:%M:%S","%Y-%m-%d %H:%M"]
    return _scope_form(form,tenant)


class ArenaReservationForm(forms.Form):
    court=forms.ModelChoiceField(queryset=apps.get_model("arena","Court").objects.none(),label="Quadra")
    modality=forms.ModelChoiceField(queryset=apps.get_model("arena","Modality").objects.none(),required=False,label="Modalidade")
    customer=forms.ModelChoiceField(queryset=apps.get_model("scheduling","Customer").objects.none(),required=False,label="Cliente cadastrado")
    customer_name=forms.CharField(max_length=160,label="Nome do cliente")
    customer_phone=forms.CharField(max_length=30,label="Telefone")
    customer_email=forms.EmailField(required=False,label="E-mail")
    starts_at=forms.DateTimeField(label="Início",widget=forms.DateTimeInput(attrs={"type":"datetime-local"},format="%Y-%m-%dT%H:%M"),input_formats=["%Y-%m-%dT%H:%M"])
    duration_minutes=forms.IntegerField(min_value=15,initial=60,label="Duração (minutos)")
    payment_method=forms.CharField(max_length=20,initial="onsite",label="Forma de pagamento")
    notes=forms.CharField(required=False,widget=forms.Textarea(attrs={"rows":3}),label="Observações")

    def __init__(self,*args,tenant=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["court"].queryset=apps.get_model("arena","Court").objects.filter(tenant=tenant,active=True)
        self.fields["modality"].queryset=apps.get_model("arena","Modality").objects.filter(tenant=tenant,active=True)
        self.fields["customer"].queryset=apps.get_model("scheduling","Customer").objects.filter(tenant=tenant,active=True)


class MedicalRecordForm(forms.Form):
    customer=forms.ModelChoiceField(queryset=apps.get_model("scheduling","Customer").objects.none(),label="Paciente")
    professional=forms.ModelChoiceField(queryset=apps.get_model("scheduling","Professional").objects.none(),label="Profissional")
    appointment=forms.ModelChoiceField(queryset=apps.get_model("scheduling","Appointment").objects.none(),required=False,label="Agendamento")
    record_type=forms.ChoiceField(choices=apps.get_model("healthcare","MedicalRecordEntry").Type.choices,label="Tipo")
    title=forms.CharField(max_length=190,label="Título")
    content=forms.CharField(widget=forms.Textarea(attrs={"rows":10}),label="Conteúdo clínico")

    def __init__(self,*args,tenant=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["customer"].queryset=apps.get_model("scheduling","Customer").objects.filter(tenant=tenant,active=True)
        self.fields["professional"].queryset=apps.get_model("scheduling","Professional").objects.filter(tenant=tenant,active=True)
        self.fields["appointment"].queryset=apps.get_model("scheduling","Appointment").objects.filter(tenant=tenant).order_by("-starts_at")[:500]

PHYSIO_BODY_AREAS=[
    ("head_central","Cabeça e face · anterior"),("neck_central","Pescoço · anterior"),
    ("shoulder_left","Ombro esquerdo · anterior"),("shoulder_right","Ombro direito · anterior"),
    ("chest_central","Tórax · anterior"),("elbow_left","Cotovelo esquerdo · anterior"),
    ("elbow_right","Cotovelo direito · anterior"),("forearm_left","Antebraço esquerdo · anterior"),
    ("forearm_right","Antebraço direito · anterior"),("wrist_left","Punho/mão esquerdo · anterior"),
    ("wrist_right","Punho/mão direito · anterior"),("hip_left","Quadril esquerdo · anterior"),
    ("hip_right","Quadril direito · anterior"),("thigh_left","Coxa esquerda · anterior"),
    ("thigh_right","Coxa direita · anterior"),("knee_left","Joelho esquerdo · anterior"),
    ("knee_right","Joelho direito · anterior"),("shin_left","Perna esquerda · anterior"),
    ("shin_right","Perna direita · anterior"),("ankle_left","Tornozelo/pé esquerdo · anterior"),
    ("ankle_right","Tornozelo/pé direito · anterior"),
    ("head_back","Cabeça · posterior"),("neck_back","Pescoço · posterior"),
    ("shoulder_back_left","Ombro esquerdo · posterior"),("shoulder_back_right","Ombro direito · posterior"),
    ("upper_back","Dorso/torácica · posterior"),("lower_back","Lombar · posterior"),
    ("elbow_back_left","Cotovelo esquerdo · posterior"),("elbow_back_right","Cotovelo direito · posterior"),
    ("wrist_back_left","Punho/mão esquerdo · posterior"),("wrist_back_right","Punho/mão direito · posterior"),
    ("hip_back_left","Quadril esquerdo · posterior"),("hip_back_right","Quadril direito · posterior"),
    ("thigh_back_left","Coxa esquerda · posterior"),("thigh_back_right","Coxa direita · posterior"),
    ("knee_back_left","Joelho esquerdo · posterior"),("knee_back_right","Joelho direito · posterior"),
    ("calf_left","Panturrilha esquerda · posterior"),("calf_right","Panturrilha direita · posterior"),
    ("ankle_back_left","Tornozelo/pé esquerdo · posterior"),("ankle_back_right","Tornozelo/pé direito · posterior"),
]


class PhysiotherapyRecordForm(forms.Form):
    registration=forms.CharField(label="CREFITO do profissional responsável",max_length=60)
    medical_diagnosis=forms.CharField(label="Diagnóstico médico informado",required=False,widget=forms.Textarea(attrs={"rows":2}))
    physiotherapy_diagnosis=forms.CharField(label="Diagnóstico fisioterapêutico",required=False,widget=forms.Textarea(attrs={"rows":2}))
    palpation=forms.CharField(label="Palpação",required=False,widget=forms.Textarea(attrs={"rows":2}))
    neurological_assessment=forms.CharField(label="Avaliação neurológica, quando aplicável",required=False,widget=forms.Textarea(attrs={"rows":2}))
    prognosis=forms.CharField(label="Prognóstico e reavaliação prevista",required=False,widget=forms.Textarea(attrs={"rows":2}))
    exercises=forms.CharField(label="Exercícios realizados",required=False,widget=forms.Textarea(attrs={"rows":2}))
    parameters=forms.CharField(label="Parâmetros dos recursos terapêuticos",required=False,widget=forms.Textarea(attrs={"rows":2}))
    adverse_events=forms.CharField(label="Intercorrências",required=False,widget=forms.Textarea(attrs={"rows":2}))
    guidance=forms.CharField(label="Orientações ao paciente",required=False,widget=forms.Textarea(attrs={"rows":2}))
    discharge=forms.CharField(label="Reavaliação, metas funcionais e alta",required=False,widget=forms.Textarea(attrs={"rows":2}))
    body_findings=forms.JSONField(required=False,initial=dict,widget=forms.HiddenInput)
    record_type=forms.ChoiceField(choices=[
        ("physio_evaluation","Avaliação inicial"),("physio_evolution","Evolução da sessão")
    ],widget=forms.RadioSelect,label="Tipo de registro")
    customer=forms.ModelChoiceField(queryset=apps.get_model("scheduling","Customer").objects.none(),label="Paciente")
    professional=forms.ModelChoiceField(queryset=apps.get_model("scheduling","Professional").objects.none(),label="Profissional responsável pelo registro")
    appointment=forms.ModelChoiceField(queryset=apps.get_model("scheduling","Appointment").objects.none(),required=False,label="Agendamento relacionado")
    chief_complaint=forms.CharField(label="Queixa principal",required=False,widget=forms.Textarea(attrs={"rows":2}))
    onset=forms.CharField(label="Início e contexto da queixa",required=False,widget=forms.Textarea(attrs={"rows":2}))
    pain_level=forms.IntegerField(label="Dor referida (0 a 10)",required=False,min_value=0,max_value=10)
    medical_history=forms.CharField(label="Histórico de saúde relevante",required=False,widget=forms.Textarea(attrs={"rows":3}))
    medications_allergies=forms.CharField(label="Medicamentos, alergias e cirurgias relevantes",required=False,widget=forms.Textarea(attrs={"rows":2}))
    precautions=forms.CharField(label="Precauções / sinais de alerta observados",required=False,widget=forms.Textarea(attrs={"rows":2}))
    functional_limits=forms.CharField(label="Limitações funcionais relatadas",required=False,widget=forms.Textarea(attrs={"rows":3}))
    goals=forms.CharField(label="Objetivos definidos com o paciente",required=False,widget=forms.Textarea(attrs={"rows":2}))
    vital_signs=forms.CharField(label="Sinais vitais e medidas relevantes",required=False,widget=forms.Textarea(attrs={"rows":2}))
    observation=forms.CharField(label="Inspeção, postura e marcha",required=False,widget=forms.Textarea(attrs={"rows":3}))
    range_of_motion=forms.CharField(label="Amplitude de movimento",required=False,widget=forms.Textarea(attrs={"rows":3}))
    strength=forms.CharField(label="Força muscular",required=False,widget=forms.Textarea(attrs={"rows":3}))
    special_tests=forms.CharField(label="Testes específicos e resultados",required=False,widget=forms.Textarea(attrs={"rows":3}))
    functional_scale=forms.CharField(label="Escalas e testes funcionais",required=False,widget=forms.Textarea(attrs={"rows":3}))
    physical_assessment=forms.CharField(label="Outros achados da avaliação",required=False,widget=forms.Textarea(attrs={"rows":3}))
    clinical_impression=forms.CharField(label="Impressão clínica do profissional",required=False,widget=forms.Textarea(attrs={"rows":3}))
    initial_plan=forms.CharField(label="Plano terapêutico inicial",required=False,widget=forms.Textarea(attrs={"rows":3}))
    subjective=forms.CharField(label="Relato do paciente desde a última sessão",required=False,widget=forms.Textarea(attrs={"rows":2}))
    treatment=forms.CharField(label="Procedimentos e recursos aplicados",required=False,widget=forms.Textarea(attrs={"rows":3}))
    response=forms.CharField(label="Resposta, tolerância e evolução observada",required=False,widget=forms.Textarea(attrs={"rows":3}))
    pain_session=forms.CharField(label="Dor antes/depois (0–10)",required=False,max_length=80)
    next_plan=forms.CharField(label="Conduta / foco da próxima sessão",required=False,widget=forms.Textarea(attrs={"rows":2}))
    body_regions=forms.MultipleChoiceField(choices=PHYSIO_BODY_AREAS,required=False,
        widget=forms.CheckboxSelectMultiple, label="Locais tratados no mapa corporal")

    assessment=forms.ModelChoiceField(queryset=apps.get_model("healthcare","PhysiotherapyAssessment").objects.none(),required=False,label="Avaliação inicial vinculada")

    def __init__(self,*args,tenant=None,user=None,**kwargs):
        super().__init__(*args,**kwargs)
        if user:
            from healthcare.assessment_services import assessments_for
            self.fields["assessment"].queryset=assessments_for(user).filter(status="finalized")
        from healthcare.patient_scope import patients_for
        self.fields["customer"].queryset=patients_for(user).filter(active=True).order_by("name")
        self.fields["professional"].queryset=apps.get_model("scheduling","Professional").objects.filter(tenant=tenant,active=True).order_by("name")
        self.fields["appointment"].queryset=apps.get_model("scheduling","Appointment").objects.filter(tenant=tenant).select_related("customer","professional").order_by("-starts_at")[:500]

    def clean_body_findings(self):
        findings=self.cleaned_data.get("body_findings")
        if findings is None:
            findings={}
        if not isinstance(findings,dict) or len(findings)>len(PHYSIO_BODY_AREAS):
            raise forms.ValidationError("Mapa corporal inválido.")
        allowed=dict(PHYSIO_BODY_AREAS)
        cleaned={}
        for region,item in findings.items():
            if region not in allowed or not isinstance(item,dict):
                raise forms.ValidationError("Região corporal inválida.")
            pain=item.get("pain")
            if isinstance(pain,bool) or not isinstance(pain,int) or not 0<=pain<=10:
                raise forms.ValidationError("Dor por região deve estar entre 0 e 10.")
            condition=item.get("condition")
            note=item.get("note","")
            if condition not in {"pain","injury","edema","treated"} or not isinstance(note,str) or len(note)>2000:
                raise forms.ValidationError("Marcação corporal inválida.")
            cleaned[region]={"pain":pain,"condition":condition,"note":note}
        return cleaned

    def clean(self):
        data=super().clean()
        assessment=data.get("assessment")
        if assessment and (data.get("record_type")!="physio_evolution" or not data.get("customer") or assessment.customer_id!=data["customer"].pk):
            self.add_error("assessment","Vincule uma avaliação finalizada do mesmo paciente a uma evolução.")
        appointment=data.get("appointment")
        if appointment and data.get("customer") and appointment.customer_id!=data["customer"].pk:
            self.add_error("appointment","Este agendamento pertence a outro paciente.")
        if set(data.get("body_findings",{})) - set(data.get("body_regions",[])):
            self.add_error("body_findings","Marcação sem região selecionada.")
        if data.get("record_type")=="physio_evaluation" and not data.get("chief_complaint"):
            self.add_error("chief_complaint","Descreva a queixa principal para iniciar a avaliação.")
        return data


def _configure_barber_reception_form(form, user, tenant, unit):
    from .barber_reception import is_barber_reception, unit_customers
    if not is_barber_reception(user):
        return
    if "customer" in form.fields:
        form.fields["customer"].queryset = unit_customers(form.fields["customer"].queryset, unit)
    if form.instance._meta.label_lower == "scheduling.appointment":
        form.fields["unit"].disabled = True
        form.fields["source"].disabled = True
        form.fields["status"].choices = [
            (value, label) for value, label in form.fields["status"].choices
            if value in {"pending", "confirmed", "cancelled"} or (form.instance.pk and value == form.instance.status)
        ]


def _configure_barber_customer_unit(form, user, tenant, unit):
    from .barber_reception import is_barber_business
    if (form.instance._meta.label_lower == "scheduling.customer" and is_barber_business(tenant)
            and (user.is_superuser or user.role in {"owner", "manager", "tenant-admin", "barber-manager"})):
        form.fields["customer_home_unit"] = forms.ModelChoiceField(
            queryset=tenant.units.filter(active=True).order_by("name"), required=False,
            label="Unidade de cadastro",
            initial=form.instance.registered_unit_id if form.instance.pk else unit,
        )


def _validate_reception_booking(appointment, user, tenant):
    from .barber_reception import is_barber_reception, today_start
    from scheduling.models import Appointment, Professional
    from scheduling.availability import AvailabilityService

    if not isinstance(appointment, Appointment) or not is_barber_reception(user):
        return
    type(appointment.unit).objects.select_for_update().get(pk=appointment.unit_id, tenant=tenant)
    previous = Appointment.objects.select_for_update().filter(pk=appointment.pk, tenant=tenant).first()
    if previous and appointment.status == Appointment.Status.CANCELLED:
        return
    if previous and all(getattr(previous, field) == getattr(appointment, field)
                        for field in ("starts_at", "ends_at", "professional_id", "service_id")):
        return
    if appointment.starts_at < today_start(tenant):
        raise ValidationError("Selecione um horário de hoje ou de uma data futura.")
    if not appointment.professional_id:
        raise ValidationError("Selecione o profissional para consultar a disponibilidade dele.")
    professional = Professional.objects.select_for_update().get(
        pk=appointment.professional_id, tenant=tenant, unit_id=appointment.unit_id,
    )
    availability = AvailabilityService()
    if not availability.professional_offers(tenant, professional.pk, appointment.service_id) or not availability.is_available(
        tenant, professional, appointment.starts_at, appointment.ends_at,
        exclude_appointment_id=appointment.pk, public_rules=False, service=appointment.service,
    ):
        raise ValidationError("Este profissional não está disponível no horário escolhido.")


def _save_queue_customer(entry, *, tenant, unit, user):
    from scheduling.models import Customer
    if not entry.customer_id:
        customer = Customer(
            tenant=tenant, registered_unit=unit, registered_by=user,
            name=entry.customer_name, phone=entry.customer_phone,
        )
        try:
            customer.full_clean()
        except ValidationError as error:
            raise ValidationError(error.messages) from error
        customer.save()
        entry.customer = customer
    entry.customer_name = entry.customer.name
    entry.customer_phone = entry.customer.phone


def _save_special(obj, *, resource, request, tenant, is_new):
    if is_new and obj._meta.label_lower=="scheduling.customer":
        obj.registered_by=request.user
    special=resource.get("special")
    if _field(obj.__class__,"tenant"):
        obj.tenant=tenant
    if is_new and _field(obj.__class__,"created_by") and not getattr(obj,"created_by_id",None):
        obj.created_by=request.user

    if special=="appointment":
        if not obj.unit_id:
            obj.unit=tenant.units.filter(active=True).order_by("-is_primary","name").first()
        if obj.professional_id and not obj.professional.works_in(obj.unit):
            raise ValidationError({"professional":"O profissional selecionado pertence a outra unidade."})
        if obj.service_id and obj.starts_at:
            obj.ends_at=obj.starts_at+timedelta(minutes=obj.service.duration_minutes)
            obj.service_price_snapshot=obj.service.price
        if is_new:
            obj.created_by=request.user
    elif special=="financial_transaction":
        if not obj.unit_id:
            obj.unit=tenant.units.filter(active=True).order_by("-is_primary","name").first()
        if obj.status==obj.Status.PAID and not obj.paid_at:
            obj.paid_at=timezone.now()
    elif special=="barber_queue":
        if is_new:
            obj.joined_at=timezone.now()
        if obj.customer_id:
            obj.customer_name=obj.customer_name or obj.customer.name
            obj.customer_phone=obj.customer_phone or obj.customer.phone
    elif special=="customer_package":
        if is_new:
            obj.purchased_at=timezone.now()
    elif special=="arena_membership":
        if is_new:
            obj.created_by=request.user
    elif special=="support_ticket":
        if is_new:
            from operations.triage import classify_priority
            obj.user=request.user
            obj.protocol=f"SUP-{tenant.pk}-{timezone.now():%Y%m%d%H%M}-{secrets.token_hex(2).upper()}"
            obj.priority=classify_priority(obj.category,obj.subject,obj.description)
            obj.status=obj.Status.OPEN
    return obj


def _value(obj, name):
    if name=="unit":
        unit=getattr(obj,"unit",None)
        return unit.name if unit else "—"
    if name=="customer" and obj._meta.label_lower=="scheduling.appointment":
        return obj.customer_display_name
    if name=="reserved_products" and obj._meta.label_lower=="scheduling.appointment":
        reservations=list(obj.product_reservations.all())
        return ", ".join(f"{item.product.name} ({item.quantity:g})" for item in reservations) or "—"
    if name=="customer_name" and obj._meta.label_lower=="arena.reservation":
        return obj.customer_display_name
    from core.operation_forms import WEEKDAYS
    if name=="weekday":
        return dict(WEEKDAYS).get(getattr(obj,name,None),"Todos os dias")
    getter=getattr(obj,f"get_{name}_display",None)
    if getter:
        try:
            return getter()
        except Exception:
            pass
    value=getattr(obj,name,None)
    if value is None or value=="":
        return "—"
    if isinstance(value,bool):
        return "Sim" if value else "Não"
    if isinstance(value,Decimal):
        formatted=number_format(value,decimal_pos=2,use_l10n=True,force_grouping=True)
        field=_field(obj.__class__,name)
        money=field and field.decimal_places==2 and not any(part in name for part in ("quantity","percent","rate"))
        return f"R$ {formatted}" if money else formatted
    if isinstance(value,time):
        return value.strftime("%H:%M")
    if isinstance(value,date) and not isinstance(value,datetime):
        return value.strftime("%d/%m/%Y")
    if hasattr(value,"strftime"):
        try:
            local=timezone.localtime(value) if timezone.is_aware(value) else value
            return local.strftime("%d/%m/%Y %H:%M")
        except Exception:
            try:
                return value.strftime("%d/%m/%Y")
            except Exception:
                return str(value)
    return str(value)


def _headers(model, columns):
    from core.labels import field_label
    result=[]
    for name in columns:
        result.append(field_label(model,name))
    return result


@login_required
def setup_checklist(request):
    tenant=_require_tenant(request)
    if tenant is None:
        return redirect("portal-home")
    arena=segment_enabled(tenant,"arena")
    require_any_capability(request.user,"arena.manage" if arena else "agenda.manage")
    module="arena" if arena else "agenda"
    resources=PORTAL_MODULES[module]["resources"]
    from core.unit_scope import selected_unit,scope_queryset
    unit=selected_unit(request,tenant)
    _require_module_access(request.user,PORTAL_MODULES[module],tenant,module,
                           "quadras" if arena else "profissionais")
    if arena:
        definitions=[("Cadastre suas quadras","quadras",{"active":True}),
                     ("Defina preços de reserva","precos",{"active":True,"court__active":True}),
                     ("Defina horários das quadras","horarios-quadras",{"active":True,"court__active":True})]
    else:
        definitions=[("Cadastre sua equipe","profissionais",{"active":True}),
                     ("Cadastre serviços e responsáveis","servicos",{"active":True}),
                     ("Defina horários de atendimento","expedientes",{"active":True,"professional__active":True})]
    steps=[]
    for title,resource,filters in definitions:
        model=apps.get_model(resources[resource]["model"])
        steps.append({"title":title,"done":scope_queryset(model.objects.filter(tenant=tenant,**filters),unit).exists(),
                      "url":reverse("portal-resource-list",args=[module,resource]),"action":"Configurar"})
    can_publish=request.user.is_superuser or request.user.role=="owner"
    steps.extend([
        {"title":"Revise sua página pública","done":bool(tenant.description and tenant.public_headline),
         "url":reverse("tenant-branding") if can_publish else reverse("portal-home"),"action":"Revisar cadastro"},
        {"title":"Publique seu link de agendamento","done":tenant.public_enabled and tenant.public_booking_enabled,
         "url":reverse("tenant-public",args=[tenant.public_slug or tenant.slug]) if tenant.public_enabled else
                reverse("tenant-branding") if can_publish else reverse("portal-home"),
         "action":"Abrir página" if tenant.public_enabled else "Configurar publicação"},
    ])
    # A service and an unrelated timetable do not make an operational schedule.
    if not arena:
        from scheduling.availability import AvailabilityService
        from scheduling.models import Service,ProfessionalAvailability
        services=list(scope_queryset(Service.objects.filter(tenant=tenant,active=True),unit))
        hours=scope_queryset(ProfessionalAvailability.objects.filter(tenant=tenant,active=True,professional__active=True,
            professional__tenant=tenant),unit).select_related("professional")
        usable=any(AvailabilityService().professional_offers(tenant,h.professional_id,s.pk)
                   and s.duration_minutes <= (datetime.combine(date.today(),h.end_time)-datetime.combine(date.today(),h.start_time)).total_seconds()/60
                   for h in hours for s in services)
        steps[2]["done"]=usable
        steps[2]["title"]="Defina horários de atendimento compatíveis com os serviços"
    else:
        from arena.models import CourtHours,PriceRule
        rules=list(scope_queryset(PriceRule.objects.filter(tenant=tenant,active=True,court__active=True,court__tenant=tenant),unit))
        hours=scope_queryset(CourtHours.objects.filter(tenant=tenant,active=True,court__active=True,court__tenant=tenant),unit).select_related("court")
        def compatible(hour,rule):
            if hour.court_id!=rule.court_id or (rule.weekday and rule.weekday!=hour.weekday):
                return False
            if rule.valid_to and rule.valid_to<timezone.localdate():
                return False
            if rule.specific_date and (rule.specific_date<timezone.localdate() or rule.specific_date.isoweekday()!=hour.weekday):
                return False
            start=max(hour.start_time,rule.start_time or hour.start_time)
            end=min(hour.end_time,rule.end_time or hour.end_time)
            duration=max(hour.court.minimum_minutes,rule.minimum_duration_minutes or 0)
            maximum=min(hour.court.maximum_minutes,rule.maximum_duration_minutes or hour.court.maximum_minutes)
            window=(datetime.combine(date.today(),end)-datetime.combine(date.today(),start)).total_seconds()/60
            return duration<=maximum and window>=duration and (not rule.modality_id or hour.court.modalities.filter(pk=rule.modality_id,active=True).exists())
        steps[2]["done"]=any(compatible(hour,rule) for hour in hours for rule in rules)
        steps[2]["title"]="Defina horários nas quadras com preço cadastrado"
    blockers=[step for index,step in enumerate(steps) if index!=3 and not step["done"]]
    if not arena:
        from scheduling.models import TenantScheduleSettings
        from billing.payment_services import has_connected_tenant_gateway
        settings=TenantScheduleSettings.objects.filter(tenant=tenant).first()
        if settings and not settings.allow_pay_on_site and not (
            settings.online_booking_payments_enabled and (settings.allow_partial_payment or settings.allow_full_payment)
            and has_connected_tenant_gateway(tenant)
        ):
            blockers.append({"title":"Configure uma forma de pagamento ou permita pagar na unidade",
                "url":reverse("tenant-payment-gateway"),"action":"Configurar pagamento"})
    unit_steps=[
        {"title":"Revise o cadastro da unidade","done":bool(unit and unit.address and unit.city and unit.state),
         "url":reverse("tenant-branding") if can_publish else "","action":"Revisar unidade"},
        {"title":"Defina o funcionamento da unidade","done":bool(unit and unit.business_hours.filter(active=True).exists()),
         "url":reverse("portal-resource-list",args=["agenda","horarios-unidades"]) if has_capability(request.user,"agenda.manage") else "","action":"Configurar funcionamento"},
    ]
    extra_steps=[]
    if unit:
        extra_steps.append({'title':'Confirme o endereço completo e as coordenadas para o Explorar',
            'done':bool(unit.postal_code and unit.address and unit.address_number and unit.city and unit.state
                        and unit.latitude is not None and unit.longitude is not None),
            'url':reverse('tenant-branding') if can_publish else '', 'action':'Corrigir localização'})
    if not arena:
        from scheduling.models import Professional,ProfessionalAvailability,Service
        from scheduling.availability import AvailabilityService
        staff=list(scope_queryset(Professional.objects.filter(tenant=tenant,active=True),unit))
        missing_hours=[p for p in staff if not ProfessionalAvailability.objects.filter(tenant=tenant,professional=p,active=True).exists()]
        orphan_services=[s for s in scope_queryset(Service.objects.filter(tenant=tenant,active=True),unit)
            if not any(AvailabilityService().professional_offers(tenant,p.pk,s.pk) for p in staff)]
        for professional in missing_hours:
            extra_steps.append({'title':f'{professional.name}: horário de atendimento não cadastrado','done':False,
                'url':reverse('portal-resource-create',args=['agenda','expedientes']),'action':'Cadastrar horário'})
        for service in orphan_services:
            extra_steps.append({'title':f'{service.name}: nenhum profissional habilitado nesta unidade','done':False,
                'url':reverse('portal-resource-list',args=['agenda','profissionais']),'action':'Vincular profissional'})
    from billing.payment_services import has_connected_tenant_gateway
    from scheduling.models import TenantScheduleSettings
    from scheduling.availability import AvailabilityService
    scheduling_settings=TenantScheduleSettings.objects.filter(tenant=tenant).first() if not arena else None
    if scheduling_settings and scheduling_settings.online_booking_payments_enabled:
        extra_steps.append({'title':'Conecte a conta de recebimento para o pagamento online',
            'done':has_connected_tenant_gateway(tenant),'url':reverse('tenant-payment-gateway') if can_publish else '',
            'action':'Configurar recebimentos'})
    guided_steps=unit_steps+(steps if arena else [steps[0],steps[2],steps[1],*steps[3:]])+extra_steps
    completed=sum(step["done"] for step in guided_steps)
    return render(request,"portal/setup.html",{"tenant":tenant,"steps":steps,"completed":completed,
                  "guided_steps":guided_steps,"setup_unit":unit,
                  "progress":round(completed*100/len(guided_steps)),"arena_mode":arena,"blockers":blockers})


@login_required
def home(request):
    from .barber_reception import is_barber_reception
    if is_barber_reception(request.user):
        return redirect("reception-panel")
    from healthcare.navigation import workspace_enabled, dental_workspace
    if workspace_enabled(request):return redirect("dental-dashboard" if dental_workspace(request.user.tenant) else "physio-dashboard")
    if request.user.role=="professional" and not request.user.is_superuser:
        return redirect("professional-area")
    if request.user.is_superuser and request.GET.get("trocar")=="1":
        request.session.pop("portal_tenant_id",None)
    tenant=_require_tenant(request)
    if tenant is None:
        Tenant=apps.get_model("tenants","Tenant")
        return render(request,"portal/select_tenant.html",{"tenants":Tenant.objects.filter(deleted_at__isnull=True,archived_at__isnull=True).order_by("name")})

    from .activation import activation_status
    modules=available_modules(request.user,tenant)
    if tenant.simple_mode:
        from .simple_mode import dashboard_context
        return render(request,"portal/simple_home.html",dashboard_context(request,tenant,modules))
    from billing.models import Module,TenantModule
    selected=set(TenantModule.objects.filter(tenant=tenant,enabled=True,module__active=True)
        .values_list("module_id",flat=True))
    subscription=active_subscription(tenant)
    if subscription:
        selected.update(subscription.plan.module_links.filter(enabled=True,module__active=True)
            .values_list("module_id",flat=True))
    routes={(item["slug"],res["slug"]) for item in modules for res in item["resources"]}
    contracted=[]
    for module in Module.objects.filter(pk__in=selected,active=True).order_by("sort_order","name"):
        if not module_enabled(tenant,module.slug):
            continue
        route=CATALOG_LINKS.get(module.slug)
        contracted.append({"name":module.name,"description":module.description,
            "route":route if route in routes else None,"gateway":module.slug=="banking_integrations" and
                (request.user.is_superuser or request.user.role=="owner"),
            "documentation":module.slug=="api"})
    from core.unit_scope import selected_unit
    unit=selected_unit(request,tenant)
    public_professionals=(tenant.professionals.filter(active=True,public_slug__isnull=False,**({"unit":unit} if unit else {}))
                          .exclude(public_slug="").order_by("name") if tenant.public_enabled else [])
    from .public_identity import short_url
    public_professionals=list(public_professionals)
    for professional in public_professionals:
        professional.short_link=short_url(professional)
    return render(request,"portal/home.html",{
        "short_link":short_url(tenant,unit),
        "tenant":tenant,"modules":modules,"contracted_modules":contracted,
        "public_professionals":public_professionals,
        "arena_mode":segment_enabled(tenant,"arena"),
        "operation_health":operation_health(tenant,unit),
        "activation":activation_status(tenant,unit),
    })


def operation_health(tenant,unit=None):
    """Read-only readiness summary for the owner; never calls external providers."""
    from scheduling.models import Professional,Service,ProfessionalAvailability,TenantScheduleSettings
    from communications.models import TenantWhatsAppConnection
    from billing.payment_services import has_connected_tenant_gateway
    settings=TenantScheduleSettings.objects.filter(tenant=tenant).first()
    checks=[]
    checks.append({"key":"public","label":"Página pública","ok":bool(tenant.public_enabled and tenant.public_booking_enabled),
        "detail":"Ativa e pronta para receber agendamentos." if tenant.public_enabled and tenant.public_booking_enabled else "Ative a página e o agendamento público.","url":reverse("tenant-branding")})
    capacity=professional_capacity(tenant)
    team=Professional.objects.filter(tenant=tenant,active=True)
    services=Service.objects.filter(tenant=tenant,active=True)
    hours=ProfessionalAvailability.objects.filter(tenant=tenant,active=True,professional__active=True)
    if unit:
        team=team.for_unit(unit)
        services=services.filter(Q(unit=unit)|Q(unit__isnull=True))
        hours=hours.filter(Q(professional__unit=unit)|Q(professional__is_manager=True))
    team_exists=team.exists()
    checks.append({"key":"team","label":"Equipe","ok":team_exists and not capacity["exceeded"],
        "detail":(f"Equipe acima do limite: {capacity['used']} ativos para {capacity['limit']} autorizados. Os cadastros existentes foram preservados; solicite ampliação ou desative um profissional." if capacity["exceeded"] else "Há profissional ativo dentro do limite contratado." if team_exists else "Cadastre pelo menos um profissional."),"url":reverse("portal-resource-list",args=["agenda","profissionais"])})
    checks.append({"key":"services","label":"Serviços","ok":services.exists(),
        "detail":"Há serviço ativo." if services.exists() else "Cadastre pelo menos um serviço.","url":reverse("portal-resource-list",args=["agenda","servicos"])})
    checks.append({"key":"hours","label":"Expedientes dos profissionais","ok":hours.exists(),
        "detail":"Existe expediente de profissional. A disponibilidade também respeita o funcionamento da unidade, intervalos e bloqueios." if hours.exists() else "Defina os dias e horários de atendimento dos profissionais.","url":reverse("portal-resource-list",args=["agenda","expedientes"])})
    units=tenant.units.filter(active=True)
    if unit:
        units=units.filter(pk=unit.pk)
    units_without_hours=units.exclude(business_hours__active=True).exists()
    checks.append({"key":"unit_hours","label":"Funcionamento da unidade" if unit else "Funcionamento das unidades","ok":units.exists() and not units_without_hours,
        "detail":"Há funcionamento cadastrado nas unidades ativas." if units.exists() and not units_without_hours else "Cadastre o funcionamento de cada unidade. Ele é exibido na página pública e é separado do expediente de cada profissional.",
        "url":reverse("portal-resource-list",args=["agenda","horarios-unidades"]),"blocking":False})
    payment_ok=bool(settings and settings.allow_pay_on_site) or has_connected_tenant_gateway(tenant)
    checks.append({"key":"payments","label":"Recebimentos","ok":payment_ok,
        "detail":"Pagamento na unidade ou Mercado Pago configurado." if payment_ok else "Permita pagar na unidade ou conecte o Mercado Pago.","url":reverse("tenant-payment-gateway")})
    whatsapp=TenantWhatsAppConnection.objects.filter(tenant=tenant,enabled=True).exists()
    checks.append({"key":"whatsapp","label":"WhatsApp","ok":whatsapp,
        "detail":"Conexão habilitada." if whatsapp else "Opcional: conecte o WhatsApp para confirmações.","url":reverse("tenant-whatsapp-settings")})
    return checks


@login_required
def operation_diagnostics(request):
    tenant=_require_tenant(request)
    if tenant is None:
        return redirect("portal-home")
    require_any_capability(request.user,"agenda.manage")
    from core.unit_scope import selected_unit
    checks=operation_health(tenant,selected_unit(request,tenant))
    blocking=[item for item in checks if not item["ok"] and item["key"]!="whatsapp" and item.get("blocking",True)]
    return render(request,"portal/diagnostics.html",{"tenant":tenant,"checks":checks,
        "blocking_count":len(blocking),"ready":not blocking})


class ReceptionAccessForm(forms.Form):
    unit = forms.ModelChoiceField(queryset=None, label="Unidade da recepção", required=False)

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        from .barber_reception import is_barber_business
        if is_barber_business(tenant):
            self.fields["unit"].queryset = tenant.units.filter(active=True).order_by("name")
            self.fields["unit"].required = True
        else:
            self.fields.pop("unit")

    first_name=forms.CharField(label="Nome da recepção",max_length=150,
        help_text="Aparece nos registros do prontuário e do caixa no lugar do e-mail.")
    email=forms.EmailField(label="E-mail da recepção")
    password1=forms.CharField(label="Senha temporária",widget=forms.PasswordInput,
        help_text="A recepção deverá trocar esta senha no primeiro acesso.")
    password2=forms.CharField(label="Confirmar senha",widget=forms.PasswordInput)
    active=forms.BooleanField(label="Acesso ativo",required=False,initial=True)

    def clean(self):
        data=super().clean()
        if data.get("password1")!=data.get("password2"):
            self.add_error("password2","As senhas não conferem.")
        if data.get("password1"):
            from django.contrib.auth.password_validation import validate_password
            try:
                validate_password(data["password1"])
            except ValidationError as exc:
                self.add_error("password1",exc)
        return data


@login_required
def reception_access(request):
    tenant=_require_tenant(request) if request.user.is_superuser else request.user.tenant
    if not tenant:
        return redirect("portal-home")
    from .barber_reception import is_barber_business
    barber_business = is_barber_business(tenant)
    roles_allowed = {"owner", "manager", "tenant-admin"}
    if barber_business:
        roles_allowed.add("barber-manager")
    if not (request.user.is_superuser or request.user.role in roles_allowed):
        raise PermissionDenied("Somente a gestão pode cadastrar a recepção.")
    User=apps.get_model("accounts","User")
    team=User.objects.filter(tenant=tenant,deleted_at__isnull=True).exclude(role__in={"customer","professional"}).order_by("role","email")
    if request.method == "POST" and request.POST.get("action") == "assign-unit":
        from core.audit import append_audit
        from django.db.models import F

        if not barber_business:
            raise PermissionDenied
        member = get_object_or_404(team, pk=request.POST.get("user"), role="reception")
        unit = get_object_or_404(tenant.units.filter(active=True), pk=request.POST.get("unit"))
        before = member.reception_unit_id
        if before != unit.pk:
            with transaction.atomic():
                member.reception_unit = unit
                member.session_version = F("session_version") + 1
                member.save(update_fields=["reception_unit", "session_version"])
                append_audit(request=request, tenant=tenant, user=request.user,
                             action="team.reception.unit.changed", entity_type="User",
                             entity_id=member.pk, before={"unit_id": before}, after={"unit_id": unit.pk})
        messages.success(request, f"Acesso vinculado à unidade {unit.name}.")
        return redirect("reception-access")
    if request.method=="POST" and request.POST.get("action")=="rename":
        member=team.filter(pk=request.POST.get("user") or 0).first()
        if member is None:
            raise PermissionDenied
        name=" ".join((request.POST.get("first_name") or "").split())[:150]
        if not name:
            messages.error(request,"Informe o nome.")
        else:
            before=member.get_full_name()
            member.first_name,member.last_name=name,""
            member.save(update_fields=["first_name","last_name"])
            from core.audit import append_audit
            append_audit(tenant=tenant,user=request.user,request=request,action="team.member.renamed",entity_type="User",
                         entity_id=member.pk,before={"name":before},after={"name":name})
            messages.success(request,f"Nome salvo: {name}.")
        return redirect("reception-access")
    form=ReceptionAccessForm(request.POST or None, tenant=tenant)
    if request.method=="POST" and form.is_valid():
        data=form.cleaned_data
        User=apps.get_model("accounts","User")
        if User.objects.filter(email__iexact=data["email"]).exists():
            form.add_error("email","Este e-mail já pertence a uma conta.")
        else:
            user=User.objects.create_user(email=data["email"].lower(),password=data["password1"],tenant=tenant,
                role="reception",is_active=data["active"],must_change_password=True,first_name=data["first_name"].strip(),
                reception_unit=data.get("unit"))
            messages.success(request,f"Acesso de recepção criado para {user.first_name} ({user.email}).")
            return redirect("reception-access")
    roles={"owner":"Gestor","tenant-admin":"Gestor","manager":"Gerente","reception":"Recepção"}
    members=[{"user":m,"role":roles.get(m.role,m.role)} for m in team.select_related("reception_unit")]
    return render(request,"portal/reception_access.html",{"tenant":tenant,"form":form,"members":members,
        "reception_units": tenant.units.filter(active=True).order_by("name") if barber_business else None})


def available_modules(user,tenant):
    modules=[]
    for slug,module in PORTAL_MODULES.items():
        capability=module.get("capability")
        if capability and not has_capability(user,capability):
            continue
        if not user.is_superuser and slug in {"barbearia","arena","auto","saude"} and not segment_enabled(tenant,{"barbearia":"barbearia","arena":"arena","auto":"auto","saude":"saude"}[slug]):
            continue
        resources=[]
        for resource_slug,resource in module["resources"].items():
            if not _role_resource_visible(user,slug,resource_slug):
                continue
            if not _feature_allowed(user,tenant,slug,resource_slug):
                continue
            resources.append({"slug":resource_slug,"title":resource["title"]})
        if not resources:
            continue
        modules.append({"slug":slug,"title":module["title"],"description":module["description"],"resources":resources})
    return modules


@login_required
def select_tenant(request, tenant_id):
    if not request.user.is_superuser:
        raise PermissionDenied
    Tenant=apps.get_model("tenants","Tenant")
    tenant=get_object_or_404(Tenant,pk=tenant_id,deleted_at__isnull=True,archived_at__isnull=True)
    request.session["portal_tenant_id"]=tenant.pk
    messages.success(request,f"Empresa de homologação: {tenant.name}.")
    return redirect("portal-home")


@login_required
def resource_list(request,module_slug,resource_slug):
    # Legacy navigation points to the generic portal resource. Clinical records
    # now have their own secured dashboard and activation instructions.
    if (module_slug,resource_slug)==("saude","prontuarios"):
        return redirect("clinical-dashboard")
    require_any_capability(request.user,MODULE_CAPABILITIES.get(module_slug,"__denied__"))
    module_for_access=PORTAL_MODULES.get(module_slug)
    if not module_for_access: raise Http404
    _require_module_access(request.user,module_for_access,_tenant(request),module_slug,resource_slug)
    module,resource,model=_resource(module_slug,resource_slug)
    if not _role_resource_visible(request.user,module_slug,resource_slug):
        raise PermissionDenied("A recepção possui apenas os acessos operacionais autorizados.")
    if resource_slug=="clientes" and module_slug=="agenda":
        # Clínica odontológica: uma só lista de pacientes, a do prontuário (busca, cadastro e agendar).
        from healthcare.patient_record import access as dental_record_access
        try:
            dental_record_access(request.user)
        except PermissionDenied:
            pass
        else:
            from urllib.parse import urlencode
            keep={k:v for k,v in (("q",request.GET.get("q","").strip()),("inativos",request.GET.get("inativos",""))) if v}
            return redirect(reverse("dental-assessments")+("?"+urlencode(keep) if keep else "")+"#pacientes")
    if resource.get("custom_list")=="arena_games":
        return redirect("arena-games")
    if resource.get("custom_list")=="arena_commands":
        return redirect("arena-commands")
    if resource.get("custom_list")=="finance_pos":
        return redirect("finance-pos")
    if resource.get("custom_list")=="finance_cash":
        return redirect("finance-cash")
    if resource.get("custom_list")=="finance_commissions":
        return redirect("finance-commissions")
    if resource.get("custom_list")=="engagement_intelligence":
        return redirect("engagement-intelligence")
    if resource.get("custom_list")=="engagement_packages":
        return redirect("engagement-packages")
    if resource.get("custom_list")=="engagement_loyalty":
        return redirect("engagement-loyalty")
    if resource.get("custom_list")=="engagement_waitlist":
        return redirect("engagement-waitlist")
    if resource.get("custom_list")=="engagement_domains":
        return redirect("engagement-domains")
    if resource.get("custom_list")=="communications_inbox":
        return redirect("communications-inbox")
    if resource.get("custom_list")=="communications_notifications":
        return redirect("communications-notifications")
    tenant=_require_tenant(request)
    if tenant is None:
        return redirect("portal-home")
    qs=_tenant_queryset(model,tenant,request.user)
    if model._meta.label_lower=="healthcare.medicalrecordentry":
        from healthcare.services import clinical_records_for
        qs=clinical_records_for(user=request.user,tenant=tenant)
    if model._meta.label_lower=="scheduling.appointment":
        qs=qs.select_related("customer","service","professional","vehicle").prefetch_related("product_reservations__product")
    from core.unit_scope import selected_unit as resolve_unit,scope_queryset,view_unit,can_view_all_units
    from .barber_reception import is_barber_reception
    barber_front_desk = is_barber_reception(request.user)
    overview_list=(module_slug,resource_slug) in {("agenda","agendamentos"),("agenda","clientes"),("arena","reservas")}
    unit=view_unit(request,tenant) if overview_list else resolve_unit(request,tenant)
    if model._meta.label_lower=="scheduling.tenantschedulesettings" and unit:
        return redirect(reverse("unit-schedule-settings")+f"?unit={unit.pk}")
    manage_barber_units = _barber_unit_price(tenant, model) is not None
    if not manage_barber_units:
        qs=scope_queryset(qs,unit)
    selected_unit=str(unit.pk) if unit else ("all" if overview_list else "")
    unit_choices=[] if manage_barber_units or barber_front_desk else list(tenant.units.filter(active=True).order_by("-is_primary","name"))
    q=(request.GET.get("q") or "").strip()
    if q:
        lookup=Q()
        if model._meta.label_lower in {"scheduling.appointment","arena.reservation"}:
            lookup |= Q(customer__name__icontains=q)|Q(customer__phone__icontains=q)|Q(customer__email__icontains=q)
        if model._meta.label_lower=="scheduling.appointment":
            lookup |= Q(service__name__icontains=q)|Q(professional__name__icontains=q)
        elif model._meta.label_lower=="arena.reservation":
            lookup |= Q(court__name__icontains=q)|Q(modality__name__icontains=q)
        for field in model._meta.fields:
            if field.get_internal_type() in {"CharField","TextField","EmailField","SlugField"}:
                lookup |= Q(**{f"{field.name}__icontains":q})
        if lookup:
            qs=qs.filter(lookup)
    agenda_filters=(module_slug,resource_slug) in {("agenda","agendamentos"),("arena","reservas")}
    period=request.GET.get("period","") if agenda_filters else ""
    if barber_front_desk and agenda_filters and period not in {"today", "upcoming"}:
        period = "today"
    status=request.GET.get("status","") if agenda_filters else ""
    status_choices=model._meta.get_field("status").choices if agenda_filters else []
    if agenda_filters:
        if period=="today":
            tz=ZoneInfo(tenant.timezone or "America/Recife")
            local_today=timezone.now().astimezone(tz).date()
            start=datetime.combine(local_today,time.min,tzinfo=tz)
            qs=qs.filter(starts_at__gte=start,starts_at__lt=start+timedelta(days=1))
        elif period=="upcoming":
            qs=qs.filter(starts_at__gte=timezone.now(),status__in=["pending","confirmed","pending_payment"])
        elif period=="cancelled":
            qs=qs.filter(status="cancelled")
        elif period=="history":
            qs=qs.filter(Q(starts_at__lt=timezone.now())|Q(status__in=["completed","no_show"]))
            qs=qs.exclude(status="cancelled")
        else:
            period=""
        if status in dict(status_choices):
            qs=qs.filter(status=status)
        else:
            status=""
    qs=_apply_order(qs,resource.get("order"))[:300]
    columns=list(resource["columns"])
    if not segment_enabled(tenant,"auto") and "vehicle" in columns:
        columns.remove("vehicle")
    rows=[{"obj":obj,"cells":[_value(obj,c) for c in columns]} for obj in qs]
    dental_patients=False
    if resource_slug=="clientes":
        from healthcare.patient_record import access as dental_record_access
        try:
            dental_record_access(request.user)
            dental_patients=True
        except PermissionDenied:
            pass
    return render(request,"portal/list.html",{
        "dental_patients":dental_patients,
        "can_schedule":has_capability(request.user,"agenda.manage") and _role_resource_write(request.user,"agenda","agendamentos"),
        "tenant":tenant,"module_slug":module_slug,"module":module,
        "resource_slug":resource_slug,"resource":resource,
        "headers":_headers(model,columns),"rows":rows,"q":q,
        "customer_column":columns.index("customer") if model._meta.label_lower=="scheduling.appointment" else None,
        "barber_front_desk": barber_front_desk, "agenda_filters":agenda_filters,"period":period,"status_filter":status,"status_choices":status_choices,
        "unit_choices":unit_choices,"selected_unit":selected_unit,
        "unit_overview_choice":overview_list and can_view_all_units(request.user,tenant),
        "can_create":_role_resource_write(request.user,module_slug,resource_slug) and (resource.get("create",True) or bool(resource.get("custom_create"))),
        "can_edit":_role_resource_write(request.user,module_slug,resource_slug) and resource.get("edit",True),
        "professional_capacity":professional_capacity(tenant) if model._meta.label_lower=="scheduling.professional" else None,
        "can_manage_professionals":request.user.is_superuser or request.user.role in {
            "owner","manager","tenant-admin","barber-manager","arena-manager","auto-manager"
        },
    })


@login_required
def resource_create(request,module_slug,resource_slug):
    require_any_capability(request.user,MODULE_CAPABILITIES.get(module_slug,"__denied__"))
    module_for_access=PORTAL_MODULES.get(module_slug)
    if not module_for_access: raise Http404
    _require_module_access(request.user,module_for_access,_tenant(request),module_slug,resource_slug)
    tenant=_require_tenant(request)
    if tenant is None:
        return redirect("portal-home")
    module,resource,model=_resource(module_slug,resource_slug)
    if not _role_resource_visible(request.user,module_slug,resource_slug) or not _role_resource_write(request.user,module_slug,resource_slug):
        raise PermissionDenied("A recepção pode consultar esta área, mas não alterá-la.")
    custom=resource.get("custom_create")

    if custom=="barber_command":
        return redirect("barber-command-create")
    if custom=="arena_reservation":
        form=ArenaReservationForm(request.POST or None,tenant=tenant)
        if request.method=="POST" and form.is_valid():
            data=form.cleaned_data
            start=data["starts_at"]
            end=start+timedelta(minutes=data["duration_minutes"])
            try:
                reservation,_token=ArenaReservationService().create_reservation(
                    tenant=tenant,court=data["court"],start=start,end=end,
                    customer_name=data["customer_name"],customer_phone=data["customer_phone"],
                    customer_email=data["customer_email"],customer=data["customer"],
                    modality=data["modality"],payment_method=data["payment_method"],
                    source=model.Source.INTERNAL,created_by=request.user,notes=data["notes"],
                    accept_terms=False,public_rules=False,
                )
                messages.success(request,f"Reserva {reservation.public_id} criada.")
                return redirect("portal-resource-list",module_slug=module_slug,resource_slug=resource_slug)
            except ValidationError as exc:
                form.add_error(None,exc)
    elif custom=="medical_record":
        is_physio=((tenant.category or "").strip().lower()=="fisioterapia" or module_enabled(tenant,"physiotherapy"))
        if is_physio and request.method=="GET" and request.GET.get("record_type")!="physio_evolution":
            from urllib.parse import urlencode
            params={key:request.GET[key] for key in ("customer","appointment") if request.GET.get(key,"").isdigit()}
            return redirect(reverse("physio-assessment-create")+("?"+urlencode(params) if params else ""))
        form=(PhysiotherapyRecordForm(request.POST or None,tenant=tenant,user=request.user,initial={key:request.GET[key] for key in ("customer","assessment","record_type") if request.GET.get(key)}) if is_physio
              else MedicalRecordForm(request.POST or None,tenant=tenant))
        from healthcare.patient_scope import patients_for
        form.fields["customer"].queryset=patients_for(request.user).filter(active=True)
        form.fields["professional"].queryset=form.fields["professional"].queryset.filter(user=request.user)
        form.fields["appointment"].queryset=apps.get_model("scheduling","Appointment").objects.filter(tenant=tenant,professional__user=request.user)
        if request.method=="POST" and form.is_valid():
            data=form.cleaned_data
            try:
                if is_physio:
                    profile=getattr(data["professional"],"clinical_registration",None)
                    if not profile or profile.council!="CREFITO":
                        raise ValidationError("Cadastre o CREFITO em Identificação profissional antes do atendimento.")
                    if data["registration"].strip()!=profile.number:
                        raise ValidationError("CREFITO informado difere do cadastro profissional.")
                    kind=data["record_type"]
                    sections={
                        "chief_complaint":data.get("chief_complaint",""),"onset":data.get("onset",""),
                        "pain_level":data.get("pain_level"),"medical_history":data.get("medical_history",""),
                        "medications_allergies":data.get("medications_allergies",""),
                        "precautions":data.get("precautions",""),"functional_limits":data.get("functional_limits",""),
                        "goals":data.get("goals",""),"vital_signs":data.get("vital_signs",""),
                        "observation":data.get("observation",""),"range_of_motion":data.get("range_of_motion",""),
                        "strength":data.get("strength",""),"special_tests":data.get("special_tests",""),
                        "functional_scale":data.get("functional_scale",""),"physical_assessment":data.get("physical_assessment",""),
                        "clinical_impression":data.get("clinical_impression",""),"initial_plan":data.get("initial_plan",""),
                        "subjective":data.get("subjective",""),"treatment":data.get("treatment",""),
                        "response":data.get("response",""),"pain_session":data.get("pain_session",""),
                        "next_plan":data.get("next_plan",""),
                        **{key:data.get(key,"") for key in ("registration","medical_diagnosis","physiotherapy_diagnosis","palpation","neurological_assessment","prognosis","exercises","parameters","adverse_events","guidance","discharge","body_findings")},
                        "body_regions":[{"id":key,"label":dict(PHYSIO_BODY_AREAS)[key]} for key in data.get("body_regions",[])],
                    }
                    title="Avaliação fisioterápica" if kind=="physio_evaluation" else "Evolução fisioterápica"
                    content=json.dumps({"schema":"applanner.physiotherapy.v1","sections":sections},ensure_ascii=False)
                else:
                    kind=data["record_type"]; title=data["title"]; content=data["content"]
                create_record(
                    tenant=tenant,customer=data["customer"],professional=data["professional"],
                    appointment=data["appointment"],record_type=kind,
                    title=title,content=content,user=request.user,
                    physiotherapy_assessment=data.get("assessment") if is_physio else None,
                    ip=request.META.get("REMOTE_ADDR",""),
                )
                messages.success(request,"Registro salvo com conteúdo criptografado.")
                return redirect("portal-resource-list",module_slug=module_slug,resource_slug=resource_slug)
            except (ValidationError,PermissionDenied) as exc:
                form.add_error(None,exc)
    else:
        if not resource.get("create",True):
            raise PermissionDenied
        from core.unit_scope import selected_unit
        unit = selected_unit(request, tenant)
        form=_model_form(model,resource,request.POST or None,request.FILES or None,tenant=tenant,unit=unit)
        _configure_barber_reception_form(form, request.user, tenant, unit)
        _configure_barber_customer_unit(form, request.user, tenant, unit)
        if resource.get("special") == "barber_queue":
            form.fields["customer"].queryset = form.fields["customer"].queryset.filter(active=True)
            form.fields["customer"].label = "Cliente cadastrado"
            form.fields["customer"].empty_label = "Cadastrar novo cliente"
            form.fields["customer_name"].required = False
            form.fields["customer_phone"].label = "Telefone com DDD"
        barber_unit_price = _barber_unit_price(tenant, model)
        if barber_unit_price is not None:
            _add_barber_unit_confirmation(form, barber_unit_price, request.user)
        if (request.method=="GET" and model._meta.label_lower=="scheduling.appointment" and request.GET.get("customer","").isdigit()
                and "customer" in form.fields and form.fields["customer"].queryset.filter(pk=int(request.GET["customer"])).exists()):
            form.initial["customer"]=int(request.GET["customer"])
        if request.method=="GET" and model._meta.label_lower=="scheduling.appointment":
            # From a free slot of the agenda: professional and time come filled in; everything is validated on save.
            pro=request.GET.get("professional","")
            if pro.isdigit() and "professional" in form.fields and form.fields["professional"].queryset.filter(pk=int(pro)).exists():
                form.initial["professional"]=int(pro)
            when=request.GET.get("starts_at","")
            if when and "starts_at" in form.fields:
                try:
                    from datetime import datetime as _dt
                    form.initial["starts_at"]=_dt.fromisoformat(when[:16])
                except ValueError:
                    pass
        if request.user.role=="reception" and model._meta.label_lower=="finance.product":
            form.fields.pop("commission_type",None)
            form.fields.pop("commission_value",None)
        if resource.get("special")=="support_ticket":
            form.fields.pop("priority",None)
            form.fields.pop("status",None)
            if request.method=="GET" and request.GET.get("request")=="professional-extra":
                capacity=professional_capacity(tenant)
                form.initial.update(category="professional-extra",subject="Solicitação de profissional extra",
                    description=(f"Solicito análise de +1 vaga de profissional para {tenant.name}. "
                        f"Equipe atual: {capacity['used']} profissionais ativos; limite: {capacity['limit'] or 'não definido'}. "
                        "Informe o valor vigente definido pelo Master e as condições antes de qualquer contratação. "
                        "Unidade e quantidade desejadas: "))
        if request.method=="POST" and form.is_valid():
            obj=form.save(commit=False)
            try:
                obj=_save_special(obj,resource=resource,request=request,tenant=tenant,is_new=True)
                with transaction.atomic():
                    if barber_unit_price is not None:
                        obj.tenant = type(tenant).objects.select_for_update().get(pk=tenant.pk)
                        _validate_barber_unit_activation(obj.tenant, obj, form)
                    elif model._meta.label_lower in {"scheduling.professional","scheduling.customer","arena.court","barber.barberqueueentry"}:
                        obj.tenant=type(tenant).objects.select_for_update().get(pk=tenant.pk)
                    if model._meta.label_lower == "scheduling.customer":
                        obj.registered_unit = form.cleaned_data.get("customer_home_unit") if "customer_home_unit" in form.fields else unit
                    if resource.get("special") == "barber_queue":
                        _save_queue_customer(obj, tenant=tenant, unit=unit, user=request.user)
                    _validate_reception_booking(obj, request.user, tenant)
                    obj.full_clean()
                    obj.save()
                    form.save_m2m()
                messages.success(request,f"{resource['title']}: cadastro criado.")
                return redirect("portal-resource-list",module_slug=module_slug,resource_slug=resource_slug)
            except ValidationError as exc:
                form.add_error(None,exc)

    is_physio=(custom=="medical_record" and ((tenant.category or "").strip().lower()=="fisioterapia" or module_enabled(tenant,"physiotherapy")))
    return render(request,"portal/physiotherapy_record_form.html" if is_physio else "portal/form.html",{
        "tenant":tenant,"module_slug":module_slug,"module":module,
        "resource_slug":resource_slug,"resource":resource,"form":form,
        "inline_queue_customer": resource.get("special") == "barber_queue",
        "barber_appointment_slots": resource.get("special") == "appointment" and is_barber_reception(request.user),
        "title":f"Novo — {resource['title']}",
        "professional_capacity":professional_capacity(tenant) if model._meta.label_lower=="scheduling.professional" else None,
        "unit_billing_notice":_unit_billing_notice(tenant,module_slug,resource_slug),
        "body_areas":PHYSIO_BODY_AREAS if is_physio else [],
        "body_selected":(form["body_regions"].value() or []) if is_physio else [],
    })


@login_required
def resource_edit(request,module_slug,resource_slug,pk):
    require_any_capability(request.user,MODULE_CAPABILITIES.get(module_slug,"__denied__"))
    module_for_access=PORTAL_MODULES.get(module_slug)
    if not module_for_access: raise Http404
    _require_module_access(request.user,module_for_access,_tenant(request),module_slug,resource_slug)
    tenant=_require_tenant(request)
    if tenant is None:
        return redirect("portal-home")
    module,resource,model=_resource(module_slug,resource_slug)
    if not _role_resource_visible(request.user,module_slug,resource_slug) or not _role_resource_write(request.user,module_slug,resource_slug):
        raise PermissionDenied("A recepção pode consultar esta área, mas não alterá-la.")
    if not resource.get("edit",True):
        raise PermissionDenied
    from core.unit_scope import selected_unit,scope_queryset
    unit=selected_unit(request,tenant)
    barber_unit_price = _barber_unit_price(tenant, model)
    queryset = _tenant_queryset(model, tenant, request.user)
    if barber_unit_price is None:
        queryset = scope_queryset(queryset, unit)
    obj = get_object_or_404(queryset, pk=pk)
    professional_existing_active=model._meta.label_lower=="scheduling.professional" and obj.active
    form=_model_form(model,resource,request.POST or None,request.FILES or None,instance=obj,tenant=tenant,unit=unit)
    _configure_barber_reception_form(form, request.user, tenant, unit)
    _configure_barber_customer_unit(form, request.user, tenant, unit)
    if barber_unit_price is not None:
        _add_barber_unit_confirmation(form, barber_unit_price, request.user)
    if request.user.role=="reception" and model._meta.label_lower=="finance.product":
        form.fields.pop("commission_type",None)
        form.fields.pop("commission_value",None)
    if request.method=="POST" and form.is_valid():
        obj=form.save(commit=False)
        try:
            obj=_save_special(obj,resource=resource,request=request,tenant=tenant,is_new=False)
            with transaction.atomic():
                if barber_unit_price is not None:
                    obj.tenant = type(tenant).objects.select_for_update().get(pk=tenant.pk)
                    _validate_barber_unit_activation(obj.tenant, obj, form)
                elif model._meta.label_lower in {"scheduling.professional","scheduling.customer","arena.court"}:
                    obj.tenant=type(tenant).objects.select_for_update().get(pk=tenant.pk)
                if "customer_home_unit" in form.fields:
                    obj.registered_unit = form.cleaned_data["customer_home_unit"]
                _validate_reception_booking(obj, request.user, tenant)
                obj.full_clean()
                obj.save()
                form.save_m2m()
            messages.success(request,"Alterações salvas.")
            return redirect("portal-resource-list",module_slug=module_slug,resource_slug=resource_slug)
        except ValidationError as exc:
            form.add_error(None,exc)
    return render(request,"portal/form.html",{
        "tenant":tenant,"module_slug":module_slug,"module":module,
        "resource_slug":resource_slug,"resource":resource,"form":form,
        "title":f"Editar — {resource['title']}",
        "barber_appointment_slots": resource.get("special") == "appointment" and is_barber_reception(request.user),
        "professional_capacity":professional_capacity(tenant) if model._meta.label_lower=="scheduling.professional" else None,
        "professional_existing_active":professional_existing_active,
        "appointment_identity":obj if model._meta.label_lower=="scheduling.appointment" else None,
        "unit_billing_notice":_unit_billing_notice(tenant,module_slug,resource_slug),
    })


@login_required
def resource_detail(request,module_slug,resource_slug,pk):
    require_any_capability(request.user,MODULE_CAPABILITIES.get(module_slug,"__denied__"))
    module_for_access=PORTAL_MODULES.get(module_slug)
    if not module_for_access: raise Http404
    _require_module_access(request.user,module_for_access,_tenant(request),module_slug,resource_slug)
    tenant=_require_tenant(request)
    if tenant is None:
        return redirect("portal-home")
    module,resource,model=_resource(module_slug,resource_slug)
    obj=get_object_or_404(_tenant_queryset(model,tenant,request.user),pk=pk)
    if resource.get("detail")=="barber_command":
        return redirect("barber-command-detail",pk=obj.pk)
    if resource.get("detail")=="auto_job":
        return redirect("auto-job-detail",pk=obj.pk)
    if resource.get("detail")=="arena_tournament":
        return redirect("arena-tournament-detail",pk=obj.pk)
    if resource.get("detail")=="arena_class":
        return redirect("arena-class-detail",pk=obj.pk)
    if resource.get("detail")=="medical_record":
        content=read_record(entry=obj,user=request.user,ip=request.META.get("REMOTE_ADDR",""))
        if (tenant.category or "").strip().lower()=="fisioterapia" and content.startswith('{"schema":"applanner.physiotherapy.v1"'):
            payload=json.loads(content)
            labels={
                "chief_complaint":"Queixa principal","onset":"Início e contexto","pain_level":"Dor (0 a 10)",
                "medical_history":"Histórico relevante","medications_allergies":"Medicamentos, alergias e cirurgias",
                "precautions":"Precauções e sinais de alerta","functional_limits":"Limitações funcionais",
                "goals":"Objetivos","vital_signs":"Sinais vitais e medidas","observation":"Inspeção, postura e marcha",
                "range_of_motion":"Amplitude de movimento","strength":"Força muscular","special_tests":"Testes específicos",
                "functional_scale":"Escalas e testes funcionais","physical_assessment":"Outros achados",
                "clinical_impression":"Impressão clínica","initial_plan":"Plano terapêutico inicial",
                "subjective":"Relato do paciente","treatment":"Procedimentos aplicados",
                "response":"Resposta e evolução observada","pain_session":"Dor antes/depois",
                "next_plan":"Próxima conduta",
                "registration":"CREFITO responsável","medical_diagnosis":"Diagnóstico médico informado",
                "physiotherapy_diagnosis":"Diagnóstico fisioterapêutico","palpation":"Palpação",
                "neurological_assessment":"Avaliação neurológica","prognosis":"Prognóstico e reavaliação",
                "exercises":"Exercícios","parameters":"Parâmetros terapêuticos","adverse_events":"Intercorrências",
                "guidance":"Orientações","discharge":"Reavaliação e alta",
            }
            sections=[{"label":labels[k],"value":v} for k,v in payload.get("sections",{}).items()
                if k in labels and v not in (None,"")]
            return render(request,"portal/medical_record.html",{
                "tenant":tenant,"module_slug":module_slug,"module":module,
                "resource_slug":resource_slug,"resource":resource,"entry":obj,
                "physiotherapy":True,"sections":sections,
                "body_regions":payload.get("sections",{}).get("body_regions",[]),
                "body_findings":[{"label":dict(PHYSIO_BODY_AREAS).get(key,key),**value} for key,value in payload.get("sections",{}).get("body_findings",{}).items()],
            })
        return render(request,"portal/medical_record.html",{
            "tenant":tenant,"module_slug":module_slug,"module":module,
            "resource_slug":resource_slug,"resource":resource,"entry":obj,"content":content,
        })
    raise Http404
