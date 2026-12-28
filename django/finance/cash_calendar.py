"""Mini calendário dos caixas: verde = aberto hoje, vermelho = fechado, amarelo = dia anterior ainda aberto."""
import calendar
from datetime import date

from .clinic_services import business_today, session_day

MONTHS = ["", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto",
          "Setembro", "Outubro", "Novembro", "Dezembro"]


def _month(value, today):
    try:
        year, month = (int(part) for part in (value or "").split("-"))
        return date(year, month, 1) if 2000 <= year <= 2100 and 1 <= month <= 12 else today.replace(day=1)
    except ValueError:
        return today.replace(day=1)


def build(sessions, tenant, month_param=None, current=None):
    """sessions: caixas já filtrados (empresa/unidade). Devolve as semanas do mês com a cor de cada dia."""
    today = business_today(tenant)
    first = _month(month_param, today)
    last = date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])
    by_day = {}
    # Caixas com data do caixa no mês, ou sem data e abertos no mês (fuso da clínica pelo session_day).
    rows = sessions.filter(business_date__range=(first, last)) | sessions.filter(
        business_date__isnull=True, opened_at__date__range=(first, last))
    for row in rows.select_related("tenant", "professional").order_by("opened_at"):
        day = session_day(row)
        if first <= day <= last:
            by_day.setdefault(day, []).append(row)
    weeks = []
    for week in calendar.Calendar(firstweekday=6).monthdatescalendar(first.year, first.month):
        cells = []
        for day in week:
            items = by_day.get(day, []) if day.month == first.month else []
            opened = [s for s in items if s.status == "open"]
            if not items:
                tone, label = "", ""
            elif opened and day < today:
                tone, label = "pending", "Pendente de fechamento"
            elif opened:
                tone, label = "open", "Aberto"
            else:
                tone, label = "closed", "Fechado"
            target = (opened or items)[0] if items else None
            cells.append({"day": day, "in_month": day.month == first.month, "tone": tone, "label": label,
                          "count": len(items), "session": target, "today": day == today,
                          "current": bool(current and any(s.pk == current.pk for s in items))})
        weeks.append(cells)
    prev_month = (first.replace(day=1) - date.resolution).replace(day=1)
    next_month = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    pending = sorted({s.pk: s for s in sessions.filter(status="open").select_related("tenant")
                      if session_day(s) < today}.values(), key=session_day)
    return {"weeks": weeks, "title": f"{MONTHS[first.month]} de {first.year}",
            "prev": prev_month.strftime("%Y-%m"), "next": next_month.strftime("%Y-%m"),
            "is_current_month": first == today.replace(day=1), "pending": pending[:20],
            "weekdays": ["D", "S", "T", "Q", "Q", "S", "S"]}
