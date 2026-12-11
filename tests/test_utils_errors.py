"""
Tests unitaires pour app.utils.errors
Vérifie la sanitisation des logs (anti-injection CRLF).
"""

import pytest

from app.utils.errors import sanitize_log


class TestSanitizeLog:
    """Vérifie que les caractères de contrôle sont supprimés."""

    def test_plain_string_unchanged(self):
        assert sanitize_log("hello world") == "hello world"

    def test_crlf_removed(self):
        assert sanitize_log("line1\r\nline2") == "line1line2"

    def test_newline_removed(self):
        assert sanitize_log("line1\nline2") == "line1line2"

    def test_tab_removed(self):
        assert sanitize_log("col1\tcol2") == "col1col2"

    def test_null_byte_removed(self):
        assert sanitize_log("abc\x00def") == "abcdef"

    def test_bell_removed(self):
        assert sanitize_log("abc\x07def") == "abcdef"

    def test_del_char_removed(self):
        assert sanitize_log("abc\x7fdef") == "abcdef"

    def test_non_string_converted(self):
        assert sanitize_log(12345) == "12345"

    def test_none_converted(self):
        assert sanitize_log(None) == "None"

    def test_preserves_normal_text(self):
        text = "Erreur lors de la connexion LDAP: utilisateur inconnu"
        assert sanitize_log(text) == text