"""
Tests unitaires pour app.utils.check_data
Vérifie la validation des références et des formules chimiques.
"""

import pytest

from app.utils.check_data import is_valid_reference, is_valid_formula


class TestIsValidReference:
    """Validation des références d'échantillons."""

    def test_simple_reference(self):
        assert is_valid_reference("REF001") is True

    def test_reference_with_dots(self):
        assert is_valid_reference("REF.001.A") is True

    def test_reference_with_dashes(self):
        assert is_valid_reference("REF-001-A") is True

    def test_reference_with_underscores(self):
        assert is_valid_reference("REF_001") is True

    def test_reference_with_spaces(self):
        assert is_valid_reference("REF 001 A") is True

    def test_empty_reference(self):
        assert is_valid_reference("") is False

    def test_none_reference(self):
        assert is_valid_reference(None) is False

    def test_reference_too_long(self):
        ref = "A" + "B" * 100
        assert is_valid_reference(ref) is False

    def test_reference_starts_with_special_char(self):
        assert is_valid_reference(".REF001") is False
        assert is_valid_reference("-REF001") is False
        assert is_valid_reference(" REF001") is False

    def test_reference_with_invalid_chars(self):
        assert is_valid_reference("REF@001") is False
        assert is_valid_reference("REF/001") is False
        assert is_valid_reference("REF;001") is False


class TestIsValidFormula:
    """Validation des formules chimiques."""

    def test_simple_formula(self):
        assert is_valid_formula("C6H6") is True

    def test_formula_without_parentheses(self):
        # pyopenms ne supporte pas les parenthèses dans EmpiricalFormula
        assert is_valid_formula("CaO2H2") is True

    def test_formula_parentheses_rejected(self):
        # pyopenms rejette les parenthèses
        assert is_valid_formula("Ca(OH)2") is False

    def test_water(self):
        assert is_valid_formula("H2O") is True

    def test_methanol(self):
        assert is_valid_formula("CH4O") is True

    def test_empty_formula(self):
        assert is_valid_formula("") is False

    def test_whitespace_only(self):
        assert is_valid_formula("   ") is False

    def test_none_formula(self):
        assert is_valid_formula(None) is False

    def test_non_string(self):
        assert is_valid_formula(123) is False

    def test_formula_with_html_injection(self):
        assert is_valid_formula("<script>alert(1)</script>") is False

    def test_formula_too_long(self):
        assert is_valid_formula("C" * 300) is False

    def test_valid_formula_with_charge(self):
        assert is_valid_formula("C6H5O-") is True
        assert is_valid_formula("C19H34N+") is True
        assert is_valid_formula("C19H32N+3") is True
        assert is_valid_formula("C6H6") is True
        assert is_valid_formula("C6H5O2-2") is True
        
    def test_not_a_formula(self):
        assert is_valid_formula("not a formula!!!") is False

    def test_simple_organic_formula(self):
        assert is_valid_formula("C6H5O") is True

    def test_salt_formula(self):
        assert is_valid_formula("NaCl") is True

    def test_invalid_formula(self):
        assert is_valid_formula("Xx99Yy88") is False