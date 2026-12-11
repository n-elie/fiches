"""
Tests complémentaires pour models.py : lignes non encore couvertes.
"""

import pytest
from datetime import datetime

from app.models import db, User, Sample, MSSample, NMRSample, SampleStatus, PeakAnnotation


class TestUserExtra:
    """Lignes manquantes de User."""

    def test_repr(self, db, user_factory):
        user = user_factory(username='repruser')
        assert 'repruser' in repr(user)

    def test_get_status_name_sample(self, db, sample_factory):
        """Sample.get_status_name pour chaque statut."""
        sample = sample_factory()
        for status in SampleStatus:
            sample.set_status(status)
            name = sample.get_status_name()
            assert isinstance(name, str)
            assert len(name) > 0

    def test_get_html_formula(self, db, sample_factory):
        sample = sample_factory(formula='C6H6')
        html = sample.get_html_formula()
        assert 'C' in html and 'H' in html

    def test_get_html_formula_none(self, db, sample_factory):
        sample = sample_factory(formula=None)
        assert sample.get_html_formula() == '-'

    def test_sample_repr(self, db, sample_factory):
        sample = sample_factory(reference='REPR-1')
        assert 'REPR-1' in repr(sample)

    def test_base_sample_get_type(self, db, user_factory):
        """Sample (base) get_type retourne 'Unknown'."""
        assert Sample.get_type() == 'Unknown'


class TestSetStatusEdgeCases:
    """set_status avec différents types."""

    def test_set_status_string_analysing(self, db, sample_factory):
        sample = sample_factory()
        sample.set_status('analysing')
        assert sample.status == SampleStatus.analysing
        assert sample.analysed_at is None

    def test_set_status_string_cancelled(self, db, sample_factory):
        sample = sample_factory()
        sample.set_status('cancelled')
        assert sample.status == SampleStatus.cancelled

    def test_set_status_back_to_pending(self, db, sample_factory):
        sample = sample_factory()
        sample.set_status('analysed')
        assert sample.analysed_at is not None
        sample.set_status('pending')
        assert sample.status == SampleStatus.pending