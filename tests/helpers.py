import fnmatch


class FakeRedis:
    """Redis en mémoire pour les tests (évite une dépendance fakeredis)."""

    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def setex(self, key, ttl, value):
        self.store[key] = value.encode() if isinstance(value, str) else value

    def delete(self, *keys):
        n = 0
        for k in keys:
            if self.store.pop(k, None) is not None:
                n += 1
        return n

    def scan_iter(self, pattern='*'):
        return [k for k in list(self.store) if fnmatch.fnmatch(k, pattern)]

    def llen(self, key):
        v = self.store.get(key)
        return len(v) if isinstance(v, list) else 0