import logging
import smtplib
from datetime import datetime
from email.message import EmailMessage

from celery import shared_task
from flask import current_app
from flask_babel import gettext as _, ngettext, force_locale

from ..models import db, User, Sample
from ..utils.errors import sanitize_log

logger = logging.getLogger(__name__)


def _send_mail(to_addr: str, subject: str, body: str):
    """Envoie un mail via le serveur SMTP configuré ([mail] dans config.toml)."""
    cfg = current_app.config
    msg = EmailMessage()
    msg['From'] = cfg['MAIL_FROM']
    msg['To'] = to_addr
    msg['Subject'] = subject
    msg.set_content(body)
    with smtplib.SMTP(cfg['MAIL_HOST'], cfg['MAIL_PORT'], timeout=30) as smtp:
        if cfg['MAIL_USE_TLS']:
            smtp.starttls()
        if cfg['MAIL_USERNAME']:
            smtp.login(cfg['MAIL_USERNAME'], cfg['MAIL_PASSWORD'])
        smtp.send_message(msg)


@shared_task
def notify_analysed_samples():
    """Envoie un mail à chaque utilisateur dont un ou plusieurs échantillons sont
    passés au statut 'analysed' depuis le dernier mail envoyé (last_analysis_notification).
    Aucun mail si aucun échantillon n'a changé de statut depuis le précédent envoi."""
    cfg = current_app.config
    if not cfg.get('MAIL_ENABLED'):
        return {'sent': 0, 'reason': 'mail disabled'}

    now = datetime.utcnow()
    sent = 0
    errors = 0
    for user in db.session.scalars(db.select(User)).all():
        if not user.email:
            continue
        stmt = db.select(Sample).where(
            Sample.user_id == user.id,
            Sample.analysed_at.isnot(None),
        )
        if user.last_analysis_notification is not None:
            stmt = stmt.where(Sample.analysed_at > user.last_analysis_notification)
        samples = db.session.scalars(stmt.order_by(Sample.analysed_at)).all()
        if not samples:
            continue

        count = len(samples)
        user_lang = user.language if user.language in current_app.config['BABEL_SUPPORTED_LOCALES'] else current_app.config ['BABEL_DEFAULT_LOCALE']
        with force_locale(user_lang):   # le mail part dans la langue de l'utilisateur
            subject = ngettext('New analysed sample', 'New analysed samples', count)
            lines = "\n".join(
                f"- {s.reference} ({s.get_type()}, {s.analysed_at.strftime('%Y-%m-%d %H:%M')})"
                for s in samples
            )
            body = _('%(count)s of your samples have been analysed:') % {'count': count} + "\n\n" + lines + "\n"

        try:
            _send_mail(user.email, subject, body)
            user.last_analysis_notification = now
            sent += 1
        except Exception as e:
            errors += 1
            logger.error("Erreur envoi mail notification à %s: %s",
                         sanitize_log(user.username), sanitize_log(str(e)))

    db.session.commit()
    return {'sent': sent, 'errors': errors}