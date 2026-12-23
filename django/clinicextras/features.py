"""Recursos opcionais da clínica: tudo desligado por padrão; o gestor liga o que quiser usar."""
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.urls import reverse

MANAGERS = {"owner", "tenant-admin", "manager"}

# chave, nome, descrição, grupo, rota da tela (sem argumentos)
FEATURES = [
    ("contas_pagar", "Contas a pagar", "Despesas futuras e recorrentes (aluguel, salários, laboratório) com vencimento e aviso. Ao pagar, entra no caixa.", "Financeiro", "extras-bills"),
    ("repasse", "Repasse automático por dentista", "Defina o percentual de cada dentista; ao lançar o total pago, o sistema divide entre dentista e clínica.", "Financeiro", "extras-repasse"),
    ("cobranca_link", "Cobrança por link Pix", "Gere um link com QR Code Pix para o paciente pagar e envie pelo WhatsApp.", "Financeiro", "extras-payment-links"),
    ("convenios", "Convênios odontológicos", "Cadastro de convênios, tabela de procedimentos e controle de guias, pagamentos e glosas.", "Financeiro", "extras-insurance"),
    ("estoque", "Estoque de materiais", "Materiais com estoque mínimo, entradas e baixa automática por procedimento.", "Operação", "extras-stock"),
    ("confirmacao_whatsapp", "Confirmação de consulta pelo WhatsApp", "O lembrete pede para o paciente responder 1 para confirmar ou 2 para remarcar; a resposta aparece na recepção.", "Operação", ""),
    ("recall", "Retorno automático (recall)", "Chama o paciente de volta pelo WhatsApp depois de X meses sem atendimento.", "Operação", "extras-recall"),
    ("termos", "Termo de consentimento assinado", "O paciente lê e assina na tela do celular/tablet; o PDF assinado vai para o prontuário.", "Prontuário", "extras-consent-templates"),
    ("periograma", "Periograma", "Profundidade de sondagem, sangramento e recessão por dente, salvos no prontuário.", "Prontuário", ""),
    ("ortodontia", "Ficha de ortodontia", "Manutenções ortodônticas: arcos, elásticos, braquetes e próximos passos.", "Prontuário", ""),
    ("assinatura_icp", "Assinatura digital ICP-Brasil", "O dentista cadastra o certificado A1 e os documentos saem assinados digitalmente (PDF com validade jurídica).", "Prontuário", "extras-icp"),
    ("nfse", "Nota fiscal de serviço (NFS-e)", "Emita a NFS-e da clínica para o paciente pelo seu provedor de notas.", "Financeiro", "extras-nfse"),
]
KEYS = {key for key, *_ in FEATURES}
LABELS = {key: label for key, label, *_ in FEATURES}


def current(tenant):
    stored = ((getattr(tenant, "metadata", None) or {}).get("clinic_features") or {}) if tenant else {}
    return {key: bool(stored.get(key, False)) for key in KEYS}


def enabled(tenant, key):
    return bool(tenant) and current(tenant).get(key, False)


def require(tenant, key):
    if not enabled(tenant, key):
        raise PermissionDenied(f"O recurso “{LABELS.get(key, key)}” está desligado. O gestor pode ligá-lo em Recursos da clínica.")


def is_manager(user):
    return getattr(user, "role", "") in MANAGERS


@transaction.atomic
def save(tenant, user, values, request=None):
    from core.audit import append_audit
    from tenants.models import Tenant
    if not is_manager(user) or user.tenant_id != tenant.pk:
        raise PermissionDenied("Somente o gestor liga e desliga recursos.")
    locked = Tenant.objects.select_for_update().get(pk=tenant.pk)
    before = current(locked)
    after = {key: bool(values.get(key)) for key in KEYS}
    locked.metadata = {**(locked.metadata or {}), "clinic_features": after}
    locked.save(update_fields=["metadata"])
    tenant.metadata = locked.metadata
    append_audit(tenant=tenant, user=user, request=request, action="clinic.features.updated", entity_type="Tenant",
                 entity_id=tenant.pk, before=before, after=after)
    return after


def enabled_links(tenant):
    rows = []
    flags = current(tenant)
    for key, label, description, group, route in FEATURES:
        if flags[key] and route:
            rows.append({"key": key, "label": label, "description": description, "group": group, "url": reverse(route)})
    return rows
