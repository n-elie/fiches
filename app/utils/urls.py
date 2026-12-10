from urllib.parse import urlparse

from flask import redirect, request, url_for


def safe_redirect_back(fallback: str, **url_kwargs):
    """Redirige vers le Referer uniquement s'il pointe vers cette application
    (même hôte, ou chemin relatif interne), sinon vers l'endpoint de repli.

    Protège contre les open redirects (Referer contrôlé par le client)
    et contre les URL protocol-relative ('//evil.com')."""
    
    ref = request.referrer or ''
    parsed = urlparse(ref)
    if parsed.netloc == request.host:
        return redirect(ref)
    if ref.startswith('/') and not ref.startswith('//'):
        return redirect(ref)
    return redirect(url_for(fallback, **url_kwargs))
    
def safe_next_url(fallback: str, **url_kwargs):
    """Redirige vers request.args['next'] (ajouté par Flask-Login aux liens /login?next=...)
    uniquement si c'est un chemin interne à cette application, sinon vers l'endpoint de repli.

    Protège contre les open redirects : URL absolue externe, protocol-relative ('//evil.com')
    ou commençant par '/\\' (interprété comme '//' par les navigateurs)."""

    next_url = request.values.get('next', '')   # query string (GET) ou champ de formulaire (POST)
    parsed = urlparse(next_url)
    if (next_url.startswith('/')
            and next_url[1:2] not in ('/', '\\')
            and not parsed.netloc
            and not parsed.scheme):
        return redirect(next_url)
    return redirect(url_for(fallback, **url_kwargs))