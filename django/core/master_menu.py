"""Catálogo do Master: cada área junta as ferramentas e os cadastros do mesmo assunto.

Toda página do Master aparece em exatamente uma área. Cadastros novos que ninguém
encaixou caem em "Técnico", para nunca sumirem do menu.
"""
from django.urls import NoReverseMatch, reverse

# (url_name, args, título, descrição, abre em nova aba)
AREAS = [
    {
        "key": "empresas", "title": "Empresas e clientes",
        "description": "Quem usa o ApPlanner, acessos, saúde e retenção de cada empresa.",
        "tools": [
            ("master-companies", (), "Painel de empresas", "Situação, uso, cobrança e chamados de cada empresa", False),
            ("master-access-release", (), "Liberar acesso empresa", "Boas-vindas e criação de senha por usuário", False),
            ("master-company-health", (), "Saúde das empresas", "Ativação e uso recente", False),
            ("master-retention", (), "Retenção", "Empresas em risco de cancelar e motivos", False),
            ("master-customer-import", (), "Importar base de clientes", "Planilhas de clientes das empresas", False),
        ],
        "resources": ["empresas", "usuarios", "papeis-usuarios", "onboarding", "historico-empresas", "acessos-suporte", "imports"],
    },
    {
        "key": "planos", "title": "Planos, módulos e IA",
        "description": "O que cada plano inclui, módulos vendáveis e o Assistente IA.",
        "tools": [
            ("master-resource-list", ("planos",), "Planos", "Preços, teste grátis e visibilidade pública", False),
            ("master-resource-list", ("modulos",), "Módulos", "Módulos dos planos e adicionais vendáveis, com preço", False),
            ("master-assistant", (), "IA do Master", "Resumo da plataforma, análise de empresa e divulgação", False),
            ("master-ai", (), "Assistente IA das empresas", "Provedores, liberação e cota de tokens por empresa", False),
            ("billing-plans", (), "Ver página de vendas", "Abre em nova aba", True),
        ],
        "resources": ["solicitacoes-modulos", "addons-modulos", "ajustes-modulos", "cupons", "isencoes-assinaturas",
                      "reajustes-assinaturas"],
    },
    {
        "key": "financeiro", "title": "Financeiro e cobrança",
        "description": "Recebimentos da plataforma, cobranças, notas fiscais e relatórios.",
        "tools": [
            ("master-finance-dashboard", (), "Painel financeiro", "Recebimentos, despesas e previsão", False),
            ("master-charges", (), "Cobranças", "Pagamentos pendentes, vencidos e consulta ao provedor", False),
            ("master-reports", (), "Relatórios", "Receita, empresas e assinaturas por período", False),
            ("master-platform-payment", (), "Receber assinaturas", "Cadastro bancário da plataforma", False),
            ("master-fiscal-settings", (), "Configuração fiscal", "Dados para as notas", False),
            ("master-nfse-center", (), "NFS-e", "Notas e pendências fiscais", False),
        ],
        "resources": ["assinaturas", "historico-assinaturas", "checkouts", "faturas", "notas-fiscais", "pagamentos", "pix",
                      "contas-bancarias", "despesas", "financeiro", "solicitacoes-billing", "conexoes-pagamento",
                      "transacoes-pagamento", "recorrencias-pagamento"],
    },
    {
        "key": "atendimento", "title": "Atendimento e comunicação",
        "description": "WhatsApp, chamados, Central de ajuda, e-mail e notificações.",
        "tools": [
            ("master-whatsapp", (), "WhatsApp Master", "Conversas e QR code", False),
            ("master-whatsapp-flow", (), "Fluxo do WhatsApp", "Automação do atendimento", False),
            ("master-chatbot", (), "Fluxo do chatbot", "Atendimento automatizado", False),
            ("master-help-questions", (), "Perguntas da Central de ajuda", "O que as empresas mais perguntam", False),
            ("master-smtp-settings", (), "E-mail (SMTP)", "Envio e teste de e-mail", False),
            ("master-email-templates", (), "Modelos de e-mail", "Personalizar mensagens", False),
            ("master-delivery-providers", (), "Provedores Push e SMS", "Configuração de notificações", False),
        ],
        "resources": ["suporte", "whatsapp-conversas", "incidentes", "solicitacoes-lgpd"],
    },
    {
        "key": "comercial", "title": "Comercial e marketing",
        "description": "Site, campanhas, indicações, equipe comercial e leads.",
        "tools": [
            ("master-homepage", (), "Página inicial do site", "Logo e textos do site", False),
            ("master-marketing", (), "Campanhas de e-mail", "Captação e envios", False),
        ],
        "resources": ["equipe-comercial", "comerciais", "comissoes-comerciais", "leads", "propostas", "campanhas-indicacao",
                      "recompensas-indicacao", "marketing-contatos", "marketing-campanhas", "marketing-entregas", "blog",
                      "landings", "avaliacoes-publicas", "faq", "aquisicao", "meta-conversoes"],
    },
    {
        "key": "tecnico", "title": "Técnico",
        "description": "Monitoramento, alertas, backups, rotinas e integrações.",
        "tools": [
            ("master-runtime-monitor", (), "Monitoramento", "Erros, lentidão e filas", False),
            ("master-alerts", (), "Alertas", "Falhas que pedem ação", False),
        ],
        "resources": ["eventos-provedor", "backups", "verificacoes-backup", "homologacao", "crons", "alertas-cron", "operacao"],
    },
]


def catalog(resources, counts):
    """Áreas prontas para o template: ferramentas primeiro, depois os cadastros com a contagem."""
    placed = set()
    areas = []
    for area in AREAS:
        items = []
        for name, args, title, description, new_tab in area["tools"]:
            try:
                url = reverse(name, args=args)
            except NoReverseMatch:
                continue
            if name == "master-resource-list" and args:
                placed.add(args[0])
            items.append({"url": url, "title": title, "description": description, "new_tab": new_tab, "tool": True})
        for slug in area["resources"]:
            if slug in resources and slug not in placed:
                placed.add(slug)
                items.append({"url": reverse("master-resource-list", args=[slug]), "title": resources[slug]["title"],
                              "description": f"{counts.get(slug, 0)} registro{'s' if counts.get(slug, 0) != 1 else ''}",
                              "new_tab": False, "tool": False})
        areas.append({**area, "items": items})
    leftovers = [slug for slug in resources if slug not in placed]
    for slug in leftovers:
        areas[-1]["items"].append({"url": reverse("master-resource-list", args=[slug]), "title": resources[slug]["title"],
                                   "description": f"{counts.get(slug, 0)} registros", "new_tab": False, "tool": False})
    return areas
