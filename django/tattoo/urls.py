from django.urls import path

from . import portal

# Sob /app/profissional/ porque o tatuador também usa estas telas; cada uma confere o acesso em Studio.
urlpatterns = [
    path("orcamentos/", portal.quotes, name="tattoo-quotes"),
    path("orcamentos/<int:pk>/", portal.quote, name="tattoo-quote"),
    path("referencia/<int:pk>/", portal.reference, name="tattoo-reference"),
    path("fichas/", portal.health_forms, name="tattoo-health-forms"),
    path("fichas/<int:pk>/", portal.health_form, name="tattoo-health-form"),
    path("portfolio/", portal.portfolio, name="tattoo-portfolio"),
    path("textos/", portal.settings_page, name="tattoo-settings"),
]
