from django import template

register = template.Library()


@register.inclusion_tag("communications/_automation_switches.html", takes_context=True)
def automation_switches(context, only="", compact=False):
    """Painel com Ativar/Desativar das automações do WhatsApp. only="chatbot" mostra só uma."""
    from communications.automation_switches import can_toggle, switches
    request = context.get("request")
    tenant = context.get("tenant") or getattr(getattr(request, "user", None), "tenant", None)
    rows = []
    if request and tenant:
        try:
            rows = [row for row in switches(tenant, request.user) if not only or row["key"] == only]
        except Exception:
            rows = []
    return {"rows": rows, "compact": compact, "manager": bool(request and can_toggle(request.user)),
            "next": request.get_full_path() if request else "", "csrf_token": context.get("csrf_token")}
