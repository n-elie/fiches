"""
Tests pour ms_routes : soumission POST, édition, import batch (CSV), spectre mzML.
"""

import io
import pytest
from unittest.mock import patch, MagicMock

from app.models import db, MSSample, SampleStatus


@pytest.fixture
def logged_user(client, db, user_factory):
    user = user_factory(username='mssubmit', password='pass123', teams='Chem')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True
    return client, user


class TestMSSubmit:
    def test_submit_invalid_solvent(self, logged_user):
        client, user = logged_user
        response = client.post('/ms/sample/submit', data={
            'reference': 'MS-BADSOLV', 'quantity': '1.0', 'solvents': ['INVALID_SOLVENT'],
        }, follow_redirects=False)
        assert response.status_code == 302
        assert db.session.scalars(db.select(MSSample)).first() is None

    def test_submit_no_solvent(self, logged_user):
        client, user = logged_user
        client.post('/ms/sample/submit', data={'reference': 'MS-NOSOLV', 'quantity': '1.0'})
        assert db.session.scalars(db.select(MSSample)).first() is None

    def test_submit_invalid_reference(self, logged_user):
        client, user = logged_user
        client.post('/ms/sample/submit', data={
            'reference': '<script>', 'quantity': '1.0', 'solvents': ['MeOH'],
        })
        assert db.session.scalars(db.select(MSSample)).first() is None

    def test_submit_invalid_formula(self, logged_user):
        client, user = logged_user
        client.post('/ms/sample/submit', data={
            'reference': 'MS-BADFORM', 'quantity': '1.0',
            'solvents': ['MeOH'], 'formula': '<script>alert(1)</script>',
        })
        assert db.session.scalars(db.select(MSSample)).first() is None

    def test_submit_invalid_file_type(self, logged_user):
        client, user = logged_user
        client.post('/ms/sample/submit', data={
            'reference': 'MS-BADFILE', 'quantity': '1.0', 'solvents': ['MeOH'],
            'structure_file': (io.BytesIO(b'MZ...'), 'virus.exe'),
        }, content_type='multipart/form-data')
        assert db.session.scalars(db.select(MSSample).where(
            MSSample.reference == 'MS-BADFILE')).first() is None

    def test_submit_success_with_formula(self, logged_user, app, tmp_path):
        client, user = logged_user
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        response = client.post('/ms/sample/submit', data={
            'reference': 'MS-OK-1', 'quantity': '2.5', 'solvents': ['MeOH', 'H2O'],
            'formula': 'C6H6', 'notes': 'Test sample', 'team': 'Chem',
            'structure_file': (io.BytesIO(b''), ''),
        }, follow_redirects=False, content_type='multipart/form-data')
        assert response.status_code == 302
        sample = db.session.scalars(db.select(MSSample).where(
            MSSample.reference == 'MS-OK-1')).first()
        assert sample is not None
        assert sample.formula == 'C6H6'
        assert sample.mass > 0
        assert sample.solvents == 'MeOH, H2O'

    def test_submit_success_with_mol_file(self, logged_user, app, tmp_path):
        client, user = logged_user
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        mol_content = b"  Mrv\n  1  0  0  0  0  0  0  0  0  0999 V2000\n    0.0000    0.0000    0.0000 C   0  0\nM  END\n"
        with patch('app.routes.ms_routes.read_mol') as mock_read, \
             patch('app.routes.ms_routes.mol_to_smiles', return_value='C'), \
             patch('app.routes.ms_routes.mol_to_formula', return_value='CH4'):
            mock_read.return_value = MagicMock()
            response = client.post('/ms/sample/submit', data={
                'reference': 'MS-MOL-1', 'quantity': '1.0', 'solvents': ['MeOH'],
                'structure_file': (io.BytesIO(mol_content), 'methane.mol'),
            }, follow_redirects=False, content_type='multipart/form-data')
            assert response.status_code == 302
            sample = db.session.scalars(db.select(MSSample).where(
                MSSample.reference == 'MS-MOL-1')).first()
            assert sample.formula == 'CH4'

    def test_submit_mol_parse_error(self, logged_user, app, tmp_path):
        client, user = logged_user
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        with patch('app.routes.ms_routes.read_mol', side_effect=RuntimeError('bad mol')):
            response = client.post('/ms/sample/submit', data={
                'reference': 'MS-BADMOL', 'quantity': '1.0', 'solvents': ['MeOH'],
                'structure_file': (io.BytesIO(b'garbage'), 'bad.mol'),
            }, follow_redirects=False, content_type='multipart/form-data')
            assert response.status_code in (302, 500)
            assert db.session.scalars(db.select(MSSample).where(
                MSSample.reference == 'MS-BADMOL')).first() is None


class TestMSSuccess:
    def test_success_own_sample(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='MS-SUC-1')
        response = client.get(f'/ms/success/{sample.id}')
        assert response.status_code in (200, 302)

    def test_success_other_user_denied(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='mssucother')
        sample = sample_factory(user=other, analysis_type='ms', reference='MS-SUC-2')
        response = client.get(f'/ms/success/{sample.id}', follow_redirects=False)
        assert response.status_code in (302, 403)


class TestMSEdit:
    def test_edit_own_sample_get(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='MS-EDIT-1', solvents='MeOH')
        response = client.get(f'/ms/sample/{sample.id}/edit')
        assert response.status_code in (200, 302)

    def test_edit_other_user_denied(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='mseditother')
        sample = sample_factory(user=other, analysis_type='ms', reference='MS-EDIT-2')
        response = client.get(f'/ms/sample/{sample.id}/edit', follow_redirects=False)
        assert response.status_code in (302, 403)


class TestParseImportFile:
    def _make_csv(self, content: str):
        class FakeFile:
            filename = 'samples.csv'
            def read(self):
                return content.encode('utf-8')
        return FakeFile()

    def test_parse_csv_valid(self):
        from app.routes.ms_routes import _parse_import_file
        csv = "reference;quantity;solvent;formula;notes\nREF-1;1.5;MeOH;C6H6;test\n"
        rows, errors = _parse_import_file(self._make_csv(csv))
        assert len(rows) == 1
        assert rows[0]['reference'] == 'REF-1'
        assert rows[0]['mass'] is not None
        assert errors == []

    def test_parse_csv_invalid_reference(self):
        from app.routes.ms_routes import _parse_import_file
        csv = "reference;quantity\n<script>;1.0\n"
        rows, errors = _parse_import_file(self._make_csv(csv))
        assert rows == [] and len(errors) == 1

    def test_parse_csv_missing_columns(self):
        from app.routes.ms_routes import _parse_import_file
        csv = "name;value\nfoo;bar\n"
        with pytest.raises(ValueError, match="Missing columns"):
            _parse_import_file(self._make_csv(csv))

    def test_parse_empty_file(self):
        from app.routes.ms_routes import _parse_import_file
        with pytest.raises(ValueError, match="Empty file"):
            _parse_import_file(self._make_csv(""))

    def test_parse_csv_with_smiles(self):
        from app.routes.ms_routes import _parse_import_file
        csv = "reference;quantity;smiles\nREF-S;1.0;CCO\n"
        with patch('app.routes.ms_routes.mol_from_smiles') as mock_mfs, \
             patch('app.routes.ms_routes.mol_to_formula', return_value='C2H6O'):
            mock_mfs.return_value = MagicMock()
            rows, errors = _parse_import_file(self._make_csv(csv))
            assert rows[0]['formula'] == 'C2H6O'

    def test_parse_disallowed_filetype(self):
        from app.routes.ms_routes import _parse_import_file
        class FakeFile:
            filename = 'evil.exe'
            def read(self): return b'MZ...'
        with pytest.raises(ValueError):
            _parse_import_file(FakeFile())


class TestImportPreview:
    def test_preview_requires_login(self, client):
        response = client.post('/ms/samples/import/preview', data={})
        assert response.status_code == 302

    def test_preview_csv(self, logged_user):
        client, user = logged_user
        csv = "reference;quantity;solvent\nREF-P;1.0;MeOH\n"
        response = client.post('/ms/samples/import/preview', data={
            'excel_file': (io.BytesIO(csv.encode()), 'samples.csv'),
        }, content_type='multipart/form-data')
        assert response.status_code == 200
        data = response.get_json()
        assert data['samples'][0]['reference'] == 'REF-P'

    def test_preview_no_file(self, logged_user):
        client, user = logged_user
        response = client.post('/ms/samples/import/preview', data={})
        assert response.status_code == 400


class TestSpectrumMzml:
    def test_mzml_download_denied_other_user(self, logged_user, sample_factory, user_factory, tmp_path, app):
        client, user = logged_user
        other = user_factory(username='mzother')
        sample = sample_factory(user=other, analysis_type='ms', reference='MZ-1')
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        response = client.get(f'/ms/sample/{sample.id}/spectrum/mzml', follow_redirects=False)
        assert response.status_code in (302, 403, 404)

    def test_mzml_download_no_file(self, logged_user, sample_factory, tmp_path, app):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='MZ-2')
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        response = client.get(f'/ms/sample/{sample.id}/spectrum/mzml')
        assert response.status_code in (404, 302, 500)


class TestSpectrumExportPdf:
    def test_export_pdf_denied_other_user(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='pdfother')
        sample = sample_factory(user=other, analysis_type='ms', reference='PDF-1')
        response = client.get(f'/ms/sample/{sample.id}/spectrum/export/pdf', follow_redirects=False)
        assert response.status_code in (302, 403)

    def test_export_pdf_own_sample_mocked(self, logged_user, sample_factory, app, tmp_path):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='PDF-2')
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            spectra_dir = tmp_path / 'ms' / 'spectra'
            spectra_dir.mkdir(parents=True)
            (spectra_dir / f'{sample.id}.mzML').write_text('<mzML/>')
        with patch('app.routes.ms_routes.create_spectrum_pdf') as mock_pdf, \
             patch('app.routes.ms_routes.load_mzml_spectra', return_value={'+': {}, '-': {}}):
            mock_pdf.return_value = io.BytesIO(b'%PDF-1.4 fake')
            response = client.get(f'/ms/sample/{sample.id}/spectrum/export/pdf')
            assert response.status_code == 200
            assert response.headers.get('Content-Type') == 'application/pdf'