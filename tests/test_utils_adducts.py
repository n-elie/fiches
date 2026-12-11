"""
Tests unitaires pour app.utils.adducts
Vérifie les calculs de masse neutre, m/z et la recherche d'adduits.
"""

import pytest

from app.utils.adducts import ADDUCTS, neutral_mass, mz, find_adduct


class TestAdductsData:
    """Vérifie la cohérence des données d'adduits."""

    def test_positive_adducts_exist(self):
        assert len(ADDUCTS["+"]) > 0

    def test_negative_adducts_exist(self):
        assert len(ADDUCTS["-"]) > 0

    def test_all_adducts_have_required_fields(self):
        for polarity in ("+", "-"):
            for adduct in ADDUCTS[polarity]:
                assert "code" in adduct
                assert "label" in adduct
                assert "mass" in adduct
                assert "z" in adduct

    def test_positive_adducts_have_positive_z(self):
        for adduct in ADDUCTS["+"]:
            assert adduct["z"] > 0

    def test_negative_adducts_have_negative_z(self):
        for adduct in ADDUCTS["-"]:
            assert adduct["z"] < 0

    def test_m_h_adduct_mass(self):
        adduct = find_adduct("+", "M+H")
        assert adduct is not None
        assert adduct["mass"] == pytest.approx(1.007276, abs=1e-6)

    def test_m_minus_h_adduct_mass(self):
        adduct = find_adduct("-", "M-H")
        assert adduct is not None
        assert adduct["mass"] == pytest.approx(-1.007276, abs=1e-6)


class TestNeutralMass:
    """Tests du calcul de masse neutre M = (|z| * m/z - mass) / n."""

    def test_m_plus_h(self):
        adduct = find_adduct("+", "M+H")
        mz_val = 101.0
        result = neutral_mass(mz_val, adduct)
        assert result == pytest.approx(101.0 - 1.007276, abs=1e-4)

    def test_m_minus_h(self):
        adduct = find_adduct("-", "M-H")
        mz_val = 99.0
        result = neutral_mass(mz_val, adduct)
        assert result == pytest.approx(99.0 + 1.007276, abs=1e-4)

    def test_2m_plus_h(self):
        adduct = find_adduct("+", "2M+H")
        assert adduct.get("n") == 2
        mz_val = 201.0
        result = neutral_mass(mz_val, adduct)
        assert result == pytest.approx((201.0 - 1.007276) / 2, abs=1e-4)

    def test_round_trip_consistency(self):
        """neutral_mass(mz(M, adduct), adduct) == M."""
        adduct = find_adduct("+", "M+Na")
        m = 500.25
        mz_val = mz(m, adduct)
        recovered = neutral_mass(mz_val, adduct)
        assert recovered == pytest.approx(m, abs=1e-6)


class TestMz:
    """Tests du calcul m/z = (M * n + mass) / |z|."""

    def test_m_plus_h(self):
        adduct = find_adduct("+", "M+H")
        result = mz(100.0, adduct)
        assert result == pytest.approx(101.007276, abs=1e-4)

    def test_m_minus_h(self):
        adduct = find_adduct("-", "M-H")
        result = mz(100.0, adduct)
        assert result == pytest.approx(98.992724, abs=1e-4)

    def test_2m_plus_na(self):
        adduct = find_adduct("+", "2M+Na")
        m = 300.0
        result = mz(m, adduct)
        expected = (2 * m + 22.989218) / 1
        assert result == pytest.approx(expected, abs=1e-6)


class TestFindAdduct:
    """Tests de la recherche d'adduit par code."""

    def test_find_existing_positive(self):
        assert find_adduct("+", "M+H") is not None
        assert find_adduct("+", "M+Na") is not None

    def test_find_existing_negative(self):
        assert find_adduct("-", "M-H") is not None
        assert find_adduct("-", "M+Cl") is not None

    def test_find_nonexistent_returns_none(self):
        assert find_adduct("+", "INVALID") is None
        assert find_adduct("-", "M+H") is None  # M+H n'est pas en polarité négative

    def test_find_invalid_polarity_returns_none(self):
        assert find_adduct("x", "M+H") is None