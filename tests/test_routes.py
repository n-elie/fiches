"""
Tests d'intégration des routes Flask.
Utilise le client de test Flask pour simuler des requêtes HTTP.
"""

import pytest
from unittest.mock import patch, MagicMock
from flask_login import login_user

from app.models import db, User, SampleStatus


class TestPublicRoutes:
    """Routes accessibles sans authentification."""

    def test_login_page_get(self, client):
        response = client.get('/login')
        assert response.status_code == 200

    def test_404_page(self, client):
        response = client.get('/nonexistent-page-xyz')
        assert response.status_code == 404

    def test_set_language_en(self, client):
        response = client.get('/lang/en', follow_redirects=False)
        assert response.status_code in (302, 200)

    def test_set_language_fr(self, client):
        response = client.get('/lang/fr', follow_redirects=False)
        assert response.status_code in (302, 200)

    def test_set_language_invalid(self, client):
        response = client.get('/lang/xx', follow_redirects=False)
        assert response.status_code in (302, 200)


class TestSecurityHeaders:
    """Vérifie la présence des en-têtes de sécurité."""

    def test_x_content_type_options(self, client):
        response = client.get('/login')
        assert response.headers.get('X-Content-Type-Options') == 'nosniff'

    def test_x_frame_options(self, client):
        response = client.get('/login')
        assert response.headers.get('X-Frame-Options') == 'SAMEORIGIN'

    def test_content_security_policy(self, client):
        response = client.get('/login')
        csp = response.headers.get('Content-Security-Policy', '')
        assert "default-src 'self'" in csp


class TestLogin:
    """Tests du flux de connexion."""

    def test_login_post_empty_fields(self, client):
        response = client.post('/login', data={}, follow_redirects=True)
        assert response.status_code == 200

    def test_login_post_invalid_username_format(self, client):
        response = client.post('/login', data={
            'username': '<script>alert(1)</script>',
            'password': 'pass',
        }, follow_redirects=True)
        assert response.status_code == 200

    def test_login_success_local_user(self, client, db, user_factory):
        user_factory(username='testlogin', password='secret123', is_ldap=False)
        with patch('app.routes.auth_routes.dap_auth.authenticate') as mock_auth:
            from app.models import User as UserModel
            user = db.session.scalars(db.select(UserModel).filter_by(username='testlogin')).first()
            mock_auth.return_value = user
            response = client.post('/login', data={
                'username': 'testlogin',
                'password': 'secret123',
            }, follow_redirects=False)
            assert response.status_code == 302

    def test_login_failure(self, client):
        with patch('app.routes.auth_routes.dap_auth.authenticate', return_value=None):
            response = client.post('/login', data={
                'username': 'nobody',
                'password': 'wrong',
            }, follow_redirects=True)
            assert response.status_code == 200


class TestProtectedRoutes:
    """Routes nécessitant une authentification."""

    def test_logout_requires_login(self, client):
        response = client.get('/logout', follow_redirects=False)
        assert response.status_code == 302

    def test_admin_requires_login(self, client):
        response = client.get('/admin', follow_redirects=False)
        assert response.status_code in (302, 404)


class TestAuthenticatedRoutes:
    """Routes avec un utilisateur connecté (via login_user dans le contexte)."""

    @pytest.fixture
    def logged_in_client(self, client, db, user_factory):
        user = user_factory(username='authuser', password='pass123')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        return client, user

    def test_logout_when_logged_in(self, logged_in_client):
        client, user = logged_in_client
        response = client.get('/logout', follow_redirects=False)
        assert response.status_code == 302

    def test_user_samples_page(self, logged_in_client):
        client, user = logged_in_client
        response = client.get('/')
        assert response.status_code in (200, 302)