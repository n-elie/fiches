import csv
import io
import os
from collections.abc import Callable
from datetime import datetime
import hashlib
import json

from werkzeug.security import generate_password_hash
from flask import Blueprint, render_template, request, redirect, url_for, flash, send_file, current_app, jsonify, abort, session, make_response
from flask_babel import gettext as _, ngettext
from flask_login import login_required, current_user
from flask_limiter.util import get_remote_address
from celery.result import AsyncResult
from sqlalchemy import desc, func
from redis import Redis

import pandas as pd

from rdkit.Chem import Draw as rdDraw

from ..models import db, Sample, SampleStatus, User, MSSample, NMRSample
from ..utils.urls import safe_redirect_back
from ..utils.mol import mol_from_smiles
from .. import limiter

def _user_rate_key():
    """Clé de rate-limit : par utilisateur connecté, par IP sinon."""
    if current_user.is_authenticated:
        return f'user:{current_user.id}'
    return get_remote_address()

admin_bp = Blueprint('admin', __name__)

COLUMN_LABELS = {'month': 'Month', 'team': 'Team', 'user': 'User'}
GROUP_BY_CHOICES = {
    'none': [],
    'month': ['month'],
    'team': ['team'],
    'user': ['user', 'team'],
    'team_month': ['team', 'month'],
    'user_month': ['user', 'team', 'month'],
}

# Routes réservées à l'admin global
GLOBAL_ADMIN_ONLY = {
    'admin.all_users', 'admin.create_user', 'admin.edit_user', 'admin.delete_user',
    'admin.cleanup_orphans', 'admin.run_download_spectra'
}
# Routes liées à un service : endpoint -> service concerné
SERVICE_ADMIN_ENDPOINTS = {
    'admin.sample_list': 'ms',
    'admin.sample_list_search': 'ms',
    'admin.export_sample_list': 'ms',
    'admin.validate_sample_list': 'ms'
}

@admin_bp.before_request
def require_admin():
    if not current_user.is_authenticated or not current_user.has_admin_access():
        flash(_('Access restricted to administrators.'), 'danger')
        return redirect(url_for('main.index'))
    endpoint = request.endpoint
    if endpoint in GLOBAL_ADMIN_ONLY and not current_user.is_admin:
        flash(_('Access restricted to administrators.'), 'danger')
        return redirect(url_for('main.index'))
    if endpoint in SERVICE_ADMIN_ENDPOINTS and not current_user.is_service_admin(SERVICE_ADMIN_ENDPOINTS[endpoint]):
        flash(_('Access restricted to administrators of this service.'), 'danger')
        return redirect(url_for('main.index'))
        
def _service_filter(stmt):
    """Restreint une requête d'échantillons au service d'un admin de service."""
    if not current_user.is_admin and current_user.admin_service:
        stmt = stmt.where(Sample.analysis_type == current_user.admin_service)
    return stmt

@admin_bp.route('/dashboard')
@login_required
def dashboard():
    """Tableau de bord administrateur"""

    def _count_samples(*conditions):
        stmt = _service_filter(db.select(db.func.count()).select_from(Sample))
        for condition in conditions:
            stmt = stmt.where(condition)
        return db.session.scalar(stmt)

    total_samples = _count_samples()
    total_users = db.session.scalar(
        db.select(db.func.count()).select_from(User)
    )
    pending_samples = _count_samples(Sample.status == SampleStatus.pending)
    analysing_samples = _count_samples(Sample.status == SampleStatus.analysing)
    analysed_samples = _count_samples(Sample.status == SampleStatus.analysed)
    recent_samples = db.session.scalars(
        _service_filter(db.select(Sample)).order_by(desc(Sample.created_at)).limit(10)
    ).all()
    users = db.session.scalars(
        db.select(User).order_by(User.username)
    ).all() if current_user.is_admin else []

    return render_template('admin/dashboard.html',
                         total_samples=total_samples,
                         total_users=total_users,
                         pending_samples=pending_samples,
                         analysing_samples=analysing_samples,
                         analysed_samples=analysed_samples,
                         recent_samples=recent_samples,
                         users=users,
                         user=current_user)

@admin_bp.route('/samples')
@login_required
def all_samples():
    """Liste de tous les échantillons"""
    from ..routes.main_routes import samples
    return samples(template='admin/samples.html', show_users='all')

@admin_bp.route('/users')
@login_required
def all_users():
    """Liste de tous les utilisateurs"""

    role_filter = request.args.get('role', '')
    type_filter = request.args.get('type', '')

    stmt = db.select(User)
    if role_filter == 'admin':
        stmt = stmt.where(User.is_admin.is_(True))
    elif role_filter == 'team_admin':
        stmt = stmt.where(User.is_admin.is_(False), User.is_team_admin.is_(True))
    elif role_filter == 'service_admin':
        stmt = stmt.where(User.is_admin.is_(False), User.admin_service.isnot(None))
    elif role_filter == 'user':
        stmt = stmt.where(User.is_admin.is_(False), User.admin_service.is_(None))
    if type_filter == 'ldap':
        stmt = stmt.where(User.is_ldap.is_(True))
    elif type_filter == 'local':
        stmt = stmt.where(User.is_ldap.is_(False))
        
    search_filter = request.args.get('search', '')
    if search_filter:
        stmt = stmt.where(User.username.ilike(f'%{search_filter}%'))

    sort_columns = {
        'username': User.username,
        'full_name': User.full_name,
        'role': User.is_admin,
        'type': User.is_ldap,
        'last_login': User.last_login,
    }
    sort_by = request.args.get('sort', 'username')
    sort_order = request.args.get('order', 'asc')
    if sort_order not in ('asc', 'desc'):
        sort_order = 'asc'

    if sort_by == 'samples':
        stmt = stmt.outerjoin(Sample, Sample.user_id == User.id).group_by(User.id)
        order_column = db.func.count(Sample.id)
    else:
        if sort_by not in sort_columns:
            sort_by = 'username'
        order_column = sort_columns[sort_by]

    if sort_order == 'desc':
        stmt = stmt.order_by(desc(order_column))
    else:
        stmt = stmt.order_by(order_column)
        
    # Paramètres de pagination
    page = request.args.get('page', 1, type=int)
    per_page = current_app.config['USERS_PER_PAGE']  # Nombre d'utilisateurs par page
    
    # Pagination
    paginated_users = db.paginate(stmt, page=page, per_page=per_page, error_out=False)

    users = db.session.scalars(stmt).all()
    return render_template('admin/users.html', 
                           users=paginated_users.items,  # Liste des utilisateurs pour la page courante
                           pagination=paginated_users,   # Objet de pagination
                           search_filter=search_filter,
                           role_filter=role_filter,
                           type_filter=type_filter,
                           sort_by=sort_by,
                           sort_order=sort_order)
    
    
def csv_safe(v):
    s = str(v)
    return "'" + s if s[:1] in ('=', '+', '-', '@', '\t', '\r') else s
    
def _export_data(samples:list[Sample], callback:Callable[[Sample | None], list], data_format:str='csv'):
    """ Exporter les données en CSV ou Excel """
    match data_format:
        case 'csv':
            output = io.StringIO()
            writer = csv.writer(output, delimiter=';')
            line = callback(None)  # Header
            if line is not None:
                writer.writerow(line)
            for sample in samples:
                writer.writerow(callback(sample))
            output.seek(0)
            output = io.BytesIO(output.getvalue().encode('utf-8-sig'))
        case 'excel':
            data = []
            for sample in samples:
                data.append(callback(sample))
            df = pd.DataFrame(data)
            output = io.BytesIO()
            df.to_excel(output, index=False, engine='openpyxl')
            output.seek(0)
        case _:
            return
    return output
    
@admin_bp.route('/export/csv')
@login_required
def export_csv():
    """Exporter les données en CSV"""

    samples = db.session.scalars(
        _service_filter(db.select(Sample).join(User))
    ).all()
    
    def callback(sample: Sample | None) -> list:
        if sample is None:
            return[
                'ID', 'Date Created', 'User',
                'Team', 'Email', 'Sample Reference',
                'Quantity (mg)', 'Structure File', 'Status', 'Notes']
        else:
            return [
                sample.id,
                csv_safe(sample.created_at.strftime('%Y-%m-%d %H:%M:%S') if sample.created_at else ''),
                csv_safe(sample.user.full_name),
                csv_safe(sample.team),
                csv_safe(sample.user.email),
                csv_safe(sample.reference),
                csv_safe(sample.quantity),
                csv_safe(sample.structure_file),
                csv_safe(sample.get_status_name()),
                csv_safe(sample.notes or '')]
                
    output = _export_data(samples, callback, 'csv')

    return send_file(
        output,
        mimetype='text/csv',
        as_attachment=True,
        download_name=f'samples_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
    )


@admin_bp.route('/export/excel')
@login_required
def export_excel():
    """Exporter les données au format Excel"""

    samples = db.session.scalars(
        _service_filter(db.select(Sample).join(User))
    ).all()

    def callback(sample: Sample | None) -> dict:
        return {
            'ID': sample.id,
            'Date created': sample.created_at.strftime('%Y-%m-%d %H:%M:%S') if sample.created_at else '',
            'User': sample.user.full_name,
            'Team': sample.team,
            'Email': sample.user.email,
            'Sample Reference': sample.reference,
            'Quantity (mg)': sample.quantity,
            'Structure file': sample.structure_file,
            'Status': sample.get_status_name(),
            'Notes': sample.notes or ''
        }

    output = _export_data(samples, callback, 'excel')

    return send_file(
        output,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name=f'samples_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    )

@admin_bp.route('/sample-list')
@login_required
def sample_list():
    """Rechercher des échantillons MS 'en attente' pour construire une sample list"""

    search_filter = request.args.get('search', '').strip()
    user_filter = request.args.get('user', '')

    users = db.session.scalars(
        db.select(User).order_by(User.username)
    ).all()

    return render_template('admin/sample_list.html',
                           users=users,
                           search_filter=search_filter,
                           user_filter=user_filter,
                           user=current_user)

@admin_bp.route('/sample-list/search')
@login_required
def sample_list_search():
    """Recherche AJAX (JSON) des échantillons MS 'en attente'"""

    search_filter = request.args.get('search', '').strip()
    user_filter = request.args.get('user', '')

    stmt = db.select(Sample).join(User).where(
        Sample.status == SampleStatus.pending,
        Sample.analysis_type == 'ms'
    )
    if search_filter:
        stmt = stmt.where(Sample.reference.ilike(f'%{search_filter}%'))
    if user_filter:
        stmt = stmt.where(Sample.user_id == user_filter)
    stmt = stmt.order_by(desc(Sample.created_at))
    samples = db.session.scalars(stmt).all()
    
    return jsonify([{
        'id': sample.id,
        'reference': sample.reference,
        'team': sample.team,
        'user': sample.user.full_name,
        'formula': sample.get_html_formula(),
        'quantity': sample.quantity,
        'created_at': sample.created_at.strftime('%d/%m/%Y %H:%M') if sample.created_at else '-'
    } for sample in samples])

@admin_bp.route('/samples/export-sample-list')
@login_required
def export_sample_list():
    """Route AJAX : renvoie en JSON la référence et l'uuid des échantillons
    sélectionnés (paramètre 'ids', séparés par des virgules), dans l'ordre demandé (admin only)"""

    raw_ids = request.args.get('ids', '')
    try:
        sample_ids = [int(sid.strip()) for sid in raw_ids.split(',') if sid.strip()]
    except ValueError:
        return jsonify({'error': _('Invalid sample ID')}), 400

    if not sample_ids:
        return jsonify({'error': _('No sample selected')}), 400

    samples = db.session.scalars(
        _service_filter(db.select(Sample)).where(Sample.id.in_(sample_ids))
    ).all()

    if not samples:
        return jsonify({'error': _('No sample found')}), 404

    # Conserver l'ordre de la liste construite côté client
    samples_by_id = {sample.id: sample for sample in samples}
    ordered_samples = [samples_by_id[sid] for sid in sample_ids if sid in samples_by_id]

    return jsonify([{
        'id': sample.id,
        'reference': sample.reference,
        'uuid': str(sample.uuid)
    } for sample in ordered_samples])
    
@admin_bp.route('/sample-list/validate', methods=['POST'])
@login_required
def validate_sample_list():
    """Route AJAX : passe les échantillons sélectionnés ('pending') en statut 'analysing' (admin only)"""

    raw_ids = request.form.get('ids', '')
    try:
        sample_ids = [int(sid.strip()) for sid in raw_ids.split(',') if sid.strip()]
    except ValueError:
        return jsonify({'error': _('Invalid sample ID')}), 400

    if not sample_ids:
        return jsonify({'error': _('No sample selected')}), 400

    samples = db.session.scalars(
        _service_filter(db.select(Sample)).where(
            Sample.id.in_(sample_ids),
            Sample.status == SampleStatus.pending
        )
    ).all()

    if not samples:
        return jsonify({'error': _('No pending sample found')}), 404

    for sample in samples:
        sample.set_status(SampleStatus.analysing)
    db.session.commit()

    return jsonify({
        'updated': [{
            'id': sample.id,
            'reference': sample.reference,
            'status': sample.status.name
        } for sample in samples]
    })

@admin_bp.route('/sample/<int:sample_id>/update', methods=['POST'])
@login_required
def update_sample_status(sample_id):
    """Mettre à jour le statut d'un échantillon"""

    sample = db.get_or_404(Sample, sample_id)
    if not current_user.can_access_sample(sample):
        flash(_('Access denied'), 'error')
        return safe_redirect_back('admin.dashboard')
    new_status = request.form.get('status')
  
    if new_status in SampleStatus:
        sample.set_status(new_status)
        db.session.commit()
        flash(_('Status updated successfully'), 'success')
    else:
        flash(_('Invalid status'), 'error')

    return safe_redirect_back('admin.dashboard')
    
@admin_bp.route('/samples/batch-status', methods=['POST'])
@login_required
def batch_update_status():
    """Modifier en lot le statut des échantillons sélectionnés (admin uniquement,
    garanti par le before_request require_admin du blueprint)."""

    raw_ids = request.form.get('sample_ids', '')
    new_status = request.form.get('status', '')
    if new_status not in SampleStatus:
        flash(_('Invalid status'), 'error')
        return redirect(url_for('main.user_samples'))

    sample_ids = [int(sid.strip()) for sid in raw_ids.split(',') if sid.strip()]
    if not sample_ids:
        flash(_('No sample selected'), 'error')
        return redirect(url_for('main.user_samples'))

    samples = db.session.scalars(
        _service_filter(db.select(Sample)).where(Sample.id.in_(sample_ids))
    ).all()
    if not samples:
        flash(_('No sample found'), 'error')
        return redirect(url_for('main.user_samples'))

    updated = 0
    for sample in samples:
        if not current_user.can_access_sample(sample):
            continue
        sample.set_status(new_status)
        updated += 1

    db.session.commit()

    flash(ngettext('%(num)s sample status updated', '%(num)s sample statuses updated', updated)
          % {'num': updated}, 'success')
    return redirect(url_for('main.user_samples'))
    
@admin_bp.route('/users/create', methods=['GET', 'POST'])
@login_required
def create_user():
    """Créer un nouvel utilisateur local"""
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        full_name = request.form.get('full_name', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')
        teams = request.form.get('teams', '').strip()
        is_admin = request.form.get('is_admin') == 'on'
        is_team_admin = request.form.get('is_team_admin') == 'on'
        admin_service = request.form.get('admin_service', '').strip() or None
        if admin_service not in ('ms', 'nmr'):
            admin_service = None

        # Validation
        errors = []
        if not username:
            errors.append(_('Username is required'))
        if not email:
            errors.append(_('Email is required'))
        if not password:
            errors.append(_('Password is required'))
        if password and password != confirm_password:
            errors.append(_('Passwords do not match'))
        if db.session.scalars(db.select(User).where(func.lower(User.username) == username.lower())).one_or_none() is not None:
            errors.append(_('This username already exists'))
        if db.session.scalars(db.select(User).where(func.lower(User.email) == email.lower()).limit(1)).first():
            errors.append(_('This email is already in use'))
        if len(password) < 8:
            errors.append(_('The password must be at least 8 characters long'))

        if errors:
            for error in errors:
                flash(error, 'error')
            return redirect(url_for('admin.create_user'))

        # Créer l'utilisateur local
        user = User(
            username=username.strip(),
            email=email.strip().lower(),
            full_name=full_name,
            teams=teams,
            is_admin=is_admin,
            is_team_admin=is_team_admin,
            admin_service=None if is_admin else admin_service,
            is_ldap=False,  # Utilisateur LOCAL
            ldap_dn=None
        )
        user.set_password(password)  # Hash du mot de passe

        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash(_('Username or email already used by another account.'), 'error')
            return redirect(url_for('admin.create_user'))

        flash(_('User %(username)s created successfully!', username=username), 'success')
        return redirect(url_for('admin.all_users'))

    return render_template('admin/create_user.html')

@admin_bp.route('/users/<int:user_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_user(user_id):
    """Éditer un utilisateur (LDAP ou local)"""
    user = db.get_or_404(User, user_id)

    if request.method == 'POST':
        username = request.form.get('username', user.username)
        if db.session.scalars(db.select(User).where(func.lower(User.username) == username.lower(), User.id != user.id)).one_or_none() is not None:
            flash(_('This username already exists'), 'error')
            return redirect(url_for('admin.edit_user', user_id=user.id))
            
        email = request.form.get('email', user.email)
        if db.session.scalars(db.select(User).where(func.lower(User.email) == email.lower(), User.id != user.id).limit(1)).first():
            flash(_('This email is already used by another account.'), 'error')
            return redirect(url_for('admin.edit_user', user_id=user.id))
        
        user.username = username.strip()
        user.email = email.strip().lower()
        user.full_name = request.form.get('full_name', user.full_name or '').strip()
        user.teams = request.form.get('teams', user.teams or '').strip()
        if user.id != current_user.id:
            new_is_admin = request.form.get('is_admin') == 'on'
            if user.is_admin and not new_is_admin:
                admin_count = db.session.scalar(
                    db.select(db.func.count()).select_from(User).where(User.is_admin.is_(True))
                )
                if admin_count <= 1:
                    flash(_('At least one administrator must remain.'), 'error')
                    return redirect(url_for('admin.edit_user', user_id=user_id))
            user.is_admin = new_is_admin
            
            new_admin_service = request.form.get('admin_service', '').strip() or None
            if new_admin_service not in ('ms', 'nmr'):
                new_admin_service = None
            user.admin_service = None if new_is_admin else new_admin_service
            
            is_team_admin = request.form.get('is_team_admin') == 'on'
            user.is_team_admin = is_team_admin

        # Mise à jour du mot de passe (uniquement pour les utilisateurs locaux)
        password = request.form.get('password', '')
        if password and user.is_local_user():
            confirm_password = request.form.get('confirm_password', '')
            if password == confirm_password:
                user.set_password(password)
            else:
                flash(_('Passwords do not match'), 'error')
                return redirect(url_for('admin.edit_user', user_id=user_id))

        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash(_('Username or email already used by another account.'), 'error')
            return redirect(url_for('admin.edit_user', user_id=user_id))
        
        flash(_('User %(username)s updated successfully!', username=user.username), 'success')
        return redirect(url_for('admin.all_users'))

    return render_template('admin/create_user.html', user=user, current_user=current_user)

@admin_bp.route('/users/<int:user_id>/delete', methods=['POST'])
@login_required
def delete_user(user_id):
    """Supprimer un utilisateur (uniquement local)"""
    user = db.get_or_404(User, user_id)

    # Empêcher la suppression des utilisateurs LDAP
    if user.is_ldap:
        flash(_('Cannot delete an LDAP user. Edit it via LDAP.'), 'error')
        return redirect(url_for('admin.all_users'))

    # Réattribuer les échantillons de l'utilisateur
    stmt = (
        db.update(Sample)
        .where(Sample.user_id == user_id)
        .values(user_id=current_user.id)
    )
    db.session.execute(stmt)

    db.session.delete(user)
    db.session.commit()

    flash(_('User %(username)s deleted successfully!', username=user.username), 'success')
    return redirect(url_for('admin.all_users'))
    
def delete_orphan_structure_files(dry_run: bool = False) -> list[str]:
    """Supprime les fichiers de structure présents sur disque mais référencés
    par aucun échantillon (ex. upload suivi d'un échec de parsing)."""
    
    removed = []
    upload = current_app.config['UPLOAD_FOLDER']
    for atype, cls in (('ms', MSSample), ('nmr', NMRSample)):
        folder = os.path.join(upload, atype, 'structures')
        if not os.path.isdir(folder):
            continue
        referenced = set(db.session.scalars(
            db.select(cls.structure_file).where(cls.structure_file.isnot(None))
        ))
        for fname in os.listdir(folder):
            path = os.path.join(folder, fname)
            if os.path.isfile(path) and fname not in referenced:
                if not dry_run:
                    os.remove(path)
                removed.append(path)
    return removed

def delete_orphan_spectra_files(dry_run: bool = False) -> list[str]:
    """Supprime les fichiers de spectres (mzML/json) dont l'échantillon n'existe plus en base."""

    removed = []
    upload = current_app.config['UPLOAD_FOLDER']
    for atype, cls in (('ms', MSSample), ('nmr', NMRSample)):
        folder = os.path.join(upload, atype, 'spectra')
        if not os.path.isdir(folder):
            continue
        referenced = set(db.session.scalars(db.select(cls.id)))
        for fname in os.listdir(folder):
            stem, ext = os.path.splitext(fname)
            if ext.lower() == '.mzml' or not stem.isdigit():
                continue
            path = os.path.join(folder, fname)
            if os.path.isfile(path) and int(stem) not in referenced:
                if not dry_run:
                    os.remove(path)
                removed.append(path)
    return removed

def delete_orphan_files(dry_run: bool = False) -> list[str]:
    """Supprime tous les fichiers orphelins (structures, spectres mzML/json)."""
    return delete_orphan_structure_files(dry_run=dry_run) + delete_orphan_spectra_files(dry_run=dry_run)

@admin_bp.route('/cleanup-orphans', methods=['POST'])
@login_required
def cleanup_orphans():
    """Nettoie les fichiers uploadés non référencés par un échantillon (admin only)"""
    
    removed = delete_orphan_files(dry_run=False)
    flash(ngettext('%(num)s orphan file deleted', '%(num)s orphan files deleted',
                   len(removed)), 'success' if removed else 'info')
    return redirect(url_for('admin.dashboard'))

def _stats_filters():
    """Lit et nettoie les filtres communs (page de stats + exports) :
    type d'analyse, période [start, end] sur analysed_at, dimensions de regroupement."""
    filters = {
        'type': request.args.get('type', ''),
        'start': request.args.get('start', ''),
        'end': request.args.get('end', ''),
        'group_by': request.args.get('group_by', 'month'),
    }
    if filters['type'] not in ('ms', 'nmr'):
        filters['type'] = ''
    if filters['group_by'] not in GROUP_BY_CHOICES:
        filters['group_by'] = 'month'
    for key in ('start', 'end'):
        if filters[key]:
            try:
                filters[key] = datetime.strptime(filters[key], '%Y-%m-%d').date()
            except ValueError:
                filters[key] = ''
    return filters

def _completed_conditions(filters):
    """Conditions sur les échantillons 'analysed' entre deux dates (analysed_at)."""
    conditions = [
        Sample.status == SampleStatus.analysed,
        Sample.analysed_at.isnot(None),
    ]
    if not current_user.is_admin and current_user.admin_service:
        conditions.append(Sample.analysis_type == current_user.admin_service)
    if filters['type']:
        conditions.append(Sample.analysis_type == filters['type'])
    if filters['start']:
        conditions.append(Sample.analysed_at >= datetime.combine(filters['start'], datetime.min.time()))
    if filters['end']:
        conditions.append(Sample.analysed_at <= datetime.combine(filters['end'], datetime.max.time()))
    return conditions

def _grouped_completed_counts(filters):
    """Nombre d'analyses terminées groupées selon les dimensions demandées
    (aucune, mois, équipe, utilisateur, équipe+mois, utilisateur+mois).
    Renvoie (columns, rows) : columns = clés ['month'|'team'|'user'],
    rows = tuples (valeurs des colonnes..., count)."""
    conditions = _completed_conditions(filters)
    columns = GROUP_BY_CHOICES[filters['group_by']]

    if not columns:
        count = db.session.scalar(
            db.select(db.func.count(Sample.id)).where(*conditions)
        ) or 0
        return columns, [(count,)]

    selects, group_bys, orders = [], [], []
    for col in columns:
        if col == 'month':
            selects += [db.func.extract('year', Sample.analysed_at).label('y'),
                        db.func.extract('month', Sample.analysed_at).label('m')]
            group_bys += ['y', 'm']
            orders += ['y', 'm']
        elif col == 'team':
            selects.append(Sample.team)
            group_bys.append(Sample.team)
            orders.append(Sample.team)
        else:  # user
            selects += [User.full_name, User.username]
            group_bys.append(User.id)
            orders.append(User.full_name)

    stmt = db.select(*selects, db.func.count(Sample.id)).where(*conditions)
    if 'user' in columns:
        stmt = stmt.join(User, Sample.user_id == User.id)
    stmt = stmt.group_by(*group_bys).order_by(*orders)

    rows = []
    for result in db.session.execute(stmt):
        count = result[-1]
        labels = []
        i = 0
        for col in columns:
            if col == 'month':
                y, m = result[i], result[i + 1]
                labels.append(f'{int(y):04d}-{int(m):02d}')
                i += 2
            elif col == 'team':
                labels.append(result[i] or _('No team'))
                i += 1
            else:  # user
                full_name, username = result[i], result[i + 1]
                labels.append(full_name or username)
                i += 2
        rows.append((*labels, count))
    return columns, rows

@admin_bp.route('/stats')
@login_required
def sample_stats():
    """Nombre d'analyses terminées groupées entre deux dates (admin only)"""

    filters = _stats_filters()
    columns, rows = _grouped_completed_counts(filters)
    total = sum(row[-1] for row in rows)

    return render_template('admin/stats.html',
                           rows=rows,
                           columns=[_(COLUMN_LABELS[c]) for c in columns],
                           total=total,
                           type_filter=filters['type'],
                           start_filter=filters['start'].isoformat() if filters['start'] else '',
                           end_filter=filters['end'].isoformat() if filters['end'] else '',
                           group_by=filters['group_by'],
                           user=current_user)

def _stats_callback(filters, columns, row: tuple | None) -> list | dict:
    labels = [_(COLUMN_LABELS[c]) for c in columns]
    if row is None:
        return labels + [_('Completed analyses')]
    data = {label: csv_safe(value) for label, value in zip(labels, row[:-1])}
    data[_('Completed analyses')] = row[-1]
    return data

@admin_bp.route('/stats/export/csv')
@login_required
def export_stats_csv():
    """Exporter le tableau de statistiques en CSV (avec filtres actifs)"""

    filters = _stats_filters()
    columns, rows = _grouped_completed_counts(filters)

    def callback(row: tuple | None) -> list:
        data = _stats_callback(filters, columns, row)
        return list(data.values()) if row is not None else data

    output = _export_data(rows, callback, 'csv')

    return send_file(
        output,
        mimetype='text/csv',
        as_attachment=True,
        download_name=f'stats_completed_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
    )

@admin_bp.route('/stats/export/excel')
@login_required
def export_stats_excel():
    """Exporter le tableau de statistiques au format Excel (avec filtres actifs)"""

    filters = _stats_filters()
    columns, rows = _grouped_completed_counts(filters)

    output = _export_data(rows, lambda row: _stats_callback(filters, columns, row), 'excel')

    return send_file(
        output,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name=f'stats_completed_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    )
    
@admin_bp.route('/tasks/download-spectra', methods=['POST'])
@login_required
def run_download_spectra():
    """Déclenche immédiatement la tâche Celery de téléchargement des spectres UNIFI
    (lancée automatiquement toutes les heures par Celery Beat)."""
    from ..tasks.download_spectra import download_spectra
    task = download_spectra.delay()
    flash(_('Spectra download task started (id: %(id)s)', id=task.id), 'success')
    return redirect(url_for('admin.dashboard'))
    
    
@admin_bp.route('/search-structure')
@login_required
def search_structure():
    """Page de recherche d'échantillons par sous-structure (Ketcher + tâche Celery)."""
    return render_template('admin/search_structure.html', user=current_user)


@admin_bp.route('/search-structure/start', methods=['POST'])
@login_required
@limiter.limit(lambda: current_app.config['SEARCH_STRUCTURE_RATE_LIMIT'],
               key_func=_user_rate_key, methods=['POST'])
def search_structure_start():
    """Lance la recherche par sous-structure (motif SMARTS) en tâche Celery (queue 'search').
    Sert le résultat depuis le cache Redis si disponible, et déduplique les recherches
    identiques concurrentes via un verrou Redis. 'type' ('ms'/'nmr') : filtre demandé
    par un admin global ; un admin de service reste restreint à son service."""
    from ..tasks.search_structure import search_by_substructure
    
    payload = request.get_json(silent=True) or {}
    smarts = (payload.get('smarts') or '').strip()
    if not smarts:
        return jsonify({'error': _('No structure provided')}), 400
    
    requested = (payload.get('type') or '').strip()
    if current_user.is_admin:
        analysis_type = requested if requested in ('ms', 'nmr') else None
        scope = analysis_type or 'all'
    elif current_user.admin_service:
        analysis_type = current_user.admin_service
        scope = f'service:{analysis_type}'
    else:
        analysis_type = None
        scope = f'user:{current_user.id}'   # chaque utilisateur a sa propre clé
    
    key = hashlib.sha256(f'{smarts}|{scope}'.encode('utf-8')).hexdigest()
    r = Redis.from_url(current_app.config['CELERY_RESULT_BACKEND'])
    
    # 1. Résultat déjà en cache ?
    cached = r.get(f'search:result:{key}')
    if cached:
        return jsonify({'task_id': None, 'cached': True, 'results': json.loads(cached)})

    # 2. Une recherche identique est déjà en cours : réutiliser sa tâche
    lock = r.get(f'search:lock:{key}')
    if lock:
        task_id = lock.decode()
        task_ids = session.get('search_task_ids', [])
        if task_id not in task_ids:
            task_ids.append(task_id)
            session['search_task_ids'] = task_ids
        return jsonify({'task_id': task_id})

    # 3. Nouvelle recherche
    task = search_by_substructure.delay(smarts, analysis_type, cache_key=key)
    r.setex(f'search:lock:{key}', 3600, task.id)
    task_ids = session.get('search_task_ids', [])
    task_ids.append(task.id)
    session['search_task_ids'] = task_ids
    return jsonify({'task_id': task.id})


@admin_bp.route('/search-structure/status/<task_id>')
@login_required
def search_structure_status(task_id):
    """État d'une recherche lancée par l'utilisateur courant (polling)."""
    from ..tasks.celery_app import celery
    
    if task_id not in session.get('search_task_ids', []):
        abort(403)
    result = celery.AsyncResult(task_id)
    if result.state == 'PROGRESS':
        return jsonify({'state': result.state, 'meta': result.info})
    if result.state == 'SUCCESS':
        return jsonify({'state': result.state, 'result': result.result})
    return jsonify({'state': result.state,
                    'error': str(result.info) if result.state == 'FAILURE' else None})


@admin_bp.route('/search-structure/image/<int:sample_id>')
@login_required
def search_structure_image(sample_id):
    """PNG de la structure de l'échantillon, avec les atomes et liaisons matchés surlignés
    (paramètre 'hit_ats' = indices séparés par des virgules,
    'hit_bounds' = indices séparés par des virgules, 'size' = taille en px)."""

    sample = db.get_or_404(Sample, sample_id)
    if not current_user.is_admin and current_user.admin_service \
            and sample.analysis_type != current_user.admin_service:
        abort(403)

    raw = request.args.get('hit_ats', '')
    try:
        hit_ats = [int(x) for x in raw.split(',') if x.strip()]
    except ValueError:
        hit_ats = []
        
    raw = request.args.get('hit_bonds', '')
    try:
        hit_bonds = [int(x) for x in raw.split(',') if x.strip()]
    except ValueError:
        hit_bonds = []
    
    try:
        size = min(max(int(request.args.get('size', 200)), 100), 800)
    except ValueError:
        size = 200

    cache_dir = os.path.join(current_app.static_folder, 'cache', 'structures')
    key = hashlib.sha256(f'{sample.smiles}|{raw}|{size}'.encode('utf-8')).hexdigest()
    path = os.path.join(cache_dir, f'{key}.png')
    if os.path.exists(path):
        return send_file(path, mimetype='image/png', max_age=31536000)
    
    mol = mol_from_smiles(sample.smiles or '')
    if mol is None:
        abort(404)
    img = rdDraw.MolToImage(mol, size=(size, size), highlightAtoms=hit_ats, highlightBonds=hit_bonds)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    
    os.makedirs(cache_dir, exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(buf.getvalue())
    os.replace(tmp, path)  # écriture atomique
    return send_file(path, mimetype='image/png', max_age=31536000)
    

@admin_bp.route('/search-queue/status')
@login_required
def search_queue_status():
    """Supervision de la file Celery 'search' (admin global uniquement) :
    longueur de file, workers actifs, tâches en cours. Scrapable par Prometheus."""
    if not current_user.is_admin:
        abort(403)
    from redis import Redis
    from ..tasks.celery_app import celery
    r = Redis.from_url(current_app.config['CELERY_BROKER_URL'])
    queue_len = r.llen('search')
    insp = celery.control.inspect()
    active = insp.active() or {}
    stats = insp.stats() or {}
    return jsonify({
        'queue': 'search',
        'queue_length': queue_len,
        'workers_online': len(stats),
        'active_tasks': sum(len(v) for v in active.values()),
        'detail': {
            name: {'active': len(tasks), 'prefetch': tasks[0].get('delivery_info', {})}
            for name, tasks in active.items()
        },
    })