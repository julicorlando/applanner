from healthcare import workspace_views as physio_workspace
from django.urls import path
from . import portal, operation_insights, reception_app, barber_customers
from barber import ai_views as barber_ai
from .branding import tenant_branding, workspace_logo
from .unit_settings import unit_schedule_settings
from .bulk_work_schedule import bulk_work_schedule
from billing.tenant_gateway import tenant_gateway
from .professional_area import professional_area, professional_access, professional_appointment, professional_waitlist, reception_appointment
from scheduling.ratings import tenant_ratings
from engagement.referrals import referrals

from .booking_funnel import dashboard as booking_funnel

from .professional_blocks import blocks
from .business_groups import dashboard as business_groups
from communications import mobile_portal
from .calendar_view import calendar,move
from .global_search import search
from .work_notes import notes,photo
from .professional_materials import materials

from contenthub import help_views

urlpatterns = [
    path("agenda/clientes-rapido/", barber_customers.customers, name="barber-customer-quick"),
    path("profissional/assistente-ia/", barber_ai.assistant, name="barber-ai"),
    path("profissional/assistente-ia/analisar/", barber_ai.run_start, name="barber-ai-start"),
    path("profissional/assistente-ia/<int:pk>/", barber_ai.run_status, name="barber-ai-status"),
    path("ajuda/",help_views.center,name="help-center"),
    path("ajuda/sugestoes/",help_views.suggestions,name="help-suggestions"),
    path("ajuda/buscar/",help_views.search,name="help-search"),
    path("ajuda/retorno/",help_views.feedback,name="help-feedback"),
    path("ajuda/abriu/<slug:slug>/",help_views.opened,name="help-opened"),
    path("odontologia/dashboard/",physio_workspace.dashboard,name="dental-dashboard"),
    path("odontologia/configuracoes/",physio_workspace.settings,name="dental-settings"),
    path("odontologia/implantacao/",physio_workspace.implementation,name="dental-implementation"),
    path("fisioterapia/dashboard/",physio_workspace.dashboard,name="physio-dashboard"),
    path("fisioterapia/configuracoes/",physio_workspace.settings,name="physio-settings"),
    path("agenda/expedientes/em-massa/", bulk_work_schedule, name="bulk-work-schedule"),
    path('identidade/logo/', workspace_logo, name='workspace-company-logo'),
    path("profissional/notificacoes/",mobile_portal.user_preferences,name="professional-notification-preferences"),
    path("profissional/notificacoes/push/",mobile_portal.subscription,name="professional-push-subscription"),
    path("grupos/",business_groups,name="business-groups"),
    path("profissional/consumo/<int:pk>/",materials,name="professional-materials"),
    path("busca/",search,name="operation-search"),
    path("profissional/busca/",search,name="professional-search"),
    path("calendario/",calendar,name="operation-calendar"),
    path("agenda/agendamentos/<int:pk>/mover/",move,name="operation-calendar-move"),
    path("profissional/ficha/<int:pk>/",notes,name="appointment-work-notes"),
    path("profissional/foto/<int:pk>/",photo,name="appointment-work-photo"),
    path("profissional/bloqueios/",blocks,name="professional-blocks"),
    path("funil-agendamento/",booking_funnel,name="booking-funnel"),
    path('hoje/',operation_insights.today,name='operation-today'),
    path('hoje/<int:pk>/acao/',operation_insights.appointment_action,name='operation-today-action'),
    path('indicadores/',operation_insights.performance,name='operation-performance'),
    path('cliente/<int:pk>/historico/',operation_insights.customer_history,name='customer-history'),
    path("configuracao-unidade/",unit_schedule_settings,name="unit-schedule-settings"),
    path("primeiros-passos/",portal.setup_checklist,name="portal-setup"),
    path("diagnostico/",portal.operation_diagnostics,name="portal-diagnostics"),
    path("recepcao/novo/",portal.reception_access,name="reception-access"),
    path("recepcao/agendamento/<int:pk>/",reception_appointment,name="reception-appointment"),
    path("recepcao/painel/",reception_app.panel,name="reception-panel"),
    path("recepcao/instalar/",reception_app.install,name="reception-app-install"),
    path("recepcao/instalar/windows/",reception_app.windows_installer,name="reception-app-windows"),
    path("profissional/",professional_area,name="professional-area"),
    path("profissional/indicacoes/",referrals,name="professional-referrals"),
    path("profissional/espera/<int:pk>/",professional_waitlist,name="professional-waitlist"),
    path("profissional/agendamento/<int:pk>/",professional_appointment,name="professional-appointment"),
    path("avaliacoes/",tenant_ratings,name="tenant-ratings"),
    path("profissionais/<int:pk>/acesso/",professional_access,name="professional-access"),
    path("cadastro-bancario/",tenant_gateway,name="tenant-payment-gateway"),
    path("pagamentos/mercado-pago/",tenant_gateway,name="tenant-payment-gateway-legacy"),
    path("minha-pagina/",tenant_branding,name="tenant-branding"),
    path("", portal.home, name="portal-home"),
    path("tenant/<int:tenant_id>/", portal.select_tenant, name="portal-select-tenant"),
    path("<slug:module_slug>/<slug:resource_slug>/", portal.resource_list, name="portal-resource-list"),
    path("<slug:module_slug>/<slug:resource_slug>/novo/", portal.resource_create, name="portal-resource-create"),
    path("<slug:module_slug>/<slug:resource_slug>/<int:pk>/", portal.resource_detail, name="portal-resource-detail"),
    path("<slug:module_slug>/<slug:resource_slug>/<int:pk>/editar/", portal.resource_edit, name="portal-resource-edit"),
]
