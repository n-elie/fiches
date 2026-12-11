"""
Tests pour main_routes : génération PDF (WeasyPrint mocké), batch PDF, set_language.
"""

import io
import pytest
from unittest.mock import patch, MagicMock

from app.models import db, Sample, SampleStatus


@pytest.fixture
def logged_user(client, db, user_factory):
    user = user_factory(username='pdfuser', password='pass123', teams='Chem')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True
    return client, user


class TestSetLanguage:
    """GET /lang/<lang>."""

    def test_set_language_valid(self, logged_user):
        client, user = logged_user
        response = client.get('/lang/fr', follow_redirects=False)
        assert response.status_code == 302

    def test_set_language_invalid_ignored(self, logged_user):
        client, user = logged_user
        response = client.get('/lang/xx', follow_redirects=False)
        assert response.status_code == 302

    def test_set_language_updates_user(self, logged_user):
        client, user = logged_user
        client.get('/lang/fr')
        db.session.refresh(user)
        assert user.language == 'fr'


class TestGeneratePdf:
    """GET /sample/<id>/pdf."""

    def test_generate_pdf_own_sample(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='PDF-1')
        with patch('app.routes.main_routes.create_analysis_sheet_pdf') as mock_pdf:
            mock_pdf.return_value = io.BytesIO(b'%PDF-1.4 fake')
            response = client.get(f'/sample/{sample.id}/pdf')
            assert response.status_code == 200
            assert response.headers.get('Content-Type') == 'application/pdf'
            assert 'attachment' in response.headers.get('Content-Disposition', '')

    def test_generate_pdf_denied_other_user(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='pdfother2')
        sample = sample_factory(user=other, analysis_type='ms', reference='PDF-2')
        response = client.get(f'/sample/{sample.id}/pdf', follow_redirects=False)
        assert response.status_code == 302

    def test_generate_pdf_error_handled(self, logged_user, sample_factory):
        """Si la génération PDF plante, redirection avec flash erreur."""
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='PDF-ERR')
        with patch('app.routes.main_routes.create_analysis_sheet_pdf', side_effect=Exception("weasyprint crash")):
            response = client.get(f'/sample/{sample.id}/pdf', follow_redirects=False)
            assert response.status_code == 302

    def test_generate_pdf_404(self, logged_user):
        client, user = logged_user
        response = client.get('/sample/99999/pdf')
        assert response.status_code == 404


class TestBatchGeneratePdf:
    """POST /samples/batch-pdf."""

    def test_batch_pdf_no_selection(self, logged_user):
        client, user = logged_user
        response = client.post('/samples/batch-pdf', data={'sample_ids': ''},
                               follow_redirects=False)
        assert response.status_code == 302

    def test_batch_pdf_success(self, logged_user, sample_factory):
        client, user = logged_user
        s1 = sample_factory(user=user, analysis_type='ms', reference='BP-1')
        s2 = sample_factory(user=user, analysis_type='ms', reference='BP-2')
        with patch('app.routes.main_routes.create_analysis_sheet_pdf') as mock_pdf:
            mock_pdf.return_value = io.BytesIO(b'%PDF-1.4 batch')
            response = client.post('/samples/batch-pdf',
                                   data={'sample_ids': f'{s1.id},{s2.id}'})
            assert response.status_code == 200
            assert response.headers.get('Content-Type') == 'application/pdf'

    def test_batch_pdf_only_own_samples(self, logged_user, sample_factory, user_factory):
        """Un échantillon d'un autre user dans la sélection est filtré :
        seuls les échantillons propres sont passés au générateur PDF."""
        client, user = logged_user
        other = user_factory(username='bpother')
        s1 = sample_factory(user=user, analysis_type='ms', reference='BP-3')
        s2 = sample_factory(user=other, analysis_type='ms', reference='BP-4')
        with patch('app.routes.main_routes.create_analysis_sheet_pdf') as mock_pdf:
            mock_pdf.return_value = io.BytesIO(b'%PDF-1.4 batch')
            response = client.post('/samples/batch-pdf',
                                   data={'sample_ids': f'{s1.id},{s2.id}'})
            assert response.status_code == 200
            passed_samples = mock_pdf.call_args[0][0]
            assert [s.id for s in passed_samples] == [s1.id]  # s2 exclu

    def test_batch_pdf_error_handled(self, logged_user, sample_factory):
        client, user = logged_user
        s1 = sample_factory(user=user, analysis_type='ms', reference='BP-5')
        with patch('app.routes.main_routes.create_analysis_sheet_pdf', side_effect=Exception("crash")):
            response = client.post('/samples/batch-pdf', data={'sample_ids': str(s1.id)},
                                   follow_redirects=False)
            assert response.status_code == 302


class TestDeleteSampleWithFile:
    """Suppression avec fichier de structure présent."""

    def test_delete_removes_structure_file(self, logged_user, sample_factory, app, tmp_path):
        client, user = logged_user
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            structures = tmp_path / 'ms' / 'structures'
            structures.mkdir(parents=True)
            f = structures / 'test.mol'
            f.write_text('dummy')
        sample = sample_factory(user=user, analysis_type='ms',
                                reference='DELFILE', structure_file='test.mol')
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            response = client.post(f'/sample/{sample.id}/delete', follow_redirects=False)
            assert response.status_code == 302
            assert db.session.get(Sample, sample.id) is None
            assert not f.exists()  # fichier supprimé