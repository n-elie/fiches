"""
Tests complémentaires pour main_routes :
suppression d'échantillons, téléchargement, image de structure, index.
"""

import pytest
from unittest.mock import patch

from app.models import db, Sample, SampleStatus


@pytest.fixture
def logged_user(client, db, user_factory):
    user = user_factory(username='mainuser', password='pass123', teams='Chem')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True
    return client, user


class TestIndex:
    def test_index_anonymous(self, client):
        response = client.get('/')
        assert response.status_code == 200

    def test_index_authenticated_redirects(self, logged_user):
        client, user = logged_user
        response = client.get('/', follow_redirects=False)
        assert response.status_code == 302

    def test_favicon(self, client):
        response = client.get('/favicon.svg')
        assert response.status_code in (200, 404)


class TestDeleteSample:
    def test_delete_own_pending_sample(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='DEL-1')
        response = client.post(f'/sample/{sample.id}/delete', follow_redirects=False)
        assert response.status_code == 302
        assert db.session.get(Sample, sample.id) is None

    def test_cannot_delete_analysed_sample(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='DEL-2')
        sample.set_status('analysed')
        db.session.commit()
        client.post(f'/sample/{sample.id}/delete')
        assert db.session.get(Sample, sample.id) is not None

    def test_cannot_delete_other_user_sample(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='otherdel')
        sample = sample_factory(user=other, analysis_type='ms', reference='DEL-3')
        client.post(f'/sample/{sample.id}/delete')
        assert db.session.get(Sample, sample.id) is not None

    def test_delete_nonexistent_returns_404(self, logged_user):
        client, user = logged_user
        response = client.post('/sample/99999/delete')
        assert response.status_code == 404

    def test_batch_delete(self, logged_user, sample_factory):
        client, user = logged_user
        s1 = sample_factory(user=user, analysis_type='ms', reference='BD-1')
        s2 = sample_factory(user=user, analysis_type='nmr', reference='BD-2', frequency=400)
        response = client.post('/samples/batch-delete',
                               data={'sample_ids': f'{s1.id},{s2.id}'},
                               follow_redirects=False)
        assert response.status_code == 302
        assert db.session.get(Sample, s1.id) is None
        assert db.session.get(Sample, s2.id) is None

    def test_batch_delete_empty(self, logged_user):
        client, user = logged_user
        response = client.post('/samples/batch-delete', data={'sample_ids': ''},
                               follow_redirects=False)
        assert response.status_code == 302


class TestDownloadFile:
    def test_download_requires_login(self, client):
        response = client.get('/download/test.mol', follow_redirects=False)
        assert response.status_code == 302

    def test_download_denied_for_other_user(self, logged_user, sample_factory, user_factory, tmp_path, app):
        client, user = logged_user
        other = user_factory(username='dlother')
        sample = sample_factory(user=other, analysis_type='ms', structure_file='secret.mol')
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        response = client.get('/download/secret.mol', follow_redirects=False)
        assert response.status_code == 302


class TestStructureImage:
    def test_structure_image_no_smiles_404(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='IMG-1')
        response = client.get(f'/sample/{sample.id}/structure.png')
        assert response.status_code == 404

    def test_structure_image_access_denied(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='imgother')
        sample = sample_factory(user=other, analysis_type='ms', smiles='CCO')
        response = client.get(f'/sample/{sample.id}/structure.png', follow_redirects=False)
        assert response.status_code == 302


class TestUserSamplesPage:
    def test_user_samples_with_data(self, logged_user, sample_factory):
        client, user = logged_user
        sample_factory(user=user, analysis_type='ms', reference='LIST-1')
        sample_factory(user=user, analysis_type='nmr', reference='LIST-2', frequency=400)
        response = client.get('/samples')
        assert response.status_code in (200, 302)

    def test_user_samples_with_filters(self, logged_user, sample_factory):
        client, user = logged_user
        sample_factory(user=user, analysis_type='ms', reference='FLT-MS')
        sample_factory(user=user, analysis_type='nmr', reference='FLT-NMR', frequency=400)
        response = client.get('/samples?type=ms&status=pending&search=FLT')
        assert response.status_code in (200, 302)

    def test_user_samples_sorting(self, logged_user, sample_factory):
        client, user = logged_user
        sample_factory(user=user, analysis_type='ms', reference='SORT-1')
        response = client.get('/samples?sort=reference&order=asc')
        assert response.status_code in (200, 302)