"""
Tests pour les fonctions utilitaires de ms_routes :
_formula_task_params, _saved_formulas_results, annotations spectrum.
"""

import pytest
from unittest.mock import patch, MagicMock

from app.routes.ms_routes import _formula_task_params, _saved_formulas_results, _is_valid_mzml
from app.models import db, PeakAnnotation, PeakFormula, SampleStatus
from app.utils.peak_composition import FORMULA_RULES


class TestFormulaTaskParams:
    def test_none_payload(self):
        assert _formula_task_params(None) is None

    def test_default_params(self):
        result = _formula_task_params({})
        assert result['tolerance_ppm'] == 5.0
        assert result['rules'] == list(FORMULA_RULES)
        assert result['estimate_counts'] is False

    def test_invalid_tolerance_zero(self):
        assert _formula_task_params({'tolerance_ppm': 0}) is None

    def test_invalid_tolerance_negative(self):
        assert _formula_task_params({'tolerance_ppm': -5}) is None

    def test_custom_rules_filtered(self):
        result = _formula_task_params({'rules': ['hc', 'invalid_rule', 'rdbe']})
        assert result['rules'] == ['hc', 'rdbe']

    def test_invalid_rules_type(self):
        assert _formula_task_params({'rules': 'hc'}) is None

    def test_min_max_formula_valid(self):
        result = _formula_task_params({'min_formula': 'C6', 'max_formula': 'C20H30'})
        assert result['min_formula'] == 'C6'
        assert result['max_formula'] == 'C20H30'

    def test_min_formula_invalid(self):
        assert _formula_task_params({'min_formula': '<script>'}) is None


class TestSavedFormulasResults:
    def test_empty_results(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        assert _saved_formulas_results(sample.id) == []

    def test_with_formulas(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        ann = PeakAnnotation(sample_id=sample.id, charge=1, mz=150.0,
                             adduct='M+H', neutral_mass=149.0, user_id=user.id)
        db.session.add(ann)
        db.session.commit()
        db.session.add(PeakFormula(annotation_id=ann.id, formula='C8H10',
                     neutral_mass=106.08, mz_exp=150.0, mz_theo=150.05,
                     delta_ppm=1.2, hc=1.25, rdbe=4.0, rms=92.0))
        db.session.commit()
        results = _saved_formulas_results(sample.id)
        assert len(results) == 1
        assert results[0]['formula'] == 'C8H10'
        assert results[0]['polarity'] == '+'


class TestIsValidMzml:
    def test_nonexistent_file(self, tmp_path):
        assert _is_valid_mzml(str(tmp_path / 'nope.mzML')) is False

    def test_empty_file(self, tmp_path):
        f = tmp_path / 'empty.mzML'
        f.write_text('')
        assert _is_valid_mzml(str(f)) is False

    def test_non_mzml_content(self, tmp_path):
        f = tmp_path / 'bad.mzML'
        f.write_text('hello world, not mzML')
        assert _is_valid_mzml(str(f)) is False


class TestSpectrumAnnotations:
    @pytest.fixture
    def logged_user(self, client, db, user_factory):
        user = user_factory(username='msuser', password='pass123', teams='Chem')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        return client, user

    def test_get_annotations_empty(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='ANN-1')
        response = client.get(f'/ms/sample/{sample.id}/spectrum/annotations')
        assert response.status_code == 200
        assert response.get_json() == []

    def test_get_annotations_with_data(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='ANN-1B')
        ann = PeakAnnotation(sample_id=sample.id, charge=1, mz=150.0,
                             adduct='M+H', neutral_mass=149.0, user_id=user.id)
        db.session.add(ann)
        db.session.commit()
        data = client.get(f'/ms/sample/{sample.id}/spectrum/annotations').get_json()
        assert len(data) == 1
        assert data[0]['adduct'] == 'M+H'

    def test_post_annotation(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='ANN-2')
        response = client.post(f'/ms/sample/{sample.id}/spectrum/annotations', json={
            'polarity': '+', 'mz': 150.0, 'adduct': 'M+H',
        })
        assert response.status_code == 200
        anns = db.session.scalars(db.select(PeakAnnotation)).all()
        assert len(anns) == 1
        assert anns[0].adduct == 'M+H'

    def test_post_annotation_upsert(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='ANN-2B')
        client.post(f'/ms/sample/{sample.id}/spectrum/annotations', json={
            'polarity': '+', 'mz': 200.0, 'adduct': 'M+H'})
        client.post(f'/ms/sample/{sample.id}/spectrum/annotations', json={
            'polarity': '+', 'mz': 200.0, 'adduct': 'M+Na'})
        anns = db.session.scalars(db.select(PeakAnnotation)).all()
        assert len(anns) == 1
        assert anns[0].adduct == 'M+Na'

    def test_post_annotation_invalid_adduct(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='ANN-3')
        response = client.post(f'/ms/sample/{sample.id}/spectrum/annotations', json={
            'polarity': '+', 'mz': 150.0, 'adduct': 'INVALID'})
        assert response.status_code == 400

    def test_post_annotation_invalid_mz(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='ANN-3B')
        response = client.post(f'/ms/sample/{sample.id}/spectrum/annotations', json={
            'polarity': '+', 'mz': 'not_a_number', 'adduct': 'M+H'})
        assert response.status_code == 400

    def test_delete_annotation(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='ANN-4')
        ann = PeakAnnotation(sample_id=sample.id, charge=1, mz=100.0,
                             adduct='M+H', user_id=user.id)
        db.session.add(ann)
        db.session.commit()
        response = client.delete(f'/ms/sample/{sample.id}/spectrum/annotations/{ann.id}')
        assert response.status_code == 200
        assert db.session.get(PeakAnnotation, ann.id) is None

    def test_spectrum_formulas_get(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='FRM-1')
        response = client.get(f'/ms/sample/{sample.id}/spectrum/formulas')
        assert response.status_code == 200
        assert response.get_json()['ok'] is True

    def test_spectrum_formulas_post_invalid_params(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='FRM-2')
        response = client.post(f'/ms/sample/{sample.id}/spectrum/formulas',
                               json={'tolerance_ppm': -5})
        assert response.status_code == 400

    def test_spectrum_formulas_post_valid(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='FRM-3')
        with patch('app.routes.ms_routes.compute_spectrum_formulas') as mock_task:
            mock_task.delay.return_value = MagicMock(id='fake-task-id')
            response = client.post(f'/ms/sample/{sample.id}/spectrum/formulas',
                                   json={'tolerance_ppm': 10})
            assert response.status_code == 202
            assert response.get_json()['task_id'] == 'fake-task-id'

    def test_access_denied_other_user(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='frother')
        sample = sample_factory(user=other, analysis_type='ms', reference='FRM-4')
        response = client.get(f'/ms/sample/{sample.id}/spectrum/formulas')
        assert response.status_code == 403