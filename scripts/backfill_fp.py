from app import create_app
from app.models import db, Sample
from app.utils.mol import mol_from_smiles, mol_to_fp

app = create_app()
with app.app_context():
    q = db.select(Sample).where(Sample.smiles.isnot(None), Sample.fp.is_(None))
    n = 0
    for s in db.session.scalars(q):
        mol = mol_from_smiles(s.smiles)
        if mol is not None:
            s.fp = mol_to_fp(mol)
            n += 1
            if n % 200 == 0:
                db.session.commit()
    db.session.commit()
    print(f'{n} empreinte(s) calculée(s)')