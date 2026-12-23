import io

import pandas as pd
import pytest

from app.models import Sample, SampleStatus


@pytest.fixture
def logged_admin(client, db, user_factory):
    admin = user_factory(username='rootadmin', password='pass123', is_admin=True, teams='Admin')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(admin.id)
        sess['_fresh'] = True
    return client, admin


def _pending_sample_no_date(db, user_factory, sample_factory):
    """Échantillon 'pending' avec created_at forcé à NULL (le default du modèle
    s'applique sinon à l'insert)."""
    s = sample_factory(user_factory(), analysis_type='ms',
                       reference='NODATE', smiles='CCO',
                       status=SampleStatus.pending)
    db.session.execute(
        db.update(Sample).where(Sample.id == s.id).values(created_at=None)
    )
    db.session.commit()
    db.session.refresh(s)
    assert s.created_at is None
    return s


def test_sample_list_search_empty_created(logged_admin, db, user_factory, sample_factory):
    client, _ = logged_admin
    s = _pending_sample_no_date(db, user_factory, sample_factory)
    r = client.get('/admin/sample-list/search')
    assert r.status_code == 200
    row = [x for x in r.get_json() if x['id'] == s.id][0]
    assert row['reference'] == 'NODATE'
    assert row['created_at'] in ('', None, '-')   # garde du code : pas de crash sur NULL


def test_export_csv_empty_created(logged_admin, db, user_factory, sample_factory):
    client, _ = logged_admin
    _pending_sample_no_date(db, user_factory, sample_factory)
    r = client.get('/admin/export/csv')
    assert r.status_code == 200
    assert 'text/csv' in r.headers['Content-Type']
    assert b'NODATE' in r.data          # CSV = texte brut


def test_export_excel_empty_created(logged_admin, db, user_factory, sample_factory):
    client, _ = logged_admin
    _pending_sample_no_date(db, user_factory, sample_factory)
    r = client.get('/admin/export/excel')
    assert r.status_code == 200
    assert r.headers['Content-Type'].startswith(
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    df = pd.read_excel(io.BytesIO(r.data))   # le xlsx est un zip : on le décompresse
    assert 'NODATE' in df['Sample Reference'].values