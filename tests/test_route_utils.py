"""
Tests pour les fonctions utilitaires des routes :
allowed_file, csv_safe, _export_data, _detect_import_filetype, delete_orphan_files.
"""

import io
import os
import pytest
import zipfile

from app.routes.main_routes import allowed_file
from app.routes.admin_routes import csv_safe, _export_data, delete_orphan_files, delete_orphan_structure_files
from app.routes.ms_routes import _detect_import_filetype


class TestAllowedFile:
    def test_allowed_extensions(self, app):
        with app.app_context():
            app.config['ALLOWED_EXTENSIONS'] = {'cdx', 'cdxml', 'mol', 'sdf'}
            assert allowed_file('structure.mol') is True
            assert allowed_file('structure.CDX') is True

    def test_disallowed_extension(self, app):
        with app.app_context():
            app.config['ALLOWED_EXTENSIONS'] = {'cdx', 'mol'}
            assert allowed_file('script.py') is False

    def test_no_extension(self, app):
        with app.app_context():
            app.config['ALLOWED_EXTENSIONS'] = {'mol'}
            assert allowed_file('noextension') is False

    def test_dotfile(self, app):
        with app.app_context():
            app.config['ALLOWED_EXTENSIONS'] = {'mol'}
            assert allowed_file('.mol') is True


class TestCsvSafe:
    def test_safe_value_unchanged(self):
        assert csv_safe('hello') == 'hello'
        assert csv_safe('REF-001') == 'REF-001'

    def test_formula_injection_prefixed(self):
        assert csv_safe('=1+1') == "'=1+1"
        assert csv_safe('+cmd') == "'+cmd"
        assert csv_safe('-10') == "'-10"
        assert csv_safe('@mention') == "'@mention"

    def test_none_value(self):
        assert csv_safe(None) == 'None'

    def test_number_value(self):
        assert csv_safe(42) == '42'


class TestExportData:
    def test_csv_export(self):
        def callback(sample):
            if sample is None: return ['ID', 'Ref']
            return [sample.id, sample.reference]
        class FakeSample:
            id = 1
            reference = 'REF-1'
        output = _export_data([FakeSample()], callback, data_format='csv')
        content = output.getvalue().decode('utf-8-sig')
        assert 'ID' in content and 'REF-1' in content

    def test_excel_export(self):
        def callback(sample):
            return {'ID': sample.id, 'Ref': sample.reference}
        class FakeSample:
            id = 1
            reference = 'REF-1'
        output = _export_data([FakeSample()], callback, data_format='excel')
        assert output is not None and len(output.getvalue()) > 0

    def test_unknown_format_returns_none(self):
        assert _export_data([], lambda s: [], data_format='xml') is None


class TestDetectImportFiletype:
    def test_csv_extension(self):
        assert _detect_import_filetype('data.csv', b'col1,col2\\n1,2') == 'csv'

    def test_disallowed_extension_raises(self):
        with pytest.raises(ValueError, match="not allowed"):
            _detect_import_filetype('malware.exe', b'MZ...')

    def test_xlsx_valid(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('xl/workbook.xml', '<workbook/>')
        assert _detect_import_filetype('data.xlsx', buf.getvalue()) == 'excel'

    def test_xlsx_not_zip_raises(self):
        with pytest.raises(ValueError):
            _detect_import_filetype('data.xlsx', b'not a zip')

    def test_xlsx_zip_without_workbook_raises(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('random.txt', 'hello')
        with pytest.raises(ValueError, match="not a valid .xlsx"):
            _detect_import_filetype('data.xlsx', buf.getvalue())

    def test_ods_valid(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('mimetype', 'application/vnd.oasis.opendocument.spreadsheet')
        assert _detect_import_filetype('data.ods', buf.getvalue()) == 'ods'


class TestDeleteOrphanFiles:
    def test_dry_run_does_not_delete(self, app, db, tmp_path):
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            folder = tmp_path / 'ms' / 'structures'
            folder.mkdir(parents=True)
            orphan = folder / 'orphan.mol'
            orphan.write_text('dummy')
            result = delete_orphan_structure_files(dry_run=True)
            assert len(result) == 1 and orphan.exists()

    def test_real_delete_removes_orphan(self, app, db, tmp_path):
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            folder = tmp_path / 'ms' / 'structures'
            folder.mkdir(parents=True)
            orphan = folder / 'orphan.mol'
            orphan.write_text('dummy')
            delete_orphan_structure_files(dry_run=False)
            assert not orphan.exists()

    def test_referenced_file_not_deleted(self, app, db, tmp_path, user_factory, sample_factory):
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            folder = tmp_path / 'ms' / 'structures'
            folder.mkdir(parents=True)
            user = user_factory()
            sample_factory(user=user, analysis_type='ms', structure_file='keep.mol')
            keep = folder / 'keep.mol'
            keep.write_text('dummy')
            result = delete_orphan_structure_files(dry_run=False)
            assert keep.exists() and len(result) == 0

    def test_missing_folder_returns_empty(self, app, tmp_path):
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            assert delete_orphan_files(dry_run=True) == []