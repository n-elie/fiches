"""
Tests pour les routes MS restantes : spectrum view, import POST, edit POST, success.
"""

import io
import pytest
from unittest.mock import patch, MagicMock

from app.models import db, MSSample, SampleStatus


@pytest.fixture
def logged_user(client, db, user_factory):
    user = user_factory(username='msrem', password='pass123', teams='Chem')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True
    return client, user


class TestMSSpectrumView:
    """GET /ms/sample/<id>/spectrum."""

    def test_spectrum_page_no_file(self, logged_user, sample_factory, tmp_path, app):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='SPEC-1')
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        response = client.get(f'/ms/sample/{sample.id}/spectrum')
        assert response.status_code in (200, 302, 404)

    def test_spectrum_denied_other_user(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='specother')
        sample = sample_factory(user=other, analysis_type='ms', reference='SPEC-2')
        response = client.get(f'/ms/sample/{sample.id}/spectrum', follow_redirects=False)
        assert response.status_code in (302, 403)


class TestMSImportPost:
    """POST /ms/samples/import : import réel depuis CSV."""

    def test_import_creates_samples(self, logged_user, app, tmp_path):
        client, user = logged_user
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        csv = "reference;quantity;solvent;formula\nIMP-1;1.0;MeOH;C6H6\nIMP-2;2.0;H2O;H2O\n"
        response = client.post('/ms/samples/import', data={
            'excel_file': (io.BytesIO(csv.encode()), 'import.csv'),
            'team': 'Chem',
        }, follow_redirects=False, content_type='multipart/form-data')
        assert response.status_code == 302
        samples = db.session.scalars(db.select(MSSample).where(
            MSSample.reference.in_(['IMP-1', 'IMP-2']))).all()
        assert len(samples) == 2

    def test_import_no_file(self, logged_user):
        client, user = logged_user
        response = client.post('/ms/samples/import', data={}, follow_redirects=False)
        assert response.status_code in (302, 400)

    def test_import_invalid_file(self, logged_user):
        client, user = logged_user
        response = client.post('/ms/samples/import', data={
            'excel_file': (io.BytesIO(b'MZ...'), 'evil.exe'),
        }, content_type='multipart/form-data')
        assert response.status_code in (302, 400)


class TestMSEditPost:
    """POST /ms/sample/<id>/edit."""

    def test_edit_post_success(self, logged_user, sample_factory, app, tmp_path):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='MS-EP',
                                solvents='MeOH', quantity=1.0)
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        response = client.post(f'/ms/sample/{sample.id}/edit', data={
            'reference': 'MS-EDITED', 'quantity': '3.5', 'solvents': ['H2O'],
            'notes': 'updated', 'team': 'Bio',
        }, follow_redirects=False)
        assert response.status_code == 302
        db.session.refresh(sample)
        assert sample.reference == 'MS-EDITED'
        assert sample.quantity == 3.5

    def test_edit_post_invalid_reference(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='MS-ER')
        client.post(f'/ms/sample/{sample.id}/edit', data={
            'reference': '<bad>', 'quantity': '1.0', 'solvents': ['MeOH'],
        })
        db.session.refresh(sample)
        assert sample.reference == 'MS-ER'

    def test_edit_post_invalid_solvent(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='MS-ES')
        client.post(f'/ms/sample/{sample.id}/edit', data={
            'reference': 'MS-ES-2', 'quantity': '1.0', 'solvents': ['BAD'],
        })
        db.session.refresh(sample)
        assert sample.reference == 'MS-ES'

    def test_edit_denied_other_user(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='mseother')
        sample = sample_factory(user=other, analysis_type='ms', reference='MS-EO')
        response = client.post(f'/ms/sample/{sample.id}/edit', data={
            'reference': 'HACKED', 'quantity': '1.0',
        }, follow_redirects=False)
        assert response.status_code in (302, 403)
        db.session.refresh(sample)
        assert sample.reference == 'MS-EO'


class TestMSFormulasStatus:
    """GET /ms/sample/<id>/spectrum/formulas/<task_id>."""

    def test_formulas_status_pending(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='FS-1')
        with patch('app.routes.ms_routes.AsyncResult') as mock_ar:
            mock_ar.return_value.state = 'PENDING'
            response = client.get(f'/ms/sample/{sample.id}/spectrum/formulas/some-task-id')
            assert response.status_code == 202
            data = response.get_json()
            assert data['state'] == 'PENDING'

    def test_formulas_status_failure(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='FS-2')
        with patch('app.routes.ms_routes.AsyncResult') as mock_ar:
            mock_ar.return_value.state = 'FAILURE'
            response = client.get(f'/ms/sample/{sample.id}/spectrum/formulas/task-id')
            assert response.status_code == 200
            data = response.get_json()
            assert data['ok'] is False

    def test_formulas_status_success(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='FS-3')
        with patch('app.routes.ms_routes.AsyncResult') as mock_ar:
            mock_ar.return_value.state = 'SUCCESS'
            mock_ar.return_value.result = {'ok': True, 'sample_id': sample.id}
            response = client.get(f'/ms/sample/{sample.id}/spectrum/formulas/task-id')
            assert response.status_code == 200
            data = response.get_json()
            assert data['ok'] is True

    def test_formulas_status_wrong_sample(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='FS-4')
        with patch('app.routes.ms_routes.AsyncResult') as mock_ar:
            mock_ar.return_value.state = 'SUCCESS'
            mock_ar.return_value.result = {'ok': True, 'sample_id': 99999}
            response = client.get(f'/ms/sample/{sample.id}/spectrum/formulas/task-id')
            assert response.status_code == 403