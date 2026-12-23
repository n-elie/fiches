"""
Tests de la recherche par sous-structure (routes admin) :
démarrage, polling, cache Redis, filtres, images, supervision.
"""

import pytest


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    """Remplace Redis par un fake en mémoire (routes + tâche)."""
    import redis
    from tests.helpers import FakeRedis
    fake = FakeRedis()
    monkeypatch.setattr(redis.Redis, 'from_url', classmethod(lambda cls, url, **kw: fake))
    yield fake


@pytest.fixture
def logged_admin(client, db, user_factory):
    admin = user_factory(username='rootadmin', password='pass123', is_admin=True, teams='Admin')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(admin.id)
        sess['_fresh'] = True
    return client, admin


@pytest.fixture
def logged_user(client, db, user_factory):
    user = user_factory(username='plainuser', password='pass123')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True
    return client, user


def _results_of(data):
    """Extrait les résultats d'une réponse de statut (SUCCESS ou PROGRESS en eager)."""
    return (data.get('result') or {}).get('results') or (data.get('meta') or {}).get('results') or []


def test_start_requires_admin(client, db, logged_user):
    c, _ = logged_user
    r = c.post('/admin/search-structure/start', json={'smarts': 'c1ccccc1'})
    assert r.status_code in (302, 403)


def test_start_empty_smarts_400(logged_admin):
    c, _ = logged_admin
    r = c.post('/admin/search-structure/start', json={'smarts': ''})
    assert r.status_code == 400


def test_start_and_status_flow(logged_admin, db, user_factory, sample_factory):
    c, _ = logged_admin
    sample_factory(user_factory(), smiles='c1ccccc1O', reference='PHENOL')
    r = c.post('/admin/search-structure/start', json={'smarts': 'c1ccccc1'})
    assert r.status_code == 200
    task_id = r.get_json()['task_id']
    data = c.get(f'/admin/search-structure/status/{task_id}').get_json()
    assert [x['reference'] for x in _results_of(data)] == ['PHENOL']


def test_search_start_has_rate_limit(logged_admin, app, db, user_factory, sample_factory):
    """Au-delà de SEARCH_STRUCTURE_RATE_LIMIT, /admin/search-structure/start renvoie 429."""
    from app import limiter
    from limits.storage import MemoryStorage
    client, _ = logged_admin
    sample_factory(user_factory(), smiles='c1ccccc1', reference='BENZENE')

    app.config['SEARCH_STRUCTURE_RATE_LIMIT'] = '2 per minute'
    limiter._storage = MemoryStorage()   # remplace le stockage Redis par de la mémoire
    limiter.reset()
    codes = [client.post('/admin/search-structure/start',
                         json={'smarts': 'c1ccccc1'}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_status_foreign_task_403(logged_admin):
    c, _ = logged_admin
    r = c.get('/admin/search-structure/status/00000000-0000-0000-0000-000000000000')
    assert r.status_code == 403


def test_start_uses_cache_on_second_call(logged_admin, db, user_factory, sample_factory):
    c, _ = logged_admin
    sample_factory(user_factory(), smiles='c1ccccc1', reference='BENZENE')
    r1 = c.post('/admin/search-structure/start', json={'smarts': 'c1ccccc1'})
    assert r1.get_json().get('task_id')
    r2 = c.post('/admin/search-structure/start', json={'smarts': 'c1ccccc1'})
    data = r2.get_json()
    assert data.get('cached') is True
    assert data['task_id'] is None
    assert data['results']['results'][0]['reference'] == 'BENZENE'


def test_type_filter(logged_admin, db, user_factory, sample_factory):
    c, _ = logged_admin
    u = user_factory()
    sample_factory(u, analysis_type='ms', smiles='c1ccccc1', reference='MS1')
    sample_factory(u, analysis_type='nmr', smiles='c1ccccc1', reference='NMR1')
    r = c.post('/admin/search-structure/start', json={'smarts': 'c1ccccc1', 'type': 'nmr'})
    task_id = r.get_json()['task_id']
    data = c.get(f'/admin/search-structure/status/{task_id}').get_json()
    assert [x['reference'] for x in _results_of(data)] == ['NMR1']


def test_service_admin_limited_to_own_service(client, db, user_factory, sample_factory):
    ms_admin = user_factory(username='msadmin', is_admin=False, admin_service='ms')
    with client.session_transaction() as sess:
        sess['_user_id'] = str(ms_admin.id)
        sess['_fresh'] = True
    u = user_factory()
    sample_factory(u, analysis_type='ms', smiles='c1ccccc1', reference='MS1')
    sample_factory(u, analysis_type='nmr', smiles='c1ccccc1', reference='NMR1')
    r = client.post('/admin/search-structure/start', json={'smarts': 'c1ccccc1'})
    assert r.status_code == 200          # admin de service admis
    task_id = r.get_json()['task_id']
    data = client.get(f'/admin/search-structure/status/{task_id}').get_json()
    refs = [x['reference'] for x in _results_of(data)]
    assert refs == ['MS1']               # jamais NMR1 : périmètre restreint au service


def test_image_route(logged_admin, app, db, tmp_path, user_factory, sample_factory):
    c, _ = logged_admin
    s = sample_factory(user_factory(), smiles='c1ccccc1O', reference='PHENOL')
    app.static_folder = str(tmp_path / 'static')   # cache PNG hors du dépôt
    import os
    os.makedirs(app.static_folder, exist_ok=True)
    r = c.get(f'/admin/search-structure/image/{s.id}?match=0,1,2&size=300')
    assert r.status_code == 200
    assert r.headers['Content-Type'] == 'image/png'
    assert r.data[:8] == b'\x89PNG\r\n\x1a\n'


def test_queue_status_admin_ok(app, logged_admin, user_factory):
    c, u = logged_admin
    r = c.get('/admin/search-queue/status')
    assert u.is_admin == True
    assert r.status_code == 200
    assert 'queue_length' in r.get_json()

def test_queue_status_admin_only(app, client, user_factory):
    u = user_factory()
    assert u.is_admin == False
    r2 = client.get('/admin/search-queue/status')
    assert r2.status_code in (302, 403)