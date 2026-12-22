"""
Tests du statut 'Team Admin' : un team admin voit et modifie tous les
échantillons de ses équipes, et rien d'autre.
"""

import pytest

from app.models import db, Sample


@pytest.fixture
def team_admin(client, db, user_factory):
    u = user_factory(username='teamadmin', password='pass123',
                     is_admin=False, is_team_admin=True, teams='Chem, Bio')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(u.id)
        sess['_fresh'] = True
    return client, u


def _mk(client, db, user_factory, sample_factory, team, ref, owner=None):
    return sample_factory(owner or user_factory(), team=team, reference=ref, smiles='CCO')


def test_team_list_parsing(db, user_factory):
    u = user_factory(teams='Chem,Bio , ')
    assert u.get_teams() == ['Chem', 'Bio']


def test_can_access_sample_team_admin(db, user_factory, sample_factory):
    admin = user_factory(is_team_admin=True, teams='Chem')
    own = sample_factory(user_factory(), team='Other', reference='OTHER')
    team_s = sample_factory(user_factory(), team='Chem', reference='CHEM1')
    assert admin.can_access_sample(team_s) is True
    assert admin.can_access_sample(own) is False


def test_team_admin_sees_team_samples_in_list(team_admin, db, user_factory, sample_factory):
    client, admin = team_admin
    _mk(client, db, user_factory, sample_factory, team='Chem', ref='CHEM1')
    _mk(client, db, user_factory, sample_factory, team='Other', ref='OTHER1')
    r = client.get('/samples')
    assert r.status_code == 200
    assert b'CHEM1' in r.data
    assert b'OTHER1' not in r.data


def test_team_admin_can_edit_team_sample(team_admin, db, user_factory, sample_factory):
    client, admin = team_admin
    s = _mk(client, db, user_factory, sample_factory, team='Bio', ref='BIO1')
    r = client.get(f'/ms/sample/{s.id}/edit')
    assert r.status_code == 200


def test_team_admin_cannot_edit_other_team_sample(team_admin, db, user_factory, sample_factory):
    client, admin = team_admin
    s = _mk(client, db, user_factory, sample_factory, team='Other', ref='OTHER1')
    r = client.get(f'/ms/sample/{s.id}/edit')
    assert r.status_code in (302, 403)


def test_team_admin_can_delete_pending_team_sample(team_admin, db, user_factory, sample_factory):
    client, admin = team_admin
    s = _mk(client, db, user_factory, sample_factory, team='Chem', ref='CHEM2')
    r = client.post(f'/sample/{s.id}/delete', follow_redirects=True)
    assert db.session.get(Sample, s.id) is None


def test_team_admin_cannot_delete_other_team_sample(team_admin, db, user_factory, sample_factory):
    client, admin = team_admin
    s = _mk(client, db, user_factory, sample_factory, team='Other', ref='OTHER2')
    client.post(f'/sample/{s.id}/delete')
    assert db.session.get(Sample, s.id) is not None


def test_team_admin_no_admin_blueprint(team_admin):
    client, _ = team_admin
    r = client.get('/admin/dashboard')
    assert r.status_code in (302, 403)   # team admin ≠ admin global