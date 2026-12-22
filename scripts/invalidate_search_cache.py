from redis import Redis
from app.config import config

r = Redis.from_url(config.CELERY_RESULT_BACKEND)
keys = list(r.scan_iter('search:*'))
if keys:
    r.delete(*keys)
    print(f'{len(keys)} clé(s) supprimée(s)')