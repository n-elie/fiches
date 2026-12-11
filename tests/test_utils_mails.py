"""
Tests unitaires pour app.utils.mails
Vérifie l'envoi de mails et la notification admin (avec mocks SMTP/Redis).
"""

import pytest
from unittest.mock import patch, MagicMock, call

from app.utils.mails import send_mail, send_mail_to_admins, ERROR_MAIL_TTL


class TestSendMail:
    """send_mail : construction et envoi du message via SMTP."""

    def _app_config(self, **overrides):
        cfg = {
            'MAIL_FROM': 'noreply@test.com',
            'MAIL_HOST': 'smtp.test.com',
            'MAIL_PORT': 587,
            'MAIL_USE_TLS': True,
            'MAIL_USERNAME': 'user',
            'MAIL_PASSWORD': 'pass',
        }
        cfg.update(overrides)
        return cfg

    def _mock_smtp(self):
        mock_smtp_instance = MagicMock()
        mock_smtp = MagicMock(return_value=mock_smtp_instance)
        mock_smtp_instance.__enter__ = MagicMock(return_value=mock_smtp_instance)
        mock_smtp_instance.__exit__ = MagicMock(return_value=False)
        return mock_smtp, mock_smtp_instance

    def test_send_plain_text_mail(self, app):
        cfg = self._app_config()
        mock_smtp, mock_smtp_instance = self._mock_smtp()
        with app.app_context():
            app.config.update(cfg)
            with patch('app.utils.mails.smtplib.SMTP', mock_smtp):
                send_mail('dest@test.com', 'Subject', 'Body text')

        mock_smtp.assert_called_once_with('smtp.test.com', 587, timeout=30)
        mock_smtp_instance.starttls.assert_called_once()
        mock_smtp_instance.login.assert_called_once_with('user', 'pass')
        mock_smtp_instance.send_message.assert_called_once()
        msg = mock_smtp_instance.send_message.call_args[0][0]
        assert msg['From'] == 'noreply@test.com'
        assert msg['To'] == 'dest@test.com'
        assert msg['Subject'] == 'Subject'

    def test_send_html_mail(self, app):
        cfg = self._app_config()
        mock_smtp, mock_smtp_instance = self._mock_smtp()
        with app.app_context():
            app.config.update(cfg)
            with patch('app.utils.mails.smtplib.SMTP', mock_smtp):
                send_mail('dest@test.com', 'Subject', 'Body', html='<p>Body</p>')

        msg = mock_smtp_instance.send_message.call_args[0][0]
        assert msg.is_multipart()

    def test_no_tls_no_login(self, app):
        cfg = self._app_config(MAIL_USE_TLS=False, MAIL_USERNAME='')
        mock_smtp, mock_smtp_instance = self._mock_smtp()
        with app.app_context():
            app.config.update(cfg)
            with patch('app.utils.mails.smtplib.SMTP', mock_smtp):
                send_mail('dest@test.com', 'S', 'B')

        mock_smtp_instance.starttls.assert_not_called()
        mock_smtp_instance.login.assert_not_called()


class TestSendMailToAdmins:
    """send_mail_to_admins : envoi groupé aux admins avec antispam Redis."""

    def test_disabled_mail_returns_false(self, app):
        with app.app_context():
            app.config['MAIL_ENABLED'] = False
            assert send_mail_to_admins('subject', 'body') is False

    def test_no_admins_returns_false(self, app, db, user_factory):
        with app.app_context():
            app.config['MAIL_ENABLED'] = True
            assert send_mail_to_admins('subject', 'body') is False

    def test_sends_to_admins(self, app, db, user_factory):
        user_factory(username='admin1', email='admin1@test.com', is_admin=True)
        user_factory(username='admin2', email='admin2@test.com', is_admin=True)
        user_factory(username='regular', email='reg@test.com', is_admin=False)

        with app.app_context(), patch('app.utils.mails.send_mail') as mock_send:
            app.config['MAIL_ENABLED'] = True
            result = send_mail_to_admins('Test Subject', 'Body')
            assert result is True
            assert mock_send.call_count == 2
            dests = {c[0][0] for c in mock_send.call_args_list}
            assert dests == {'admin1@test.com', 'admin2@test.com'}

    def test_antispam_redis_blocks_duplicate(self, app):
        with app.app_context(), \
             patch('app.utils.mails._redis_client') as mock_redis:
            app.config['MAIL_ENABLED'] = True
            app.config['CELERY_BROKER_URL'] = 'redis://localhost'
            mock_redis.return_value.setnx.return_value = False
            result = send_mail_to_admins('S', 'B', error_key='task-error:mytask')
            assert result is False

    def test_antispam_redis_allows_first(self, app, db, user_factory):
        user_factory(username='admin', email='a@t.com', is_admin=True)
        with app.app_context(), \
             patch('app.utils.mails._redis_client') as mock_redis, \
             patch('app.utils.mails.send_mail') as mock_send:
            app.config['MAIL_ENABLED'] = True
            app.config['CELERY_BROKER_URL'] = 'redis://localhost'
            mock_redis.return_value.setnx.return_value = True
            result = send_mail_to_admins('S', 'B', error_key='task-error:mytask')
            assert result is True
            mock_redis.return_value.expire.assert_called_once_with('task-error:mytask', ERROR_MAIL_TTL)

    def test_skips_admin_without_email(self, app, db, user_factory):
        from app.models import User
        admin_no_mail = user_factory(username='nomail', is_admin=True)
        db.session.execute(db.text("UPDATE users SET email = '' WHERE username = 'nomail'"))
        db.session.commit()
        user_factory(username='withmail', email='ok@test.com', is_admin=True)
        with app.app_context(), patch('app.utils.mails.send_mail') as mock_send:
            app.config['MAIL_ENABLED'] = True
            result = send_mail_to_admins('S', 'B')
            assert result is True
            assert mock_send.call_count == 1
            assert mock_send.call_args[0][0] == 'ok@test.com'

    def test_send_failure_still_returns_true_if_one_sent(self, app, db, user_factory):
        user_factory(username='a1', email='a1@t.com', is_admin=True)
        user_factory(username='a2', email='a2@t.com', is_admin=True)
        with app.app_context(), \
             patch('app.utils.mails.send_mail', side_effect=[Exception('SMTP down'), None]):
            app.config['MAIL_ENABLED'] = True
            result = send_mail_to_admins('S', 'B')
            assert result is True