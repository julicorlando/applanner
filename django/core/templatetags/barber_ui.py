"""Menu reorganizado e contadores do topo para o layout Barber & Salão.

O menu continua vindo de core.workspace.navigation (permissões e plano já
aplicados); aqui ele só é reagrupado em seções com nomes e descrições claras.
"""
import unicodedata
from datetime import timedelta

from django import template
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

register = template.Library()


def _key(text):
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower().strip()


SECTIONS = [
    ("dia", "Dia a dia"),
    ("clientes", "Clientes"),
    ("equipe", "Equipe e horários"),
    ("dinheiro", "Dinheiro"),
    ("negocio", "Sua barbearia"),
    ("conta", "Conta"),
    ("mais", "Mais funções"),
]

# título original (normalizado) -> (seção, título novo, descrição, ícone)
CATALOG = {
    "dashboard": ("dia", "Painel do dia", "Resumo, próximos clientes e metas", "home"),
    "recepcao": ("dia", "Recepção", "Chegadas, fila e comandas do dia", "home"),
    "central operacional": ("dia", "Central operacional", "Todos os módulos em um só lugar", "grid"),
    "agenda · dia, semana e mes": ("dia", "Agenda", "Dia, semana e mês por profissional", "calendar"),
    "calendario · dia, semana e mes": ("dia", "Agenda", "Dia, semana e mês", "calendar"),
    "atendimentos de hoje": ("dia", "Atendimentos de hoje", "Quem vem hoje e em que horário", "clock"),
    "agendamentos": ("dia", "Agendamentos", "Lista completa, filtros e edição", "list"),
    "fila de atendimento": ("dia", "Fila de atendimento", "Quem chegou e quem está atendendo", "queue"),
    "orcamentos": ("dia", "Orçamentos", "Pedidos com referências, valores e aceite", "note"),
    "comandas": ("dia", "Comandas", "Serviços e produtos por cliente", "receipt"),
    "assistente ia": ("dia", "Assistente IA", "Ficha do cliente, roteiro do dia e diagnóstico", "zap"),
    "minha agenda e ganhos": ("dia", "Minha agenda e ganhos", "Seus horários e quanto você fez", "calendar"),
    "clientes": ("clientes", "Clientes", "Cadastro, histórico e preferências", "users"),
    "agenda inteligente e retorno": ("clientes", "Retorno inteligente", "Quem está na hora de voltar", "repeat"),
    "inteligencia de retorno": ("clientes", "Retorno inteligente", "Quem está na hora de voltar", "repeat"),
    "fichas de saude e termos": ("clientes", "Fichas e termos", "Saúde e consentimento assinados", "check"),
    "lista de espera": ("clientes", "Lista de espera", "Avise quando abrir um horário", "list"),
    "pacotes de servicos": ("clientes", "Pacotes", "Combos vendidos com desconto", "box"),
    "pacotes dos clientes": ("clientes", "Pacotes dos clientes", "Saldo de sessões de cada cliente", "box"),
    "recorrencias": ("clientes", "Planos mensais", "Assinaturas e horários fixos", "repeat"),
    "fidelidade": ("clientes", "Fidelidade", "Pontos e recompensas", "star"),
    "indicacoes": ("clientes", "Indicações", "Clientes que trazem clientes", "users"),
    "profissionais": ("equipe", "Profissionais", "Quem atende e o que cada um faz", "scissors"),
    "servicos": ("equipe", "Serviços e preços", "Duração, valor e cor na agenda", "scissors"),
    "expedientes": ("equipe", "Expedientes", "Dias e horários de cada profissional", "clock"),
    "intervalos": ("equipe", "Intervalos", "Almoço e pausas fixas", "clock"),
    "folgas, ferias e bloqueios": ("equipe", "Folgas e férias", "Bloqueie dias e horários", "calendar"),
    "bloqueios e pausas": ("equipe", "Bloqueios e pausas", "Bloqueie seus horários", "calendar"),
    "expediente e intervalo em massa": ("equipe", "Horários em massa", "Mesma escala para vários de uma vez", "clock"),
    "horarios das unidades": ("equipe", "Horário de funcionamento", "Abertura e fechamento por unidade", "clock"),
    "metas profissionais": ("equipe", "Metas", "Quanto cada um precisa produzir", "target"),
    "remuneracao": ("equipe", "Remuneração", "Salário, comissão ou aluguel de cadeira", "wallet"),
    "comissoes": ("equipe", "Comissões", "Quanto cada profissional recebe", "wallet"),
    "avaliacoes da equipe": ("equipe", "Avaliações da equipe", "O que os clientes acharam", "star"),
    "caixa": ("dinheiro", "Caixa", "Abrir, fechar, sangria e conferência", "wallet"),
    "pdv / vendas": ("dinheiro", "Vendas (PDV)", "Venda rápida de produtos e serviços", "cash"),
    "lancamentos": ("dinheiro", "Contas e lançamentos", "Entradas e despesas", "list"),
    "produtos": ("dinheiro", "Produtos e estoque", "Pomadas, óleos e reposição", "box"),
    "indicadores": ("dinheiro", "Relatórios", "Faturamento, ocupação e ticket médio", "chart"),
    "funil de agendamento": ("dinheiro", "Funil de agendamento", "Quantos visitam e quantos agendam", "chart"),
    "recebimentos": ("dinheiro", "Recebimentos online", "Pix e cartão pela sua conta", "cash"),
    "personalizacao e logos": ("negocio", "Página de agendamento", "Visual, textos, logo e link", "globe"),
    "portfolio": ("negocio", "Portfólio", "Trabalhos que aparecem na sua página", "grid"),
    "termo e cuidados": ("negocio", "Termo e cuidados", "Textos que o cliente lê e assina", "note"),
    "unidades": ("negocio", "Unidades", "Endereço, contato e fotos", "pin"),
    "configuracao da agenda": ("negocio", "Regras da agenda", "Antecedência, intervalo e confirmação", "gear"),
    "configuracao por unidade": ("negocio", "Agenda por unidade", "Regras diferentes em cada endereço", "gear"),
    "primeiros passos": ("negocio", "Primeiros passos", "O que falta configurar", "check"),
    "diagnostico": ("negocio", "Diagnóstico", "Encontre o que impede agendamentos", "check"),
    "acesso da recepcao": ("negocio", "Acessos da equipe", "Logins da recepção e permissões", "users"),
    "whatsapp da empresa": ("negocio", "WhatsApp", "Lembretes e confirmações automáticas", "whats"),
    "dominios personalizados": ("negocio", "Domínio próprio", "Seu endereço na internet", "globe"),
    "plano applanner": ("negocio", "Meu plano", "Assinatura e pagamento do ApPlanner", "card"),
    "buscar": ("conta", "Buscar", "Clientes, agendamentos e funções", "search"),
    "notificacoes neste dispositivo": ("conta", "Notificações", "Avisos neste aparelho", "bell"),
    "notificacoes": ("conta", "Notificações", "Avisos neste aparelho", "bell"),
    "seguranca da conta": ("conta", "Segurança", "Senha e verificação em 2 etapas", "lock"),
    "documentacao e api": ("conta", "Documentação e API", "Integrações e ajuda", "note"),
    "meus dados e privacidade": ("conta", "Privacidade", "Seus dados pessoais", "lock"),
    "central master": ("conta", "Central Master", "", "gear"),
    "administracao": ("conta", "Administração", "", "gear"),
}


# ajustes de texto para o estúdio de tatuagem (o resto do catálogo é o mesmo)
TATTOO_SECTIONS = {"negocio": "Seu estúdio"}
TATTOO_CATALOG = {
    "profissionais": ("equipe", "Tatuadores", "Quem atende e o que cada um faz", "needle"),
    "servicos": ("equipe", "Sessões e preços", "Duração, valor e cor na agenda", "needle"),
    "produtos": ("dinheiro", "Produtos e estoque", "Tintas, agulhas, pomadas e reposição", "box"),
    "remuneracao": ("equipe", "Remuneração", "Comissão ou aluguel de estação", "wallet"),
    "pacotes de servicos": ("clientes", "Pacotes", "Sessões vendidas em conjunto", "box"),
}


@register.simple_tag
def barber_menu(groups, tattoo=False):
    catalog = {**CATALOG, **TATTOO_CATALOG} if tattoo else CATALOG
    titles = {**dict(SECTIONS), **(TATTOO_SECTIONS if tattoo else {})}
    buckets = {key: [] for key, _ in SECTIONS}
    seen = set()
    for group in groups or []:
        for item in group.get("items", []):
            section, title, hint, icon = catalog.get(_key(item["title"]), ("mais", item["title"], "", "dot"))
            if item["url"] in seen or (section, title) in seen:
                continue
            seen.update({item["url"], (section, title)})
            buckets[section].append({**item, "title": title, "hint": hint, "icon": icon})
    return [{"key": key, "title": titles[key], "items": buckets[key]} for key, _ in SECTIONS if buckets[key]]


def _safe_reverse(name, *args):
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return ""


@register.simple_tag(takes_context=True)
def barber_counters(context, groups):
    """Contadores do topo, mostrados apenas quando o usuário tem acesso à tela correspondente."""
    request = context.get("request")
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or not user.tenant_id:
        return []
    allowed = {item["url"] for group in groups or [] for item in group.get("items", [])}
    from scheduling.models import Appointment
    tenant_id = user.tenant_id
    now = timezone.localtime()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = Appointment.objects.filter(tenant_id=tenant_id, starts_at__gte=start, starts_at__lt=start + timedelta(days=1)).exclude(
        status__in=[Appointment.Status.CANCELLED, Appointment.Status.NO_SHOW])
    if user.role == "professional":
        today = today.filter(professional__user=user)
    calendar = _safe_reverse("operation-calendar")
    rows = []
    if calendar in allowed or user.role == "professional":
        rows.append({"label": "Hoje", "count": today.count(), "url": calendar or "/", "icon": "calendar"})
    quotes_url = _safe_reverse("tattoo-quotes")
    if quotes_url in allowed:
        from tattoo.models import TattooQuote
        new = TattooQuote.objects.filter(tenant_id=tenant_id, status=TattooQuote.Status.NEW)
        if user.role == "professional":
            new = new.filter(professional__user=user)
        count = new.count()
        rows.append({"label": "Orçamentos novos", "count": count, "url": quotes_url + "?status=new", "icon": "note", "hot": count > 0})
    if user.role != "professional":
        queue_url = _safe_reverse("portal-resource-list", "barbearia", "fila")
        if queue_url in allowed:
            from barber.models import BarberQueueEntry
            waiting = BarberQueueEntry.objects.filter(tenant_id=tenant_id, status=BarberQueueEntry.Status.WAITING).count()
            rows.append({"label": "Na fila", "count": waiting, "url": queue_url, "icon": "queue", "hot": waiting > 0})
        command_url = _safe_reverse("portal-resource-list", "barbearia", "comandas")
        if command_url in allowed:
            from barber.models import BarberCommand
            rows.append({"label": "Comandas abertas", "count": BarberCommand.objects.filter(
                tenant_id=tenant_id, status=BarberCommand.Status.OPEN).count(), "url": command_url, "icon": "receipt"})
        customers_url = _safe_reverse("portal-resource-list", "agenda", "clientes")
        if customers_url in allowed:
            from scheduling.models import Customer
            birthdays = Customer.objects.filter(tenant_id=tenant_id, active=True, birth_date__month=now.month,
                                                birth_date__day=now.day).count()
            if birthdays:
                rows.append({"label": "Aniversariantes", "count": birthdays, "url": customers_url, "icon": "gift"})
    return rows


@register.filter
def initials(value):
    parts = [part for part in str(value or "").split() if part]
    if not parts:
        return "?"
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()
