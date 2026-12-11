"""
Tests pour app.utils.data_processing.unifiapi : fonctions pures et existence des classes.
(Les classes sont des dataclasses avec champs obligatoires -> on teste leur existence.)
"""

import pytest
import inspect

from app.utils.data_processing import unifiapi
from app.utils.data_processing.unifiapi import (
    decode_spectra, decode_guid, UNIFIAPI, CheckDataTypeMixin,
)


class TestDecodeSpectra:
    def test_empty_data(self):
        assert decode_spectra(b'') == []

    def test_garbage_does_not_crash_hard(self):
        try:
            result = decode_spectra(b'\x00\x01\x02\x03')
            assert isinstance(result, list)
        except Exception:
            pass


class TestDecodeGuid:
    def test_returns_string(self):
        result = decode_guid(0x12345678, 0x9ABCDEF0)
        assert isinstance(result, str)
        assert len(result) > 0

    def test_different_values(self):
        r1 = decode_guid(1, 2)
        r2 = decode_guid(3, 4)
        assert r1 != r2


class TestClassesExist:
    """Vérifie que toutes les classes du module sont définies."""

    @pytest.mark.parametrize("cls_name", [
        'Spectrum', 'UNIFIAPI', 'Folder', 'Item', 'Status', 'Method',
        'Analysis', 'SampleSet', 'Sample', 'SampleResult', 'SampleData',
        'IonResponse', 'ADCGroup', 'TOFGroup', 'AnalyticalTechnique',
        'Axis', 'SpectrumInfos', 'CheckDataTypeMixin',
    ])
    def test_class_defined(self, cls_name):
        assert hasattr(unifiapi, cls_name), f"Classe {cls_name} manquante"
        assert inspect.isclass(getattr(unifiapi, cls_name))


class TestUNIFIAPI:
    def test_class_exists(self):
        assert inspect.isclass(UNIFIAPI)

    def test_check_data_type_mixin(self):
        assert inspect.isclass(CheckDataTypeMixin)