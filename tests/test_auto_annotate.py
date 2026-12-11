"""
Tests pour auto_annotate_sample / extract_peaks_by_polarity (app.utils.peak_annotation)
et pour la route POST /ms/sample/<id>/spectrum/annotate.
"""

import pytest
import numpy as np
import pyopenms as oms
from unittest.mock import patch, MagicMock

from app.utils.peak_annotation import auto_annotate_sample, extract_peaks_by_polarity
from app.models import db, PeakAnnotation, PeakFormula, MSSample


def _make_centroid(mzs, intensities=None):
    spec = oms.MSSpectrum()
    if intensities is None:
        intensities = [1000.0] * len(mzs)
    spec.set_peaks((np.array(mzs, dtype=np.float64), np.array(intensities, dtype=np.float64)))
    spec.setType(oms.SpectrumSettings.SpectrumType.CENTROID)
    return spec


def _make_spectra(mzs_pos=None, mzs_neg=None):
    """Simule le dict retourné par load_mzml_spectra(return_scan=True)."""
    spectra = {'+': {'centroid': _make_centroid(mzs_pos or [])},
               '-': {'centroid': _make_centroid(mzs_neg or [])},
               'method': None}
    return spectra


class TestExtractPeaksByPolarity:
    def test_extracts_both_polarities(self):
        spectra = _make_spectra(mzs_pos=[100.0, 200.0], mzs_neg=[50.0])
        result = extract_peaks_by_polarity(spectra)
        assert result['+'] == [100.0, 200.0]
        assert result['-'] == [50.0]

    def test_ignores_non_polarity_keys(self):
        spectra = _make_spectra(mzs_pos=[100.0])
        spectra['method'] = 'ESI'
        result = extract_peaks_by_polarity(spectra)
        assert 'method' not in result
        assert result['+'] == [100.0]

    def test_empty(self):
        assert extract_peaks_by_polarity({}) == {}
        
    def test_data_format_list_of_dicts(self):
        """Format return_data=True : centroid = liste de dicts {'x','y'}."""
        spectra = {'+': {'centroid': [{'x': 100.5, 'y': 1000.0}, {'x': 200.5, 'y': 500.0}]},
                   '-': {'centroid': []}}
        result = extract_peaks_by_polarity(spectra)
        assert result['+'] == [100.5, 200.5]
        assert result['-'] == []


class TestAutoAnnotateSample:
    """auto_annotate_sample : annotation auto + persistance, avec replace."""

    def test_creates_annotations(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0, formula='C6H6')
        from app.utils.adducts import find_adduct
        from app.utils.peak_annotation import theoretical_mz
        mz_h = theoretical_mz(100.0, find_adduct('+', 'M+H'))
        spectra = _make_spectra(mzs_pos=[mz_h])
        count = auto_annotate_sample(sample, spectra, replace=True)
        assert count >= 1
        anns = db.session.scalars(db.select(PeakAnnotation).where(
            PeakAnnotation.sample_id == sample.id)).all()
        assert len(anns) == count
        assert any(a.adduct == 'M+H' for a in anns)

    def test_replace_deletes_old_annotations_and_formulas(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0)
        old_ann = PeakAnnotation(sample_id=sample.id, charge=1, mz=999.0,
                                 adduct='M+H', user_id=user.id)
        db.session.add(old_ann)
        db.session.commit()
        db.session.add(PeakFormula(annotation_id=old_ann.id, formula='OLD'))
        db.session.commit()

        from app.utils.adducts import find_adduct
        from app.utils.peak_annotation import theoretical_mz
        mz_h = theoretical_mz(100.0, find_adduct('+', 'M+H'))
        spectra = _make_spectra(mzs_pos=[mz_h])
        count = auto_annotate_sample(sample, spectra, replace=True)

        anns = db.session.scalars(db.select(PeakAnnotation).where(
            PeakAnnotation.sample_id == sample.id)).all()
        assert all(a.mz != 999.0 for a in anns)
        formulas = db.session.scalars(db.select(PeakFormula)).all()
        assert all(f.formula != 'OLD' for f in formulas)

    def test_no_replace_keeps_existing(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0)
        old_ann = PeakAnnotation(sample_id=sample.id, charge=1, mz=999.0,
                                 adduct='M+H', user_id=user.id)
        db.session.add(old_ann)
        db.session.commit()
        spectra = _make_spectra(mzs_pos=[])
        count = auto_annotate_sample(sample, spectra, replace=False)
        assert count == 0
        anns = db.session.scalars(db.select(PeakAnnotation).where(
            PeakAnnotation.sample_id == sample.id)).all()
        assert len(anns) == 1

    def test_commit_false(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0)
        from app.utils.adducts import find_adduct
        from app.utils.peak_annotation import theoretical_mz
        mz_h = theoretical_mz(100.0, find_adduct('+', 'M+H'))
        spectra = _make_spectra(mzs_pos=[mz_h])
        count = auto_annotate_sample(sample, spectra, replace=True, commit=False)
        assert count >= 1
        db.session.rollback()
        anns = db.session.scalars(db.select(PeakAnnotation)).all()
        assert len(anns) == 0


class TestAannotateRoute:
    """POST /ms/sample/<id>/spectrum/annotate."""

    @pytest.fixture
    def admin_client(self, client, db, user_factory):
        admin = user_factory(username='reannadmin', password='pass123', is_admin=True, teams='Admin')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(admin.id)
            sess['_fresh'] = True
        return client, admin

    @pytest.fixture
    def ms_admin_client(self, client, db, user_factory):
        admin = user_factory(username='msreann', password='pass123', admin_service='ms', teams='Chem')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(admin.id)
            sess['_fresh'] = True
        return client, admin

    @pytest.fixture
    def user_client(self, client, db, user_factory):
        user = user_factory(username='reannuser', password='pass123', teams='Chem')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        return client, user

    def _setup_mzml(self, app, tmp_path, sample):
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            spectra_dir = tmp_path / 'ms' / 'spectra'
            spectra_dir.mkdir(parents=True, exist_ok=True)
            (spectra_dir / f'{sample.id}.mzML').write_text('<mzML/>')

    def test_annotate_as_global_admin(self, admin_client, sample_factory, app, tmp_path):
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms', mass=100.0)
        self._setup_mzml(app, tmp_path, sample)
        fake_spectra = _make_spectra(mzs_pos=[101.0073])
        with patch('app.routes.ms_routes.load_mzml_spectra', return_value=fake_spectra) as mock_load:
            response = client.post(f'/ms/sample/{sample.id}/spectrum/annotate',
                                   follow_redirects=False)
            assert response.status_code == 302
            # Vérifie que la route charge le spectre avec les bons flags :
            # return_data=True est indispensable pour peupler 'centroid'
            _, kwargs = mock_load.call_args
            assert kwargs.get('return_data') is True
            anns = db.session.scalars(db.select(PeakAnnotation).where(
                PeakAnnotation.sample_id == sample.id)).all()
            assert len(anns) >= 1

    def test_reannotate_loads_with_return_data_true(self, admin_client, sample_factory, app, tmp_path):
        """Régression : return_scan=True + return_data=False laissait 'centroid' vide."""
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms', mass=100.0)
        self._setup_mzml(app, tmp_path, sample)
        fake_spectra = {'+': {'centroid': [{'x': 101.0073, 'y': 1000.0}]},
                        '-': {'centroid': []}, 'method': None}
        with patch('app.routes.ms_routes.load_mzml_spectra', return_value=fake_spectra) as mock_load:
            client.post(f'/ms/sample/{sample.id}/spectrum/annotate')
            _, kwargs = mock_load.call_args
            assert kwargs.get('return_data') is True, \
                f"return_data doit être True pour peupler 'centroid', got {kwargs}"
            assert kwargs.get('return_scan') is False

    def test_annotate_as_ms_service_admin(self, ms_admin_client, sample_factory, app, tmp_path, user_factory):
        client, ms_admin = ms_admin_client
        owner = user_factory(username='reannowner')
        sample = sample_factory(user=owner, analysis_type='ms', mass=100.0)
        self._setup_mzml(app, tmp_path, sample)
        fake_spectra = _make_spectra(mzs_pos=[101.0073])
        with patch('app.routes.ms_routes.load_mzml_spectra', return_value=fake_spectra):
            response = client.post(f'/ms/sample/{sample.id}/spectrum/annotate',
                                   follow_redirects=False)
            assert response.status_code == 302

    def test_annotate_denied_for_regular_user(self, user_client, sample_factory):
        client, user = user_client
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0)
        response = client.post(f'/ms/sample/{sample.id}/spectrum/annotate',
                               follow_redirects=False)
        assert response.status_code == 302
        anns = db.session.scalars(db.select(PeakAnnotation).where(
            PeakAnnotation.sample_id == sample.id)).all()
        assert len(anns) == 0

    def test_annotate_denied_for_nmr_admin(self, client, db, user_factory, sample_factory):
        nmr_admin = user_factory(username='nmrreann', admin_service='nmr')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(nmr_admin.id)
            sess['_fresh'] = True
        sample = sample_factory(user=nmr_admin, analysis_type='ms', mass=100.0)
        response = client.post(f'/ms/sample/{sample.id}/spectrum/annotate',
                               follow_redirects=False)
        assert response.status_code == 302
        assert len(db.session.scalars(db.select(PeakAnnotation)).all()) == 0

    def test_annotate_no_mzml(self, admin_client, sample_factory, app, tmp_path):
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms', mass=100.0)
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
        response = client.post(f'/ms/sample/{sample.id}/spectrum/annotate',
                               follow_redirects=False)
        assert response.status_code == 302

    def test_annotate_replaces_existing(self, admin_client, sample_factory, app, tmp_path):
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms', mass=100.0)
        self._setup_mzml(app, tmp_path, sample)
        old = PeakAnnotation(sample_id=sample.id, charge=1, mz=999.0,
                             adduct='M+H', user_id=admin.id)
        db.session.add(old)
        db.session.commit()
        db.session.add(PeakFormula(annotation_id=old.id, formula='OLD'))
        db.session.commit()
        fake_spectra = _make_spectra(mzs_pos=[101.0073])
        with patch('app.routes.ms_routes.load_mzml_spectra', return_value=fake_spectra):
            client.post(f'/ms/sample/{sample.id}/spectrum/annotate')
            anns = db.session.scalars(db.select(PeakAnnotation).where(
                PeakAnnotation.sample_id == sample.id)).all()
            assert all(a.mz != 999.0 for a in anns)
            assert len(db.session.scalars(db.select(PeakFormula)).all()) == 0