import pytest

from app.tasks.search_structure import search_by_substructure, invalidate_search_cache


@pytest.fixture(autouse=True)
def _celery_eager(app):
    from app.tasks.celery_app import celery
    celery.conf.update(task_always_eager=True, task_eager_propagates=True)
    yield


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    import redis
    from tests.helpers import FakeRedis  # voir helpers ci-dessous
    fake = FakeRedis()
    monkeypatch.setattr(redis.Redis, 'from_url', classmethod(lambda cls, url, **kw: fake))
    return fake


def _run(smarts, analysis_type=None, cache_key=None):
    return search_by_substructure.delay(smarts, analysis_type, cache_key=cache_key).get()


def test_search_matches_aromatic_ring(app, db, sample_factory, user_factory):
    u = user_factory()
    sample_factory(u, smiles='c1ccccc1O', reference='PHENOL')
    sample_factory(u, smiles='CCO', reference='ETOH')
    res = _run('c1ccccc1')
    assert res['ok'] is True
    assert res['found'] == 1
    assert res['results'][0]['reference'] == 'PHENOL'
    assert len(res['results'][0]['hit_ats']) == 6


def test_search_no_match(app, db, sample_factory, user_factory):
    sample_factory(user_factory(), smiles='CCO', reference='ETOH')
    res = _run('c1ccccc1')
    assert res['ok'] is True and res['found'] == 0 and res['results'] == []


def test_invalid_smarts(app):
    res = _run('[[[not a smarts')
    assert res['ok'] is False and 'error' in res


def test_analysis_type_filter(app, db, sample_factory, user_factory):
    u = user_factory()
    sample_factory(u, analysis_type='ms', smiles='c1ccccc1', reference='MS1')
    sample_factory(u, analysis_type='nmr', smiles='c1ccccc1', reference='NMR1')
    res = _run('c1ccccc1', analysis_type='nmr')
    assert [r['reference'] for r in res['results']] == ['NMR1']


def test_result_written_to_redis_cache(app, db, sample_factory, user_factory, fake_redis):
    sample_factory(user_factory(), smiles='c1ccccc1', reference='BENZENE')
    res = _run('c1ccccc1', cache_key='abc123')
    assert res['ok'] is True
    assert 'search:result:abc123' in fake_redis.store


def test_invalidate_search_cache(app, fake_redis):
    fake_redis.store['search:result:x'] = b'{}'
    fake_redis.store['search:lock:y'] = b'z'
    invalidate_search_cache()
    assert 'search:result:x' not in fake_redis.store
    assert 'search:lock:y' in fake_redis.store