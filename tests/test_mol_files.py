"""
Tests pour read_mol avec de vrais fichiers .mol/.sdf générés via RDKit.
"""

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from app.utils.mol import read_mol, mol_to_formula


def _make_mol_file(tmp_path, smiles, ext='mol'):
    """Génère un vrai fichier .mol ou .sdf depuis un SMILES via RDKit."""
    mol = Chem.MolFromSmiles(smiles)
    mol = Chem.AddHs(mol)
    AllChem.Compute2DCoords(mol)
    f = tmp_path / f"test.{ext}"
    if ext == 'mol':
        f.write_text(Chem.MolToMolBlock(mol))
    else:
        f.write_text(Chem.MolToMolBlock(mol) + '$$$$\n')
    return str(f)


class TestReadMolFile:
    """read_mol avec de vrais fichiers générés par RDKit."""

    def test_read_mol_methane(self, tmp_path):
        path = _make_mol_file(tmp_path, 'C', 'mol')
        mol = read_mol(path)
        assert mol is not None
        assert mol_to_formula(mol) == 'CH4'

    def test_read_mol_water(self, tmp_path):
        path = _make_mol_file(tmp_path, 'O', 'mol')
        mol = read_mol(path)
        assert mol is not None
        formula = mol_to_formula(mol)
        assert 'H' in formula and 'O' in formula

    def test_read_mol_benzene(self, tmp_path):
        path = _make_mol_file(tmp_path, 'c1ccccc1', 'mol')
        mol = read_mol(path)
        assert mol_to_formula(mol) == 'C6H6'

    def test_read_sdf_file(self, tmp_path):
        path = _make_mol_file(tmp_path, 'O', 'sdf')
        mol = read_mol(path)
        assert mol is not None

    def test_read_empty_mol_raises(self, tmp_path):
        f = tmp_path / "empty.mol"
        f.write_text("")
        with pytest.raises(RuntimeError):
            read_mol(str(f))

    def test_read_empty_sdf_raises(self, tmp_path):
        f = tmp_path / "empty.sdf"
        f.write_text("$$$$\n")
        with pytest.raises(RuntimeError):
            read_mol(str(f))

    def test_read_nonexistent_returns_none(self):
        assert read_mol("/no/such/file.mol") is None