from django.views.generic import RedirectView
from healthcare.drive_views import configuration as clinical_drive_configuration, callback as clinical_drive_callback
from .global_search import search as global_search
from communications.mobile_portal import providers
from django.urls import path
from barber import master_assistant
from barber.ai_views import master_ai as barber_ai_master
from healthcare import master_records
from . import master, master_access_release, master_board, master_console, master_retention, simple_mode, customer_import_views
from .branding import platform_homepage
from communications.master_whatsapp import master_whatsapp_flow,master_whatsapp_messages,master_whatsapp_attachment,master_whatsapp_simulate
from .master_email import email_templates,smtp_settings,waive_onboarding_email
from communications.master_marketing import campaigns,create_campaign,cancel_campaign,import_contacts
from billing.fiscal import master_fiscal_document
from billing.fiscal_views import settings_view as fiscal_settings,center as nfse_center,retry as nfse_retry

from finance.platform_dashboard import dashboard as finance_dashboard

from .company_health_views import dashboard as company_health_dashboard
from operations.master_support import ticket_detail as support_ticket

from operations.monitoring import dashboard as runtime_monitor

from contenthub.help_views import master_questions as help_questions

urlpatterns=[
    path("ia/", barber_ai_master, name="master-ai"),
    path("ia/assistente/", master_assistant.page, name="master-assistant"),
    path("ia/assistente/analisar/", master_assistant.run_start, name="master-assistant-start"),
    path("ia/assistente/<int:pk>/", master_assistant.run_status, name="master-assistant-status"),
    path("ia-barbearias/", RedirectView.as_view(pattern_name="master-ai", permanent=False)),
    path("ajuda-perguntas/",help_questions,name="master-help-questions"),
    path("empresas/<int:pk>/backup-clinico/",clinical_drive_configuration,name="master-clinical-drive"),
    path("backup-clinico/google/retorno/",clinical_drive_callback,name="master-clinical-drive-callback"),
    path("importar-clientes/", customer_import_views.upload, name="master-customer-import"),
    path("importar-clientes/modelo.csv", customer_import_views.example, name="master-customer-import-example"),
    path("importar-clientes/<int:pk>/", customer_import_views.detail, name="master-customer-import-detail"),
    path("importar-clientes/<int:pk>/relatorio/", customer_import_views.report, name="master-customer-import-report"),
    path("provedores-notificacao/",providers,name="master-delivery-providers"),
    path("busca/",global_search,name="master-global-search"),
    path("painel-empresas/",master_board.companies,name="master-companies"),
    path("sair-da-empresa/",master_board.leave_company,name="master-leave-company"),
    path("empresas/<int:pk>/modo-simples/",simple_mode.set_mode,name="master-company-simple-mode"),
    path("fiscal/configuracao/",fiscal_settings,name="master-fiscal-settings"),
    path("fiscal/notas/",nfse_center,name="master-nfse-center"),
    path("fiscal/notas/<int:pk>/processar/",nfse_retry,name="master-nfse-retry"),
    path("monitoramento/",runtime_monitor,name="master-runtime-monitor"),
    path("saude-empresas/",company_health_dashboard,name="master-company-health"),
    path("suporte/<int:pk>/atendimento/",support_ticket,name="master-support-ticket"),
    path("cobrancas/<int:pk>/financeiro/",master_retention.consult_accounting,name="master-financial-consult"),
    path("retencao/",master_retention.dashboard,name="master-retention"),
    path("retencao/<int:pk>/motivo/",master_retention.save_note,name="master-retention-note"),
    path("alertas/",master_console.alerts,name="master-alerts"),
    path("cobrancas/",master_console.charges,name="master-charges"),
    path("cobrancas/<int:pk>/",master_console.charge_detail,name="master-charge-detail"),
    path("cobrancas/<int:pk>/consultar/",master_console.charge_consult,name="master-charge-consult"),
    path("relatorios/",master_console.reports,name="master-reports"),
    path("empresas/<int:pk>/ficha/",master_console.company_detail,name="master-company-detail"),
    path("empresas/<int:pk>/prontuarios/",master_records.patients,name="master-patient-records"),
    path("empresas/<int:pk>/prontuarios/<int:customer_pk>/",master_records.patient,name="master-patient-record"),
    path("empresas/<int:pk>/importar-fichas/",master_records.import_sheets,name="master-record-import"),
    path("empresas/<int:pk>/<str:action>/confirmar/",master_console.company_lifecycle,name="master-company-lifecycle"),
    path("financeiro/painel/",finance_dashboard,name="master-finance-dashboard"),
    path("liberar-acesso/",master_access_release.companies,name="master-access-release"),
    path("liberar-acesso/<int:pk>/",master_access_release.company,name="master-access-release-company"),
    path("liberar-acesso/<int:pk>/usuarios/<int:user_pk>/",master_access_release.release,name="master-access-release-user"),
    path("empresas/<int:pk>/acessos/",master.tenant_access,name="master-tenant-access"),
    path("empresas/<int:pk>/enviar-termos/",master.send_tenant_terms,name="master-send-tenant-terms"),
    path("usuarios/<int:pk>/excluir/",master.remove_user,name="master-user-remove"),
    path("planos/<int:pk>/excluir/",master.delete_plan,name="master-plan-delete"),
    path("marketing/",campaigns,name="master-marketing"),
    path("marketing/criar/",create_campaign,name="master-marketing-create"),
    path("marketing/importar/",import_contacts,name="master-marketing-import"),
    path("marketing/<int:pk>/cancelar/",cancel_campaign,name="master-marketing-cancel"),
    path("pagina-inicial/",platform_homepage,name="master-homepage"),
    path("pagamentos/cadastro-bancario/",master.platform_payment_gateway,name="master-platform-payment"),
    path("pagamentos/mercado-pago/",master.platform_payment_gateway,name="master-platform-payment-legacy"),
    path("email/smtp/",smtp_settings,name="master-smtp-settings"),
    path("notas-fiscais/<int:pk>/",master_fiscal_document,name="master-fiscal-document"),
    path("email/modelos/",email_templates,name="master-email-templates"),
    path("email/modelos/<slug:key>/",email_templates,name="master-email-template-edit"),
    path("onboarding/<int:pk>/dispensa-email/",waive_onboarding_email,name="master-onboarding-waive-email"),
    path("whatsapp/",master.master_whatsapp_inbox,name="master-whatsapp"),
    path("whatsapp/estado/",master.master_whatsapp_status,name="master-whatsapp-status"),
    path("whatsapp/parear/",master.master_whatsapp_connect,name="master-whatsapp-connect"),
    path("whatsapp/desconectar/",master.master_whatsapp_disconnect,name="master-whatsapp-disconnect"),
    path("whatsapp/receber/",master.master_whatsapp_receive,name="master-whatsapp-receive"),
    path("whatsapp/fluxo/",master_whatsapp_flow,name="master-whatsapp-flow"),
    path("whatsapp/fluxo/simular/",master_whatsapp_simulate,name="master-whatsapp-simulate"),
    path("whatsapp/anexo/<int:pk>/",master_whatsapp_attachment,name="master-whatsapp-attachment"),
    path("whatsapp/<int:pk>/mensagens/",master_whatsapp_messages,name="master-whatsapp-messages"),
    path("whatsapp/<int:pk>/",master.master_whatsapp_conversation,name="master-whatsapp-conversation"),
    path("acoes/<str:action>/",master.operational_action,name="master-operational-action"),
    path("acoes/<str:action>/<int:pk>/",master.operational_action,name="master-operational-object-action"),
    path("",master.home,name="master-home"),
    path("chatbot/",master.chatbot_flow,name="master-chatbot"),
    path("planos/<int:pk>/modulos/",master.plan_modules,name="master-plan-modules"),
    path("<slug:slug>/",master.resource_list,name="master-resource-list"),
    path("<slug:slug>/novo/",master.resource_form,name="master-resource-create"),
    path("<slug:slug>/<int:pk>/editar/",master.resource_form,name="master-resource-edit"),
]
