from celery import shared_task


@shared_task(time_limit=330, soft_time_limit=300)
def run_ai(run_id):
    from .ai_service import execute
    execute(run_id)
