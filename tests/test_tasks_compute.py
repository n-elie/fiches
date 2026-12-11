"""
Tests pour la tâche Celery compute_spectrum_formulas.
Le spectre mzML et le calcul de formules sont mockés.
"""

import pytest
from unittest.mock import patch, MagicMock

from app.models import db, PeakAnnotation, PeakFormula


class TestComputeSpectrumFormulas:
    def test_sample_not_found(self, app):
        from app.tasks.compute_formulas import compute_spectrum_formulas
        with app.app_context():
            result = compute_spectrum_formulas.run(99999)
            assert result['ok'] is False
            assert 'not found' in result['error'].lower()

    def test_no_mzml_file(self, app, db, user_factory, sample_factory, tmp_path):
        from app.tasks.compute_formulas import compute_spectrum_formulas
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            user = user_factory()
            sample = sample_factory(user=user, analysis_type='ms')
            result = compute_spectrum_formulas.run(sample.id)
            assert result['ok'] is False

    def test_successful_computation(self, app, db, user_factory, sample_factory, tmp_path):
        from app.tasks.compute_formulas import compute_spectrum_formulas
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            spectra_folder = tmp_path / 'ms' / 'spectra'
            spectra_folder.mkdir(parents=True)
            mzml_file = spectra_folder / '1.mzML'
            mzml_file.write_text('<mzML/>')
            user = user_factory()
            sample = sample_factory(user=user, analysis_type='ms')
            ann = PeakAnnotation(sample_id=sample.id, charge=1, mz=100.0,
                                 adduct='M+H', neutral_mass=99.0, user_id=user.id)
            db.session.add(ann)
            db.session.commit()
            fake_spectra = {'+': {'scan': MagicMock()}}
            fake_candidates = [{'formula': 'C5H8', 'neutral_mass': 68.06, 'delta_ppm': 1.0,
                                'delta_mda': 0.001, 'hc': 1.6, 'rdbe': 2.0, 'rms': 95.0}]
            with patch('app.tasks.compute_formulas.load_mzml_spectra', return_value=fake_spectra), \
                 patch('app.tasks.compute_formulas.compute_formulas', return_value=fake_candidates):
                result = compute_spectrum_formulas.run(sample.id, params={'tolerance_ppm': 10})
                assert result['ok'] is True
                formulas = db.session.scalars(db.select(PeakFormula)).all()
                assert len(formulas) == 1
                assert formulas[0].formula == 'C5H8'

    def test_replaces_old_formulas(self, app, db, user_factory, sample_factory, tmp_path):
        from app.tasks.compute_formulas import compute_spectrum_formulas
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            spectra_folder = tmp_path / 'ms' / 'spectra'
            spectra_folder.mkdir(parents=True)
            (spectra_folder / '1.mzML').write_text('<mzML/>')
            user = user_factory()
            sample = sample_factory(user=user, analysis_type='ms')
            ann = PeakAnnotation(sample_id=sample.id, charge=1, mz=100.0,
                                 adduct='M+H', neutral_mass=99.0, user_id=user.id)
            db.session.add(ann)
            db.session.commit()
            db.session.add(PeakFormula(annotation_id=ann.id, formula='OLD'))
            db.session.commit()
            with patch('app.tasks.compute_formulas.load_mzml_spectra', return_value={'+': {'scan': MagicMock()}}), \
                 patch('app.tasks.compute_formulas.compute_formulas', return_value=[]):
                result = compute_spectrum_formulas.run(sample.id)
                assert result['ok'] is True
                assert len(db.session.scalars(db.select(PeakFormula)).all()) == 0