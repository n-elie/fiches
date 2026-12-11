"""
Tests complémentaires pour app.utils.errors : log_error et report_error.
"""

import pytest
from unittest.mock import patch

from app.utils.errors import log_error, report_error


class TestLogError:
    """log_error : journalise l'exception avec contexte (dans un vrai except)."""

    def test_log_error_with_context(self):
        with patch('app.utils.errors.logger') as mock_logger:
            try:
                raise ValueError("test")
            except ValueError as e:
                log_error(e, "mon contexte")
            mock_logger.exception.assert_called_once()
            args = mock_logger.exception.call_args[0]
            assert args[1] == "mon contexte"  # 2e arg = context

    def test_log_error_without_context(self):
        with patch('app.utils.errors.logger') as mock_logger:
            try:
                raise RuntimeError("boom")
            except RuntimeError as e:
                log_error(e)
            args = mock_logger.exception.call_args[0]
            assert args[1] == "contexte inconnu"

    def test_log_error_empty_context(self):
        with patch('app.utils.errors.logger') as mock_logger:
            try:
                raise Exception("x")
            except Exception as e:
                log_error(e, "")
            args = mock_logger.exception.call_args[0]
            assert args[1] == "contexte inconnu"


class TestReportError:
    """report_error : log + flash (détail uniquement en debug)."""

    def test_report_error_debug_shows_detail(self, app):
        with app.test_request_context():
            app.debug = True
            with patch('app.utils.errors.flash') as mock_flash:
                report_error(ValueError("detail secret"), "Erreur")
                mock_flash.assert_called_once()
                msg = mock_flash.call_args[0][0]
                assert "Erreur" in msg
                assert "detail secret" in msg

    def test_report_error_production_hides_detail(self, app):
        with app.test_request_context():
            app.debug = False
            with patch('app.utils.errors.flash') as mock_flash:
                report_error(ValueError("detail secret"), "Erreur générique")
                mock_flash.assert_called_once_with("Erreur générique", 'error')