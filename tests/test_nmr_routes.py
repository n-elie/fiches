"""
Tests pour les routes NMR : soumission POST, édition, succès.
"""

import io
import pytest

from app.models import db, NMRSample, SampleStatus


@pytest.fixture
def logged_user(client, db, user_factory):
    user = user_factory(username='nmruser', password='pass123', teams='Chem')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True
    return client, user


class TestNMRSubmit:
    def test_submit_invalid_reference(self, logged_user):
        client, user = logged_user
        response = client.post('/nmr/sample/submit', data={
            'reference': '<script>', 'quantity': '1.5', 'frequency': '400',
            'experiments': ['1H'],
        }, follow_redirects=False)
        assert response.status_code == 302
        assert db.session.scalars(db.select(NMRSample)).first() is None

    def test_submit_missing_required_fields(self, logged_user):
        client, user = logged_user
        client.post('/nmr/sample/submit', data={'reference': '', 'quantity': ''})
        assert db.session.scalars(db.select(NMRSample)).first() is None

    def test_submit_no_experiment(self, logged_user):
        client, user = logged_user
        client.post('/nmr/sample/submit', data={
            'reference': 'NMR-NOEXP', 'quantity': '1.0', 'frequency': '400',
        })
        assert db.session.scalars(db.select(NMRSample)).first() is None

    def test_submit_invalid_experiment_for_frequency(self, logged_user):
        client, user = logged_user
        client.post('/nmr/sample/submit', data={
            'reference': 'NMR-BADEXP', 'quantity': '1.0', 'frequency': '999',
            'experiments': ['1H'],
        })
        assert db.session.scalars(db.select(NMRSample)).first() is None

    def test_submit_success(self, logged_user, app, tmp_path):
        client, user = logged_user
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        mol_content = b"  test\n  0  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n"
        response = client.post('/nmr/sample/submit', data={
            'reference': 'NMR-OK-1', 'quantity': '2.5', 'frequency': '400',
            'experiments': ['1H', '13C'], 'solvent': 'CDCl3', 'stability': '1',
            'team': 'Chem', 'structure_file': (io.BytesIO(mol_content), 'test.mol'),
        }, follow_redirects=False, content_type='multipart/form-data')
        assert response.status_code == 302
        sample = db.session.scalars(db.select(NMRSample).where(
            NMRSample.reference == 'NMR-OK-1')).first()
        assert sample is not None
        assert sample.solvent == 'CDCl3'

    def test_submit_invalid_file_type(self, logged_user):
        client, user = logged_user
        client.post('/nmr/sample/submit', data={
            'reference': 'NMR-BADFILE', 'quantity': '1.0', 'frequency': '400',
            'experiments': ['1H'],
            'structure_file': (io.BytesIO(b'MZ...'), 'malware.exe'),
        }, content_type='multipart/form-data')
        assert db.session.scalars(db.select(NMRSample).where(
            NMRSample.reference == 'NMR-BADFILE')).first() is None


class TestNMRSuccess:
    def test_success_own_sample(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='nmr', reference='NMR-SUC-1',
                                frequency=400, experiments='1H')
        response = client.get(f'/nmr/success/{sample.id}')
        assert response.status_code in (200, 302)

    def test_success_other_user_denied(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='nmrother')
        sample = sample_factory(user=other, analysis_type='nmr', reference='NMR-SUC-2',
                                frequency=400, experiments='1H')
        response = client.get(f'/nmr/success/{sample.id}', follow_redirects=False)
        assert response.status_code in (302, 403)


class TestNMREdit:
    def test_edit_own_sample_get(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='nmr', reference='NMR-EDIT-1',
                                frequency=400, experiments='1H')
        response = client.get(f'/nmr/sample/{sample.id}/edit')
        assert response.status_code in (200, 302)

    def test_edit_other_user_denied(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='nmreditother')
        sample = sample_factory(user=other, analysis_type='nmr', reference='NMR-EDIT-2',
                                frequency=400, experiments='1H')
        response = client.get(f'/nmr/sample/{sample.id}/edit', follow_redirects=False)
        assert response.status_code in (302, 403)