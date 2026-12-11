"""
Tests pour l'authentification LDAP de app.auth (lignes 103-145) avec mocks ldap3.
"""

import pytest
from unittest.mock import patch, MagicMock

from app.auth import dap_auth
from app.models import db, User


class TestAuthenticateLDAP:
    """authenticate : branche LDAP (lignes 103-145)."""

    def _mock_ldap_entry(self, username='ldapuser', email='ldap@t.com', cn='LDAP User'):
        entry = MagicMock()
        entry.entry_dn = f'cn={username},ou=users,dc=test,dc=com'
        entry.__contains__ = lambda self, key: key in ('cn', 'mail', 'uid', 'ou')
        entry.__getitem__ = lambda self, key: MagicMock(value={
            'cn': cn, 'mail': email, 'uid': username, 'ou': 'Chemistry'
        }[key])
        return entry

    def test_ldap_bind_connection_fails(self, db):
        """Connexion bind échoue -> None."""
        with patch.object(dap_auth, '_create_bind_connection', return_value=None):
            assert dap_auth.authenticate('someone', 'pass') is None

    def test_ldap_bind_not_bound(self, db):
        conn = MagicMock()
        conn.bound = False
        with patch.object(dap_auth, '_create_bind_connection', return_value=conn):
            assert dap_auth.authenticate('someone', 'pass') is None

    def test_ldap_user_not_found(self, db, app):
        conn = MagicMock()
        conn.bound = True
        conn.entries = []
        with app.app_context(), \
             patch.object(dap_auth, '_create_bind_connection', return_value=conn):
            assert dap_auth.authenticate('ghost', 'pass') is None
            conn.unbind.assert_called()

    def test_ldap_auth_success_creates_user(self, db, app):
        """Authentification LDAP réussie -> crée l'utilisateur en base."""
        bind_conn = MagicMock()
        bind_conn.bound = True
        bind_conn.entries = [self._mock_ldap_entry('newldap')]
        user_conn = MagicMock()
        user_conn.bound = True

        with app.app_context(), \
             patch.object(dap_auth, '_create_bind_connection', return_value=bind_conn), \
             patch.object(dap_auth, '_create_server'), \
             patch('app.auth.Connection', return_value=user_conn), \
             patch.object(dap_auth, 'user_attributes', ['cn', 'mail', 'uid']), \
             patch.object(dap_auth, 'team_attribute', 'ou'):
            app.config['ADMIN_USERS'] = []
            app.config['SERVICES'] = {}
            result = dap_auth.authenticate('newldap', 'ldappass')
            assert result is not None
            assert result.username == 'newldap'
            assert result.email == 'ldap@t.com'
            assert result.is_ldap is True
            user_conn.unbind.assert_called()
            bind_conn.unbind.assert_called()

    def test_ldap_auth_wrong_password(self, db, app):
        """Mot de passe LDAP incorrect -> None."""
        from ldap3.core.exceptions import LDAPException
        bind_conn = MagicMock()
        bind_conn.bound = True
        bind_conn.entries = [self._mock_ldap_entry('badpw')]

        with app.app_context(), \
             patch.object(dap_auth, '_create_bind_connection', return_value=bind_conn), \
             patch.object(dap_auth, '_create_server'), \
             patch('app.auth.Connection', side_effect=LDAPException("invalid credentials")), \
             patch.object(dap_auth, 'user_attributes', ['cn', 'mail', 'uid']), \
             patch.object(dap_auth, 'team_attribute', 'ou'):
            app.config['ADMIN_USERS'] = []
            app.config['SERVICES'] = {}
            assert dap_auth.authenticate('badpw', 'wrong') is None

    def test_ldap_general_exception_returns_none(self, db, app):
        """Exception générale pendant l'auth LDAP -> None."""
        with app.app_context(), \
             patch.object(dap_auth, '_create_bind_connection', side_effect=Exception("network error")):
            assert dap_auth.authenticate('anyone', 'pass') is None

    def test_ldap_updates_existing_user(self, db, app, user_factory):
        """Un utilisateur LDAP existant (avec ldap_dn) est mis à jour, pas recréé."""
        existing = user_factory(username='existingldap', email='old@t.com', is_ldap=True)
        existing.ldap_dn = 'cn=existingldap,ou=users,dc=test,dc=com'
        db.session.commit()
        bind_conn = MagicMock()
        bind_conn.bound = True
        bind_conn.entries = [self._mock_ldap_entry('existingldap', email='new@t.com')]
        user_conn = MagicMock()
        user_conn.bound = True

        with app.app_context(), \
             patch.object(dap_auth, '_create_bind_connection', return_value=bind_conn), \
             patch.object(dap_auth, '_create_server'), \
             patch('app.auth.Connection', return_value=user_conn), \
             patch.object(dap_auth, 'user_attributes', ['cn', 'mail', 'uid']), \
             patch.object(dap_auth, 'team_attribute', 'ou'):
            app.config['ADMIN_USERS'] = []
            app.config['SERVICES'] = {}
            result = dap_auth.authenticate('existingldap', 'pass')
            assert result is not None
            assert result.id == existing.id
            assert result.email == 'new@t.com'


class TestLDAPInit:
    """init_app et test_connection."""

    def test_test_connection_success(self, app):
        conn = MagicMock()
        conn.bound = True
        with app.app_context(), \
             patch.object(dap_auth, '_create_bind_connection', return_value=conn):
            assert dap_auth.test_connection() is True
            conn.unbind.assert_called_once()

    def test_test_connection_no_conn(self, app):
        with app.app_context(), \
             patch.object(dap_auth, '_create_bind_connection', return_value=None):
            assert dap_auth.test_connection() is False

    def test_test_connection_exception(self, app):
        with app.app_context(), \
             patch.object(dap_auth, '_create_bind_connection', side_effect=Exception("down")):
            assert dap_auth.test_connection() is False