from celery import Celery, signals
from ..config import config
from ..utils.mails import send_mail_to_admins
    
celery = Celery(
    __name__,
    broker_url=config.CELERY_BROKER_URL,
    result_backend=config.CELERY_RESULT_BACKEND,
)
celery.conf.update(
    task_serializer='json',
    result_serializer='json',
    accept_content=['json'],   # jamais de pickle : un message forgé = RCE
)

@signals.task_failure.connect
def on_task_failure(sender=None, task_id=None, exception=None, **kw):
    send_mail_to_admins(
        subject=f"Échec de la tâche {sender.name}",
        body=f"Tâche : {sender.name}\nID : {task_id}\nErreur : {exception!r}",
        error_key=f"fiches:task-error-mail:{sender.name}",  # antispam : 1 mail/heure/tâche
    )

def init_celery(app):
    class ContextTask(celery.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery.Task = ContextTask
    celery.autodiscover_tasks(['app.tasks'])
    celery.set_default()
    
    celery.conf.beat_schedule = {
        # Check if there is spectra to download every hour
        'downlad_spectra': {
            'task': 'app.tasks.download_spectra.download_spectra',
            'schedule': 3600,
        },
        # Remove orphan files (structures, spectra mzML/json) once per week
        'cleanup_orphan_files': {
            'task': 'app.tasks.cleanup.cleanup_orphan_files_task',
            'schedule': 604800,  # 7 days
        },
        # Notify users by mail when their samples became 'analysed' (every hour)
        'notify_analysed_samples': {
            'task': 'app.tasks.notify_analysed.notify_analysed_samples',
            'schedule': 3600,
        },
    }
    
    return celery