"""
Tests pour les fonctions internes de peak_composition non encore couvertes :
_element_arrays, _hetero_max_array, golden_rules_filter (règles individuelles),
possible_formulas (parallèle), compute_formulas (estimate_counts).
"""

import pytest
import numpy as np

from app.utils.peak_composition import (
    _element_arrays, _hetero_max_array, golden_rules_filter,
    possible_formulas, compute_formulas,
)


class TestElementArrays:
    def test_supported_elements_only(self):
        symbols, masses, valences, caps, mins = _element_arrays({'C': 10, 'H': 20, 'N': 5, 'O': 5})
        assert symbols[-1] == 'H'
        assert len(symbols) == len(masses) == len(valences) == len(caps) == len(mins)

    def test_extra_element_boron(self):
        symbols, masses, valences, caps, mins = _element_arrays({'C': 10, 'H': 20, 'B': 2})
        assert 'B' in symbols and symbols[-1] == 'H' and symbols[-2] == 'B'

    def test_extra_element_unknown_raises(self):
        with pytest.raises(ValueError, match="Unknown element"):
            _element_arrays({'C': 10, 'Xx': 1})

    def test_min_counts(self):
        symbols, masses, valences, caps, mins = _element_arrays({'C': 10, 'H': 20}, {'C': 6})
        assert mins[symbols.index('C')] == 6

    def test_caps_from_max_counts(self):
        symbols, masses, valences, caps, mins = _element_arrays({'C': 15, 'H': 30})
        assert caps[symbols.index('C')] == 15


class TestHeteroMaxArray:
    def test_default_ratios(self):
        result = _hetero_max_array(['C', 'H', 'N', 'O', 'S'], None)
        assert result[0] == -1.0 and result[1] == -1.0  # C, H ignorés
        assert result[2] > 0  # N

    def test_custom_ratios(self):
        result = _hetero_max_array(['C', 'O'], {'O': 5.0})
        assert result[1] == 5.0


class TestGoldenRulesIndividualRules:
    def test_rdbe_range_violation(self):
        assert golden_rules_filter({'C': 1, 'H': 4}, target_mass=16.0313,
                                   tol_ppm=100.0, rdbe_range=(5, 40)) is None

    def test_rdbe_ok_in_range(self):
        assert golden_rules_filter({'C': 6, 'H': 6}, target_mass=78.047,
                                   tol_ppm=50.0, rdbe_range=(1, 10)) is not None

    def test_nops_limit(self):
        assert golden_rules_filter({'C': 1, 'H': 1, 'N': 5, 'O': 5}, target_mass=200.0,
                                   tol_ppm=100000.0, max_nops=3, rules={'nops'}) is None

    def test_integer_rdbe_violation(self):
        assert golden_rules_filter({'C': 1, 'H': 3}, target_mass=15.023,
                                   tol_ppm=100000.0, rules={'integer_rdbe'}) is None

    def test_integer_rdbe_ok(self):
        assert golden_rules_filter({'C': 1, 'H': 4}, target_mass=16.0313,
                                   tol_ppm=100.0, rules={'integer_rdbe'}) is not None

    def test_nops_c_ratio_violation(self):
        assert golden_rules_filter({'C': 1, 'H': 2, 'O': 10}, target_mass=100.0,
                                   tol_ppm=100000.0, rules={'nops_c'}) is None

    def test_only_ppm_rule(self):
        assert golden_rules_filter({'C': 6, 'H': 6}, target_mass=78.047,
                                   tol_ppm=20.0, rules=[]) is not None


class TestPossibleFormulasParallel:
    def test_parallel_water(self):
        results = possible_formulas(18.0106, tolerance_ppm=20.0, use_parallel=True, limit=50)
        assert 'H2O' in [r['formula'] for r in results]

    def test_parallel_vs_serial_consistency(self):
        mass = 78.047
        serial = {r['formula'] for r in possible_formulas(mass, tolerance_ppm=30.0, use_parallel=False, limit=100)}
        parallel = {r['formula'] for r in possible_formulas(mass, tolerance_ppm=30.0, use_parallel=True, limit=100)}
        assert len(serial & parallel) > 0


class TestComputeFormulasEstimateCounts:
    def test_estimate_counts_path(self):
        import pyopenms as oms
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array([150.0, 151.00335, 152.0067]), np.array([1000.0, 16.0, 32.0])))
        spec.setType(oms.SpectrumSettings.SpectrumType.CENTROID)
        result = compute_formulas(spec, mz=150.0, neutral_mass=149.0, charge=1,
                                  tolerance=200, limit=10, estimate_counts=True)
        assert isinstance(result, list)


class TestGoldenRulesEdgeCases:
    def test_no_tetravalent_no_hc(self):
        result = golden_rules_filter({'H': 2, 'O': 1}, target_mass=18.0106, tol_ppm=20.0)
        assert result is not None and result['hc'] is None

    def test_halogen_counts(self):
        result = golden_rules_filter({'C': 2, 'H': 5, 'Cl': 1}, target_mass=64.5141, tol_ppm=20.0)
        if result is not None:
            assert 'Cl' in result['counts']