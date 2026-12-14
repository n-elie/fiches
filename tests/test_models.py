"""
Tests des modèles SQLAlchemy : User, Sample, MSSample, NMRSample.
"""

import pytest
from datetime import datetime

from app.models import db, User, Sample, MSSample, NMRSample, SampleStatus, STATUS_NAMES


class TestUser:
    """Tests du modèle User."""

    def test_create_user(self, db, user_factory):
        user = user_factory(username='alice', email='alice@test.com')
        assert user.id is not None
        assert user.username == 'alice'
        assert user.email == 'alice@test.com'

    def test_password_hashing(self, db, user_factory):
        user = user_factory(password='mypassword')
        assert user.password_hash != 'mypassword'
        assert user.check_password('mypassword') is True
        assert user.check_password('wrongpass') is False

    def test_get_teams_single(self, db):
        user = User(username='bob', email='bob@test.com', teams='Chemistry')
        db.session.add(user)
        db.session.commit()
        assert user.get_teams() == ['Chemistry']

    def test_get_teams_multiple(self, db):
        user = User(username='carol', email='carol@test.com', teams='Chem,Bio')
        db.session.add(user)
        db.session.commit()
        assert user.get_teams() == ['Chem', 'Bio']

    def test_get_teams_none(self, db):
        user = User(username='dave', email='dave@test.com')
        db.session.add(user)
        db.session.commit()
        assert user.get_teams() == []

    def test_is_local_user_ldap(self, db):
        user = User(username='ldapuser', email='ldap@test.com', is_ldap=True, ldap_dn='cn=x')
        assert user.is_local_user() is False

    def test_is_local_user_local(self, db):
        user = User(username='localuser', email='local@test.com', is_ldap=False, ldap_dn=None)
        assert user.is_local_user() is True

    def test_has_admin_access_global_admin(self, db):
        user = User(username='admin', email='admin@test.com', is_admin=True)
        assert user.has_admin_access() is True

    def test_has_admin_access_service_admin(self, db):
        user = User(username='msadmin', email='ms@test.com', admin_service='ms')
        assert user.has_admin_access() is True

    def test_has_admin_access_regular_user(self, db):
        user = User(username='regular', email='reg@test.com')
        assert user.has_admin_access() is False

    def test_is_service_admin_global(self, db):
        user = User(username='gadmin', email='ga@test.com', is_admin=True)
        assert user.is_service_admin('ms') is True
        assert user.is_service_admin('nmr') is True
        assert user.is_service_admin() is True

    def test_is_service_admin_ms(self, db):
        user = User(username='msa', email='msa@test.com', admin_service='ms')
        assert user.is_service_admin('ms') is True
        assert user.is_service_admin('nmr') is False
        assert user.is_service_admin() is True

    def test_is_service_admin_regular(self, db):
        user = User(username='reg2', email='reg2@test.com')
        assert user.is_service_admin('ms') is False
        assert user.is_service_admin() is False

    def test_get_role_name_admin(self, db):
        user = User(username='radmin', email='ra@test.com', is_admin=True)
        assert 'Admin' in user.get_role_name()

    def test_get_role_name_user(self, db):
        user = User(username='ruser', email='ru@test.com')
        assert user.get_role_name() == 'User'

    def test_can_access_own_sample(self, db, user_factory, sample_factory):
        user = user_factory()
        sample = sample_factory(user=user)
        assert user.can_access_sample(sample) is True

    def test_cannot_access_other_user_sample(self, db, user_factory, sample_factory):
        owner = user_factory(username='owner')
        other = user_factory(username='other')
        sample = sample_factory(user=owner, analysis_type='ms')
        assert other.can_access_sample(sample) is False

    def test_global_admin_can_access_any_sample(self, db, user_factory, sample_factory):
        admin = user_factory(username='gadmin', is_admin=True)
        owner = user_factory(username='owner2')
        sample = sample_factory(user=owner, analysis_type='nmr')
        assert admin.can_access_sample(sample) is True

    def test_service_admin_can_access_own_service_sample(self, db, user_factory, sample_factory):
        ms_admin = user_factory(username='msadm', admin_service='ms')
        owner = user_factory(username='owner3')
        sample = sample_factory(user=owner, analysis_type='ms')
        assert ms_admin.can_access_sample(sample) is True

    def test_service_admin_cannot_access_other_service_sample(self, db, user_factory, sample_factory):
        ms_admin = user_factory(username='msadm2', admin_service='ms')
        owner = user_factory(username='owner4')
        sample = sample_factory(user=owner, analysis_type='nmr')
        assert ms_admin.can_access_sample(sample) is False


class TestSample:
    """Tests du modèle Sample et ses classes filles."""

    def test_create_ms_sample(self, db, sample_factory):
        sample = sample_factory(analysis_type='ms', reference='MS-001')
        assert isinstance(sample, MSSample)
        assert sample.analysis_type == 'ms'
        assert sample.reference == 'MS-001'
        assert sample.get_type() == 'MS'

    def test_create_nmr_sample(self, db, sample_factory):
        sample = sample_factory(analysis_type='nmr', reference='NMR-001', frequency=400)
        assert isinstance(sample, NMRSample)
        assert sample.analysis_type == 'nmr'
        assert sample.get_type() == 'RMN'

    def test_default_status_pending(self, db, sample_factory):
        sample = sample_factory()
        assert sample.status == SampleStatus.pending
        assert sample.is_pending() is True
        assert sample.is_analysed() is False

    def test_set_status_to_analysed(self, db, sample_factory):
        sample = sample_factory()
        sample.set_status('analysed')
        assert sample.status == SampleStatus.analysed
        assert sample.is_analysed() is True
        assert sample.analysed_at is not None

    def test_set_status_with_enum(self, db, sample_factory):
        sample = sample_factory()
        sample.set_status(SampleStatus.cancelled)
        assert sample.status == SampleStatus.cancelled
        assert sample.analysed_at is None

    def test_uuid_generated(self, db, sample_factory):
        s1 = sample_factory(reference='S1')
        s2 = sample_factory(reference='S2')
        assert s1.uuid is not None
        assert s2.uuid is not None
        assert s1.uuid != s2.uuid

    def test_status_names_dict(self):
        assert "pending" in STATUS_NAMES
        assert "analysing" in STATUS_NAMES
        assert "analysed" in STATUS_NAMES
        assert "cancelled" in STATUS_NAMES

    def test_ms_sample_solvents(self, db, sample_factory):
        sample = sample_factory(
            analysis_type='ms',
            solvents='MeOH',
            other_solvent='Custom',
        )
        assert sample.solvents == 'MeOH'
        assert sample.other_solvent == 'Custom'

    def test_nmr_sample_fields(self, db, sample_factory):
        sample = sample_factory(
            analysis_type='nmr',
            stability=1,
            solvent='CDCl3',
            frequency=500,
            experiments='1H, 13C',
        )
        assert sample.stability == 1
        assert sample.solvent == 'CDCl3'
        assert sample.frequency == 500
        assert sample.experiments == '1H, 13C'

    def test_sample_belongs_to_user(self, db, user_factory, sample_factory):
        user = user_factory(username='sampleowner')
        sample = sample_factory(user=user, reference='OWN-001')
        assert sample.user_id == user.id
        assert sample in user.samples
        
    def test_set_status_analysed_twice_keeps_analysed_at(self, db, sample_factory):
        """Re-passer à 'analysed' ne doit pas rafraîchir analysed_at
        (évite de re-déclencher le mail de notification lors d'un re-download)."""
        from datetime import datetime, timedelta
        sample = sample_factory()
        sample.set_status('analysed')
        first = sample.analysed_at
        assert first is not None
        # Simule le temps qui passe
        past = datetime.utcnow() - timedelta(days=1)
        sample.analysed_at = past
        sample.set_status(SampleStatus.analysed)  # déjà analysed -> no-op sur analysed_at
        assert sample.analysed_at == past
        assert sample.status == SampleStatus.analysed

    def test_set_status_analysed_after_other_status_updates_analysed_at(self, db, sample_factory):
        """Passage effectif vers 'analysed' (depuis un autre statut) -> analysed_at renseigné."""
        sample = sample_factory()
        sample.set_status(SampleStatus.analysing)
        assert sample.analysed_at is None
        sample.set_status('analysed')
        assert sample.analysed_at is not None