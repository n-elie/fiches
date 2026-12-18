"""
Tests pour app.utils.peak_annotation : l'annotation automatique doit retrouver
l'adduit [M]+ pour une molécule déjà chargée (ex. ammonium quaternaire C19H34N+).
"""
import pytest
from pyopenms.Constants import ELECTRON_MASS_U

from app.utils.peak_annotation import annotate_with_theoretical_mass, annotate_peaks
from app.utils.adducts import find_adduct


class TestChargedMoleculeAnnotation:
    def test_M_plus_found_for_quaternary_ammonium(self):
        # C19H34N+ : m/z de [M]+ = masse neutre - m_e
        M_neutral = 276.2691250894
        mz_ion = M_neutral - ELECTRON_MASS_U   # 276.268577
        anns = annotate_with_theoretical_mass([mz_ion], '+', M_neutral, tolerance_ppm=10.0)
        codes = [a['adduct'] for a in anns]
        assert 'M' in codes
        ann_M = next(a for a in anns if a['adduct'] == 'M')
        assert ann_M['mz'] == pytest.approx(mz_ion, abs=1e-4)
        assert ann_M['neutral_mass'] == pytest.approx(M_neutral, abs=1e-3)

    def test_annotate_peaks_charged_molecule(self):
        M_neutral = 276.2691250894
        mz_ion = M_neutral - ELECTRON_MASS_U
        anns = annotate_peaks({'+': [mz_ion]}, theoretical_mass=M_neutral)
        assert any(a['adduct'] == 'M' for a in anns)

    def test_neutral_molecule_still_uses_M_plus_H(self):
        # C6H6 (benzène) : [M+H]+ attendu, pas [M]+
        anns = annotate_with_theoretical_mass([79.0542], '+', 78.0470, tolerance_ppm=10.0)
        codes = [a['adduct'] for a in anns]
        assert 'M+H' in codes