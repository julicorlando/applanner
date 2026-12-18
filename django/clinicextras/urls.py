from django.urls import path

from . import clinical, fiscal_views, ops_views, purchase_views, views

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
    path("termos/", clinical.consent_templates, name="extras-consent-templates"),
    path("termos/assinar/<int:pk>/", clinical.consent_sign, name="extras-consent-sign"),
    path("periograma/<int:pk>/", clinical.perio, name="extras-perio"),
    path("ortodontia/<int:pk>/", clinical.ortho, name="extras-ortho"),
    path("assinatura-digital/", fiscal_views.icp, name="extras-icp"),
    path("nota-fiscal/", fiscal_views.nfse, name="extras-nfse"),
    path("nota-fiscal/<int:pk>/<str:kind>/", fiscal_views.nfse_file, name="extras-nfse-file"),
    path("estoque/compras/", purchase_views.purchases, name="extras-purchases"),
    path("estoque/compras/<int:pk>/", purchase_views.purchase_order, name="extras-purchase-order"),
]
