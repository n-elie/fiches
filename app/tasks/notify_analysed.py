import logging
from datetime import datetime

from celery import shared_task
from flask import current_app, render_template
from flask_babel import gettext as _, ngettext, force_locale

from ..models import db, User, Sample, SampleStatus
from ..utils.errors import sanitize_log
from ..utils.mails import send_mail

logger = logging.getLogger(__name__)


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
            Sample.status == SampleStatus.analysed,
            Sample.analysed_at.isnot(None),
        )
        if user.last_analysis_notification is not None:
            stmt = stmt.where(Sample.analysed_at > user.last_analysis_notification)
        samples = db.session.scalars(stmt.order_by(Sample.analysed_at)).all()
        if not samples:
            continue

        count = len(samples)
        user_lang = user.language if user.language in current_app.config['BABEL_SUPPORTED_LOCALES'] else current_app.config ['BABEL_DEFAULT_LOCALE']
        base_url = current_app.config.get('BASE_URL', '')
        if not base_url:
            current_app.config.setdefault('SERVER_NAME', 'localhost')  # url_for hors requête
        with force_locale(user_lang):
            subject = ngettext('New analysed sample', 'New analysed samples', count)
            ctx = {'samples': samples, 'count': count, 'base_url': base_url, 'lang': user_lang}
            body = render_template('mails/analysed_samples.txt', **ctx)
            html = render_template('mails/analysed_samples.html', **ctx)
        send_mail(user.email, subject, body, html=html)

        try:
            send_mail(user.email, subject, body)
            user.last_analysis_notification = now
            sent += 1
        except Exception as e:
            errors += 1
            logger.error("Erreur envoi mail notification à %s: %s",
                         sanitize_log(user.username), sanitize_log(str(e)))

    db.session.commit()
    return {'sent': sent, 'errors': errors}