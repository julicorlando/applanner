from django.urls import path

from . import views

urlpatterns = [
    path("", views.hub, name="extras-hub"),
    path("configurar/", views.feature_settings, name="extras-features"),
    path("contas-a-pagar/", views.bills, name="extras-bills"),
    path("repasse/", views.repasse, name="extras-repasse"),
    path("cobranca-pix/", views.payment_links, name="extras-payment-links"),
]
