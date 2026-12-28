"""One tenant-scoped physiotherapy workspace, independent of individual views."""

from django.core.exceptions import PermissionDenied
from django.urls import reverse
from accounts.permissions import has_capability
from billing.entitlements import module_enabled
from scheduling.models import Professional


def is_physiotherapy(tenant):
    return bool(
        tenant
        and (
            (tenant.category or "").strip().lower() == "fisioterapia"
            or module_enabled(tenant, "physiotherapy")
        )
    )


def is_dentistry(tenant):
    return bool(tenant and ((tenant.category or "").strip().lower() in {"odontologia", "dentistry"} or module_enabled(tenant, "dentistry")))


def dental_workspace(tenant):
    return is_dentistry(tenant) and ((tenant.category or "").strip().lower() in {"odontologia", "dentistry"} or not is_physiotherapy(tenant))


def workspace_enabled(request):
    user = getattr(request, "user", None)
    if (
        not user
        or not user.is_authenticated
        or not user.is_active
        or user.is_superuser
        or not user.tenant_id
    ):
        return False
    if user.role.startswith("master") or user.role == "commercial":
        return False
    path = request.path
    private = path == "/" or path.startswith(
        ("/app/", "/billing/", "/account/", "/legal/privacidade/meus-dados/")
    )
    return bool(private and (is_physiotherapy(user.tenant) or is_dentistry(user.tenant)))


def resource_routes(user):
    from core.portal import available_modules

    return {
        (m["slug"], r["slug"])
        for m in available_modules(user, user.tenant)
        for r in m["resources"]
    }


def shell_context(user, request=None):
    from .services import assert_clinical_access
    from .finance_views import allowed

    profile = (
        Professional.objects.filter(tenant_id=user.tenant_id, user=user, active=True)
        .select_related("clinical_registration")
        .first()
    )
    registration = getattr(profile, "clinical_registration", None) if profile else None
    identity = (
        (registration.professional_name if registration else "")
        or user.get_full_name()
        or (profile.name if profile else user.email)
    )
    try:
        assert_clinical_access(user)
        clinical = True
    except PermissionDenied:
        clinical = False
    routes = resource_routes(user)
    management = user.role in {"owner", "manager", "tenant-admin"}
    agenda = has_capability(user, "agenda.manage")
    patient_url = (
        (
            reverse("professional-search")
            if user.role in {"professional","healthcare"}
            else reverse("portal-resource-list", args=["agenda", "clientes"])
        )
        if ("agenda", "clientes") in routes
        else None
    )
    finance_url = reverse("clinic-professional-finance") if user.role in {"professional","healthcare"} and module_enabled(user.tenant,"finance") else reverse("clinic-finance-desk") if user.role in {"owner","tenant-admin","manager","reception","finance"} and module_enabled(user.tenant,"finance") else (
        reverse("portal-resource-list", args=["financeiro", "lancamentos"])
        if ("financeiro", "lancamentos") in routes
        else reverse("clinical-finance")
        if allowed(user)
        else None
    )
    clinical_url = (
        reverse("physio-assessments")
        if clinical and module_enabled(user.tenant, "medical_records")
        else reverse("clinical-dashboard")
        if user.role in {"owner", "tenant-admin"}
        else None
    )
    dental = dental_workspace(user.tenant)
    shared_record = user.role in {"owner", "tenant-admin", "manager"} and module_enabled(user.tenant, "medical_records")
    if dental and (clinical or (user.role == "reception" and agenda) or shared_record) and module_enabled(user.tenant, "dentistry"):
        clinical_url = reverse("dental-assessments")
    rows = [
        ("Dashboard", reverse("dental-dashboard" if dental else "physio-dashboard"), "dashboard"),
        ("Agenda", reverse("operation-calendar") if agenda else None, "calendar"),
        ("Pacientes", patient_url, "users"),
        (
            "Atendimentos",
            reverse("professional-area")
            if user.role in {"professional","healthcare"}
            else reverse("operation-today")
            if agenda
            else None,
            "record",
        ),
        ("Prontuário" if dental else "Fisioterapia", clinical_url, "tooth" if dental else "physio"),
        ("Financeiro", finance_url, "money"),
        (
            "Relatórios",
            reverse("operation-performance") if management and agenda else None,
            "report",
        ),
        ("Configurações", reverse("dental-settings" if dental else "physio-settings"), "settings"),
    ]
    if dental and management and module_enabled(user.tenant,"finance"):
        rows.insert(6,("Tratamentos",reverse("clinical-treatment-sales"),"tooth"))
    if dental and agenda and user.role not in {"professional", "healthcare"}:
        rows.insert(1, ("Recepção", reverse("reception-panel"), "users"))
    if dental and clinical_url == reverse("dental-assessments"):
        # Uma só entrada para pacientes: a lista do prontuário já busca, cadastra e agenda.
        rows = [("Pacientes e prontuário", url, icon) if title == "Prontuário" else (title, url, icon)
                for title, url, icon in rows if title != "Pacientes"]
    if dental and any(title == "Recepção" for title, *_ in rows):
        # O painel da recepção já mostra os atendimentos do dia; o link completo fica dentro dele.
        rows = [row for row in rows if row[0] != "Atendimentos"]
    if dental:
        from communications.birthdays import can_configure, can_connect_whatsapp
        if can_configure(user) or can_connect_whatsapp(user):
            rows.insert(len(rows) - 1, ("Aniversariantes", reverse("clinic-birthdays-today"), "heart"))
    if user.tenant_id:
        # Assistente IA: aparece para todos; sem o módulo contratado a página mostra como contratar.
        rows.insert(len(rows) - 1, ("Assistente IA", reverse("barber-ai"), "spark"))
    if user.tenant_id:
        from clinicextras.features import enabled_links, is_manager
        if is_manager(user) or enabled_links(user.tenant):
            rows.insert(len(rows) - 1, ("Mais recursos", reverse("extras-hub"), "target"))
    if user.tenant_id and user.role in {"owner", "tenant-admin", "manager", "reception"}:
        # Um só botão: pagar a mensalidade, upgrade de plano e novos profissionais.
        rows.insert(len(rows) - 1, ("Plano ApPlanner", reverse("billing-plan-hub"), "plan"))
    path = request.path if request else reverse("physio-assessments")
    name = (
        getattr(getattr(request, "resolver_match", None), "url_name", "")
        if request
        else ""
    )
    if name in {"physio-dashboard", "dental-dashboard", "portal-home"} or path == "/":
        active = "Dashboard"
    elif name in {"reception-panel", "reception-app-install"}:
        active = "Recepção"
    elif name in {
        "operation-calendar",
        "professional-blocks",
        "operation-calendar-move",
    }:
        active = "Agenda"
    elif (
        name in {"clinical-patient", "customer-history"}
        or "/agenda/clientes/" in path
        or name in {"operation-search", "professional-search"}
    ):
        active = "Pacientes"
    elif (
        name
        in {
            "operation-today",
            "professional-area",
            "professional-appointment",
            "reception-appointment",
        }
        or "/agenda/agendamentos/" in path
    ):
        active = "Atendimentos"
    elif name == "clinical-treatment-sales":
        active = "Tratamentos"
    elif name in {"operation-performance", "booking-funnel"}:
        active = "Relatórios"
    elif name in {"clinic-birthdays-today", "clinic-birthday-settings"}:
        active = "Aniversariantes"
    elif (name or "").startswith("barber-ai"):
        active = "Assistente IA"
    elif (name or "").startswith("extras-"):
        active = "Mais recursos"
    elif name in {"billing-plan-hub", "billing-professional-seats", "billing-subscription-status", "billing-subscription-modules", "billing-subscription-pix"}:
        active = "Plano ApPlanner"
    elif "/financeiro/" in path or name == "clinical-finance":
        active = "Financeiro"
    elif path.startswith("/app/clinica/") and name not in {"clinical-registration"}:
        active = "Fisioterapia"
    else:
        active = "Configurações"
    if dental and (active == "Fisioterapia" or (path.startswith("/app/odontologia/") and name not in {"dental-dashboard", "dental-settings", "dental-implementation"})):
        active = "Prontuário"
    present = {row[0] for row in rows}
    if active in {"Prontuário", "Pacientes"} and "Pacientes e prontuário" in present:
        active = "Pacientes e prontuário"
    if active == "Atendimentos" and "Atendimentos" not in present:
        active = "Agenda" if "/agenda/agendamentos/" in path else "Recepção"
    locked = bool(request and getattr(request, "billing_locked", False))
    menu = []
    for title, url, icon in rows:
        if locked:
            url = (
                reverse("billing-subscription-status")
                if title == "Financeiro"
                else reverse("billing-plan-hub")
                if title == "Plano ApPlanner"
                else "/account/2fa/setup/"
                if title == "Configurações"
                else None
            )
        menu.append(
            {
                "title": title,
                "url": url,
                "icon": icon,
                "active": title == ("Financeiro" if locked else active),
            }
        )
    role_label = {
        "reception": "Recepção",
        "owner": "Gestão da clínica",
        "manager": "Gestão da clínica",
        "tenant-admin": "Gestão da clínica",
        "finance": "Financeiro",
    }.get(user.role, ("Cirurgião-dentista" if dental else "Fisioterapeuta") if clinical else "Equipe da clínica")
    return {
        "clinical_segment": "Odontologia" if dental else "Fisioterapia",
        "dental_workspace": dental,
        "physio_identity": identity,
        "physio_photo": profile.photo.url if profile and profile.photo else "",
        "physio_role_label": role_label,
        "physio_menu": menu,
        "waiting_room_enabled": module_enabled(user.tenant, "waiting-room-tv"),
        "physio_search_url": reverse(
            "professional-search" if user.role in {"professional","healthcare"} else "operation-search"
        ),
        "physio_notifications_url": reverse(
            "professional-notification-preferences"
            if user.role in {"professional","healthcare"}
            else "user-notification-preferences"
        ),
        "physio_clinical_access": clinical,
    }
