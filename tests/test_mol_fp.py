from app.utils.mol import mol_from_smiles, mol_to_fp, fp_to_bits, FP_SIZE


def test_mol_to_fp_size():
    fp = mol_to_fp(mol_from_smiles('c1ccccc1'))
    assert fp is not None
    assert len(fp) == FP_SIZE // 8  # 2048 bits = 256 octets


def test_fp_roundtrip_and_subset_property():
    b_bits = fp_to_bits(mol_to_fp(mol_from_smiles('c1ccccc1')))   # benzène
    t_bits = fp_to_bits(mol_to_fp(mol_from_smiles('Cc1ccccc1')))    # toluène
    # propriété de sous-ensemble : sous-structure => bits requête ⊆ bits molécule
    assert b_bits.issubset(t_bits)


def test_mol_to_fp_none():
    assert mol_to_fp(None) is None


def test_sample_fp_computed_on_create(db, sample_factory, user_factory):
    s = sample_factory(user_factory(), smiles='c1ccccc1')
    assert s.fp is not None
    assert len(s.fp) == FP_SIZE // 8


def test_sample_fp_updated_on_smiles_change(db, sample_factory, user_factory):
    s = sample_factory(user_factory(), smiles='c1ccccc1')
    old_fp = s.fp
    s.smiles = 'CCO'
    db.session.commit()
    assert s.fp != old_fp
    assert fp_to_bits(s.fp) == fp_to_bits(mol_to_fp(mol_from_smiles('CCO')))