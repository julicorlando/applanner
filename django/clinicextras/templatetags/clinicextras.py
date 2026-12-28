import json

from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.simple_tag(takes_context=True)
def repasse_script(context):
    """Percentual de repasse por profissional para o JS dividir o total pago (só com o recurso ligado)."""
    request = context.get("request")
    user = getattr(request, "user", None)
    if not user or not getattr(user, "tenant_id", None):
        return ""
    from clinicextras.views import repasse_map
    rules = repasse_map(user.tenant)
    if not rules:
        return ""
    from django.templatetags.static import static
    data = json.dumps(rules).replace("<", "\\u003c")
    return mark_safe(f'<script type="application/json" id="repasse-rules">{data}</script>'
                     f'<script src="{static("js/repasse.js")}" defer></script>')


@register.simple_tag(takes_context=True)
def bills_alert(context):
    request = context.get("request")
    user = getattr(request, "user", None)
    if not user or not getattr(user, "tenant_id", None):
        return ""
    from clinicextras.views import bills_due_soon
    from django.urls import reverse
    from django.utils import timezone
    from django.utils.html import format_html
    rows = bills_due_soon(user.tenant)
    if not rows:
        return ""
    today = timezone.localdate()
    overdue = sum(1 for r in rows if r.due_date < today)
    total = sum(r.amount for r in rows)
    label = f"{len(rows)} conta(s) a pagar vencendo em até 7 dias" + (f", {overdue} vencida(s)" if overdue else "")
    money = f"{total:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return format_html('<p class="cx-bills-alert{}" role="status">{} · R$ {} <a href="{}">Ver contas a pagar</a></p>',
                       " is-late" if overdue else "", label, money, reverse("extras-bills"))


@register.simple_tag(takes_context=True)
def feature_enabled(context, key):
    request = context.get("request")
    user = getattr(request, "user", None)
    if not user or not getattr(user, "tenant_id", None):
        return False
    from clinicextras.features import enabled
    return enabled(user.tenant, key)
