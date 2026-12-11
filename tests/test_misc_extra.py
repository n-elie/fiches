"""
Tests divers pour compléter la couverture :
auth_routes (lignes 26, 48), notify_analysed (45, 57-59), compute_formulas (54-56, 93-96),
mails (15, 51-52), peak_annotation (78), config (lignes restantes).
"""

import pytest
from unittest.mock import patch, MagicMock


# ─── auth_routes ─────────────────────────────────────────────

class TestAuthRoutesExtra:
    """Couverture des lignes restantes de auth_routes."""

    def test_login_get_renders_form(self, client):
        response = client.get('/login')
        assert response.status_code == 200

    def test_login_already_authenticated_redirects(self, client, db, user_factory):
        user = user_factory(username='already', password='pass123')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        response = client.get('/login', follow_redirects=False)
        assert response.status_code == 302

    def test_login_post_missing_fields(self, client):
        response = client.post('/login', data={'username': '', 'password': ''},
                               follow_redirects=False)
        assert response.status_code == 302

    def test_logout(self, client, db, user_factory):
        user = user_factory(username='logoutuser', password='pass123')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        response = client.get('/logout', follow_redirects=False)
        assert response.status_code == 302


# ─── notify_analysed ─────────────────────────────────────────

class TestNotifyAnalysedExtra:
    """Lignes 45, 57-59 : erreur d'envoi mail."""

    def test_send_mail_failure_counted_as_error(self, app, db, user_factory, sample_factory):
        """Si l'unique send_mail (dans le try) échoue, l'erreur est comptée :
        sent=0, errors=1, et last_analysis_notification n'est pas mis à jour."""
        from app.tasks.notify_analysed import notify_analysed_samples
        user = user_factory(username='mailfail', email='mf@t.com')
        sample = sample_factory(user=user, analysis_type='ms', reference='ERR-1')
        sample.set_status('analysed')
        db.session.commit()
        assert user.last_analysis_notification is None

        with app.app_context():
            app.config['MAIL_ENABLED'] = True
            app.config['BABEL_SUPPORTED_LOCALES'] = ['en', 'fr']
            app.config['BABEL_DEFAULT_LOCALE'] = 'en'
            app.config['BASE_URL'] = 'http://localhost'
            with patch('app.tasks.notify_analysed.send_mail', side_effect=Exception("SMTP down")), \
                 patch('app.tasks.notify_analysed.render_template', return_value='body'):
                result = notify_analysed_samples()
                assert result == {'sent': 0, 'errors': 1}
                db.session.expire_all()
                assert user.last_analysis_notification is None  # pas marqué comme notifié
                
    def test_send_mail_success_updates_notification(self, app, db, user_factory, sample_factory):
        """Si send_mail réussit : sent=1 et last_analysis_notification est renseigné."""
        from app.tasks.notify_analysed import notify_analysed_samples
        user = user_factory(username='mailok', email='mo@t.com')
        sample = sample_factory(user=user, analysis_type='ms', reference='OK-1')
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
                assert result['errors'] == 0
                mock_send.assert_called_once()  # un seul appel maintenant
                db.session.expire_all()
                assert user.last_analysis_notification is not None


# ─── compute_formulas task ───────────────────────────────────

class TestComputeFormulasTaskExtra:
    """Lignes 54-56 (mzML illisible), 93-96 (exception générale)."""

    def test_mzml_read_error(self, app, db, user_factory, sample_factory, tmp_path):
        from app.tasks.compute_formulas import compute_spectrum_formulas
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            spectra = tmp_path / 'ms' / 'spectra'
            spectra.mkdir(parents=True)
            (spectra / '1.mzML').write_text('bad content')
            user = user_factory()
            sample = sample_factory(user=user, analysis_type='ms')
            with patch('app.tasks.compute_formulas.load_mzml_spectra', side_effect=Exception("parse error")):
                result = compute_spectrum_formulas.run(sample.id)
                assert result['ok'] is False
                assert 'could not be read' in result['error'].lower()

    def test_general_exception_rollback(self, app, db, user_factory, sample_factory, tmp_path):
        from app.tasks.compute_formulas import compute_spectrum_formulas
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            spectra = tmp_path / 'ms' / 'spectra'
            spectra.mkdir(parents=True)
            (spectra / '1.mzML').write_text('<mzML/>')
            user = user_factory()
            sample = sample_factory(user=user, analysis_type='ms')
            with patch('app.tasks.compute_formulas.load_mzml_spectra', side_effect=RuntimeError("crash")), \
                 patch('app.tasks.compute_formulas.db.session.commit', side_effect=Exception("db error")):
                result = compute_spectrum_formulas.run(sample.id)
                assert result['ok'] is False


# ─── mails ───────────────────────────────────────────────────

class TestMailsExtra:
    """Lignes 15 (_redis_client), 51-52 (Redis indisponible)."""

    def test_redis_client_created(self, app):
        from app.utils.mails import _redis_client
        with app.app_context():
            app.config['CELERY_BROKER_URL'] = 'redis://localhost:6379/0'
            with patch('app.utils.mails.redis.Redis.from_url') as mock_from_url:
                _redis_client()
                mock_from_url.assert_called_once_with('redis://localhost:6379/0', decode_responses=True)

    def test_redis_error_sends_mail_anyway(self, app, db, user_factory):
        """Si Redis est down, le mail est quand même envoyé (ligne 51-52)."""
        import redis as redis_lib
        from app.utils.mails import send_mail_to_admins
        user_factory(username='adm', email='adm@t.com', is_admin=True)
        with app.app_context():
            app.config['MAIL_ENABLED'] = True
            app.config['CELERY_BROKER_URL'] = 'redis://localhost'
            with patch('app.utils.mails._redis_client') as mock_rc, \
                 patch('app.utils.mails.send_mail') as mock_send:
                mock_rc.return_value.setnx.side_effect = redis_lib.RedisError("down")
                result = send_mail_to_admins('S', 'B', error_key='k')
                assert result is True
                mock_send.assert_called_once()


# ─── peak_annotation ligne 78 ────────────────────────────────

class TestPeakAnnotationExtra:
    def test_annotate_with_theoretical_mass_tight_tolerance(self):
        """Ligne 78 : aucun pic dans la tolérance -> liste vide."""
        from app.utils.peak_annotation import annotate_with_theoretical_mass
        result = annotate_with_theoretical_mass([100.0, 200.0], "+", 500.0, tolerance_ppm=0.001)
        assert result == []


# ─── config lignes restantes ─────────────────────────────────

class TestConfigExtra:
    def test_config_has_celery_broker_url(self):
        from app.config import config
        assert hasattr(config, 'CELERY_BROKER_URL')

    def test_config_has_mail_settings(self):
        from app.config import config
        assert hasattr(config, 'MAIL_ENABLED') or hasattr(config, 'MAIL_HOST')