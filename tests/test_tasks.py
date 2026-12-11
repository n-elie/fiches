"""
Tests pour les tâches Celery (notify_analysed, cleanup).
Les envois de mail et le rendu de templates sont mockés.
"""

import pytest
from unittest.mock import patch, MagicMock
from datetime import datetime, timedelta

from app.models import db, User, Sample, MSSample, SampleStatus
from app.tasks.notify_analysed import notify_analysed_samples


class TestNotifyAnalysedSamples:
    """Tâche notify_analysed_samples."""

    def test_mail_disabled_returns_zero(self, app):
        with app.app_context():
            app.config['MAIL_ENABLED'] = False
            app.config['BABEL_SUPPORTED_LOCALES'] = ['en', 'fr']
            app.config['BABEL_DEFAULT_LOCALE'] = 'en'
            result = notify_analysed_samples()
            assert result == {'sent': 0, 'reason': 'mail disabled'}

    def test_no_analysed_samples(self, app, db, user_factory):
        user_factory(username='u1', email='u1@t.com')
        with app.app_context():
            app.config['MAIL_ENABLED'] = True
            app.config['BABEL_SUPPORTED_LOCALES'] = ['en', 'fr']
            app.config['BABEL_DEFAULT_LOCALE'] = 'en'
            app.config['BASE_URL'] = 'http://localhost'
            with patch('app.tasks.notify_analysed.send_mail') as mock_send:
                result = notify_analysed_samples()
                assert result['sent'] == 0
                mock_send.assert_not_called()

    def test_sends_mail_for_analysed_sample(self, app, db, user_factory, sample_factory):
        user = user_factory(username='u2', email='u2@t.com')
        sample = sample_factory(user=user, analysis_type='ms', reference='NOTIF-1')
        sample.set_status('analysed')
        db.session.commit()
        with app.app_context():
            app.config['MAIL_ENABLED'] = True
            app.config['BABEL_SUPPORTED_LOCALES'] = ['en', 'fr']
            app.config['BABEL_DEFAULT_LOCALE'] = 'en'
            app.config['BASE_URL'] = 'http://localhost'
            with patch('app.tasks.notify_analysed.send_mail') as mock_send, \
                 patch('app.tasks.notify_analysed.render_template', return_value='body'):
                result = notify_analysed_samples()
                assert result['sent'] == 1
                mock_send.assert_called()

    def test_skips_user_without_email(self, app, db, user_factory, sample_factory):
        user = user_factory(username='nomail', email='nomail@t.com')
        db.session.execute(db.text("UPDATE users SET email = '' WHERE username = 'nomail'"))
        sample = sample_factory(user=user, analysis_type='ms', reference='NOTIF-2')
        sample.set_status('analysed')
        db.session.commit()
        with app.app_context():
            app.config['MAIL_ENABLED'] = True
            app.config['BABEL_SUPPORTED_LOCALES'] = ['en', 'fr']
            app.config['BABEL_DEFAULT_LOCALE'] = 'en'
            app.config['BASE_URL'] = 'http://localhost'
            with patch('app.tasks.notify_analysed.send_mail') as mock_send:
                result = notify_analysed_samples()
                assert result['sent'] == 0
                mock_send.assert_not_called()

    def test_only_new_analysed_since_last_notification(self, app, db, user_factory, sample_factory):
        user = user_factory(username='u3', email='u3@t.com')
        user.last_analysis_notification = datetime.utcnow()
        db.session.commit()
        sample = sample_factory(user=user, analysis_type='ms', reference='OLD-1')
        sample.set_status('analysed')
        sample.analysed_at = datetime.utcnow() - timedelta(hours=2)
        db.session.commit()
        with app.app_context():
            app.config['MAIL_ENABLED'] = True
            app.config['BABEL_SUPPORTED_LOCALES'] = ['en', 'fr']
            app.config['BABEL_DEFAULT_LOCALE'] = 'en'
            app.config['BASE_URL'] = 'http://localhost'
            with patch('app.tasks.notify_analysed.send_mail') as mock_send:
                result = notify_analysed_samples()
                assert result['sent'] == 0


class TestCleanupTask:
    """Tâche cleanup_orphan_files_task."""

    def test_calls_delete_orphan_files(self, app):
        with app.app_context():
            with patch('app.tasks.cleanup.delete_orphan_files', return_value=5) as mock_del:
                from app.tasks.cleanup import cleanup_orphan_files_task
                result = cleanup_orphan_files_task()
                assert result == {'deleted': 5}
                mock_del.assert_called_once_with(dry_run=False)