"""
Tests unitaires pour app.utils.mol
Vérifie la mise en forme HTML des formules et le texte de charge.
Couvre également formula_to_mass, SMILES, et le cache d'images de structures.
"""

import pytest

from app.utils.mol import (
    text_charge, html_formula,
    formula_to_mass, mol_from_smiles, mol_to_smiles, mol_to_formula,
    structure_image_path, structure_image_file, read_mol, _split_charge
)

class TestSplitCharge:
    def test_no_charge(self):
        assert _split_charge("C6H6") == ("C6H6", 0)

    def test_plus_alone(self):
        assert _split_charge("C19H34N+") == ("C19H34N", 1)

    def test_minus_alone(self):
        assert _split_charge("C6H5O-") == ("C6H5O", -1)

    def test_sign_then_digits(self):
        assert _split_charge("C19H32N+3") == ("C19H32N", 3)

    def test_element_index_not_confused_with_charge(self):
        assert _split_charge("C6H5O2-2") == ("C6H5O2", -2)
        assert _split_charge("C6H5O2-") == ("C6H5O2", -1)

class TestTextCharge:
    """Formatage textuel de la charge."""

    def test_zero_charge(self):
        assert text_charge(0) == ""

    def test_positive_one(self):
        assert text_charge(1) == "+"

    def test_negative_one(self):
        assert text_charge(-1) == "-"

    def test_positive_two(self):
        assert text_charge(2) == "2+"

    def test_negative_three(self):
        assert text_charge(-3) == "3-"


class TestHtmlFormula:
    """Mise en forme HTML des formules chimiques."""

    def test_none_formula(self):
        assert html_formula(None) == '-'

    def test_simple_formula(self):
        result = html_formula("H2O")
        assert "<sub>2</sub>" in result
        assert "H" in result
        assert "O" in result

    def test_carbon_hydrogen(self):
        result = html_formula("C6H6")
        assert "C<sub>6</sub>" in result
        assert "H<sub>6</sub>" in result

    def test_formula_with_charge_suffix(self):
        # 'C6H5O-' est accepté : charge -1 affichée en exposant
        result = html_formula("C6H5O-")
        assert "C<sub>6</sub>" in result
        assert "<sup>-</sup>" in result

    def test_html_escaping(self):
        result = html_formula("C6H6")
        assert "<script>" not in result
        
    def test_isotope_deuterium_no_exception(self):
        # '[2H]' ne doit pas lever de RuntimeError
        result = html_formula("C12H12[2H]NO2")
        assert "C<sub>1</sub><sub>2</sub>" in result
        assert "H" in result

    def test_isotope_tritium_and_carbon13(self):
        result = html_formula("[3H][13C]H3")
        assert "C" in result and "H" in result

    def test_multiple_heavy_isotopes(self):
        result = html_formula("C2[2H]4[13C][3H]")
        assert "<sub>2</sub>" in result and "<sub>4</sub>" in result


class TestFormulaToMass:
    """Calcul de masse exacte via pyopenms."""

    def test_water(self):
        assert formula_to_mass("H2O") == pytest.approx(18.0106, abs=1e-3)

    def test_methane(self):
        assert formula_to_mass("CH4") == pytest.approx(16.0313, abs=1e-3)

    def test_benzene(self):
        assert formula_to_mass("C6H6") == pytest.approx(78.0470, abs=1e-3)

    def test_caffeine(self):
        assert formula_to_mass("C8H10N4O2") == pytest.approx(194.0804, abs=1e-3)
        
    def test_deuterium_formula(self):
        # C12H12[2H]NO2 : un H remplacé par 2H
        assert formula_to_mass("C12H12[2H]NO2") == pytest.approx(204.1009, abs=1e-3)

    def test_deuterium_vs_hydrogen_mass_delta(self):
        delta = formula_to_mass("[2H]") - formula_to_mass("H")
        assert delta == pytest.approx(2.014102 - 1.007825, abs=1e-5)

    def test_tritium_formula(self):
        # [3H]2O = 2 x 3.016049 + 15.994915
        assert formula_to_mass("[3H]2O") == pytest.approx(2 * 3.016049 + 15.994915, abs=1e-3)

    def test_carbon13_formula(self):
        # [13C]H4 = 13.003355 + 4 x 1.007825
        assert formula_to_mass("[13C]H4") == pytest.approx(13.003355 + 4 * 1.007825, abs=1e-3)

    def test_multiple_heavy_isotopes(self):
        # C2[2H]4[13C][3H]
        expected = 2 * 12.0 + 4 * 2.014102 + 13.003355 + 3.016049
        assert formula_to_mass("C2[2H]4[13C][3H]") == pytest.approx(expected, abs=1e-3)

    def test_isotope_equivalent_openms_notation(self):
        # la notation OpenMS '(2)H' doit donner la même masse que '[2H]'
        assert formula_to_mass("C6[2H]6") == pytest.approx(formula_to_mass("C6(2)H6"), abs=1e-6)

    def test_charged_formula_mass_corrected(self):
        # [C19H34N]+ : masse neutre 276.269125 - masse électron
        assert formula_to_mass("C19H34N+") == pytest.approx(276.268577, abs=1e-5)

    def test_negative_charge_mass(self):
        # [M]- : masse neutre + masse électron
        assert formula_to_mass("C6H5O-") == pytest.approx(93.034040 + 0.000549, abs=1e-5)

    def test_html_formula_with_charge(self):
        result = html_formula("C19H34N+")
        assert "C<sub>1</sub><sub>9</sub>" in result
        assert "<sup>+</sup>" in result

    def test_html_formula_with_negative_charge(self):
        result = html_formula("C6H5O-")
        assert "<sup>-</sup>" in result

    def test_multiple_charge_plus3_suffix(self):
        # C19H32N neutre = 274.253475 ; ion +3 = neutre - 3 x masse électron
        assert formula_to_mass("C19H32N+3") == pytest.approx(274.253475 - 3 * 0.000549, abs=1e-5)

    def test_charge_multiple_written_after_sign(self):
        # 'N+3' = charge +3
        assert formula_to_mass("C19H32N+3") == pytest.approx(274.253475 - 3 * 0.000549, abs=1e-5)

    def test_digit_before_sign_is_element_index(self):
        # 'N3+' = 3 atomes de N + charge +1 (et non charge +3)
        assert formula_to_mass("C19H32N3+") == pytest.approx(formula_to_mass("C19H32N3") - 0.000549, abs=1e-6)

    def test_html_formula_multiple_charge(self):
        result = html_formula("C19H32N+3")
        assert "<sup>3</sup><sup>+</sup>" in result

    def test_single_negative_charge(self):
        # C19H34N- : masse neutre + masse électron
        assert formula_to_mass("C19H34N-") == pytest.approx(276.269125 + 0.000549, abs=1e-5)

    def test_single_positive_charge_no_digit(self):
        assert formula_to_mass("C19H34N+") == pytest.approx(276.269125 - 0.000549, abs=1e-5)


class TestSmilesConversion:
    """Conversion SMILES <-> Mol via RDKit."""

    def test_mol_from_smiles_valid(self):
        mol = mol_from_smiles("c1ccccc1")
        assert mol is not None

    def test_mol_from_smiles_invalid_returns_none(self):
        assert mol_from_smiles("not_a_smiles!!!") is None

    def test_round_trip_smiles(self):
        mol = mol_from_smiles("CCO")
        result = mol_to_smiles(mol)
        assert result is not None
        assert mol_from_smiles(result) is not None

    def test_mol_to_formula(self):
        mol = mol_from_smiles("CCO")
        formula = mol_to_formula(mol)
        assert 'C' in formula and 'H' in formula and 'O' in formula


class TestStructureImageCache:
    """Cache des images PNG de structures."""

    def test_structure_image_path_deterministic(self, tmp_path):
        p1 = structure_image_path("CCO", str(tmp_path))
        p2 = structure_image_path("CCO", str(tmp_path))
        assert p1 == p2 and p1.endswith('.png')

    def test_structure_image_path_different_smiles(self, tmp_path):
        assert structure_image_path("CCO", str(tmp_path)) != structure_image_path("c1ccccc1", str(tmp_path))

    def test_structure_image_file_empty_smiles(self, tmp_path):
        assert structure_image_file("", str(tmp_path)) is None
        assert structure_image_file(None, str(tmp_path)) is None

    def test_structure_image_file_invalid_smiles(self, tmp_path):
        assert structure_image_file("invalid!!!", str(tmp_path)) is None


class TestReadMol:
    """read_mol : lecture de fichiers de structure."""

    def test_nonexistent_file_returns_none(self):
        assert read_mol("/nonexistent/file.mol") is None

    def test_empty_path_returns_none(self):
        assert read_mol("") is None
        assert read_mol(None) is None

    def test_unknown_extension_raises(self, tmp_path):
        f = tmp_path / "test.xyz"
        f.write_text("dummy")
        with pytest.raises(RuntimeError, match="Unknown file format"):
            read_mol(str(f))