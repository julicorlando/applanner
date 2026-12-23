"""Fatos calculados do banco (nunca pela IA) e os pedidos enviados ao modelo, para qualquer categoria.

Só o primeiro nome do cliente vai para a IA; telefone, CPF e endereço nunca são enviados.
Em clínicas (saúde) também não vão as anotações livres nem as preferências, que podem ter dado clínico.
"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
CANCELLED = ("cancelled", "no_show")


def first_name(name):
    return (name or "Cliente").strip().split(" ")[0][:30]


def _money(value):
    return f"R$ {Decimal(value or 0):.2f}".replace(".", ",")


def _price(row):
    return row.service_price_snapshot if row.service_price_snapshot is not None else getattr(row.service, "price", 0)


def health(tenant):
    try:
        from healthcare.navigation import is_dentistry, is_physiotherapy
        return bool(is_dentistry(tenant) or is_physiotherapy(tenant))
    except Exception:  # noqa: BLE001 - módulo de saúde ausente não pode derrubar a IA
        return False


def person(tenant):
    return "paciente" if health(tenant) else "cliente"


def business_kind(tenant):
    from core.barber_reception import is_tattoo_business
    if is_tattoo_business(tenant):
        return "o estúdio de tatuagem"
    category = (tenant.category or "").strip().lower()
    if "sal" in category and "barb" not in category:
        return "o salão"
    if "barb" in category:
        return "a barbearia"
    if "odont" in category or "dent" in category:
        return "a clínica odontológica"
    if "fisio" in category or "physio" in category:
        return "a clínica de fisioterapia"
    if health(tenant):
        return "a clínica"
    return f"o negócio ({tenant.category})" if tenant.category else "o negócio"


def system_prompt(tenant):
    kind = business_kind(tenant)
    return (f"Você é o assistente de gestão e marketing para {kind} {tenant.name}, dentro do sistema ApPlanner. "
            "Responda sempre em português do Brasil, de forma direta, prática e gentil. "
            "Use SOMENTE os dados fornecidos: não invente números, preços, nomes, serviços ou fatos. "
            "Se um dado não existir, não mencione. Não use tabelas nem markdown pesado; use títulos curtos e listas com '-'.")


# ---------- cliente ----------
def customer_facts(tenant, customer):
    from scheduling.models import Appointment
    now = timezone.now()
    rows = list(Appointment.objects.filter(tenant=tenant, customer=customer)
                .select_related("service", "professional").order_by("starts_at"))
    done = [r for r in rows if r.status == "completed" or (r.starts_at < now and r.status not in CANCELLED + ("pending",))]
    lines = [f"{person(tenant).capitalize()}: {first_name(customer.name)}"]
    if not done:
        lines.append("Ainda não tem atendimento concluído (cliente novo).")
    else:
        lines.append(f"Cliente desde: {timezone.localtime(done[0].starts_at):%m/%Y} · atendimentos concluídos: {len(done)}")
        gaps = [(b.starts_at - a.starts_at).days for a, b in zip(done, done[1:]) if (b.starts_at - a.starts_at).days > 0]
        if gaps:
            lines.append(f"Costuma voltar a cada {round(sum(gaps) / len(gaps))} dias")
        last = done[-1]
        lines.append(f"Última visita: há {(now - last.starts_at).days} dias, {last.service.name}"
                     + (f" com {last.professional.name}" if last.professional_id else ""))
        services = Counter(r.service.name for r in done).most_common(3)
        lines.append("Serviços mais feitos: " + ", ".join(f"{name} ({count}x)" for name, count in services))
        pros = Counter(r.professional.name for r in done if r.professional_id).most_common(1)
        if pros:
            lines.append(f"Profissional preferido: {pros[0][0]} ({pros[0][1]} de {len(done)} atendimentos)")
        prices = [_price(r) for r in done if _price(r)]
        if prices:
            lines.append(f"Ticket médio dos serviços: {_money(sum(prices) / len(prices))}")
        weekday = Counter(timezone.localtime(r.starts_at).weekday() for r in done).most_common(1)[0][0]
        hour = Counter(timezone.localtime(r.starts_at).hour for r in done).most_common(1)[0][0]
        lines.append(f"Costuma vir: {WEEKDAYS[weekday]}, por volta das {hour}h")
    missed = sum(1 for r in rows if r.status == "no_show")
    cancelled = sum(1 for r in rows if r.status == "cancelled")
    if missed or cancelled:
        lines.append(f"Faltas: {missed} · cancelamentos: {cancelled}")
    upcoming = next((r for r in rows if r.starts_at >= now and r.status not in CANCELLED), None)
    lines.append(f"Próximo horário: {timezone.localtime(upcoming.starts_at):%d/%m às %H:%M}, {upcoming.service.name}"
                 if upcoming else "Próximo horário: nenhum marcado")
    if customer.preferences and not health(tenant):
        lines.append(f"Preferências anotadas: {customer.preferences[:300]}")
    notes = [] if health(tenant) else [r.notes.strip()[:160] for r in reversed(rows) if (r.notes or "").strip()][:3]
    if notes:
        lines.append("Observações recentes: " + " | ".join(notes))
    if customer.birth_date:
        today = timezone.localdate()
        birthday = customer.birth_date.replace(year=today.year)
        if birthday < today:
            birthday = birthday.replace(year=today.year + 1)
        days = (birthday - today).days
        if days <= 30:
            lines.append("Faz aniversário hoje" if days == 0 else f"Faz aniversário em {days} dias")
    return "\n".join(lines)


def customer_prompt(facts):
    return (f"Dados do cliente ou paciente:\n{facts}\n\n"
            "Escreva para o profissional que vai atender, em no máximo 140 palavras, com estes títulos:\n"
            "Perfil: quem é o cliente em 1 ou 2 frases.\n"
            "Como atender: preferências e cuidados, com base no histórico.\n"
            "Oportunidade: o que oferecer ou quando chamar de volta, só se o histórico justificar.\n"
            "Mensagem: uma mensagem curta de WhatsApp (até 280 caracteres) para o profissional enviar agora, "
            "chamando o cliente pelo primeiro nome.")


# ---------- dia ----------
def _availability_minutes(tenant, professional, day):
    from scheduling.models import ProfessionalAvailability, ProfessionalBreak
    weekday = day.isoweekday()
    spans = [(a.start_time, a.end_time) for a in ProfessionalAvailability.objects.filter(
        tenant=tenant, professional=professional, weekday=weekday, active=True)]
    breaks = [(b.start_time, b.end_time) for b in ProfessionalBreak.objects.filter(
        tenant=tenant, professional=professional, weekday=weekday, active=True)]
    return spans, breaks


def overdue_customers(tenant, limit=5):
    from scheduling.models import Appointment, Customer
    now = timezone.now()
    history = defaultdict(list)
    for customer_id, when in Appointment.objects.filter(tenant=tenant, status="completed", starts_at__gte=now - timedelta(days=240)
                                                         ).values_list("customer_id", "starts_at").order_by("starts_at"):
        history[customer_id].append(when)
    future = set(Appointment.objects.filter(tenant=tenant, starts_at__gte=now).exclude(status__in=CANCELLED)
                 .values_list("customer_id", flat=True))
    rows = []
    for customer_id, visits in history.items():
        if len(visits) < 2 or customer_id in future:
            continue
        gaps = [(b - a).days for a, b in zip(visits, visits[1:]) if (b - a).days > 0]
        if not gaps:
            continue
        usual = max(7, sum(gaps) // len(gaps))
        since = (now - visits[-1]).days
        if since > usual:
            rows.append((since - usual, customer_id, since, usual))
    rows.sort(reverse=True)
    names = Customer.objects.in_bulk([row[1] for row in rows[:limit]])
    return [{"customer": names[c], "since": s, "usual": u} for _, c, s, u in rows[:limit] if c in names], len(rows)


def day_facts(tenant, day, professional=None):
    from scheduling.models import Appointment, Professional
    tz = timezone.get_current_timezone()
    start = datetime.combine(day, datetime.min.time(), tzinfo=tz)
    rows = (Appointment.objects.filter(tenant=tenant, starts_at__gte=start, starts_at__lt=start + timedelta(days=1))
            .exclude(status__in=CANCELLED).select_related("customer", "service", "professional").order_by("starts_at"))
    pros = [professional] if professional else list(Professional.objects.filter(tenant=tenant, active=True).order_by("name"))
    if professional:
        rows = rows.filter(professional=professional)
    rows = list(rows)
    customer_ids = {r.customer_id for r in rows}
    past = defaultdict(list)
    for r in Appointment.objects.filter(tenant=tenant, customer_id__in=customer_ids, starts_at__lt=start).select_related("service"):
        past[r.customer_id].append(r)
    lines = [f"Data: {WEEKDAYS[day.weekday()]}, {day:%d/%m/%Y}", f"Atendimentos marcados: {len(rows)}"]
    for r in rows:
        before = sorted(past[r.customer_id], key=lambda x: x.starts_at)
        visits = [x for x in before if x.status == "completed"]
        info = [f"{timezone.localtime(r.starts_at):%H:%M}", first_name(r.customer_display_name), r.service.name]
        if not professional and r.professional_id:
            info.append(f"com {first_name(r.professional.name)}")
        info.append(f"{len(visits)} visitas antes" if visits else "PRIMEIRA VISITA")
        if visits:
            info.append(f"última há {(r.starts_at - visits[-1].starts_at).days} dias ({visits[-1].service.name})")
        if any(x.status == "no_show" for x in before):
            info.append("já faltou antes")
        if r.status == "pending":
            info.append("ainda não confirmou")
        if r.customer.preferences and not health(tenant):
            info.append("preferência: " + r.customer.preferences[:80])
        lines.append("- " + " · ".join(info))
    # horários livres
    gaps = []
    for pro in pros:
        spans, breaks = _availability_minutes(tenant, pro, day)
        busy = sorted([(timezone.localtime(r.starts_at).time(), timezone.localtime(r.ends_at).time()) for r in rows
                       if r.professional_id == pro.pk] + breaks)
        for open_at, close_at in spans:
            cursor = open_at
            for begin, end in busy + [(close_at, close_at)]:
                if begin > cursor:
                    free = (datetime.combine(day, min(begin, close_at)) - datetime.combine(day, cursor)).seconds // 60
                    if free >= 30 and cursor < close_at:
                        gaps.append(f"{first_name(pro.name)} {cursor:%H:%M}–{min(begin, close_at):%H:%M} ({free} min)")
                cursor = max(cursor, end)
    if gaps:
        lines.append("Horários livres: " + "; ".join(gaps[:8]))
    overdue, total = overdue_customers(tenant, 5)
    if overdue:
        lines.append(f"Clientes atrasados para voltar ({total} no total), para preencher vagas: " + "; ".join(
            f"{first_name(o['customer'].name)} (sem vir há {o['since']} dias, costuma a cada {o['usual']})" for o in overdue))
    return "\n".join(lines)


def day_prompt(facts):
    return (f"Agenda do dia:\n{facts}\n\n"
            "Monte o roteiro do dia para o profissional, em no máximo 180 palavras, com estes títulos:\n"
            "Destaques: os 2 ou 3 atendimentos que pedem atenção (primeira visita, quem já faltou, quem não confirmou) e o que fazer.\n"
            "Dicas por cliente: uma linha para cada cliente com algo útil do histórico.\n"
            "Vagas livres: como preencher os horários livres, citando os clientes atrasados pelo primeiro nome.\n"
            "Se não houver atendimentos, foque em como encher a agenda.")


# ---------- semana ----------
def week_facts(tenant):
    from finance.models import FinancialTransaction
    from scheduling.models import Appointment, Customer
    now = timezone.now()
    current, previous = now - timedelta(days=28), now - timedelta(days=56)

    def block(start, end):
        rows = Appointment.objects.filter(tenant=tenant, starts_at__gte=start, starts_at__lt=end)
        total = rows.count()
        done = rows.filter(status="completed").count()
        missed = rows.filter(status="no_show").count()
        revenue = FinancialTransaction.objects.filter(tenant=tenant, type="income", status="paid", paid_at__gte=start,
                                                      paid_at__lt=end).aggregate(t=Sum("amount"))["t"] or 0
        return total, done, missed, revenue

    t, d, m, r = block(current, now)
    pt, pd, pm, pr = block(previous, current)
    lines = [f"Últimas 4 semanas: {t} agendamentos, {d} concluídos, {m} faltas, faturamento {_money(r)}",
             f"4 semanas anteriores: {pt} agendamentos, {pd} concluídos, {pm} faltas, faturamento {_money(pr)}"]
    recent = Appointment.objects.filter(tenant=tenant, starts_at__gte=current, starts_at__lt=now).exclude(
        status__in=CANCELLED).select_related("service", "professional")
    services = Counter(a.service.name for a in recent).most_common(5)
    if services:
        lines.append("Serviços mais feitos: " + ", ".join(f"{n} ({c})" for n, c in services))
    slots = Counter((timezone.localtime(a.starts_at).weekday(), timezone.localtime(a.starts_at).hour) for a in recent)
    if slots:
        busiest = ", ".join(f"{WEEKDAYS[w]} {h}h ({c})" for (w, h), c in slots.most_common(3))
        lines.append(f"Horários mais cheios: {busiest}")
        by_day = Counter(timezone.localtime(a.starts_at).weekday() for a in recent)
        open_days = sorted(by_day.items(), key=lambda x: x[1])[:2]
        lines.append("Dias mais vazios: " + ", ".join(f"{WEEKDAYS[w]} ({c} atendimentos)" for w, c in open_days))
    per_pro = Counter(first_name(a.professional.name) for a in recent if a.professional_id)
    if per_pro:
        lines.append("Atendimentos por profissional: " + ", ".join(f"{n} {c}" for n, c in per_pro.most_common()))
    new = Customer.objects.filter(tenant=tenant, created_at__gte=current).count()
    lines.append(f"Clientes novos cadastrados: {new}")
    overdue, total = overdue_customers(tenant, 0)
    lines.append(f"Clientes atrasados para voltar: {total}")
    ahead = Appointment.objects.filter(tenant=tenant, starts_at__gte=now, starts_at__lt=now + timedelta(days=7)).exclude(
        status__in=CANCELLED).count()
    lines.append(f"Agendamentos já marcados para os próximos 7 dias: {ahead}")
    return "\n".join(lines)


def week_prompt(facts):
    return (f"Números do negócio:\n{facts}\n\n"
            "Faça um diagnóstico para o gestor, em no máximo 200 palavras, com estes títulos:\n"
            "Como está: 2 frases comparando com o período anterior.\n"
            "5 ações para esta semana: ações práticas e específicas (preencher dias vazios, reduzir faltas, "
            "chamar clientes atrasados, promover serviços), cada uma ligada a um número acima.\n"
            "Atenção: um risco, se houver.")


# ---------- marketing (as ferramentas do Axion Social, com os dados do ApPlanner) ----------
def business_context(tenant):
    """Quem é o negócio, com serviços e preços reais do cadastro (nada inventado)."""
    from scheduling.models import Service
    lines = [f"Empresa: {tenant.name}", f"Tipo: {business_kind(tenant).split(' ', 1)[1]}"]
    unit = tenant.units.filter(active=True).order_by("-is_primary", "pk").first()
    if unit and unit.city:
        lines.append(f"Cidade: {unit.city}{'/' + unit.state if unit.state else ''}")
    if tenant.description:
        lines.append(f"Sobre: {tenant.description[:300]}")
    services = list(Service.objects.filter(tenant=tenant, active=True).order_by("name").values_list("name", "price")[:12])
    if services:
        lines.append("Serviços e preços: " + "; ".join(f"{name} ({_money(price)})" if price else name for name, price in services))
    if tenant.public_enabled and tenant.public_booking_enabled:
        lines.append("Aceita agendamento online pelo link da página")
    return "\n".join(lines)


def caption_facts(tenant, topic, objective, tone, post_type, cta, hashtags):
    return "\n".join([business_context(tenant), "---",
                      f"Formato: {post_type}", f"Tema: {topic}", f"Objetivo: {objective or 'engajamento'}",
                      f"Tom: {tone or 'próximo e profissional'}", f"Chamada para ação: {cta or 'adequada ao objetivo'}",
                      f"Hashtags: {hashtags}"])


def caption_prompt(facts):
    extra = ("Não prometa resultado de tratamento, não use antes/depois nem preço de procedimento como promoção "
             "(regras dos conselhos de saúde). ") if "clínica" in facts.split("---")[0] else ""
    return (f"Dados do negócio e do pedido:\n{facts}\n\n"
            "Crie uma legenda para Instagram no formato pedido, sobre o tema e com o objetivo indicados. "
            "Use só os serviços e preços listados quando citar algum. " + extra +
            "Máximo de 1.800 caracteres, com quebras de linha e no máximo 3 emojis. "
            "No final, numa linha separada começando por 'HASHTAGS:', coloque a quantidade de hashtags pedida, em português.")


def plan_facts(tenant, goal, per_week, month):
    return "\n".join([business_context(tenant), "---", f"Mês: {month}", f"Objetivo do mês: {goal}",
                      f"Publicações por semana: {per_week}"])


def plan_prompt(facts):
    return (f"Dados do negócio e do pedido:\n{facts}\n\n"
            "Monte um planejamento de 4 semanas para o Instagram com a quantidade de publicações por semana pedida. "
            "Para cada publicação: semana, dia sugerido, formato (carrossel, reels, foto ou story), tema e a ideia da "
            "legenda em uma frase. Aproveite datas comemorativas brasileiras do mês e os serviços listados. "
            "Organize por semana, com títulos curtos e listas com '-'.")
