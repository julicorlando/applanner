"""Regras de uso da IA: provedores, cota mensal por empresa (definida pelo Master) e execução das análises."""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .ai_client import AIProviderError, generate
from .ai_models import AIAllowance, AIProvider, AIRun


class AIUnavailable(Exception):
    pass


def ensure_global_provider():
    """Com AI_OLLAMA_URL definido, cria o provedor geral (Ollama gratuito) na primeira vez."""
    url = getattr(settings, "AI_OLLAMA_URL", "")
    if url and not AIProvider.objects.filter(tenant__isnull=True).exists():
        provider = AIProvider.objects.create(kind=AIProvider.Kind.OLLAMA, base_url=url,
                                             model=getattr(settings, "AI_OLLAMA_MODEL", "qwen2.5:3b"), priority=10)
        from .tasks import pull_ollama_model
        transaction.on_commit(lambda: pull_ollama_model.delay(provider.pk))


def ordered_providers(tenant):
    ensure_global_provider()
    rows = list(AIProvider.objects.filter(active=True).filter(Q(tenant=tenant) | Q(tenant__isnull=True)))
    return sorted(rows, key=lambda p: (p.tenant_id is None, p.priority, p.pk))


def allowance(tenant):
    row = AIAllowance.objects.filter(tenant=tenant).first()
    default = getattr(settings, "AI_DEFAULT_MONTHLY_LIMIT", 200)
    if row is None:
        return True, default
    return row.enabled, row.monthly_limit if row.monthly_limit is not None else default


def month_used(tenant):
    start = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return AIRun.objects.filter(tenant=tenant, created_at__gte=start).exclude(status=AIRun.Status.FAILED).count()


def status(tenant):
    enabled, limit = allowance(tenant)
    used = month_used(tenant)
    return {"enabled": enabled, "limit": limit, "used": used, "left": max(limit - used, 0),
            "configured": bool(ordered_providers(tenant))}


def start(tenant, user, feature, subject, facts, refresh=False):
    """Cria (ou reaproveita) uma análise e agenda a execução."""
    info = status(tenant)
    if not info["configured"]:
        raise AIUnavailable("A IA ainda não foi configurada pela plataforma.")
    if not info["enabled"]:
        raise AIUnavailable("A IA não está liberada para esta empresa. Fale com o suporte do ApPlanner.")
    recent = AIRun.objects.filter(tenant=tenant, feature=feature, subject=subject,
                                  created_at__gte=timezone.now() - timedelta(hours=6)).exclude(status=AIRun.Status.FAILED).first()
    if recent and not refresh and (recent.status != AIRun.Status.DONE or recent.facts == facts):
        return recent
    with transaction.atomic():
        type(tenant).objects.select_for_update().get(pk=tenant.pk)
        if month_used(tenant) >= info["limit"]:
            raise AIUnavailable(f"As {info['limit']} análises de IA deste mês já foram usadas.")
        run = AIRun.objects.create(tenant=tenant, user=user, feature=feature, subject=subject, facts=facts)
    from .tasks import run_ai
    transaction.on_commit(lambda: run_ai.delay(run.pk))
    return run


def execute(run_id):
    from . import ai_facts
    run = AIRun.objects.select_related("tenant").filter(pk=run_id).first()
    if not run or run.status not in (AIRun.Status.QUEUED, AIRun.Status.RUNNING):
        return
    AIRun.objects.filter(pk=run.pk).update(status=AIRun.Status.RUNNING)
    prompt = {"customer": ai_facts.customer_prompt, "day": ai_facts.day_prompt, "week": ai_facts.week_prompt}[run.feature](run.facts)
    system = ai_facts.system_prompt(run.tenant)
    errors = []
    for provider in ordered_providers(run.tenant):
        try:
            result = generate(provider, system, prompt, max_tokens=700)
        except AIProviderError as exc:
            if provider.kind == "ollama" and exc.status == 404:
                from .tasks import pull_ollama_model
                pull_ollama_model.delay(provider.pk)
                errors.append("A IA está sendo preparada pela primeira vez (baixando o modelo). Tente de novo em alguns minutos")
            else:
                errors.append(str(exc))
            continue
        text = (result.text or "").strip()
        if not text:
            errors.append("resposta vazia")
            continue
        AIRun.objects.filter(pk=run.pk).update(
            status=AIRun.Status.DONE, output=text[:6000], provider=provider.kind, model=provider.model[:120],
            input_tokens=result.input_tokens or 0, output_tokens=result.output_tokens or 0, finished_at=timezone.now(), error="")
        return
    AIRun.objects.filter(pk=run.pk).update(status=AIRun.Status.FAILED, finished_at=timezone.now(),
                                           error=("; ".join(errors) or "Nenhum provedor respondeu.")[:300])
