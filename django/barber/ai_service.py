"""Regras de uso do Assistente IA (todas as categorias).

* Quem pode usar: empresa com o módulo pago "ai-assistant" ativo, ou liberada pelo Master.
  O Master também pode bloquear uma empresa mesmo com o módulo.
* Quanto: cota mensal de tokens por empresa (Master); análises por mês só se o Master definir.
"""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q, Sum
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


AI_MODULE = "ai-assistant"


def _allowance_row(tenant):
    return AIAllowance.objects.filter(tenant=tenant).first()


def contracted(tenant):
    from billing.entitlements import module_enabled
    return module_enabled(tenant, AI_MODULE)


def access(tenant):
    """(liberada, motivo) — a decisão do Master vence; sem ela, vale o módulo contratado."""
    row = _allowance_row(tenant)
    if row is not None:
        return (True, "") if row.enabled else (False, "O Assistente IA foi pausado para esta empresa pelo suporte do ApPlanner.")
    if contracted(tenant):
        return True, ""
    return False, "Contrate o Assistente IA em Plano ApPlanner › Módulos adicionais para usar."


def token_limit(tenant):
    row = _allowance_row(tenant)
    if row is not None and row.monthly_tokens is not None:
        return row.monthly_tokens
    return getattr(settings, "AI_DEFAULT_MONTHLY_TOKENS", 200000)


def _month_start():
    return timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def month_used(tenant):
    return AIRun.objects.filter(tenant=tenant, created_at__gte=_month_start()).exclude(status=AIRun.Status.FAILED).count()


def month_tokens(tenant):
    total = AIRun.objects.filter(tenant=tenant, created_at__gte=_month_start(), status=AIRun.Status.DONE).aggregate(
        t=Sum(F("input_tokens") + F("output_tokens")))["t"]
    return int(total or 0)


def allowance(tenant):
    """Compatibilidade: (liberada, limite de análises ou None)."""
    row = _allowance_row(tenant)
    return access(tenant)[0], (row.monthly_limit if row else None)


def status(tenant):
    enabled, reason = access(tenant)
    row = _allowance_row(tenant)
    limit, used = token_limit(tenant), month_tokens(tenant)
    runs_limit = row.monthly_limit if row else None
    runs_used = month_used(tenant)
    return {"enabled": enabled, "reason": reason, "contracted": contracted(tenant),
            "tokens_limit": limit, "tokens_used": used, "tokens_left": max(limit - used, 0),
            "percent": min(100, round(used * 100 / limit)) if limit else 100,
            "limit": runs_limit, "used": runs_used,
            "left": max(runs_limit - runs_used, 0) if runs_limit is not None else None,
            "configured": bool(ordered_providers(tenant))}


def start(tenant, user, feature, subject, facts, refresh=False):
    """Cria (ou reaproveita) uma análise e agenda a execução."""
    info = status(tenant)
    if not info["configured"]:
        raise AIUnavailable("A IA ainda não foi configurada pela plataforma.")
    if not info["enabled"]:
        raise AIUnavailable(info["reason"])
    if info["tokens_left"] <= 0:
        raise AIUnavailable("A cota de IA deste mês acabou. Ela volta no dia 1º ou pode ser ampliada pelo suporte do ApPlanner.")
    recent = AIRun.objects.filter(tenant=tenant, feature=feature, subject=subject,
                                  created_at__gte=timezone.now() - timedelta(hours=6)).exclude(status=AIRun.Status.FAILED).first()
    if recent and not refresh and (recent.status != AIRun.Status.DONE or recent.facts == facts):
        return recent
    with transaction.atomic():
        type(tenant).objects.select_for_update().get(pk=tenant.pk)
        if info["limit"] is not None and month_used(tenant) >= info["limit"]:
            raise AIUnavailable(f"As {info['limit']} análises de IA deste mês já foram usadas.")
        run = AIRun.objects.create(tenant=tenant, user=user, feature=feature, subject=subject, facts=facts)
    from .tasks import run_ai
    transaction.on_commit(lambda: run_ai.delay(run.pk))
    return run


def start_master(user, feature, subject, facts, refresh=False):
    """Análise do próprio Master: usa só os provedores gerais e não consome a cota das empresas."""
    if not ordered_providers(None):
        raise AIUnavailable("Nenhum provedor geral de IA está ativo. Configure em Provedores e cotas.")
    recent = AIRun.objects.filter(tenant__isnull=True, feature=feature, subject=subject,
                                  created_at__gte=timezone.now() - timedelta(hours=1)).exclude(status=AIRun.Status.FAILED).first()
    waiting = recent and recent.status != AIRun.Status.DONE and recent.created_at > timezone.now() - timedelta(minutes=10)
    if recent and (waiting or (not refresh and recent.status == AIRun.Status.DONE and recent.facts == facts)):
        return recent
    run = AIRun.objects.create(tenant=None, user=user, feature=feature, subject=subject, facts=facts)
    from .tasks import run_ai
    transaction.on_commit(lambda: run_ai.delay(run.pk))
    return run


def execute(run_id):
    from . import ai_facts, master_assistant
    run = AIRun.objects.select_related("tenant").filter(pk=run_id).first()
    if not run or run.status not in (AIRun.Status.QUEUED, AIRun.Status.RUNNING):
        return
    AIRun.objects.filter(pk=run.pk).update(status=AIRun.Status.RUNNING)
    prompt = {"customer": ai_facts.customer_prompt, "day": ai_facts.day_prompt, "week": ai_facts.week_prompt,
              "caption": ai_facts.caption_prompt, "plan": ai_facts.plan_prompt,
              **master_assistant.PROMPTS}[run.feature](run.facts)
    max_tokens = {"plan": 1800, "caption": 900, "m-promo": 900}.get(run.feature, 700)
    system = ai_facts.system_prompt(run.tenant) if run.tenant_id else master_assistant.SYSTEM
    errors = []
    for provider in ordered_providers(run.tenant):
        try:
            result = generate(provider, system, prompt, max_tokens=max_tokens)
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
        # Alguns provedores não informam o consumo: estima ~4 caracteres por token para a cota valer igual.
        AIRun.objects.filter(pk=run.pk).update(
            status=AIRun.Status.DONE, output=text[:8000], provider=provider.kind, model=provider.model[:120],
            input_tokens=result.input_tokens or (len(system) + len(prompt)) // 4,
            output_tokens=result.output_tokens or len(text) // 4, finished_at=timezone.now(), error="")
        return
    AIRun.objects.filter(pk=run.pk).update(status=AIRun.Status.FAILED, finished_at=timezone.now(),
                                           error=("; ".join(errors) or "Nenhum provedor respondeu.")[:300])
