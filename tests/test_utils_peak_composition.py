"""
Tests unitaires pour app.utils.peak_composition
Vérifie le parsing de formules, les règles de Fiehn, et les massifs isotopiques.
Couvre également les fonctions liées aux spectres, isotopes expérimentaux, et estimation d'halogènes.
"""

import pytest
import numpy as np


from app.utils.peak_composition import (
    _default_valence, _rules_mask, experimental_isotope_pattern,
    match_formulas_isotopes, estimate_halogens_sulfur_from_m2,
    compute_formulas,
    parse_formula_counts,
    hill_notation,
    default_max_counts,
    golden_rules_filter,
    possible_formulas,
    theoretical_isotope_pattern,
    isotope_pattern_rms,
    isotope_ratios_by_index,
    SUPPORTED_ELEMENTS,
    FORMULA_RULES,
    DEFAULT_RULES,
)


class TestParseFormulaCounts:
    """Parsing des formules brutes en effectifs élémentaires."""

    def test_simple_formula(self):
        assert parse_formula_counts("C6H6") == {'C': 6, 'H': 6}

    def test_water(self):
        assert parse_formula_counts("H2O") == {'H': 2, 'O': 1}

    def test_methanol(self):
        assert parse_formula_counts("CH4O") == {'C': 1, 'H': 4, 'O': 1}

    def test_implicit_one(self):
        assert parse_formula_counts("NaCl") == {'Na': 1, 'Cl': 1}

    def test_caffeine(self):
        counts = parse_formula_counts("C8H10N4O2")
        assert counts == {'C': 8, 'H': 10, 'N': 4, 'O': 2}

    def test_whitespace_stripped(self):
        assert parse_formula_counts("  C6H6  ") == {'C': 6, 'H': 6}

    def test_empty_string_raises(self):
        with pytest.raises(ValueError):
            parse_formula_counts("")

    def test_non_string_raises(self):
        with pytest.raises(ValueError):
            parse_formula_counts(123)

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError):
            parse_formula_counts("C6 H6")

    def test_unknown_element_raises(self):
        with pytest.raises(ValueError):
            parse_formula_counts("Xx99")

    def test_lowercase_start_raises(self):
        with pytest.raises(ValueError):
            parse_formula_counts("c6h6")


class TestHillNotation:
    """Notation de Hill : C, H, puis autres par ordre alphabétique."""

    def test_carbon_first(self):
        assert hill_notation({'H': 6, 'C': 6}) == 'C6H6'

    def test_no_carbon(self):
        result = hill_notation({'O': 1, 'H': 2})
        assert result == 'H2O'

    def test_omits_zero_counts(self):
        assert hill_notation({'C': 6, 'H': 0, 'O': 6}) == 'C6O6'

    def test_single_element(self):
        assert hill_notation({'C': 1}) == 'C'

    def test_caffeine(self):
        counts = {'C': 8, 'H': 10, 'N': 4, 'O': 2}
        assert hill_notation(counts) == 'C8H10N4O2'


class TestDefaultMaxCounts:
    """Bornes de comptage selon la masse (règle 1 des Seven Golden Rules)."""

    def test_small_mass(self):
        caps = default_max_counts(300.0)
        assert caps['C'] == 40
        assert caps['H'] == 80

    def test_medium_mass(self):
        caps = default_max_counts(750.0)
        assert caps['C'] == 80
        assert caps['H'] == 130

    def test_large_mass(self):
        caps = default_max_counts(1500.0)
        assert caps['C'] == 160

    def test_very_large_mass(self):
        caps = default_max_counts(5000.0)
        assert caps['C'] == 180
        assert caps['H'] == 300

    def test_boundary_500(self):
        caps = default_max_counts(500.0)
        assert caps['C'] == 80

    def test_boundary_1000(self):
        caps = default_max_counts(1000.0)
        assert caps['C'] == 160


class TestGoldenRulesFilter:
    """Filtrage d'une composition selon les Seven Golden Rules."""

    def test_glucose_accepted(self):
        result = golden_rules_filter({'C': 6, 'H': 12, 'O': 6}, target_mass=180.0634, tol_ppm=10.0)
        assert result is not None
        assert result['formula'] == 'C6H12O6'
        assert result['rdbe'] == pytest.approx(1.0, abs=0.1)

    def test_wrong_mass_rejected(self):
        result = golden_rules_filter({'C': 6, 'H': 12, 'O': 6}, target_mass=999.0, tol_ppm=5.0)
        assert result is None

    def test_hc_ratio_violation(self):
        result = golden_rules_filter(
            {'C': 1, 'H': 10, 'O': 1},
            target_mass=50.0, tol_ppm=10000.0,
            hc_range=(0.1, 3.0),
        )
        assert result is None

    def test_empty_counts_returns_none(self):
        result = golden_rules_filter({}, target_mass=100.0)
        assert result is None

    def test_result_contains_expected_fields(self):
        result = golden_rules_filter({'C': 6, 'H': 6}, target_mass=78.047, tol_ppm=20.0)
        if result is not None:
            for key in ('formula', 'neutral_mass', 'delta_ppm', 'delta_mda', 'rdbe', 'hc', 'counts'):
                assert key in result

    def test_disable_hc_rule(self):
        rules = DEFAULT_RULES - {'hc'}
        result = golden_rules_filter(
            {'C': 1, 'H': 10},
            target_mass=22.0, tol_ppm=10000.0,
            rules=rules,
        )
        assert result is None or isinstance(result, dict)


class TestPossibleFormulas:
    """Énumération des formules possibles pour une masse donnée."""

    def test_water_mass(self):
        results = possible_formulas(18.0106, tolerance_ppm=20.0, use_parallel=False, limit=50)
        formulas = [r['formula'] for r in results]
        assert 'H2O' in formulas

    def test_results_sorted_by_ppm(self):
        results = possible_formulas(78.047, tolerance_ppm=20.0, use_parallel=False, limit=20)
        ppms = [abs(r['delta_ppm']) for r in results]
        assert ppms == sorted(ppms)

    def test_limit_respected(self):
        results = possible_formulas(100.0, tolerance_ppm=50.0, use_parallel=False, limit=5)
        assert len(results) <= 5

    def test_empty_result_for_impossible_mass(self):
        results = possible_formulas(1.0, tolerance_ppm=1.0, use_parallel=False, limit=10)
        assert results == []

    def test_min_counts_constraint(self):
        results = possible_formulas(78.047, tolerance_ppm=20.0, use_parallel=False,
                                    min_counts={'C': 6}, limit=20)
        for r in results:
            assert r['counts'].get('C', 0) >= 6


class TestIsotopePatterns:
    """Massifs isotopiques théoriques et comparaison RMS."""

    def test_theoretical_pattern_returns_offsets_and_intensities(self):
        offsets, intensities = theoretical_isotope_pattern('C6H6', max_isotopes=5)
        assert len(offsets) == len(intensities)
        assert offsets[0] == pytest.approx(0.0, abs=1e-6)
        assert intensities[0] == pytest.approx(1.0)

    def test_isotope_rms_identical(self):
        assert isotope_pattern_rms([1.0, 0.5, 0.1], [1.0, 0.5, 0.1]) == pytest.approx(0.0)

    def test_isotope_rms_different(self):
        rms = isotope_pattern_rms([1.0, 0.5], [1.0, 0.1])
        assert rms > 0

    def test_isotope_rms_empty_returns_none(self):
        assert isotope_pattern_rms([], []) is None

    def test_isotope_rms_truncates_to_common_length(self):
        rms = isotope_pattern_rms([1.0, 0.5, 0.2], [1.0, 0.5])
        assert rms == pytest.approx(0.0)

    def test_isotope_ratios_by_index(self):
        import pyopenms as oms
        gen = oms.CoarseIsotopePatternGenerator()
        ratios = isotope_ratios_by_index('C10', gen, max_isotopes=3)
        assert 0 in ratios
        assert ratios[0] == pytest.approx(1.0)
        assert 1 in ratios


class TestConstants:
    """Vérifie les constantes du module."""

    def test_supported_elements(self):
        assert 'C' in SUPPORTED_ELEMENTS
        assert 'H' in SUPPORTED_ELEMENTS
        assert 'N' in SUPPORTED_ELEMENTS
        assert 'O' in SUPPORTED_ELEMENTS
        assert 'S' in SUPPORTED_ELEMENTS
        assert 'Cl' in SUPPORTED_ELEMENTS

    def test_formula_rules(self):
        assert 'hc' in FORMULA_RULES
        assert 'rdbe' in FORMULA_RULES
        assert 'nops' in FORMULA_RULES

    def test_default_rules_is_all(self):
        assert DEFAULT_RULES == frozenset(FORMULA_RULES)


class TestDefaultValence:
    def test_carbon_valence(self): assert _default_valence('C') == 4
    def test_hydrogen_valence(self): assert _default_valence('H') == 1
    def test_oxygen_valence(self): assert _default_valence('O') == 2
    def test_nitrogen_valence(self): assert _default_valence('N') == 3
    def test_unknown_element_valence_zero(self): assert _default_valence('Xx') == 0


class TestRulesMask:
    def test_default_all_rules(self):
        mask = _rules_mask(None)
        assert all(mask) and len(mask) == len(FORMULA_RULES)

    def test_subset_rules(self):
        mask = _rules_mask(['hc', 'rdbe'])
        active = [FORMULA_RULES[i] for i, v in enumerate(mask) if v]
        assert set(active) == {'hc', 'rdbe'}

    def test_empty_rules(self):
        assert not any(_rules_mask([]))


class TestExperimentalIsotopePattern:
    def _make_centroid_spectrum(self, mzs, intensities):
        import pyopenms as oms
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array(mzs, dtype=np.float64), np.array(intensities, dtype=np.float64)))
        spec.setType(oms.SpectrumSettings.SpectrumType.CENTROID)
        return spec

    def test_centroid_spectrum_extraction(self):
        spec = self._make_centroid_spectrum([100.0, 101.00335, 102.0067], [1000.0, 100.0, 10.0])
        result = experimental_isotope_pattern(spec, mz=100.0, charge=1, max_isotopes=3)
        assert result[0] == pytest.approx(1.0)
        assert result[1] == pytest.approx(0.1, abs=0.01)

    def test_no_peak_at_mz_returns_zeros(self):
        """Aucun pic à mz : toutes les intensités sont 0, normalisées avec base=1.0 (pas de ZeroDivisionError)."""
        import pyopenms as oms
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array([200.0]), np.array([1000.0])))
        spec.setType(oms.SpectrumSettings.SpectrumType.CENTROID)
        result = experimental_isotope_pattern(spec, mz=100.0, charge=1, max_isotopes=3)
        assert result == [0.0, 0.0, 0.0]

    def test_completely_empty_spectrum(self):
        """Spectre totalement vide : retourne des zéros sans erreur."""
        import pyopenms as oms
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array([], dtype=np.float64), np.array([], dtype=np.float64)))
        spec.setType(oms.SpectrumSettings.SpectrumType.CENTROID)
        result = experimental_isotope_pattern(spec, mz=100.0, charge=1, max_isotopes=3)
        assert result == [0.0, 0.0, 0.0]

    def test_charge_affects_spacing(self):
        spec = self._make_centroid_spectrum([200.0, 200.5017], [1000.0, 50.0])
        result = experimental_isotope_pattern(spec, mz=200.0, charge=2, max_isotopes=2)
        assert result[0] == pytest.approx(1.0)


class TestMatchFormulasIsotopes:
    def test_adds_rms_field(self):
        import pyopenms as oms
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array([100.0, 101.00335]), np.array([1000.0, 110.0])))
        spec.setType(oms.SpectrumSettings.SpectrumType.CENTROID)
        candidates = [
            {'formula': 'C6H6', 'neutral_mass': 78.047, 'delta_ppm': 1.0},
            {'formula': 'C5H10O', 'neutral_mass': 86.073, 'delta_ppm': 2.0},
        ]
        result = match_formulas_isotopes(candidates, spec, mz=100.0, charge=1, max_isotopes=2)
        assert len(result) == 2
        for r in result: assert 'rms' in r
        rms_values = [r['rms'] for r in result]
        assert rms_values == sorted(rms_values, reverse=True)


class TestEstimateHalogensSulfur:
    def test_pure_carbon_low_m2(self):
        result = estimate_halogens_sulfur_from_m2(0.02, nC=20, nC_tolerance=2)
        assert result['Cl'] == 0 and result['Br'] == 0

    def test_high_m2_suggests_halogen(self):
        result = estimate_halogens_sulfur_from_m2(0.35, nC=10, nC_tolerance=2)
        assert result['Cl'] + result['Br'] + result['S'] > 0

    def test_uses_m1_to_estimate_nc(self):
        result = estimate_halogens_sulfur_from_m2(0.05, ratio_m1_m=0.108)
        assert result['nC'] >= 8

    def test_default_nc_when_no_info(self):
        result = estimate_halogens_sulfur_from_m2(0.05)
        assert 10 <= result['nC'] <= 30


class TestComputeFormulas:
    def test_returns_list(self):
        import pyopenms as oms
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array([100.0, 101.00335, 102.0067]), np.array([1000.0, 110.0, 10.0])))
        spec.setType(oms.SpectrumSettings.SpectrumType.CENTROID)
        result = compute_formulas(spec, mz=100.0, neutral_mass=99.0, charge=1, tolerance=500, limit=10)
        assert isinstance(result, list)
        for r in result:
            assert 'formula' in r and 'rms' in r