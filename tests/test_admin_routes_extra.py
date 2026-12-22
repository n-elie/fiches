"""
Tests complémentaires pour admin_routes :
CRUD utilisateurs, filtres de liste, _service_filter.
"""

import pytest
from unittest.mock import patch

from app.models import db, User, Sample, SampleStatus
from app.routes.admin_routes import _service_filter


@pytest.fixture
def logged_admin(client, db, user_factory):
    admin = user_factory(username='rootadmin', password='pass123', is_admin=True, teams='Admin')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(admin.id)
        sess['_fresh'] = True
    return client, admin


class TestCreateUser:
    def test_create_user_success(self, logged_admin):
        client, admin = logged_admin
        response = client.post('/admin/users/create', data={
            'username': 'newlocal', 'email': 'newlocal@test.com',
            'full_name': 'New Local', 'password': 'password123',
            'confirm_password': 'password123', 'teams': 'Chem',
        }, follow_redirects=False)
        assert response.status_code == 302
        user = db.session.scalars(db.select(User).where(User.username == 'newlocal')).first()
        assert user is not None
        assert user.is_ldap is False
        assert user.check_password('password123') is True

    def test_create_user_duplicate_username(self, logged_admin, user_factory):
        client, admin = logged_admin
        user_factory(username='existing')
        client.post('/admin/users/create', data={
            'username': 'existing', 'email': 'other@test.com',
            'password': 'password123', 'confirm_password': 'password123',
        })
        users = db.session.scalars(db.select(User).where(User.username == 'existing')).all()
        assert len(users) == 1

    def test_create_user_password_mismatch(self, logged_admin):
        client, admin = logged_admin
        client.post('/admin/users/create', data={
            'username': 'mismatch', 'email': 'mm@test.com',
            'password': 'password123', 'confirm_password': 'different',
        })
        assert db.session.scalars(db.select(User).where(User.username == 'mismatch')).first() is None

    def test_create_user_short_password(self, logged_admin):
        client, admin = logged_admin
        client.post('/admin/users/create', data={
            'username': 'shortpw', 'email': 'sp@test.com',
            'password': 'short', 'confirm_password': 'short',
        })
        assert db.session.scalars(db.select(User).where(User.username == 'shortpw')).first() is None

    def test_create_admin_user(self, logged_admin):
        client, admin = logged_admin
        client.post('/admin/users/create', data={
            'username': 'newadmin', 'email': 'na@test.com',
            'password': 'password123', 'confirm_password': 'password123', 'is_admin': 'on',
        })
        user = db.session.scalars(db.select(User).where(User.username == 'newadmin')).first()
        assert user.is_admin is True

    def test_create_user_duplicate_email_case_insensitive(self, logged_admin, user_factory):
        client, _ = logged_admin
        user_factory(username='owner', email='Taken@Test.com')
        client.post('/admin/users/create', data={
            'username': 'newbie', 'email': 'taken@test.com',   # même email, casse différente
            'full_name': 'New', 'password': 'password123', 'confirm_password': 'password123',
        })
        assert db.session.scalars(db.select(User).where(User.username == 'newbie')).first() is None

    def test_create_user_email_normalized(self, logged_admin, user_factory):
        client, _ = logged_admin
        client.post('/admin/users/create', data={
            'username': 'cased', 'email': '  Mixed@Case.COM ',   # espaces + casse
            'full_name': 'C', 'password': 'password123', 'confirm_password': 'password123',
        })
        u = db.session.scalars(db.select(User).where(User.username == 'cased')).first()
        assert u is not None
        assert u.email == 'mixed@case.com'


class TestEditUser:
    def test_edit_user_fields(self, logged_admin, user_factory):
        client, admin = logged_admin
        target = user_factory(username='editme', email='e@t.com', full_name='Old Name')
        response = client.post(f'/admin/users/{target.id}/edit', data={
            'username': 'edited', 'email': 'edited@t.com',
            'full_name': 'New Name', 'teams': 'Bio',
        }, follow_redirects=False)
        assert response.status_code == 302
        db.session.refresh(target)
        assert target.username == 'edited'
        assert target.teams == 'Bio'

    def test_edit_own_user_no_admin_change(self, logged_admin):
        client, admin = logged_admin
        client.post(f'/admin/users/{admin.id}/edit', data={
            'username': 'rootadmin', 'email': admin.email, 'is_admin': '',
        })
        db.session.refresh(admin)
        assert admin.is_admin is True

    def test_edit_local_user_password(self, logged_admin, user_factory):
        client, admin = logged_admin
        target = user_factory(username='pwuser', password='oldpass123', is_ldap=False, teams='Chem')
        client.post(f'/admin/users/{target.id}/edit', data={
            'username': 'pwuser', 'email': target.email, 'teams': 'Chem',
            'password': 'newpass456', 'confirm_password': 'newpass456',
        })
        db.session.refresh(target)
        assert target.check_password('newpass456') is True
        
    def test_edit_duplicate_email_rejected(self, logged_admin, user_factory):
        """Un email déjà pris par un AUTRE utilisateur est refusé (même casse)."""
        client, _ = logged_admin
        user_factory(username='mailowner', email='taken@test.com')
        target = user_factory(username='editme', email='free@test.com')
        r = client.post(f'/admin/users/{target.id}/edit', data={
            'username': 'editme', 'email': 'taken@test.com',
        })
        assert r.status_code in (302, 400)
        db.session.refresh(target)
        assert target.email == 'free@test.com'   # inchangé

    def test_edit_duplicate_email_case_insensitive(self, logged_admin, user_factory):
        """Même email en casse différente : refusé aussi."""
        client, _ = logged_admin
        user_factory(username='owner', email='Taken@Test.com')
        target = user_factory(username='editme2', email='free@test.com')
        client.post(f'/admin/users/{target.id}/edit', data={
            'username': 'editme2', 'email': 'tAKEN@test.COM',
        })
        db.session.refresh(target)
        assert target.email == 'free@test.com'

    def test_edit_keep_own_email_accepted(self, logged_admin, user_factory):
        """Rééditer un utilisateur SANS changer son email doit être accepté."""
        client, _ = logged_admin
        target = user_factory(username='selfmail', email='self@test.com')
        r = client.post(f'/admin/users/{target.id}/edit', data={
            'username': 'selfmail', 'email': 'self@test.com',   # identique
            'full_name': 'New Name',
        })
        assert r.status_code == 302   # pas d'erreur
        db.session.refresh(target)
        assert target.email == 'self@test.com'
        assert target.full_name == 'New Name'

    def test_edit_own_email_different_case_accepted(self, logged_admin, user_factory):
        """Garder son propre email avec une casse différente est accepté
        (exclusion User.id != user.id) et normalisé en minuscules."""
        client, _ = logged_admin
        target = user_factory(username='selfmail2', email='Self@Test.com')
        r = client.post(f'/admin/users/{target.id}/edit', data={
            'username': 'selfmail2', 'email': 'SELF@test.com',
        })
        assert r.status_code == 302
        db.session.refresh(target)
        assert target.email == 'self@test.com'


class TestDeleteUser:
    def test_delete_local_user(self, logged_admin, user_factory):
        client, admin = logged_admin
        target = user_factory(username='todelete', is_ldap=False)
        response = client.post(f'/admin/users/{target.id}/delete', follow_redirects=False)
        assert response.status_code == 302
        assert db.session.get(User, target.id) is None

    def test_cannot_delete_ldap_user(self, logged_admin, user_factory):
        client, admin = logged_admin
        target = user_factory(username='ldapdel', is_ldap=True)
        client.post(f'/admin/users/{target.id}/delete')
        assert db.session.get(User, target.id) is not None

    def test_delete_reattributes_samples(self, logged_admin, user_factory, sample_factory):
        client, admin = logged_admin
        target = user_factory(username='sampleowner', is_ldap=False)
        sample = sample_factory(user=target, analysis_type='ms', reference='REAT-1')
        client.post(f'/admin/users/{target.id}/delete')
        db.session.refresh(sample)
        assert sample.user_id == admin.id


class TestUsersListFilters:
    def test_filter_by_role_admin(self, logged_admin, user_factory):
        client, admin = logged_admin
        user_factory(username='adm2', is_admin=True)
        response = client.get('/admin/users?role=admin')
        assert response.status_code in (200, 302)

    def test_filter_by_type_local(self, logged_admin, user_factory):
        client, admin = logged_admin
        user_factory(username='local1', is_ldap=False)
        response = client.get('/admin/users?type=local')
        assert response.status_code in (200, 302)

    def test_search_filter(self, logged_admin):
        client, admin = logged_admin
        response = client.get('/admin/users?search=root')
        assert response.status_code in (200, 302)

    def test_sort_by_samples(self, logged_admin, user_factory, sample_factory):
        client, admin = logged_admin
        u = user_factory(username='withsample')
        sample_factory(user=u, analysis_type='ms')
        response = client.get('/admin/users?sort=samples&order=desc')
        assert response.status_code in (200, 302)


class TestServiceFilter:
    def test_service_admin_filters(self, app, db, user_factory):
        ms_admin = user_factory(username='msadm', admin_service='ms')
        with app.test_request_context():
            with patch('app.routes.admin_routes.current_user', ms_admin):
                stmt = _service_filter(db.select(Sample))
                compiled = str(stmt.compile(compile_kwargs={'literal_binds': True}))
                assert 'ms' in compiled
                

class TestDuplicateEmail:
    def test_create_user_duplicate_email(self, logged_admin, user_factory):
        client, _ = logged_admin
        user_factory(username='mailowner', email='taken@test.com')
        r = client.post('/admin/users/create', data={
            'username': 'newbie', 'email': 'taken@test.com',
            'full_name': 'New', 'password': 'password123',
            'confirm_password': 'password123',
        })
        assert r.status_code in (302, 400)
        assert db.session.scalars(
            db.select(User).where(User.username == 'newbie')).first() is None

    def test_edit_user_duplicate_email(self, logged_admin, user_factory):
        client, _ = logged_admin
        user_factory(username='mailowner', email='taken@test.com')
        target = user_factory(username='editme2', email='free@test.com')
        client.post(f'/admin/users/{target.id}/edit', data={
            'username': 'editme2', 'email': 'taken@test.com',
        })
        db.session.refresh(target)
        assert target.email == 'free@test.com'   # inchangé