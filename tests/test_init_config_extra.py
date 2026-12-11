"""
Tests pour app/__init__.py (get_locale, SanitizingFormatter, headers) et app/config.py.
"""

import logging
import pytest
from unittest.mock import patch, MagicMock

from app import get_locale, SanitizingFormatter, SUPPORTED_LOCALES, DEFAULT_LOCALE


class TestGetLocale:
    """get_locale : priorité session > Accept-Language > défaut."""

    def test_no_request_context_returns_default(self):
        # Hors requête -> DEFAULT_LOCALE
        assert get_locale() == DEFAULT_LOCALE

    def test_session_lang_fr(self, app):
        with app.test_request_context('/', headers={'Accept-Language': 'en'}):
            with patch('app.session', {'lang': 'fr'}):
                assert get_locale() == 'fr'

    def test_session_lang_invalid_falls_to_header(self, app):
        with app.test_request_context('/', headers={'Accept-Language': 'fr'}):
            with patch('app.session', {'lang': 'xx'}):
                assert get_locale() == 'fr'

    def test_accept_language_en(self, app):
        with app.test_request_context('/', headers={'Accept-Language': 'en-US,en;q=0.9'}):
            with patch('app.session', {}):
                assert get_locale() == 'en'

    def test_accept_language_fr(self, app):
        with app.test_request_context('/', headers={'Accept-Language': 'fr-FR'}):
            with patch('app.session', {}):
                assert get_locale() == 'fr'

    def test_no_header_returns_default(self, app):
        with app.test_request_context('/'):
            with patch('app.session', {}):
                assert get_locale() in SUPPORTED_LOCALES


class TestSanitizingFormatter:
    """SanitizingFormatter : supprime les caractères de contrôle et échappe le HTML."""

    def test_removes_crlf(self):
        fmt = SanitizingFormatter('%(message)s')
        record = logging.LogRecord('t', logging.INFO, __file__, 1, "line1\r\nline2", None, None)
        result = fmt.format(record)
        assert '\r' not in result and '\n' not in result

    def test_escapes_html(self):
        fmt = SanitizingFormatter('%(message)s')
        record = logging.LogRecord('t', logging.INFO, __file__, 1, "<script>alert(1)</script>", None, None)
        result = fmt.format(record)
        assert '<script>' not in result

    def test_formats_args(self):
        fmt = SanitizingFormatter('%(message)s')
        record = logging.LogRecord('t', logging.INFO, __file__, 1, "user %s", ('bob\r\n',), None)
        result = fmt.format(record)
        assert '\r' not in result


class TestAppFactory:
    """create_app : branches de configuration."""

    def test_app_has_security_headers(self, app):
        client = app.test_client()
        response = client.get('/login')
        assert 'X-Content-Type-Options' in response.headers
        assert 'Content-Security-Policy' in response.headers

    def test_app_404_handler(self, app):
        client = app.test_client()
        response = client.get('/nonexistent-xyz-123')
        assert response.status_code == 404

    def test_csp_nonce_in_context(self, app):
        with app.test_request_context():
            from flask import g
            app.preprocess_request()
            assert hasattr(g, 'csp_nonce')


class TestConfigExtra:
    """app.config : attributs restants."""

    def test_config_attributes(self):
        from app.config import config
        for attr in ('SECRET_KEY', 'CELERY_BROKER_URL', 'SERVICES'):
            assert hasattr(config, attr), f"config manque {attr}"

    def test_services_ms_nmr(self):
        from app.config import config
        assert 'ms' in config.SERVICES
        assert 'nmr' in config.SERVICES
        assert 'solvents' in config.SERVICES['ms']
        assert 'solvents' in config.SERVICES['nmr']