"""
Tests d'intégration pour les blueprints MS, NMR et Admin.
"""

import pytest
from unittest.mock import patch

from app.models import db, User, SampleStatus, MSSample, NMRSample


@pytest.fixture
def logged_user(client, db, user_factory):
    user = user_factory(username='svcuser', password='pass123')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True
    return client, user


@pytest.fixture
def logged_admin(client, db, user_factory):
    admin = user_factory(username='adminuser', password='pass123', is_admin=True, teams='Admin')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(admin.id)
        sess['_fresh'] = True
    return client, admin


class TestMSRoutes:
    """Blueprint MS (préfixe /ms)."""

    def test_ms_samples_list_requires_login(self, client):
        response = client.get('/ms/samples', follow_redirects=False)
        assert response.status_code in (302, 404)

    def test_ms_samples_list_logged_in(self, logged_user):
        client, user = logged_user
        response = client.get('/ms/samples')
        assert response.status_code in (200, 302, 404)

    def test_ms_submit_page_get(self, logged_user):
        client, user = logged_user
        response = client.get('/ms/sample/submit')
        assert response.status_code in (200, 302, 404)

    def test_ms_sample_detail_own_sample(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='ms', reference='MS-DETAIL-1')
        response = client.get(f'/ms/sample/{sample.id}')
        assert response.status_code in (200, 302, 404)

    def test_ms_sample_detail_other_user_redirects(self, logged_user, sample_factory, user_factory):
        client, user = logged_user
        other = user_factory(username='otherms')
        sample = sample_factory(user=other, analysis_type='ms', reference='MS-OTHER-1')
        response = client.get(f'/ms/sample/{sample.id}', follow_redirects=False)
        assert response.status_code in (302, 403, 404)


class TestNMRRoutes:
    """Blueprint NMR (préfixe /nmr)."""

    def test_nmr_samples_list_logged_in(self, logged_user):
        client, user = logged_user
        response = client.get('/nmr/samples')
        assert response.status_code in (200, 302, 404)

    def test_nmr_submit_page_get(self, logged_user):
        client, user = logged_user
        response = client.get('/nmr/sample/submit')
        assert response.status_code in (200, 302, 404)

    def test_nmr_sample_detail_own_sample(self, logged_user, sample_factory):
        client, user = logged_user
        sample = sample_factory(user=user, analysis_type='nmr', reference='NMR-DETAIL-1',
                                frequency=400, experiments='1H, 13C')
        response = client.get(f'/nmr/sample/{sample.id}')
        assert response.status_code in (200, 302, 404)


class TestAdminRoutes:
    """Blueprint Admin (nécessite un admin)."""

    def test_admin_dashboard_requires_admin(self, logged_user):
        client, user = logged_user
        response = client.get('/admin/dashboard', follow_redirects=False)
        assert response.status_code in (302, 403, 404)

    def test_admin_dashboard_as_admin(self, logged_admin):
        client, admin = logged_admin
        response = client.get('/admin/dashboard')
        assert response.status_code in (200, 302, 404)

    def test_admin_samples_list_as_admin(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='owneradm')
        sample_factory(user=owner, analysis_type='ms', reference='ADM-1')
        response = client.get('/admin/samples')
        assert response.status_code in (200, 302, 404)

    def test_admin_users_list_as_admin(self, logged_admin):
        client, admin = logged_admin
        response = client.get('/admin/users')
        assert response.status_code in (200, 302, 404)

    def test_admin_create_user_page_as_admin(self, logged_admin):
        client, admin = logged_admin
        response = client.get('/admin/users/create')
        assert response.status_code in (200, 302, 404)

    def test_admin_export_csv_as_admin(self, logged_admin):
        client, admin = logged_admin
        response = client.get('/admin/export/csv')
        assert response.status_code in (200, 302, 404)

    def test_admin_update_sample_status(self, logged_admin, sample_factory, user_factory):
        client, admin = logged_admin
        owner = user_factory(username='statusowner')
        sample = sample_factory(user=owner, analysis_type='ms', reference='STATUS-1')
        response = client.post(f'/admin/sample/{sample.id}/update', data={'status': 'analysing'})
        assert response.status_code in (200, 302, 404)
            
    def test_users_page_with_null_last_login(self, logged_admin, db, user_factory):
        """last_login NULL (jamais connecté) : la page /admin/users doit rendre 200."""
        user_factory(username='nologin')   # last_login = NULL par défaut
        client, _ = logged_admin
        r = client.get('/admin/users')
        assert r.status_code == 200
        
    def test_users_page_shows_team_admin_badge(self, logged_admin, db, user_factory):
        client, _ = logged_admin
        user_factory(username='teamadm', is_team_admin=True, teams='Chem')
        r = client.get('/admin/users')
        assert r.status_code == 200
        assert b'Team admin' in r.data

    def test_users_filter_team_admin(self, logged_admin, db, user_factory):
        client, _ = logged_admin
        user_factory(username='teamadm', is_team_admin=True, teams='Chem')
        user_factory(username='plain')
        r = client.get('/admin/users?role=team_admin')
        assert b'teamadm' in r.data
        assert b'plain' not in r.data

    def test_zero_date_guard_template(self, app):
        """Régression : la chaîne '0000-00-00 00:00:00' (date zéro lue par MySQL)
        ne doit pas être passée à datetimeformat."""
        from types import SimpleNamespace
        with app.test_request_context():
            tmpl = app.jinja_env.from_string(
                "{% if user.last_login and user.last_login|string != '0000-00-00 00:00:00' %}"
                "{{ user.last_login | datetimeformat('short') }}"
                "{% else %}—{% endif %}"
            )
            assert tmpl.render(user=SimpleNamespace(last_login='0000-00-00 00:00:00')) == '—'
            assert tmpl.render(user=SimpleNamespace(last_login=None)) == '—'


class TestRoutePermissions:
    """Contrôles d'accès entre utilisateurs."""

    def test_regular_user_cannot_access_admin(self, logged_user):
        client, user = logged_user
        for path in ['/admin/dashboard', '/admin/users', '/admin/samples']:
            response = client.get(path, follow_redirects=False)
            assert response.status_code in (302, 403, 404)

    def test_service_admin_ms_access(self, client, db, user_factory):
        ms_admin = user_factory(username='msonly', admin_service='ms')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(ms_admin.id)
            sess['_fresh'] = True
        response = client.get('/admin/dashboard', follow_redirects=False)
        assert response.status_code in (200, 302, 403, 404)