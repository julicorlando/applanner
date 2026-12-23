"""Área do estúdio: orçamentos, sessões, fichas, portfólio e textos."""
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from core.audit import append_audit
from core.barber_dashboard import _wa_link
from scheduling.models import Service

from . import services
from .access import Studio
from .forms import PortfolioForm, QuoteReplyForm, SessionForm, StudioSettingsForm
from .models import HealthForm, PortfolioItem, QuoteReference, StudioSettings, TattooQuote


def _absolute(request, name, tenant, token):
    return request.build_absolute_uri(services.public_path(name, tenant, token))


@login_required
@never_cache
def quotes(request):
    studio = Studio(request)
    rows = studio.quotes()
    counts = dict(rows.order_by().values_list("status").annotate(total=Count("pk")))
    status = request.GET.get("status") or ""
    if status in TattooQuote.Status.values:
        rows = rows.filter(status=status)
    q = (request.GET.get("q") or "").strip()[:80]
    if q:
        rows = rows.filter(Q(name__icontains=q) | Q(phone__icontains=q) | Q(idea__icontains=q))
    page = Paginator(rows.select_related("professional", "unit").prefetch_related("references"), 24).get_page(request.GET.get("page"))
    tenant = studio.tenant
    return render(request, "tattoo/quotes.html", {
        "tenant": tenant, "page": page, "status": status, "q": q,
        "tabs": [("", "Todos", sum(counts.values()))] + [(key, label, counts.get(key, 0)) for key, label in TattooQuote.Status.choices],
        "request_url": request.build_absolute_uri(f"/p/{tenant.public_slug or tenant.slug}/orcamento/") if tenant.public_enabled else "",
        "manager": studio.manager})


@login_required
@never_cache
def quote(request, pk):
    studio = Studio(request)
    row = get_object_or_404(studio.quotes().select_related("professional", "unit", "customer"), pk=pk)
    tenant, action = studio.tenant, request.POST.get("action")
    S = TattooQuote.Status
    reply = QuoteReplyForm(request.POST if action == "reply" else None, instance=row, professionals=studio.professionals,
                           initial={"professional": studio.own} if studio.own else None)
    offered = Service.objects.filter(tenant=tenant, active=True).order_by("name")
    if row.professional_id and (row.professional.services_restricted or row.professional.services.exists()):
        offered = offered.filter(professionals=row.professional_id)
    remaining = max((row.sessions or 1), 1)
    session_price = (row.price / remaining).quantize(Decimal("0.01"), ROUND_HALF_UP) if row.price else None
    session = SessionForm(request.POST if action == "schedule" else None, quote=row, services=offered,
                          initial={"minutes": row.session_minutes, "price": session_price, "service": offered.filter(name__istartswith="sess").first() or offered.first()})
    if request.method == "POST":
        back = redirect("tattoo-quote", pk=row.pk)
        if action == "reply" and row.status != S.SCHEDULED:
            if reply.is_valid():
                row = reply.save(commit=False)
                row.status, row.answered_at, row.decided_at = S.ANSWERED, timezone.now(), None
                row.save()
                services.email_answer(row, _absolute(request, "tattoo-quote-public", tenant, row.token))
                messages.success(request, "Orçamento respondido. Envie o link ao cliente pelo WhatsApp.")
                return back
            row.refresh_from_db()
        elif action == "schedule" and row.status in {S.ACCEPTED, S.SCHEDULED}:
            if session.is_valid():
                data = session.cleaned_data
                try:
                    services.schedule_session(row.pk, tenant=tenant, service=data["service"], starts_at=data["starts_at"],
                                              ends_at=data["ends_at"], price=data["price"], user=request.user)
                except ValidationError as error:
                    session.add_error(None, error)
                else:
                    messages.success(request, "Sessão agendada e já na agenda.")
                    return back
        elif action in {"accept", "decline"}:
            _, changed = services.decide(row.pk, tenant, action == "accept")
            if changed:
                messages.success(request, "Orçamento marcado como aceito." if action == "accept" else "Orçamento marcado como não fechado.")
            return back
        elif action == "close" and row.status in {S.NEW, S.ACCEPTED}:
            row.status, row.decided_at = S.DECLINED, timezone.now()
            row.save(update_fields=["status", "decided_at", "updated_at"])
            messages.success(request, "Orçamento marcado como não fechado.")
            return back
        elif action == "deposit" and row.deposit:
            row.deposit_received_at = None if row.deposit_received_at else timezone.now()
            row.save(update_fields=["deposit_received_at", "updated_at"])
            append_audit(tenant=tenant, user=request.user, request=request, action="TATTOO_DEPOSIT_MARKED",
                         entity_type="tattoo.TattooQuote", entity_id=row.pk, after={"received": bool(row.deposit_received_at)})
            return back
        elif action == "health":
            if not row.professional_id:
                messages.error(request, "Responda o orçamento e escolha o tatuador antes de pedir a ficha.")
                return back
            try:
                customer = services.link_customer(row)
            except ValidationError as error:
                messages.error(request, " ".join(error.messages))
                return back
            HealthForm.objects.create(tenant=tenant, customer=customer, professional=row.professional, quote=row,
                                      requested_by=request.user)
            messages.success(request, "Ficha criada. Envie o link ao cliente.")
            return back
        else:
            return back
    client_url = _absolute(request, "tattoo-quote-public", tenant, row.token)
    forms = list(row.health_forms.all())
    for item in forms:
        item.url = _absolute(request, "tattoo-health-public", tenant, item.token)
        item.whatsapp = _wa_link(row.phone, f"Oi, {row.name.split()[0]}! Antes da sessão, preencha a ficha de saúde e o termo: {item.url}")
    return render(request, "tattoo/quote.html", {
        "tenant": tenant, "quote": row, "reply": reply, "session": session, "client_url": client_url, "health_forms": forms,
        "whatsapp": _wa_link(row.phone, f"Oi, {row.name.split()[0]}! Aqui é do {tenant.name}. Seu orçamento está neste link: {client_url}"),
        "appointments": row.appointments.select_related("service", "professional").order_by("starts_at"),
        "can_read_health": studio.can_read_health, "reply_open": action == "reply" or row.status == S.NEW,
        "sessions_done": row.appointments.exclude(status__in=["cancelled", "no_show"]).count()})


@login_required
@never_cache
def reference(request, pk):
    row = get_object_or_404(QuoteReference, pk=pk, quote__in=Studio(request).quotes())
    response = FileResponse(row.image.open("rb"), content_type="image/jpeg")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@never_cache
def health_forms(request):
    studio = Studio(request)
    if request.method == "POST":
        from scheduling.customer_identity import resolve_customer
        artist = studio.professionals.filter(pk=request.POST.get("professional") or 0).first() if (
            request.POST.get("professional") or "").isdigit() else None
        if artist is None:
            messages.error(request, "Escolha o tatuador que vai atender.")
        else:
            try:
                customer = resolve_customer(studio.tenant, request.POST.get("name"), request.POST.get("phone"))[0]
            except ValidationError as error:
                messages.error(request, " ".join(error.messages))
            else:
                HealthForm.objects.create(tenant=studio.tenant, customer=customer, professional=artist, requested_by=request.user)
                messages.success(request, f"Ficha criada para {customer.name}. Envie o link.")
        return redirect("tattoo-health-forms")
    rows = studio.health_forms().select_related("customer", "professional")
    q = (request.GET.get("q") or "").strip()[:80]
    if q:
        rows = rows.filter(customer__name__icontains=q)
    page = Paginator(rows, 30).get_page(request.GET.get("page"))
    for item in page:
        item.url = _absolute(request, "tattoo-health-public", studio.tenant, item.token)
        item.whatsapp = _wa_link(item.customer.phone, f"Oi, {item.customer.name.split()[0]}! Antes da sessão, preencha a ficha de saúde e o termo: {item.url}")
    return render(request, "tattoo/health_forms.html", {"tenant": studio.tenant, "page": page, "q": q,
                                                        "professionals": studio.professionals, "can_read_health": studio.can_read_health})


@login_required
@never_cache
def health_form(request, pk):
    studio = Studio(request)
    if not studio.can_read_health:
        raise PermissionDenied("As respostas de saúde são visíveis apenas para o tatuador e a gestão.")
    row = get_object_or_404(studio.health_forms().select_related("customer", "professional"), pk=pk, signed_at__isnull=False)
    append_audit(tenant=studio.tenant, user=request.user, request=request, action="TATTOO_HEALTH_FORM_VIEWED",
                 entity_type="tattoo.HealthForm", entity_id=row.pk)
    answers = row.answers
    from datetime import date
    return render(request, "tattoo/health_form.html", {
        "tenant": studio.tenant, "row": row, "details": answers.get("details", ""),
        "birth_date": date.fromisoformat(answers["birth_date"]),
        "answers": [(label, answers.get(key) == "yes") for key, label in HealthForm.QUESTIONS]})


@login_required
def portfolio(request):
    studio = Studio(request)
    if studio.unit:
        raise PermissionDenied("O portfólio é organizado pelos tatuadores e pela gestão.")
    rows = PortfolioItem.objects.filter(tenant=studio.tenant).select_related("professional")
    if studio.own:
        rows = rows.filter(professional=studio.own)
    action = request.POST.get("action")
    if request.method == "POST" and action in {"toggle", "delete"}:
        item = get_object_or_404(rows, pk=request.POST.get("item") if (request.POST.get("item") or "").isdigit() else 0)
        if action == "toggle":
            item.active = not item.active
            item.save(update_fields=["active", "updated_at"])
        else:
            item.image.delete(save=False)
            item.delete()
            messages.success(request, "Foto excluída do portfólio.")
        return redirect("tattoo-portfolio")
    form = PortfolioForm(request.POST or None, request.FILES or None, professionals=studio.professionals, own=studio.own)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.tenant = studio.tenant
        if studio.own:
            item.professional = studio.own
        item.save()
        messages.success(request, "Foto publicada no portfólio.")
        return redirect("tattoo-portfolio")
    return render(request, "tattoo/portfolio.html", {"tenant": studio.tenant, "form": form,
                                                     "page": Paginator(rows, 24).get_page(request.GET.get("page"))})


@login_required
def settings_page(request):
    studio = Studio(request)
    studio.require_manager()
    form = StudioSettingsForm(request.POST or None, instance=StudioSettings.for_tenant(studio.tenant))
    if request.method == "POST" and form.is_valid():
        form.save()
        append_audit(tenant=studio.tenant, user=request.user, request=request, action="TATTOO_SETTINGS_CHANGED",
                     entity_type="tattoo.StudioSettings", entity_id=form.instance.pk, after={"fields": form.changed_data})
        messages.success(request, "Textos salvos. Os termos já assinados não mudam.")
        return redirect("tattoo-settings")
    return render(request, "tattoo/settings.html", {"tenant": studio.tenant, "form": form})
