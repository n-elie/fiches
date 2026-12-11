"""
Tests pour app.auth.LDAPAuth
Vérifie la récupération d'utilisateurs et la logique admin de service.
L'authentification LDAP réelle est mockée.
"""

import pytest
from unittest.mock import patch, MagicMock

from app.auth import LDAPAuth, dap_auth
from app.models import db, User


class TestGetUserByUsername:
    """get_user_by_username : recherche par nom d'utilisateur."""

    def test_existing_user(self, db, user_factory):
        user_factory(username='alice')
        result = dap_auth.get_user_by_username('alice')
        assert result is not None
        assert result.username == 'alice'

    def test_nonexistent_user(self, db):
        assert dap_auth.get_user_by_username('nobody') is None

    def test_returns_first_match(self, db, user_factory):
        user_factory(username='bob')
        result = dap_auth.get_user_by_username('bob')
        assert result.id is not None


class TestGetUserById:
    """get_user_by_id : recherche par ID."""

    def test_existing_user(self, db, user_factory):
        user = user_factory(username='charlie')
        result = dap_auth.get_user_by_id(user.id)
        assert result is not None
        assert result.username == 'charlie'

    def test_nonexistent_id(self, db):
        assert dap_auth.get_user_by_id(99999) is None


class TestAdminServiceFor:
    """_admin_service_for : détermine le service admin d'un utilisateur."""

    def test_global_admin_returns_none(self, app):
        with app.app_context():
            app.config['ADMIN_USERS'] = ['bigadmin']
            app.config['SERVICES'] = {'ms': {'admin_users': ['msadmin']}, 'nmr': {}}
            assert dap_auth._admin_service_for('bigadmin') is None

    def test_ms_service_admin(self, app):
        with app.app_context():
            app.config['ADMIN_USERS'] = []
            app.config['SERVICES'] = {'ms': {'admin_users': ['msadmin']}, 'nmr': {'admin_users': ['nmradmin']}}
            assert dap_auth._admin_service_for('msadmin') == 'ms'
            assert dap_auth._admin_service_for('nmradmin') == 'nmr'

    def test_regular_user_returns_none(self, app):
        with app.app_context():
            app.config['ADMIN_USERS'] = []
            app.config['SERVICES'] = {'ms': {'admin_users': []}, 'nmr': {}}
            assert dap_auth._admin_service_for('regular') is None


class TestAuthenticateLocalUser:
    """authenticate : compte local (sans LDAP)."""

    def test_empty_username_returns_none(self, db):
        assert dap_auth.authenticate('', 'password') is None

    def test_empty_password_returns_none(self, db):
        assert dap_auth.authenticate('user', '') is None

    def test_local_user_success(self, db, user_factory):
        user_factory(username='localuser', password='secret', is_ldap=False)
        result = dap_auth.authenticate('localuser', 'secret')
        assert result is not None
        assert result.username == 'localuser'

    def test_local_user_wrong_password(self, db, user_factory):
        user_factory(username='localuser2', password='secret', is_ldap=False)
        assert dap_auth.authenticate('localuser2', 'wrong') is None

    def test_nonexistent_user_falls_through_to_ldap(self, db):
        with patch.object(dap_auth, '_create_bind_connection', return_value=None):
            assert dap_auth.authenticate('ghost', 'pass') is None


class TestSyncUserToDb:
    """_sync_user_to_db : création/mise à jour d'un utilisateur LDAP."""

    def test_create_new_user(self, app, db):
        with app.app_context():
            app.config['ADMIN_USERS'] = ['admin']
            app.config['SERVICES'] = {}
            user_info = {'email': 'new@t.com', 'full_name': 'New User', 'teams': ['Chem']}
            user = dap_auth._sync_user_to_db('newuser', user_info, 'cn=newuser,dc=test')
            assert user.id is not None
            assert user.username == 'newuser'
            assert user.email == 'new@t.com'
            assert user.full_name == 'New User'
            assert user.teams == 'Chem'
            assert user.is_ldap is True

    def test_update_existing_user(self, app, db, user_factory):
        existing = user_factory(username='existing', email='old@t.com')
        with app.app_context():
            app.config['ADMIN_USERS'] = []
            app.config['SERVICES'] = {}
            user_info = {'email': 'new@t.com', 'full_name': 'Updated', 'teams': ['Bio', 'Chem']}
            user = dap_auth._sync_user_to_db('existing', user_info, 'cn=existing,dc=test')
            assert user.id == existing.id
            assert user.email == 'new@t.com'
            assert user.full_name == 'Updated'
            assert user.teams == 'Bio, Chem'

    def test_admin_user_flag(self, app, db):
        with app.app_context():
            app.config['ADMIN_USERS'] = ['root']
            app.config['SERVICES'] = {}
            user_info = {'email': 'root@t.com', 'full_name': 'Root', 'teams': []}
            user = dap_auth._sync_user_to_db('root', user_info, 'cn=root,dc=test')
            assert user.is_admin is True


class TestParseUserData:
    """_parse_user_data : extraction des attributs LDAP."""

    def test_parse_standard_attributes(self, app):
        with app.app_context():
            app.config['LDAP_USER_ATTRIBUTES'] = ['cn', 'mail', 'uid']
            app.config['LDAP_TEAM_ATTRIBUTE'] = 'ou'
            entry = MagicMock()
            entry.__contains__ = lambda self, key: key in ('cn', 'mail', 'uid', 'ou')
            entry.__getitem__ = lambda self, key: MagicMock(value={
                'cn': 'John Doe', 'mail': 'john@t.com', 'uid': 'jdoe', 'ou': 'Chemistry'
            }[key])
            dap_auth.user_attributes = ['cn', 'mail', 'uid']
            dap_auth.team_attribute = 'ou'
            info = dap_auth._parse_user_data(entry)
            assert info.get('full_name') == 'John Doe'
            assert info.get('email') == 'john@t.com'
            assert info.get('username') == 'jdoe'
            assert info.get('teams') == ['Chemistry']