"""Números do Painel do dia no layout Barber & Salão (somente leitura)."""
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import quote

from django.db.models import Sum
from django.utils import timezone

from .calendar_grid import NO_PROFESSIONAL, professional_colours

AVATAR_COLOURS = ("#6d35d8", "#0f7bd1", "#e0479e", "#12884a", "#d9553f", "#8f6bd6", "#5a7d1a", "#0891b2")
WEEKDAYS = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")


def _money(qs):
    return qs.aggregate(total=Sum("amount"))["total"] or Decimal("0")


def _wa_link(phone, text):
    digits = "".join(ch for ch in phone or "" if ch.isdigit())
    if len(digits) < 10:
        return ""
    if not digits.startswith("55"):
        digits = "55" + digits
    return f"https://wa.me/{digits}?text={quote(text)}"


def extras(request, tenant, selected_unit=None):
    from finance.models import FinancialTransaction
    from scheduling.models import Appointment, ProfessionalAvailability, ProfessionalBreak, Professional

    now = timezone.localtime()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    unit_filter = {"unit": selected_unit} if selected_unit else {}
    cancelled = [Appointment.Status.CANCELLED, Appointment.Status.NO_SHOW]

    paid = FinancialTransaction.objects.filter(tenant=tenant, status=FinancialTransaction.Status.PAID,
                                               type=FinancialTransaction.Type.INCOME, **unit_filter)
    revenue_today = _money(paid.filter(paid_at__gte=start, paid_at__lt=end))
    last_week = start - timedelta(days=7)
    revenue_last_week = _money(paid.filter(paid_at__gte=last_week, paid_at__lt=last_week + timedelta(days=1)))
    delta = None
    if revenue_last_week:
        delta = int(round((revenue_today - revenue_last_week) * 100 / revenue_last_week))

    today = Appointment.objects.filter(tenant=tenant, starts_at__gte=start, starts_at__lt=end, **unit_filter).exclude(status__in=cancelled)
    total = today.count()
    done = today.filter(status=Appointment.Status.COMPLETED).count()
    in_chair = today.filter(status=Appointment.Status.IN_PROGRESS).count()
    remaining = today.filter(starts_at__gte=now).count()
    ticket = (revenue_today / done) if done and revenue_today else None

    # semana corrente (segunda a domingo)
    monday = start - timedelta(days=start.weekday())
    week = []
    by_day = defaultdict(Decimal)
    for paid_at, amount in paid.filter(paid_at__gte=monday, paid_at__lt=monday + timedelta(days=7)).values_list("paid_at", "amount"):
        by_day[timezone.localtime(paid_at).weekday()] += amount
    top = max(by_day.values(), default=Decimal("0")) or Decimal("1")
    for index, label in enumerate(WEEKDAYS):
        value = by_day.get(index, Decimal("0"))
        week.append({"label": label, "value": value, "pct": int(value * 100 / top) if value else 0, "today": index == start.weekday()})

    pro_colours = professional_colours(tenant.pk)
    upcoming = []
    for row in today.filter(starts_at__gte=now - timedelta(minutes=30)).exclude(status=Appointment.Status.COMPLETED).select_related(
            "customer", "service", "professional").order_by("starts_at")[:6]:
        minutes = int((row.ends_at - row.starts_at).total_seconds() // 60)
        upcoming.append({"row": row, "minutes": minutes, "colour": pro_colours.get(row.professional_id, NO_PROFESSIONAL),
                         "whatsapp": _wa_link(getattr(row.customer, "phone", ""), f"Olá, {row.customer_display_name.split(' ')[0]}! Passando para lembrar do seu horário hoje às {timezone.localtime(row.starts_at):%H:%M}.")})

    # ocupação de cada profissional hoje
    occupancy = []
    weekday = now.isoweekday()
    pros = Professional.objects.filter(tenant=tenant, active=True, **unit_filter).order_by("name")[:8]
    avail = defaultdict(int)
    for pro_id, s, e in ProfessionalAvailability.objects.filter(tenant=tenant, weekday=weekday, professional__in=pros).values_list("professional_id", "start_time", "end_time"):
        avail[pro_id] += (datetime.combine(start.date(), e) - datetime.combine(start.date(), s)).seconds // 60
    for pro_id, s, e in ProfessionalBreak.objects.filter(tenant=tenant, weekday=weekday, professional__in=pros).values_list("professional_id", "start_time", "end_time"):
        avail[pro_id] -= (datetime.combine(start.date(), e) - datetime.combine(start.date(), s)).seconds // 60
    booked = defaultdict(int)
    for pro_id, s, e in today.filter(professional__in=pros).values_list("professional_id", "starts_at", "ends_at"):
        booked[pro_id] += int((e - s).total_seconds() // 60)
    for index, pro in enumerate(pros):
        capacity = max(avail.get(pro.pk, 0), 0)
        if not capacity and not booked.get(pro.pk):
            continue
        pct = min(100, int(booked.get(pro.pk, 0) * 100 / capacity)) if capacity else 100
        occupancy.append({"name": pro.name, "pct": pct, "colour": pro_colours.get(pro.pk, NO_PROFESSIONAL)})

    # clientes que passaram do intervalo habitual de retorno
    history = defaultdict(list)
    since = start - timedelta(days=240)
    for customer_id, when in Appointment.objects.filter(tenant=tenant, status=Appointment.Status.COMPLETED, starts_at__gte=since,
                                                        **unit_filter).values_list("customer_id", "starts_at").order_by("starts_at"):
        history[customer_id].append(when)
    future = set(Appointment.objects.filter(tenant=tenant, starts_at__gte=now).exclude(status__in=cancelled).values_list("customer_id", flat=True))
    overdue = []
    returning = 0
    recent = 0
    for customer_id, visits in history.items():
        if visits[-1] >= start - timedelta(days=30):
            recent += 1
            if len(visits) > 1:
                returning += 1
        if len(visits) < 2 or customer_id in future:
            continue
        gaps = [(b - a).days for a, b in zip(visits, visits[1:]) if (b - a).days > 0]
        if not gaps:
            continue
        usual = max(7, sum(gaps) // len(gaps))
        since_last = (now - visits[-1]).days
        if since_last > usual:
            overdue.append((since_last - usual, customer_id, since_last, usual))
    overdue.sort(reverse=True)
    from scheduling.models import Customer
    customers = Customer.objects.in_bulk([row[1] for row in overdue[:4]])
    callbacks = []
    for index, (_, customer_id, since_last, usual) in enumerate(overdue[:4]):
        customer = customers.get(customer_id)
        if not customer:
            continue
        first = customer.name.split(" ")[0]
        callbacks.append({"name": customer.name, "since": since_last, "usual": usual,
                          "colour": AVATAR_COLOURS[(index + 3) % len(AVATAR_COLOURS)],
                          "whatsapp": _wa_link(customer.phone, f"Oi, {first}! Já faz {since_last} dias do seu último atendimento aqui na {tenant.name}. Quer que eu reserve um horário para você?")})

    return {
        "bx_revenue_today": revenue_today, "bx_revenue_delta": delta, "bx_total": total, "bx_done": done,
        "bx_in_chair": in_chair, "bx_remaining": remaining, "bx_ticket": ticket, "bx_week": week,
        "bx_upcoming": upcoming, "bx_occupancy": occupancy, "bx_callbacks": callbacks, "bx_overdue_total": len(overdue),
        "bx_return_rate": int(returning * 100 / recent) if recent else None, "bx_now": now,
    }
