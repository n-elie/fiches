"""
Tests unitaires pour app.utils.urls
Vérifie la protection contre les open redirects.
"""

import pytest
from unittest.mock import patch, MagicMock

from app.utils.urls import safe_redirect_back, safe_next_url


class TestSafeRedirectBack:
    """safe_redirect_back : redirige vers le Referer uniquement s'il est interne."""

    def _make_request(self, referrer='', host='localhost'):
        request = MagicMock()
        request.referrer = referrer
        request.host = host
        return request

    def test_same_host_referrer(self):
        with patch('app.utils.urls.request', self._make_request('http://localhost/page', 'localhost')):
            with patch('app.utils.urls.redirect') as mock_redirect:
                safe_redirect_back('main.index')
                mock_redirect.assert_called_once_with('http://localhost/page')

    def test_relative_path_referrer(self):
        with patch('app.utils.urls.request', self._make_request('/some/path', 'localhost')):
            with patch('app.utils.urls.redirect') as mock_redirect:
                safe_redirect_back('main.index')
                mock_redirect.assert_called_once_with('/some/path')

    def test_external_referrer_falls_back(self):
        with patch('app.utils.urls.request', self._make_request('http://evil.com/phish', 'localhost')):
            with patch('app.utils.urls.redirect') as mock_redirect, \
                 patch('app.utils.urls.url_for', return_value='/fallback'):
                safe_redirect_back('main.index')
                mock_redirect.assert_called_once_with('/fallback')

    def test_protocol_relative_referrer_falls_back(self):
        with patch('app.utils.urls.request', self._make_request('//evil.com', 'localhost')):
            with patch('app.utils.urls.redirect') as mock_redirect, \
                 patch('app.utils.urls.url_for', return_value='/fallback'):
                safe_redirect_back('main.index')
                mock_redirect.assert_called_once_with('/fallback')

    def test_empty_referrer_falls_back(self):
        with patch('app.utils.urls.request', self._make_request('', 'localhost')):
            with patch('app.utils.urls.redirect') as mock_redirect, \
                 patch('app.utils.urls.url_for', return_value='/fallback'):
                safe_redirect_back('main.index')
                mock_redirect.assert_called_once_with('/fallback')


class TestSafeNextUrl:
    """safe_next_url : redirige vers ?next= uniquement si c'est un chemin interne."""

    def _make_request(self, next_url=''):
        request = MagicMock()
        request.values = {'next': next_url} if next_url else {}
        return request

    def test_valid_internal_next(self):
        with patch('app.utils.urls.request', self._make_request('/dashboard')):
            with patch('app.utils.urls.redirect') as mock_redirect:
                safe_next_url('main.index')
                mock_redirect.assert_called_once_with('/dashboard')

    def test_external_next_falls_back(self):
        with patch('app.utils.urls.request', self._make_request('http://evil.com')):
            with patch('app.utils.urls.redirect') as mock_redirect, \
                 patch('app.utils.urls.url_for', return_value='/fallback'):
                safe_next_url('main.index')
                mock_redirect.assert_called_once_with('/fallback')

    def test_protocol_relative_next_falls_back(self):
        with patch('app.utils.urls.request', self._make_request('//evil.com')):
            with patch('app.utils.urls.redirect') as mock_redirect, \
                 patch('app.utils.urls.url_for', return_value='/fallback'):
                safe_next_url('main.index')
                mock_redirect.assert_called_once_with('/fallback')

    def test_backslash_next_falls_back(self):
        with patch('app.utils.urls.request', self._make_request('/\\evil.com')):
            with patch('app.utils.urls.redirect') as mock_redirect, \
                 patch('app.utils.urls.url_for', return_value='/fallback'):
                safe_next_url('main.index')
                mock_redirect.assert_called_once_with('/fallback')

    def test_empty_next_falls_back(self):
        with patch('app.utils.urls.request', self._make_request('')):
            with patch('app.utils.urls.redirect') as mock_redirect, \
                 patch('app.utils.urls.url_for', return_value='/fallback'):
                safe_next_url('main.index')
                mock_redirect.assert_called_once_with('/fallback')