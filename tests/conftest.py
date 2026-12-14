"""
Fixtures pytest pour l'application ASAP.

Fournit une application Flask de test isolée (SQLite en mémoire),
un client HTTP, et des fabriques d'objets (utilisateurs, échantillons).

Note : rdkit.Chem.Draw nécessite des bibliothèques système (libXrender)
qui peuvent être absentes en environnement CI. On mocke ce module avant
l'import de l'application.
"""

import os
import sys
import types
import tempfile
import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

# --- Config de test : ASAP_CONFIG_PATH pointe vers tests/config.toml ---
os.environ['ASAP_CONFIG_PATH'] = os.path.join(os.path.dirname(__file__), 'config.toml')

# --- Silence les logs verbeux de pyopenms (OpenMS) pendant les tests ---
import pyopenms as _oms
_oms.LogConfigHandler.getInstance().setLogLevel('ERROR')


@pytest.fixture(autouse=True)
def _clean_celery_locks(app):
    """Supprime le lock des tâches Celery avant/après chaque test (dépend de `app`
    pour garantir que le broker est déjà en mémoire)."""
    from app.tasks.celery_app import celery as celery_app
    from app.tasks.download_spectra import LOCK_KEY
    try:
        celery_app.backend.client.delete(LOCK_KEY)
    except Exception:
        pass
    yield
    try:
        celery_app.backend.client.delete(LOCK_KEY)
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _no_real_mzml_parsing():
    """Désactive le vrai parsing C++ des fichiers mzML pendant les tests."""
    with patch('app.utils.data_processing.oms.MzMLFile') as mock_cls:
        mock_cls.return_value.load.side_effect = RuntimeError('mzML parsing disabled in tests')
        yield


# --- Mock de rdkit.Chem.Draw si les libs système sont absentes ---
try:
    from rdkit.Chem import Draw  # noqa: F401
except ImportError:
    mock_draw = types.ModuleType('rdkit.Chem.Draw')
    mock_draw.MolToImage = MagicMock(return_value=MagicMock())
    sys.modules['rdkit.Chem.Draw'] = mock_draw

# --- Mock de weasyprint si libgobject est absent ---
try:
    import weasyprint  # noqa: F401
except OSError:
    mock_weasy = types.ModuleType('weasyprint')
    mock_weasy.HTML = MagicMock()
    mock_weasy.CSS = MagicMock()
    sys.modules['weasyprint'] = mock_weasy

from app import create_app
from app.models import db as _db, User, Sample, MSSample, NMRSample, SampleStatus


@pytest.fixture(scope='function')
def app():
    """Application Flask configurée pour les tests (SQLite en mémoire)."""
    test_config = {
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:',
        'SQLALCHEMY_TRACK_MODIFICATIONS': False,
        'SECRET_KEY': 'test-secret-key',
        'WTF_CSRF_ENABLED': False,
        'BABEL_DEFAULT_LOCALE': 'en',
        'BABEL_SUPPORTED_LOCALES': ['en', 'fr'],
        'ALLOWED_EXTENSIONS': {'cdx', 'cdxml', 'mol', 'sdf'},
        'SAMPLES_PER_PAGE': 20,
        'USER_PER_PAGE': 20,
        # NE PAS écraser SERVICES ici : on garde celles de config.toml
        # qui contiennent name, solvents, stabilities, etc.
        'CELERY_BROKER_URL': 'memory://',
        'CELERY_RESULT_BACKEND': 'cache+memory://',
        'RATELIMIT_ENABLED': False,
        'RATELIMIT_STORAGE_URI': 'memory://',
        'DEBUG': False,
        'SERVER_NAME': 'localhost',
        'BASE_URL': 'http://localhost',
        'LDAP_SERVER': 'ldap://localhost:389',
        'LDAP_BASE_DN': 'dc=test,dc=com',
        'LDAP_BIND_DN': 'cn=admin,dc=test,dc=com',
        'LDAP_BIND_PASSWORD': 'test',
        'LDAP_USER_SEARCH_BASE': 'ou=users,dc=test,dc=com',
        'LDAP_USER_ATTRIBUTES': ['cn', 'mail', 'uid'],
        'LDAP_TEAM_ATTRIBUTE': 'ou',
        'LOGIN_RATE_LIMIT': '100 per minute',
        'FORMULAS_RATE_LIMIT': '100 per minute',
        'PDF_RATE_LIMIT': '100 per minute',
    }

    with patch('app.auth.LDAPAuth.test_connection', return_value=True):
        app = create_app()

    # Garde-fou : les tests ne doivent JAMAIS toucher une vraie base de données.
    uri = app.config['SQLALCHEMY_DATABASE_URI']
    assert uri == 'sqlite:///:memory:', (
        f"Refus de lancer les tests : SQLALCHEMY_DATABASE_URI={uri!r} "
        f"n'est pas une base SQLite en mémoire. Vérifiez tests/config.toml."
    )

    app.config.update(test_config)
    assert app.config['SQLALCHEMY_DATABASE_URI'] == 'sqlite:///:memory:'

    # L'objet celery est créé à l'import avec le broker Redis du TOML :
    # on force broker/backend en mémoire (dans ce fixture, après les mocks rdkit).
    from app.tasks.celery_app import celery as _celery_app
    _celery_app.conf.update(
        broker_url='memory://',
        result_backend='cache+memory://',
    )

    with app.app_context():
        _db.create_all()
        yield app
        _db.session.remove()
        _db.drop_all()


@pytest.fixture(scope='function')
def db(app):
    """Base de données propre pour chaque test."""
    with app.app_context():
        _db.create_all()
        yield _db
        _db.session.remove()
        _db.drop_all()


@pytest.fixture(scope='function')
def client(app, db):
    """Client HTTP Flask pour simuler les requêtes."""
    return app.test_client()


@pytest.fixture
def user_factory(db):
    """Fabrique d'utilisateurs de test."""
    counter = {'n': 0}

    def _create(username=None, email=None, is_admin=False, admin_service=None,
                is_ldap=False, password='testpass123', full_name='Test User', teams=None):
        counter['n'] += 1
        uname = username or f'user{counter["n"]}'
        mail = email or f'{uname}@test.com'
        user = User(
            username=uname,
            email=mail,
            full_name=full_name,
            teams=teams,
            is_admin=is_admin,
            admin_service=admin_service,
            is_ldap=is_ldap,
            ldap_dn=None if is_ldap else '',
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        return user

    return _create


@pytest.fixture
def sample_factory(db, user_factory):
    """Fabrique d'échantillons de test."""
    def _create(user=None, analysis_type='ms', reference=None, status=SampleStatus.pending, **kwargs):
        if user is None:
            user = user_factory()
        ref = reference or f'REF-{id(object())}'
        cls = MSSample if analysis_type == 'ms' else NMRSample
        if analysis_type == 'nmr' and 'frequency' not in kwargs:
            kwargs['frequency'] = 400
        sample = cls(
            user_id=user.id,
            analysis_type=analysis_type,
            reference=ref,
            quantity=kwargs.pop('quantity', 1.5),
            status=status,
            **kwargs
        )
        db.session.add(sample)
        db.session.commit()
        return sample

    return _create