from django.contrib import admin
from accounts.api_access import api_resource
from core.reception_app import manifest as reception_app_manifest, icon_ico as reception_app_ico
from django.urls import include, path
from barber.intelligence_portal import recovery_accept

from billing.webhooks import mercadopago_platform_webhook, mercadopago_tenant_webhook
from development.views import payment_webhook as development_payment_webhook
from core.views import healthz, home, professional_public, tenant_public
from operations.status_page import public_status
from core.branding import public_platform_favicon, public_platform_logo, public_tenant_image, public_professional_image, public_blog_image
from tenants.onboarding import onboarding
from communications.views import marketing_click, marketing_open, marketing_unsubscribe, whatsapp_webhook
from communications.tenant_whatsapp import tenant_whatsapp_receive
from communications.master_whatsapp import public_master_whatsapp_chat
from clinicextras.views import pix_public as clinic_pix_public
from contenthub.views import blog_post, landing, public_directory, public_directory_page
from engagement.referrals import referral_redirect
from scheduling.public_views import appointment_page
from scheduling.ratings import public_rating
from scheduling.public_api import (
    CustomerAppointmentAPIView,
    PublicAvailabilityAPIView,
    PublicBookingAPIView, PublicWaitlistAPIView,
)
from arena.public import CourtSlotsAPIView, CourtBookingAPIView, court_reservation_page

from core.booking_funnel import track

from core.web_app import manifest as web_app_manifest, icon as web_app_icon, worker as web_app_worker
from core.public_identity import tenant_short_link, professional_short_link

from scheduling.customer_portal import portal as customer_portal
from scheduling.bundles import BundleAPIView,bundle_page
from scheduling import card_payments
from communications import mobile_portal

from healthcare import waiting_room, offline, document_validation
from tattoo import public as tattoo_public
from core.barber_host import handoff as barber_host_handoff

urlpatterns = [
    path("offline/clinica/", offline.shell, name="clinical-offline-shell"),
    path("validar/<str:code>/", document_validation.validate, name="clinical-document-validate"),
    path("tv/<str:token>/", waiting_room.short_link, name="waiting-room-short"),
    path("tv/<slug:slug>/<str:token>/", waiting_room.screen, name="waiting-room-screen"),
    path("tv/<slug:slug>/<str:token>/dados/", waiting_room.feed, name="waiting-room-feed"),
    path("tv/<slug:slug>/<str:token>/midia/<int:pk>/", waiting_room.media, name="waiting-room-media"),
    path("vaga-beleza/<str:token>/",recovery_accept,name="beauty-recovery-accept"),
    path("desenvolvimento/", include("development.urls")),
    path("webhooks/desenvolvimento/pagamentos/<uuid:public_id>/", development_payment_webhook, name="development-payment-webhook"),
    path("master/clientes-desenvolvimento/", include("development.master_urls")),
    path("p/<slug:slug>/notificacoes/",mobile_portal.customer_preferences,name="customer-notification-preferences"),
    path("p/<slug:slug>/notificacoes/push/",mobile_portal.subscription,name="customer-push-subscription"),
    path("account/notificacoes/push/",mobile_portal.subscription,name="user-push-subscription"),
    path("account/notificacoes/",mobile_portal.user_preferences,name="user-notification-preferences"),
    path("agendamento/<str:token>/cartao/",card_payments.page,name="public-appointment-card"),
    path("agendamento/<str:token>/cartao/processar/",card_payments.submit,name="public-appointment-card-submit"),
    path("api/public/<slug:slug>/bundle/",BundleAPIView.as_view(),name="public-bundle-api"),
    path("p/<slug:slug>/sequencia/",bundle_page,name="public-bundle-booking"),
    path("p/<slug:slug>/cliente/",customer_portal,name="customer-portal"),
    path("imagens/app-worker.js",web_app_worker,name="web-app-worker"),
    path("imagens/app.webmanifest",web_app_manifest,name="web-app-manifest"),
    path("imagens/recepcao.webmanifest",reception_app_manifest,name="reception-app-manifest"),
    path("imagens/recepcao.ico",reception_app_ico,name="reception-app-ico"),
    path("imagens/app/<int:size>.png",web_app_icon,name="web-app-icon"),
    path("s/p/<slug:code>/", professional_short_link, name="professional-short-link"),
    path("s/<slug:code>/", tenant_short_link, name="tenant-short-link"),
    path("api/public/<slug:slug>/funil/",track,name="public-booking-funnel"),
    path("api/v1/<slug:key>/",api_resource,name="personal-api-list"),
    path("api/v1/<slug:key>/<int:pk>/",api_resource,name="personal-api-detail"),
    path("inicio/",onboarding,name="tenant-onboarding"),
    path("healthz/", healthz, name="healthz"),
    path("status/", public_status, name="platform-status"),
    path("imagens/logo/",public_platform_logo,name="public-platform-logo"),
    path("imagens/favicon/",public_platform_favicon,name="public-platform-favicon"),
    path("imagens/empresa/<int:pk>/<str:kind>/",public_tenant_image,name="public-tenant-image"),
    path("imagens/profissional/<int:pk>/",public_professional_image,name="public-professional-image"),
    path("imagens/noticia/<int:pk>/",public_blog_image,name="public-blog-image"),
    path("atendimento/chat/", public_master_whatsapp_chat, name="public-master-whatsapp-chat"),
    path("pix/<str:token>/", clinic_pix_public, name="extras-pix-public"),
    path("", home, name="home"),
    path("admin", admin.site.index),
    path("admin/", admin.site.urls),
    path("account/troca-de-dominio/", barber_host_handoff, name="barber-host-handoff"),
    path("account/", include("accounts.urls")),
    path("", include("billing.urls")),
    path("legal/", include("legal.urls")),
    path("app/odontologia/", include("healthcare.urls")),
    path("app/clinica/recursos/", include("clinicextras.urls")),
    path("app/clinica/", include("healthcare.clinic_urls")),
    path("app/barbearia/", include("barber.urls")),
    path("app/profissional/estudio/", include("tattoo.urls")),
    path("imagens/tatuagem/<int:pk>/", tattoo_public.portfolio_image, name="tattoo-portfolio-image"),
    path("p/<slug:slug>/orcamento/", tattoo_public.quote_request, name="tattoo-quote-request"),
    path("p/<slug:slug>/orcamento/<str:token>/", tattoo_public.quote_public, name="tattoo-quote-public"),
    path("p/<slug:slug>/ficha/<str:token>/", tattoo_public.health_public, name="tattoo-health-public"),
    path("app/auto/", include("auto.urls")),
    path("auto/", include("auto.public_urls")),
    path("app/arena/", include("arena.urls")),
    path("app/financeiro/", include("finance.urls")),
    path("app/relacionamento/", include("engagement.urls")),
    path("app/suporte/", include("operations.urls")),
    path("app/comunicacao/", include("communications.urls")),
    path("app/", include("core.portal_urls")),
    path("commercial/", include("commercial.urls")),
    path("master/", include("core.master_urls")),
    path("indique/<str:code>/",referral_redirect,name="public-referral"),
    path("directory/", public_directory_page, name="public-directory"),
    path("api/directory/", public_directory, name="public-directory-api"),
    path("estabelecimentos/", public_directory_page, name="public-directory-page"),
    path("p/<slug:slug>/profissional/<slug:professional_slug>/", professional_public, name="professional-public"),
    path("p/<slug:slug>/", tenant_public, name="tenant-public"),
    path("agendamento/<str:token>/", appointment_page, name="public-appointment-page"),
    path("arena/reserva/<str:token>/",court_reservation_page,name="public-arena-reservation"),
    path("avaliar/<str:token>/", public_rating, name="public-appointment-rating"),
    path("blog/<slug:slug>/", blog_post, name="blog-post"),
    path("landing/<slug:slug>/", landing, name="landing"),
    path("tracking/email/<uuid:token>/open.gif", marketing_open, name="marketing-open"),
    path("tracking/email/unsubscribe/<str:token>/", marketing_unsubscribe, name="marketing-unsubscribe"),
    path("tracking/email/<uuid:token>/click/", marketing_click, name="marketing-click"),
    path("webhooks/whatsapp/", whatsapp_webhook, name="whatsapp-webhook"),
    path("webhooks/tenant-whatsapp/", tenant_whatsapp_receive, name="tenant-whatsapp-receive"),
    path("api/scheduling/", include("scheduling.urls")),
    path("api/public/<slug:slug>/availability/", PublicAvailabilityAPIView.as_view(), name="public-availability"),
    path("api/public/<slug:slug>/arena/slots/",CourtSlotsAPIView.as_view(),name="public-arena-slots"),
    path("api/public/<slug:slug>/arena/book/",CourtBookingAPIView.as_view(),name="public-arena-book"),
    path("api/public/<slug:slug>/book/", PublicBookingAPIView.as_view(), name="public-booking"),
    path("api/public/<slug:slug>/waitlist/", PublicWaitlistAPIView.as_view(), name="public-waitlist"),
    path("api/public/appointments/<str:token>/", CustomerAppointmentAPIView.as_view(), name="public-appointment-manage"),
    path("webhooks/pagamentos/", mercadopago_platform_webhook, name="payment-platform-webhook"),
    path("webhooks/tenant/pagamentos/<slug:slug>/", mercadopago_tenant_webhook, name="payment-tenant-webhook"),
    path("webhooks/mercadopago/", mercadopago_platform_webhook, name="mercadopago-platform-webhook"),
    path("webhooks/tenant/mercadopago/<slug:slug>/", mercadopago_tenant_webhook, name="mercadopago-tenant-webhook"),
]
