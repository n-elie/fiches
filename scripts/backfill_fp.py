from app import create_app
from app.models import db, Sample
from app.utils.mol import mol_from_smiles, mol_to_fp, FP_SIZE

EXPECTED_LEN = FP_SIZE // 8  # 256 octets (packés)

app = create_app()
with app.app_context():
    # Recalcule si fp manquant OU mauvais format (ex-* 2048 octets non packés)
    q = db.select(Sample).where(
        Sample.smiles.isnot(None),
        (Sample.fp.is_(None)) | (db.func.length(Sample.fp) != EXPECTED_LEN),
    )
    n = 0
    for s in db.session.scalars(q):
        mol = mol_from_smiles(s.smiles)
        if mol is not None:
            s.fp = mol_to_fp(mol)
            n += 1
            if n % 200 == 0:
                db.session.commit()
    db.session.commit()
    print(f'{n} empreinte(s) recalculée(s)')