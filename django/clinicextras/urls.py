from django.urls import path

from . import ops_views, views

urlpatterns = [
    path("", views.hub, name="extras-hub"),
    path("configurar/", views.feature_settings, name="extras-features"),
    path("contas-a-pagar/", views.bills, name="extras-bills"),
    path("repasse/", views.repasse, name="extras-repasse"),
    path("cobranca-pix/", views.payment_links, name="extras-payment-links"),
    path("convenios/", ops_views.insurance, name="extras-insurance"),
    path("convenios/<int:pk>/", ops_views.insurance_plan, name="extras-insurance-plan"),
    path("convenios/guias/<int:pk>/", ops_views.insurance_guide, name="extras-insurance-guide"),
    path("estoque/", ops_views.stock, name="extras-stock"),
    path("retorno/", ops_views.recall, name="extras-recall"),
]
