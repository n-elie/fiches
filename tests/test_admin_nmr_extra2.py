"""
Tests complémentaires admin_routes (batch status, sample-list, exports) et nmr_routes (edit POST).
"""

import io
import pytest
from unittest.mock import patch

from app.models import db, User, Sample, SampleStatus, MSSample, NMRSample


@pytest.fixture
def logged_admin(client, db, user_factory):
    admin = user_factory(username='admin2', password='pass123', is_admin=True, teams='Admin')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(admin.id)
        sess['_fresh'] = True
    return client, admin


@pytest.fixture
def logged_user(client, db, user_factory):
    user = user_factory(username='nmruser2', password='pass123', teams='Chem')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True
    return client, user


class TestAdminBatchStatus:
    """POST /admin/samples/batch-status."""

    def test_batch_status_invalid_status(self, logged_admin):
        client, admin = logged_admin
        response = client.post('/admin/samples/batch-status',
                               data={'sample_ids': '1', 'status': 'invalid'},
                               follow_redirects=False)
        assert response.status_code == 302

    def test_batch_status_no_selection(self, logged_admin):
        client, admin = logged_admin
        response = client.post('/admin/samples/batch-status',
                               data={'sample_ids': '', 'status': 'analysing'},
                               follow_redirects=False)
        assert response.status_code == 302

    def test_batch_status_success(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='bsowner')
        s1 = sample_factory(user=owner, analysis_type='ms', reference='BS-1')
        s2 = sample_factory(user=owner, analysis_type='ms', reference='BS-2')
        response = client.post('/admin/samples/batch-status',
                               data={'sample_ids': f'{s1.id},{s2.id}', 'status': 'analysing'},
                               follow_redirects=False)
        assert response.status_code == 302
        db.session.refresh(s1)
        db.session.refresh(s2)
        assert s1.status == SampleStatus.analysing
        assert s2.status == SampleStatus.analysing


class TestAdminUpdateSampleStatus:
    """POST /admin/sample/<id>/update."""

    def test_update_status_valid(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='usowner')
        sample = sample_factory(user=owner, analysis_type='ms', reference='US-1')
        response = client.post(f'/admin/sample/{sample.id}/update', data={'status': 'analysed'})
        assert response.status_code in (200, 302)
        db.session.refresh(sample)
        assert sample.status == SampleStatus.analysed

    def test_update_status_invalid(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='usowner2')
        sample = sample_factory(user=owner, analysis_type='ms', reference='US-2')
        client.post(f'/admin/sample/{sample.id}/update', data={'status': 'bogus'})
        db.session.refresh(sample)
        assert sample.status == SampleStatus.pending

    def test_update_status_denied_non_admin(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='US-3')
        response = client.post(f'/admin/sample/{sample.id}/update', data={'status': 'analysed'},
                               follow_redirects=False)
        assert response.status_code in (302, 403)


class TestAdminExports:
    """GET /admin/export/csv et /admin/export/excel."""

    def test_export_csv_with_data(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='expowner', full_name='=cmd', email='exp@t.com')
        sample_factory(user=owner, analysis_type='ms', reference='EXP-1')
        response = client.get('/admin/export/csv')
        assert response.status_code == 200
        content = response.get_data(as_text=True)
        assert 'EXP-1' in content

    def test_export_excel_with_data(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='expexcel')
        sample_factory(user=owner, analysis_type='ms', reference='EXPX-1')
        response = client.get('/admin/export/excel')
        assert response.status_code == 200
        assert len(response.get_data()) > 0

    def test_export_sample_list(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='sloowner')
        sample_factory(user=owner, analysis_type='ms', reference='SL-1')
        response = client.get('/admin/samples/export-sample-list')
        assert response.status_code in (200, 302, 400)


class TestAdminSampleList:
    """GET /admin/sample-list et search."""

    def test_sample_list_page(self, logged_admin):
        client, admin = logged_admin
        response = client.get('/admin/sample-list')
        assert response.status_code in (200, 302)

    def test_sample_list_search(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='searchowner')
        sample_factory(user=owner, analysis_type='ms', reference='SEARCHME')
        response = client.get('/admin/sample-list/search?q=SEARCHME')
        assert response.status_code in (200, 302)

    def test_validate_sample_list(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='valowner')
        s = sample_factory(user=owner, analysis_type='ms', reference='VAL-1')
        response = client.post('/admin/sample-list/validate',
                               data={'sample_ids': str(s.id)}, follow_redirects=False)
        assert response.status_code in (200, 302, 400)


class TestNMREditPost:
    """POST /nmr/sample/<id>/edit."""

    def test_edit_post_success(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='nmr', reference='NMR-EDIT-POST',
                                frequency=400, experiments='1H', quantity=1.0)
        response = client.post(f'/nmr/sample/{sample.id}/edit', data={
            'reference': 'NMR-EDITED', 'quantity': '2.0', 'frequency': '400',
            'experiments': ['1H', '13C'], 'solvent': 'D2O', 'team': 'Bio',
            'notes': 'updated',
        }, follow_redirects=False)
        assert response.status_code == 302
        db.session.refresh(sample)
        assert sample.reference == 'NMR-EDITED'
        assert sample.quantity == 2.0

    def test_edit_post_invalid_experiment(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='nmr', reference='NMR-EI',
                                frequency=400, experiments='1H')
        response = client.post(f'/nmr/sample/{sample.id}/edit', data={
            'reference': 'NMR-EI-2', 'quantity': '1.0', 'frequency': '999',
            'experiments': ['1H'],
        }, follow_redirects=False)
        assert response.status_code == 302
        db.session.refresh(sample)
        assert sample.reference == 'NMR-EI'  # inchangé

    def test_edit_post_invalid_reference(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='nmr', reference='NMR-IR',
                                frequency=400, experiments='1H')
        client.post(f'/nmr/sample/{sample.id}/edit', data={
            'reference': '<bad>', 'quantity': '1.0', 'frequency': '400', 'experiments': ['1H'],
        })
        db.session.refresh(sample)
        assert sample.reference == 'NMR-IR'

    def test_edit_post_no_experiment(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='nmr', reference='NMR-NE',
                                frequency=400, experiments='1H')
        client.post(f'/nmr/sample/{sample.id}/edit', data={
            'reference': 'NMR-NE-2', 'quantity': '1.0', 'frequency': '400',
        })
        db.session.refresh(sample)
        assert sample.reference == 'NMR-NE'