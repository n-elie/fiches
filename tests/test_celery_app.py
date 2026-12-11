"""
Tests pour app.tasks.celery_app : on_task_failure, init_celery, ContextTask.
"""

import pytest
from unittest.mock import patch, MagicMock

from app.tasks.celery_app import celery, on_task_failure, init_celery


class TestOnTaskFailure:
    """Signal task_failure : envoie un mail aux admins."""

    def test_no_flask_app_returns_early(self):
        with patch.object(celery, 'flask_app', None, create=True):
            # Ne doit pas planter si pas d'app Flask attachée
            on_task_failure(sender=MagicMock(name='task'), task_id='123', exception=ValueError("x"))

    def test_sends_mail_with_app(self, app):
        celery.flask_app = app
        sender = MagicMock()
        sender.name = 'my_task'
        with patch('app.tasks.celery_app.send_mail_to_admins') as mock_send:
            on_task_failure(sender=sender, task_id='abc-123', exception=RuntimeError("boom"))
            mock_send.assert_called_once()
            kwargs = mock_send.call_args[1]
            assert 'my_task' in kwargs['subject']
            assert 'abc-123' in kwargs['body']
            assert 'boom' in kwargs['body']
            assert kwargs['error_key'] == 'asap:task-error-mail:my_task'
        celery.flask_app = None


class TestInitCelery:
    """init_celery : configure le contexte Flask pour les tâches."""

    def test_init_celery_sets_flask_app(self, app):
        result = init_celery(app)
        assert result is celery
        assert celery.flask_app is app
        assert 'downlad_spectra' in celery.conf.beat_schedule
        assert 'cleanup_orphan_files' in celery.conf.beat_schedule
        assert 'notify_analysed_samples' in celery.conf.beat_schedule

    def test_context_task_runs_in_app_context(self, app):
        init_celery(app)
        # ContextTask.__call__ doit exécuter run() dans un app_context
        task = celery.Task()
        task.run = MagicMock(return_value='ok')
        result = task.__call__()
        assert result == 'ok'
        task.run.assert_called_once()


class TestCeleryConfig:
    """Configuration de sécurité Celery."""

    def test_no_pickle_accepted(self):
        assert celery.conf.accept_content == ['json']
        assert celery.conf.task_serializer == 'json'
        assert celery.conf.result_serializer == 'json'