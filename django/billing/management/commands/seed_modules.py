from django.core.management.base import BaseCommand

from billing.models import Module


MODULES={
    "waiting-room-tv":{"name":"Chamar na TV", "description":"Chamadas de pacientes, sala e mídias no painel da sala de espera.", "active":True, "sort_order":65},
    # Ordem deliberadamente igual aos IDs 1..17 do catálogo legado atual.
    "products":{
        "name":"Produtos, PDV e vendas",
        "description":"Cadastro de produtos, frente de caixa (PDV) e venda de produtos.",
        "active":True,"sort_order":0,"addon_monthly_price":"49.99","addon_sellable":True,
    },
    "stock":{
        "name":"Controle de estoque",
        "description":"Saldos, movimentações e alerta de estoque mínimo.",
        "active":True,"sort_order":0,"addon_monthly_price":"9.99","addon_sellable":True,
    },
    "finance":{
        "name":"Financeiro e controle de caixa",
        "description":"Receitas, despesas, formas de pagamento, abertura e fechamento de caixa.",
        "active":True,"sort_order":0,"addon_monthly_price":"14.99","addon_sellable":True,
    },
    "behavior":{
        "name":"Inteligência de retorno",
        "description":"Convites de retorno e relacionamento com os clientes.",
        "active":True,"sort_order":0,"addon_monthly_price":"89.90","addon_sellable":True,
    },
    "ai-assistant":{
        "name":"Assistente IA",
        "description":"Análises de clientes e da agenda, legendas para Instagram e planejamento do mês. A cota mensal de tokens é definida pelo Master.",
        "active":True,"sort_order":5,"addon_monthly_price":"29.90","addon_sellable":True,
    },
    "whatsapp":{"name":"WhatsApp","description":"Comunicação por WhatsApp e QR da empresa.","active":True,"sort_order":41},
    "professional-extra":{
        "name":"+1 profissional extra",
        "description":"Adiciona uma vaga de profissional à capacidade contratada. O valor unitário é definido pelo Master.",
        "active":True,"sort_order":1,"addon_monthly_price":"0.00","addon_sellable":True,
    },
    "multiunit":{
        "name":"Multiunidade",
        "description":"Gestão de mais de uma unidade no mesmo estabelecimento.",
        "active":True,"sort_order":0,"addon_monthly_price":"39.99","addon_sellable":True,
        "per_unit_billing":True,
    },
    "medical_records":{"name":"Prontuários","description":"Prontuário clínico.","active":True,"sort_order":60},
    "odontology":{"name":"Odontologia","description":"Recursos de odontologia.","active":False,"sort_order":61},
    "api":{"name":"API","description":"Acesso à API.","active":False,"sort_order":62},
    "packages":{
        "name":"Pacotes e mensalidades",
        "description":"Pacotes de serviços, créditos e mensalidades recorrentes.",
        "active":True,"sort_order":0,"addon_monthly_price":"19.99","addon_sellable":True,
    },
    "loyalty":{
        "name":"Fidelidade",
        "description":"Pontos, regras e recompensas para fidelização.",
        "active":True,"sort_order":0,"addon_monthly_price":"14.99","addon_sellable":True,
    },
    "waitlist":{
        "name":"Lista de espera inteligente",
        "description":"Fila para preencher horários que ficarem disponíveis.",
        "active":True,"sort_order":0,"addon_monthly_price":"29.99","addon_sellable":True,
    },
    "custom-domain":{
        "name":"Domínio personalizado",
        "description":"Uso de domínio próprio na página pública.",
        "active":True,"sort_order":0,"addon_monthly_price":"59.99","addon_sellable":True,
    },
    "sports_courts":{
        "name":"Arena",
        "description":"Gestão de arenas, quadras e espaços esportivos: agenda, reservas, rachas, mensalistas, comandas, CRM e operação esportiva.",
        "active":True,"sort_order":70,"addon_sellable":True,
    },
    "sports_academy":{
        "name":"Arena — Aulas e Escolinha",
        "description":"Turmas, alunos, responsáveis, presença, faltas e reposições vinculadas às quadras.",
        "active":True,"sort_order":71,"addon_sellable":True,
    },
    "sports_tournaments":{
        "name":"Arena — Torneios",
        "description":"Competições, equipes, partidas, classificação e mata-mata vinculados às quadras.",
        "active":True,"sort_order":72,"addon_sellable":True,
    },
    "banking_integrations":{
        "name":"Integrações Bancárias",
        "description":"Conexões autorizadas com provedores de pagamento, Pix, conciliação e webhooks por estabelecimento.",
        "active":True,"sort_order":80,"addon_sellable":True,
    },
    "verified-business":{
        "name":"Empresa verificada",
        "description":"Selo de cadastro completo após sete dias, exibido na página pública e no Explorar. Valor definido pelo Master.",
        "active":True,"sort_order":85,"addon_sellable":True,
    },
}

# Slugs criados durante a replatform que não existem no catálogo tenant-facing do PHP.
DJANGO_ONLY_ALIASES={"sports","arena","barber","auto","marketing","crm","email_marketing","growth"}


class Command(BaseCommand):
    help="Cria/atualiza o catálogo base de módulos compatível com o legado."

    def add_arguments(self, parser):
        parser.add_argument("--preserve-existing", action="store_true",
                            help="Cria módulos ausentes sem sobrescrever valores ou configurações existentes.")

    def handle(self,*args,**options):
        for slug,defaults in MODULES.items():
            payload={"addon_sellable":False,"sort_order":0,**defaults}
            if options["preserve_existing"] or slug == "verified-business":
                Module.objects.get_or_create(slug=slug,defaults=payload)
            else:
                Module.objects.update_or_create(slug=slug,defaults=payload)
        if not options["preserve_existing"]:
            Module.objects.filter(slug__in=DJANGO_ONLY_ALIASES).update(active=False)
        self.stdout.write(self.style.SUCCESS(
            f"{len(MODULES)} módulos base verificados."
        ))
