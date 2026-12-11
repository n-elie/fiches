"""
Tests unitaires pour app.utils.peak_annotation
Vérifie l'annotation automatique des pics de spectre de masse.
"""

import pytest

from app.utils.peak_annotation import (
    theoretical_mz,
    ppm_error,
    annotate_with_theoretical_mass,
    annotate_with_mass_differences,
    annotate_peaks,
    DEFAULT_TOLERANCE_PPM,
)
from app.utils.adducts import find_adduct


class TestTheoreticalMz:
    """Calcul du m/z théorique d'un adduit."""

    def test_m_plus_h(self):
        adduct = find_adduct("+", "M+H")
        result = theoretical_mz(100.0, adduct)
        assert result == pytest.approx(101.007276, abs=1e-4)

    def test_m_minus_h(self):
        adduct = find_adduct("-", "M-H")
        result = theoretical_mz(100.0, adduct)
        assert result == pytest.approx(98.992724, abs=1e-4)

    def test_2m_plus_na(self):
        adduct = find_adduct("+", "2M+Na")
        result = theoretical_mz(300.0, adduct)
        expected = (2 * 300.0 + 22.989218) / 1
        assert result == pytest.approx(expected, abs=1e-4)


class TestPpmError:
    """Calcul de l'erreur en ppm."""

    def test_zero_error(self):
        assert ppm_error(100.0, 100.0) == pytest.approx(0.0)

    def test_known_error(self):
        err = ppm_error(100.0001, 100.0)
        assert err == pytest.approx(1.0, abs=0.01)

    def test_always_positive(self):
        assert ppm_error(99.0, 100.0) > 0
        assert ppm_error(101.0, 100.0) > 0


class TestAnnotateWithTheoreticalMass:
    """Annotation basée sur une masse théorique fournie."""

    def test_finds_matching_peak(self):
        mass = 100.0
        adduct_h = find_adduct("+", "M+H")
        mz_expected = theoretical_mz(mass, adduct_h)
        peaks = [mz_expected + 0.0001, 50.0, 200.0]
        result = annotate_with_theoretical_mass(peaks, "+", mass, tolerance_ppm=10.0)
        assert len(result) >= 1
        codes = {a["adduct"] for a in result}
        assert "M+H" in codes

    def test_no_peak_within_tolerance(self):
        peaks = [10.0, 20.0, 30.0]
        result = annotate_with_theoretical_mass(peaks, "+", 500.0, tolerance_ppm=1.0)
        assert result == []

    def test_empty_peaks(self):
        result = annotate_with_theoretical_mass([], "+", 100.0)
        assert result == []

    def test_negative_polarity(self):
        mass = 100.0
        adduct = find_adduct("-", "M-H")
        mz_expected = theoretical_mz(mass, adduct)
        peaks = [mz_expected]
        result = annotate_with_theoretical_mass(peaks, "-", mass, tolerance_ppm=10.0)
        assert len(result) == 1
        assert result[0]["adduct"] == "M-H"
        assert result[0]["polarity"] == "-"
        assert result[0]["charge"] == -1

    def test_annotation_fields(self):
        mass = 200.0
        adduct = find_adduct("+", "M+Na")
        mz_th = theoretical_mz(mass, adduct)
        result = annotate_with_theoretical_mass([mz_th], "+", mass, tolerance_ppm=10.0)
        ann = result[0]
        assert "polarity" in ann
        assert "charge" in ann
        assert "mz" in ann
        assert "adduct" in ann
        assert "neutral_mass" in ann
        assert ann["mz"] == pytest.approx(round(mz_th, 4), abs=1e-3)


class TestAnnotateWithMassDifferences:
    """Annotation par différences de masse entre pics (repli)."""

    def test_detects_na_minus_h_pair(self):
        adduct_h = find_adduct("+", "M+H")
        adduct_na = find_adduct("+", "M+Na")
        delta = adduct_na["mass"] - adduct_h["mass"]
        mz_h = 101.0
        mz_na = mz_h + delta
        peaks = [mz_h, mz_na]
        result = annotate_with_mass_differences(peaks, "+", tolerance_ppm=10.0)
        codes = {a["adduct"] for a in result}
        assert "M+H" in codes
        assert "M+Na" in codes

    def test_no_pair_returns_empty(self):
        peaks = [100.0, 100.5, 101.0]
        result = annotate_with_mass_differences(peaks, "+", tolerance_ppm=1.0)
        assert result == []

    def test_empty_peaks(self):
        assert annotate_with_mass_differences([], "+") == []

    def test_single_peak_returns_empty(self):
        assert annotate_with_mass_differences([100.0], "+") == []


class TestAnnotatePeaks:
    """Fonction principale : masse théorique puis repli sur différences."""

    def test_uses_theoretical_mass_when_available(self):
        mass = 150.0
        adduct = find_adduct("+", "M+H")
        mz_th = theoretical_mz(mass, adduct)
        peaks_by_pol = {"+": [mz_th], "-": []}
        result = annotate_peaks(peaks_by_pol, theoretical_mass=mass, tolerance_ppm=10.0)
        assert len(result) >= 1
        assert any(a["adduct"] == "M+H" for a in result)

    def test_fallback_to_mass_differences(self):
        adduct_h = find_adduct("+", "M+H")
        adduct_na = find_adduct("+", "M+Na")
        delta = adduct_na["mass"] - adduct_h["mass"]
        mz_h = 200.0
        peaks_by_pol = {"+": [mz_h, mz_h + delta], "-": []}
        result = annotate_peaks(peaks_by_pol, theoretical_mass=None, tolerance_ppm=10.0)
        assert len(result) == 2

    def test_both_polarities(self):
        mass = 100.0
        mz_pos = theoretical_mz(mass, find_adduct("+", "M+H"))
        mz_neg = theoretical_mz(mass, find_adduct("-", "M-H"))
        peaks_by_pol = {"+": [mz_pos], "-": [mz_neg]}
        result = annotate_peaks(peaks_by_pol, theoretical_mass=mass, tolerance_ppm=10.0)
        polarities = {a["polarity"] for a in result}
        assert "+" in polarities
        assert "-" in polarities

    def test_empty_input(self):
        result = annotate_peaks({"+": [], "-": []})
        assert result == []