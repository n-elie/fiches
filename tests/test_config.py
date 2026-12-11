"""
Tests pour app.config.Config
Vérifie le chargement et la validation de la configuration TOML.
"""

import pytest
import os
import tempfile
from unittest.mock import patch, MagicMock

from app.config import Config, DEFAULT_MS_SOLVENTS, DEFAULT_NMR_SOLVENTS, DEFAULT_NMR_STABILITIES


class TestDefaultConstants:
    def test_default_ms_solvents(self):
        assert 'MeOH' in DEFAULT_MS_SOLVENTS
        assert 'H2O' in DEFAULT_MS_SOLVENTS

    def test_default_nmr_solvents(self):
        assert 'CDCl3' in DEFAULT_NMR_SOLVENTS
        assert 'D2O' in DEFAULT_NMR_SOLVENTS

    def test_default_nmr_stabilities(self):
        assert 0 in DEFAULT_NMR_STABILITIES
        assert 1 in DEFAULT_NMR_STABILITIES


class TestConfigLoading:
    def test_config_loads_successfully(self):
        cfg = Config()
        assert cfg is not None

    def test_secret_key_present(self):
        cfg = Config()
        assert cfg.SECRET_KEY is not None

    def test_services_config(self):
        cfg = Config()
        services = cfg.SERVICES if hasattr(cfg, 'SERVICES') else {}
        assert 'ms' in services
        assert 'nmr' in services


class TestConfigValidation:
    def test_missing_config_file_raises(self, tmp_path):
        with patch('app.config.Path') as mock_path:
            mock_instance = MagicMock()
            mock_instance.parent.parent = tmp_path
            mock_instance.__truediv__ = lambda self, x: tmp_path / x
            mock_path.return_value = mock_instance
            with pytest.raises((FileNotFoundError, RuntimeError)):
                Config()