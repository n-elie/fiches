import logging
import smtplib
from email.message import EmailMessage

import redis
from flask import current_app
from ..models import db, User

logger = logging.getLogger(__name__)

ERROR_MAIL_TTL = 3600  # 1 mail d'erreur max par tâche et par heure

def _redis_client():
    # même instance Redis que le broker Celery (config [celery])
    return redis.Redis.from_url(current_app.config['CELERY_BROKER_URL'], decode_responses=True)

def send_mail(to_addr: str, subject: str, body: str, html: str | None = None):
    """Envoie un mail via le serveur SMTP configuré ([mail] dans config.toml).
    Si html est fourni, le mail est multipart : texte + alternative HTML."""
    cfg = current_app.config
    msg = EmailMessage()
    msg['From'] = cfg['MAIL_FROM']
    msg['To'] = to_addr
    msg['Subject'] = subject
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype='html')
    with smtplib.SMTP(cfg['MAIL_HOST'], cfg['MAIL_PORT'], timeout=30) as smtp:
        if cfg['MAIL_USE_TLS']:
            smtp.starttls()
        if cfg['MAIL_USERNAME']:
            smtp.login(cfg['MAIL_USERNAME'], cfg['MAIL_PASSWORD'])
        smtp.send_message(msg)

def send_mail_to_admins(subject: str, body: str, error_key: str | None = None):
    """Envoie un mail aux administrateurs si [mail] est activé.

    error_key : si fourni, antispam Redis — un seul mail pour cette clé par TTL
    (ex. error_key=f"task-error:{task_name}").
    """
    cfg = current_app.config
    if not cfg.get('MAIL_ENABLED'):
        return False

    if error_key is not None:
        try:
            if not _redis_client().setnx(error_key, '1'):
                logger.info("Erreur déjà notifiée récemment (clé %s) : pas de mail.", error_key)
                return False
            _redis_client().expire(error_key, ERROR_MAIL_TTL)
        except redis.RedisError as e:
            logger.warning("Redis indisponible pour l'antispam (%s), envoi du mail quand même.", e)

    admins = db.session.scalars(db.select(User).where(User.is_admin.is_(True))).all()
    sent = 0
    for admin in admins:
        if not admin.email:
            continue
        try:
            send_mail(admin.email, f"[fiches] {subject}", body)
            sent += 1
        except Exception as e:
            logger.error("Mail d'erreur admin -> %s a échoué: %s", admin.username, e)
    return sent > 0