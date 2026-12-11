"""
Tests unitaires pour app.utils.i18n
Vérifie la résolution des libellés localisés cfg_text().
"""

import pytest
from unittest.mock import patch

from app.utils.i18n import cfg_text


class TestCfgTextWithDict:
    """cfg_text avec une table par langue {lang: texte}."""

    def test_returns_current_locale(self):
        value = {'en': 'Hello', 'fr': 'Bonjour'}
        with patch('app.utils.i18n.get_locale', return_value='fr'):
            assert cfg_text(value) == 'Bonjour'

    def test_returns_english(self):
        value = {'en': 'Hello', 'fr': 'Bonjour'}
        with patch('app.utils.i18n.get_locale', return_value='en'):
            assert cfg_text(value) == 'Hello'

    def test_fallback_to_default(self):
        value = {'default': 'Fallback', 'fr': 'Bonjour'}
        with patch('app.utils.i18n.get_locale', return_value='en'):
            assert cfg_text(value) == 'Fallback'

    def test_fallback_to_first_value(self):
        value = {'de': 'Hallo', 'fr': 'Bonjour'}
        with patch('app.utils.i18n.get_locale', return_value='en'):
            assert cfg_text(value) == 'Hallo'

    def test_single_language(self):
        value = {'fr': 'Bonjour'}
        with patch('app.utils.i18n.get_locale', return_value='en'):
            assert cfg_text(value) == 'Bonjour'

    def test_empty_dict_returns_empty_string(self):
        with patch('app.utils.i18n.get_locale', return_value='en'):
            assert cfg_text({}) == ''


class TestCfgTextWithString:
    """cfg_text avec une simple chaîne (passée par gettext)."""

    def test_plain_string(self):
        with patch('app.utils.i18n._', side_effect=lambda s: s):
            assert cfg_text('Methanol') == 'Methanol'

    def test_translated_string(self):
        with patch('app.utils.i18n._', return_value='Méthanol'):
            assert cfg_text('Methanol') == 'Méthanol'

    def test_none_returns_none_via_gettext(self):
        with patch('app.utils.i18n._', side_effect=lambda s: s):
            assert cfg_text(None) is None