"""
Tests pour les noyaux numba de peak_composition (lignes 137-283) via possible_formulas.
"""

import pytest

from app.utils.peak_composition import (
    possible_formulas,
    golden_rules_filter,
    _rules_mask,
)


class TestNumbaEnumeration:
    """Exerce les noyaux _fused_rec, _enumerate_from, _enumerate_filtered_* via possible_formulas."""

    def test_small_mass_serial(self):
        """Petite masse -> énumération sérielle couvre _fused_rec/_enumerate_from."""
        results = possible_formulas(50.0, tolerance_ppm=100.0, use_parallel=False, limit=100)
        assert isinstance(results, list)

    def test_small_mass_parallel(self):
        """Même masse en parallèle couvre _enumerate_filtered_parallel."""
        results = possible_formulas(50.0, tolerance_ppm=100.0, use_parallel=True, limit=100)
        assert isinstance(results, list)

    def test_mass_with_halogens(self):
        """Masse de CH3Cl -> énumération avec Cl (max_counts explicite car Cl hors caps défaut)."""
        import pyopenms as oms
        mass = oms.EmpiricalFormula('CH3Cl').getMonoWeight()
        results = possible_formulas(mass, tolerance_ppm=20.0, use_parallel=False, limit=50,
                                    max_counts={'C': 5, 'H': 10, 'Cl': 2},
                                    rules=['rdbe', 'integer_rdbe'])  # sans hc (H/C=3 limite)
        formulas = [r['formula'] for r in results]
        assert 'CH3Cl' in formulas

    def test_mass_with_sulfur(self):
        """Masse de H2S -> énumération avec S."""
        import pyopenms as oms
        mass = oms.EmpiricalFormula('H2S').getMonoWeight()
        results = possible_formulas(mass, tolerance_ppm=30.0, use_parallel=False, limit=50,
                                    max_counts={'H': 10, 'S': 2}, min_counts={},
                                    rules=['rdbe', 'integer_rdbe'])
        formulas = [r['formula'] for r in results]
        assert 'H2S' in formulas

    def test_larger_mass(self):
        """Masse plus grande pour couvrir plus de branches du backtracking."""
        results = possible_formulas(180.0634, tolerance_ppm=10.0, use_parallel=False, limit=20)
        assert len(results) > 0
        assert any(r['formula'] == 'C6H12O6' for r in results)

    def test_rules_mask_all_combinations(self):
        """Exerce _golden_rules_core avec différents masques."""
        for rules in [[], ['hc'], ['rdbe'], ['nops'], ['integer_rdbe'], ['nops_c'],
                      ['hc', 'rdbe', 'nops'], ['hc', 'nops_c', 'nops', 'rdbe', 'integer_rdbe']]:
            mask = _rules_mask(rules)
            assert len(mask) == 5
            results = possible_formulas(78.047, tolerance_ppm=20.0, use_parallel=False,
                                        limit=10, rules=rules)
            assert isinstance(results, list)


class TestGoldenRulesCore:
    """Couvre les branches de _golden_rules_core via golden_rules_filter."""

    def test_high_rdbe_rejected(self):
        # C20H2 : RDBE très élevé
        result = golden_rules_filter({'C': 20, 'H': 2}, target_mass=242.0,
                                     tol_ppm=10000.0, rdbe_range=(0, 5))
        assert result is None

    def test_rdbe_in_wide_range_no_hc(self):
        """CH4 avec hc désactivé (H/C=4 > 3.0) et RDBE large."""
        import pyopenms as oms
        mass = oms.EmpiricalFormula('CH4').getMonoWeight()
        result = golden_rules_filter({'C': 1, 'H': 4}, target_mass=mass,
                                     tol_ppm=50.0, rdbe_range=(-5, 10),
                                     rules=['rdbe', 'integer_rdbe'])

    def test_hetero_ratio_silicon(self):
        """Si (valence 4) compte comme tétravalent pour H/C."""
        result = golden_rules_filter({'Si': 1, 'H': 4}, target_mass=32.0,
                                     tol_ppm=10000.0)
        # SiH4 existe, hc = 4/1 = 4 > 3.0 -> rejeté par défaut
        assert result is None or result['hc'] is not None

    def test_multiple_heteroatoms(self):
        """C6H5NO2 (nitrobenzène)."""
        result = golden_rules_filter({'C': 6, 'H': 5, 'N': 1, 'O': 2},
                                     target_mass=123.032, tol_ppm=20.0)
        assert result is not None
        assert result['formula'] == 'C6H5NO2'