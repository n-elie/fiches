from flask_sqlalchemy import SQLAlchemy
from flask_babel import gettext as _
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
import uuid
from enum import Enum
from datetime import datetime

from sqlalchemy import event, MetaData
from .utils.mol import html_formula, mol_from_smiles, mol_to_fp

db = SQLAlchemy(metadata=MetaData(naming_convention={
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_label)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_label)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}))

class SampleStatus(Enum):
    pending = "pending"
    analysing = "analysing"
    analysed = "analysed"
    cancelled = "cancelled"
    
STATUS_NAMES = {
    "pending": _("Pending"),
    "analysing": _("Analysing"),
    "analysed": _("Analysed"),
    "cancelled": _("Cancelled")
}

class User(db.Model, UserMixin):
    """Modèle utilisateur pour stocker les informations des utilisateurs LDAP"""
    
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    full_name = db.Column(db.String(200), nullable=True)
    teams = db.Column(db.String(100), nullable=True)
    last_team_used = db.Column(db.String(5), nullable=True)
    is_admin = db.Column(db.Boolean, default=False)
    is_team_admin = db.Column(db.Boolean, default=False, nullable=False)
    admin_service = db.Column(db.String(10), nullable=True)  # 'ms', 'nmr' ou None
    ldap_dn = db.Column(db.String(500), nullable=True)
    password_hash = db.Column(db.String(128), nullable=True)  # Pour les utilisateurs locaux
    last_login = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_ldap = db.Column(db.Boolean, default=True)  # True=LDAP, False=local
    last_analysis_notification = db.Column(db.DateTime, nullable=True)  # Dernier mail de notif "analysed" envoyé
    language = db.Column(db.String(5), nullable=True)  # Langue préférée (fr/en), null = défaut

    # Relation avec les échantillons
    samples = db.relationship('Sample', backref='user', lazy=True)

    def __repr__(self):
        return f'<User {self.username}>'
        
    def get_teams(self):
        if not self.teams:
            return []
        return [t.strip() for t in (self.teams or '').split(',') if t.strip()]
        
    def set_password(self, password):
        """Définir le mot de passe (hashé)"""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        """Vérifier le mot de passe"""
        return check_password_hash(self.password_hash, password)

    def is_local_user(self):
        """Vérifier si l'utilisateur est local (non-LDAP)"""
        return not self.is_ldap or self.ldap_dn is None
        
    def has_admin_access(self):
        """True si l'utilisateur a accès à l'espace admin (global ou de service)"""
        return self.is_admin or self.admin_service is not None
        
    def is_service_admin(self, service: str | None = None) -> bool:
        """True si admin global, ou admin du service demandé ('ms'/'nmr').
        Sans argument : True si admin de service (peu importe lequel)."""
        if self.is_admin:
            return True
        if service is None:
            return self.admin_service is not None
        return self.admin_service == service

    def can_access_sample(self, sample: 'Sample') -> bool:
        """Vrai si l'utilisateur peut voir/modifier l'échantillon :
        admin global, propriétaire, admin du service de l'analyse,
        ou admin d'une équipe à laquelle appartient l'échantillon."""
        if self.is_admin or sample.user_id == self.id:
            return True
        if self.admin_service and sample.analysis_type == self.admin_service:
            return True
        if self.is_team_admin and sample.team in self.get_teams():
            return True
        return False
        
    def get_role_name(self):
        """Nom du rôle pour l'affichage (admin global, admin de service, utilisateur)."""
        if self.is_admin:
            return _("Administrator")
        if self.admin_service == 'ms':
            return _("MS Admin")
        if self.admin_service == 'nmr':
            return _("NMR Admin")
        return _("User")

class Sample(db.Model):
    """Modèle échantillon pour stocker les informations des analyses"""
    
    __tablename__ = 'samples'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.Uuid, nullable=False, default=uuid.uuid4)
    analysis_type = db.Column(db.String(10), nullable=False)  # Type d'analyse pour différencier MS/NMR
    team = db.Column(db.String(100), nullable=True)  # Équipe associée à cette analyse
    reference = db.Column(db.String(100), nullable=False)
    quantity = db.Column(db.Float, nullable=False)
    structure_file = db.Column(db.String(500), nullable=True)
    formula = db.Column(db.String(100), nullable=True)
    smiles = db.Column(db.Text, nullable=True)
    fp = db.Column(db.LargeBinary, nullable=True)   # empreinte Morgan 2048 bits (binaire numpy uint8)
    mass = db.Column(db.Double, nullable=True)
    status = db.Column(db.Enum(SampleStatus, name="sample_status"), default='pending')
    notes = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    analysed_at = db.Column(db.DateTime, nullable=True)  # Date de passage au statut 'analysed'

    # Clé étrangère vers l'utilisateur
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    __mapper_args__ = {
        'polymorphic_on': analysis_type,
        'polymorphic_identity': 'base'  # Identifiant pour la classe parente
    }

    def __repr__(self):
        return f'<Sample {self.reference}>'
      
    @classmethod      
    def get_type(self):
        return 'Unknown'
        
    def is_pending(self):
        return self.status == SampleStatus.pending
        
    def is_analysed(self):
        return self.status == SampleStatus.analysed
        
    def get_status_name(self):
        return _(STATUS_NAMES.get(self.status.name, 'Unknown'))
        
    def get_html_formula(self):
        return html_formula(self.formula)
        
    def set_status(self, new_status):
        """Change le statut ; renseigne analysed_at uniquement lors d'un vrai
        passage à 'analysed' (pas si le statut est déjà 'analysed', ex. re-download
        de spectre : évite de re-déclencher le mail de notification)."""
        if isinstance(new_status, str):
            new_status = SampleStatus(new_status)
        already_analysed = self.status == SampleStatus.analysed
        self.status = new_status
        if new_status == SampleStatus.analysed and not already_analysed:
            self.analysed_at = datetime.utcnow()


@event.listens_for(Sample, 'before_insert', propagate=True)
@event.listens_for(Sample, 'before_update', propagate=True)
def _compute_sample_fp(mapper, connection, target):
    """Recalcule l'empreinte Morgan à chaque fois que le SMILES change :
    couvre création, édition et import batch (toute route ORM)."""
    if target.smiles:
        mol = mol_from_smiles(target.smiles)
        target.fp = mol_to_fp(mol) if mol is not None else None
    else:
        target.fp = None


class MSSample(Sample):
    """Héritage pour les échantillons MS"""
    
    __tablename__ = 'ms_samples'
    
    id = db.Column(db.Integer, db.ForeignKey('samples.id'), primary_key=True)
    
    solvents = db.Column(db.String(100), nullable=True)  # Solvants utilisés
    other_solvent = db.Column(db.String(50), nullable=True)  # Solvant personnalisé
    
    __mapper_args__ = {
        'polymorphic_identity': 'ms'  # Identifiant pour MS
    }
    
    @classmethod
    def get_type(self):
        return 'MS'


class NMRSample(Sample):
    """Héritage pour les échantillons RMN"""
    
    __tablename__ = 'nmr_samples'
    
    id = db.Column(db.Integer, db.ForeignKey('samples.id'), primary_key=True)
    
    stability = db.Column(db.Integer, nullable=True) # Stabilité de l'échantillon
    solvent = db.Column(db.String(10), nullable=True)  # Solvant utilisé
    frequency = db.Column(db.Integer, nullable=False)  # Fréquence en MHz
    experiments = db.Column(db.String(200), nullable=True)  # Expériences demandées (1H, 13C, etc.)
    other_experiment = db.Column(db.String(50), nullable=True) # Expérience personnalisée
    
    __mapper_args__ = {
        'polymorphic_identity': 'nmr'  # Identifiant pour RMN
    }
    
    @classmethod
    def get_type(self):
        return 'RMN'


class PeakAnnotation(db.Model):
    """Modèle pour stocker les annotations de pics pour les échantillons MS"""
    
    __tablename__ = 'peak_annotations'
    
    id = db.Column(db.Integer, primary_key=True)
    sample_id = db.Column(db.Integer, db.ForeignKey('samples.id'), nullable=False)
    charge = db.Column(db.SmallInteger, nullable=False)   # z signé de l'adduit : +1 / -1 ; polarité = signe de charge (2 octets en SMALLINT MySQL/SQLite : extensible aux adduits multichargés z=±2...)
    mz = db.Column(db.Double, nullable=False)               # m/z du pic (arrondi à 4 déc.)
    adduct = db.Column(db.String(12), nullable=False)      # ex. '[M+H]+'
    neutral_mass = db.Column(db.Double, nullable=True)      # M calculée
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    sample = db.relationship('Sample', backref='peak_annotations')
    user = db.relationship('User', backref='peak_annotations')

    def __repr__(self):
        return f'<PeakAnnotation {self.adduct} @ {self.mz} (sample {self.sample_id}, z={self.charge})>'


class PeakFormula(db.Model):
    """Formule brute calculée pour un pic annoté (résultat de compute_formulas)"""

    __tablename__ = 'peak_formulas'

    id = db.Column(db.Integer, primary_key=True)
    annotation_id = db.Column(db.Integer, db.ForeignKey('peak_annotations.id', ondelete='CASCADE'), nullable=False, index=True)
    formula = db.Column(db.String(100), nullable=False)
    neutral_mass = db.Column(db.Double, nullable=True)
    mz_exp = db.Column(db.Double, nullable=True)
    mz_theo = db.Column(db.Double, nullable=True)
    delta_ppm = db.Column(db.Double, nullable=True)
    delta_mda = db.Column(db.Double, nullable=True)
    hc = db.Column(db.Double, nullable=True)
    rdbe = db.Column(db.Double, nullable=True)
    rms = db.Column(db.Double, nullable=True)
    computed_at = db.Column(db.DateTime, default=datetime.utcnow)

    annotation = db.relationship('PeakAnnotation', backref=db.backref('formulas', cascade='all, delete-orphan'))

    def __repr__(self):
        return f'<PeakFormula {self.formula} (annotation {self.annotation_id})>'
