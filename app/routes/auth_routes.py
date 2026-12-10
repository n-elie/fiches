import re

from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app
from flask_babel import gettext as _
from flask_login import login_user, logout_user, login_required, current_user

from ..models import User, db
from ..auth import dap_auth
from ..utils.urls import safe_next_url
from .. import login_manager, limiter

USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

@login_manager.user_loader
def load_user(user_id):
    """Charger l'utilisateur pour Flask-Login"""
    return db.session.get(User, int(user_id))

auth_bp = Blueprint('auth', __name__)

@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit(lambda: current_app.config['LOGIN_RATE_LIMIT'], methods=['POST'])
def login():
    """Page de connexion"""
    if current_user.is_authenticated:
        return safe_next_url('main.user_samples')

    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        remember = request.form.get('remember') == 'on' 

        if not username or not password:
            flash(_('Please provide a username and a password'), 'error')
            return redirect(url_for('auth.login'))
            
        if not USERNAME_RE.fullmatch(username):
            flash(_('Incorrect username or password'), 'error')
            return redirect(url_for('auth.login'))

        user = dap_auth.authenticate(username, password)

        if user:
            user.last_login = db.func.now()
            db.session.commit()
            login_user(user, remember=remember)
            if user.has_admin_access():
                return safe_next_url('admin.dashboard')
            else:
                return safe_next_url('main.user_samples')
        else:
            flash(_('Incorrect username or password'), 'error')
            return redirect(url_for('auth.login'))

    return render_template('login.html')

@auth_bp.route('/logout')
@login_required
def logout():
    """Déconnexion"""
    logout_user()
    flash(_('You have been logged out successfully'), 'success')
    return redirect(url_for('auth.login'))