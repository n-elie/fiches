"""
Tests pour app.utils.adducts : adduits usuels, dont l'adduit [M]± pour les
molécules déjà chargées (ammonium quaternaire, etc.).
"""
import pytest
from pyopenms.Constants import ELECTRON_MASS_U

from app.utils.adducts import ADDUCTS, neutral_mass, mz, find_adduct


class TestAdductM:
    def test_M_plus_present(self):
        a = find_adduct('+', 'M')
        assert a is not None
        assert a['z'] == 1
        assert a['mass'] == pytest.approx(-ELECTRON_MASS_U)

    def test_M_minus_present(self):
        a = find_adduct('-', 'M')
        assert a is not None
        assert a['z'] == -1
        assert a['mass'] == pytest.approx(ELECTRON_MASS_U)

    def test_mz_of_M_plus_is_neutral_minus_electron(self):
        # C19H34N neutre = 276.269125 ; [M]+ = 276.268577
        M = 276.2691250894
        a = find_adduct('+', 'M')
        assert mz(M, a) == pytest.approx(M - ELECTRON_MASS_U, abs=1e-9)

    def test_neutral_mass_roundtrip_zero_ppm(self):
        M = 276.2691250894
        a = find_adduct('+', 'M')
        mz_ion = 276.268576509491
        assert neutral_mass(mz_ion, a) == pytest.approx(M, abs=1e-9)
        assert mz(neutral_mass(mz_ion, a), a) == pytest.approx(mz_ion, abs=1e-9)

    def test_neutral_mass_M_minus(self):
        M = 500.0
        a = find_adduct('-', 'M')
        mz_ion = M + ELECTRON_MASS_U
        assert neutral_mass(mz_ion, a) == pytest.approx(M, abs=1e-9)


class TestExistingAdducts:
    def test_M_plus_H_unchanged(self):
        a = find_adduct('+', 'M+H')
        assert a['mass'] == pytest.approx(1.007276)
        assert a['z'] == 1

    def test_M_minus_H_unchanged(self):
        a = find_adduct('-', 'M-H')
        assert a['mass'] == pytest.approx(-1.007276)
        assert a['z'] == -1

    def test_all_adducts_have_required_keys(self):
        for pol, lst in ADDUCTS.items():
            for a in lst:
                assert {'code', 'label', 'mass', 'z'} <= set(a.keys())