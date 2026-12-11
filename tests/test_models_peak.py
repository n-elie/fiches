"""
Tests des modèles PeakAnnotation et PeakFormula.
"""

import pytest
from datetime import datetime

from app.models import db, PeakAnnotation, PeakFormula, User, MSSample, SampleStatus


class TestPeakAnnotation:
    """Modèle PeakAnnotation : annotations de pics MS."""

    def test_create_annotation(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        ann = PeakAnnotation(
            sample_id=sample.id, charge=1, mz=123.4567,
            adduct='[M+H]+', neutral_mass=122.4494, user_id=user.id,
        )
        db.session.add(ann)
        db.session.commit()
        assert ann.id is not None
        assert ann.charge == 1
        assert ann.mz == 123.4567
        assert ann.adduct == '[M+H]+'

    def test_negative_charge(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        ann = PeakAnnotation(
            sample_id=sample.id, charge=-1, mz=99.0,
            adduct='[M-H]-', user_id=user.id,
        )
        db.session.add(ann)
        db.session.commit()
        assert ann.charge == -1

    def test_relationship_with_sample(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms', reference='MS-PEAK-1')
        ann = PeakAnnotation(
            sample_id=sample.id, charge=1, mz=100.0,
            adduct='[M+H]+', user_id=user.id,
        )
        db.session.add(ann)
        db.session.commit()
        assert ann in sample.peak_annotations

    def test_relationship_with_user(self, db, user_factory, sample_factory):
        user = user_factory(username='annotator')
        sample = sample_factory(user=user, analysis_type='ms')
        ann = PeakAnnotation(
            sample_id=sample.id, charge=1, mz=100.0,
            adduct='[M+H]+', user_id=user.id,
        )
        db.session.add(ann)
        db.session.commit()
        assert ann in user.peak_annotations

    def test_repr(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        ann = PeakAnnotation(
            sample_id=sample.id, charge=2, mz=50.0,
            adduct='[M+2H]2+', user_id=user.id,
        )
        db.session.add(ann)
        db.session.commit()
        r = repr(ann)
        assert 'M+2H' in r
        assert 'z=2' in r


class TestPeakFormula:
    """Modèle PeakFormula : formules calculées pour une annotation."""

    def test_create_formula(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        ann = PeakAnnotation(
            sample_id=sample.id, charge=1, mz=100.0,
            adduct='[M+H]+', user_id=user.id,
        )
        db.session.add(ann)
        db.session.commit()
        formula = PeakFormula(
            annotation_id=ann.id, formula='C6H6', neutral_mass=78.047,
            mz_exp=100.0, mz_theo=79.054, delta_ppm=1.5, delta_mda=0.0012,
            hc=1.0, rdbe=4.0, rms=95.5,
        )
        db.session.add(formula)
        db.session.commit()
        assert formula.id is not None
        assert formula.formula == 'C6H6'
        assert formula.delta_ppm == 1.5

    def test_cascade_delete_with_annotation(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        ann = PeakAnnotation(
            sample_id=sample.id, charge=1, mz=100.0,
            adduct='[M+H]+', user_id=user.id,
        )
        db.session.add(ann)
        db.session.commit()
        f1 = PeakFormula(annotation_id=ann.id, formula='C6H6')
        f2 = PeakFormula(annotation_id=ann.id, formula='C5H10O')
        db.session.add_all([f1, f2])
        db.session.commit()
        assert len(ann.formulas) == 2
        db.session.delete(ann)
        db.session.commit()
        remaining = db.session.scalars(db.select(PeakFormula)).all()
        assert len(remaining) == 0

    def test_multiple_formulas_per_annotation(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        ann = PeakAnnotation(
            sample_id=sample.id, charge=1, mz=200.0,
            adduct='[M+H]+', user_id=user.id,
        )
        db.session.add(ann)
        db.session.commit()
        for i, f in enumerate(['C10H12', 'C9H8O', 'C8H16N2']):
            db.session.add(PeakFormula(annotation_id=ann.id, formula=f, delta_ppm=float(i)))
        db.session.commit()
        assert len(ann.formulas) == 3

    def test_repr(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        ann = PeakAnnotation(
            sample_id=sample.id, charge=1, mz=100.0,
            adduct='[M+H]+', user_id=user.id,
        )
        db.session.add(ann)
        db.session.commit()
        f = PeakFormula(annotation_id=ann.id, formula='CH4')
        db.session.add(f)
        db.session.commit()
        assert 'CH4' in repr(f)