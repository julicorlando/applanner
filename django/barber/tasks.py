from celery import shared_task


@shared_task(time_limit=330, soft_time_limit=300)
def run_ai(run_id):
    from .ai_service import execute
    execute(run_id)


@shared_task(time_limit=3600, soft_time_limit=3550)
def pull_ollama_model(provider_id):
    from .ai_client import AIProviderError, ollama_pull
    from .ai_models import AIProvider
    provider = AIProvider.objects.filter(pk=provider_id, kind="ollama").first()
    if provider:
        try:
            ollama_pull(provider)
        except AIProviderError:
            pass
