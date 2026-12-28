from .automation_switches import toggle as automation_toggle
from django.urls import path
from . import portal,tenant_chatbot
from .mobile_portal import tenant_channels
from .tenant_whatsapp import tenant_whatsapp_settings
from .whatsapp_delivery_views import deliveries as whatsapp_deliveries

from .delivery_center import dashboard as deliveries,retry as delivery_retry

urlpatterns=[
    path("canais/",tenant_channels,name="tenant-delivery-channels"),
    path("entregas/",deliveries,name="communications-deliveries"),
    path("entregas/<int:pk>/reenviar/",delivery_retry,name="communications-delivery-retry"),
    path("chatbot/",tenant_chatbot.builder,name="tenant-whatsapp-chatbot"),
    path("chatbot/simular/",tenant_chatbot.simulate,name="tenant-whatsapp-simulate"),
    path("conectar/",tenant_whatsapp_settings,name="tenant-whatsapp-settings"),
    path("automacoes/",automation_toggle,name="whatsapp-automation-toggle"),
    path("whatsapp/entregas/",whatsapp_deliveries,name="whatsapp-deliveries"),
    path("",portal.inbox,name="communications-inbox"),
    path("notificacoes/",portal.notifications,name="communications-notifications"),
    path("<int:pk>/",portal.conversation,name="communications-conversation"),
    path("<int:pk>/acao/",portal.conversation_action,name="communications-conversation-action"),
]
