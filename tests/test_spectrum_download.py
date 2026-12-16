"""
Tests pour download_spectrum_for_sample (app.utils.spectrum_download)
et la route POST /ms/sample/<id>/spectrum/download.
"""

import os
import pytest
import requests
from unittest.mock import patch, MagicMock

from app.utils.spectrum_download import download_spectrum_for_sample
from app.models import db, SampleStatus, MSSample


def _ds_config():
    return {
        'type': 'unifi', 'server': 'localhost', 'username': 'u', 'password': 'p',
        'data_folder': 'root', 'certificate': None,
        'lockmass': {'formula': 'C28H37N5O7', 'tolerance': 20},
        'centroid': {'signal_to_noise': 1.0, 'threshold': {'absolute': 1e4, 'relative': 0.01}},
        'profile': {'max_points': 10000, 'peak_window': 0.5},
        'rt_range': {'min': 0.1, 'max': 0.3},
    }


def _make_item():
    item = MagicMock()
    item.createdAt = 1000
    sr = MagicMock()
    trace = MagicMock()
    trace.name = 'DDA TOF MS'
    trace.analyticalTechnique.ionisationMode = '+'
    lock_trace = MagicMock()
    lock_trace.name = 'MS LockSpray Reference Data'
    sr.spectruminfos.return_value = [trace, lock_trace]
    item.convert.return_value = sr
    return item


class TestDownloadSpectrumForSample:
    """download_spectrum_for_sample : logique de téléchargement UNIFI extraite."""

    def test_skip_if_mzml_exists(self, db, user_factory, sample_factory, tmp_path):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        mzml_dir = tmp_path / 'ms' / 'spectra'
        mzml_dir.mkdir(parents=True)
        (mzml_dir / f'{sample.id}.mzML').write_text('existing')
        result = download_spectrum_for_sample(sample, _ds_config(), [_make_item()],
                                              force=False, upload_folder=str(tmp_path))
        assert result['ok'] is False
        assert result['reason'] == 'mzML file already exists'

    def test_force_downloads_even_if_exists(self, db, user_factory, sample_factory, tmp_path):
        import numpy as np
        import pyopenms as oms
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        mzml_dir = tmp_path / 'ms' / 'spectra'
        mzml_dir.mkdir(parents=True)
        (mzml_dir / f'{sample.id}.mzML').write_text('old')
        real_spec = oms.MSSpectrum()
        real_spec.set_peaks((np.array([100.0]), np.array([1000.0])))
        with patch('app.utils.spectrum_download.download_spectra_to_openms') as mock_dl, \
             patch('app.utils.spectrum_download.lock_mass_correct') as mock_cl, \
             patch('app.utils.spectrum_download.average_spectrum', return_value=real_spec), \
             patch('app.utils.spectrum_download.filter_centroid_peaks', side_effect=lambda s, **kw: s), \
             patch('app.utils.spectrum_download.downsample_profile', side_effect=lambda s, **kw: s), \
             patch('app.utils.spectrum_download.auto_annotate_sample', return_value=2), \
             patch('app.utils.spectrum_download.os.replace'):
            mock_dl.return_value = MagicMock()
            mock_cl.return_value = (MagicMock(), MagicMock())
            result = download_spectrum_for_sample(sample, _ds_config(), [_make_item()],
                                                  force=True, upload_folder=str(tmp_path))
            assert result['ok'] is True
            assert result['num_annotations'] == 2
            db.session.expire_all()
            assert sample.status == SampleStatus.analysed

    def test_no_sample_items(self, db, user_factory, sample_factory, tmp_path):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        result = download_spectrum_for_sample(sample, _ds_config(), [],
                                              upload_folder=str(tmp_path))
        assert result['ok'] is False
        assert 'No sample item' in result['reason']

    def test_connection_error(self, db, user_factory, sample_factory, tmp_path):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        with patch('app.utils.spectrum_download.download_spectra_to_openms',
                   side_effect=requests.exceptions.ConnectTimeout("timeout")):
            result = download_spectrum_for_sample(sample, _ds_config(), [_make_item()],
                                                  upload_folder=str(tmp_path))
            assert result['ok'] is False
            assert 'UNIFI' in result['reason']

    def test_success_creates_annotations(self, db, user_factory, sample_factory, tmp_path):
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0)
        with patch('app.utils.spectrum_download.download_spectra_to_openms') as mock_dl, \
             patch('app.utils.spectrum_download.lock_mass_correct') as mock_cl, \
             patch('app.utils.spectrum_download.average_spectrum') as mock_avg, \
             patch('app.utils.spectrum_download.centroid_experiment', side_effect=lambda s, **kw: s), \
             patch('app.utils.spectrum_download.filter_centroid_peaks', side_effect=lambda s, **kw: s), \
             patch('app.utils.spectrum_download.downsample_profile', side_effect=lambda s, **kw: s), \
             patch('app.utils.spectrum_download.os.replace'):
            import numpy as np
            import pyopenms as oms
            centroid = oms.MSSpectrum()
            centroid.set_peaks((np.array([101.0073]), np.array([1000.0])))
            mock_dl.return_value = MagicMock()
            mock_cl.return_value = (MagicMock(), MagicMock())
            mock_avg.return_value = centroid
            result = download_spectrum_for_sample(sample, _ds_config(), [_make_item()],
                                                  upload_folder=str(tmp_path))
            print(result)
            assert result['ok'] is True
            assert result['num_annotations'] >= 1

    def test_atomic_write_uses_tmp_then_replace(self, db, user_factory, sample_factory, tmp_path):
        """Le mzML est d'abord écrit dans un fichier .tmp puis renommé (os.replace),
        pour qu'un lecteur concurrent ne voie jamais un fichier partiel."""
        import numpy as np
        import pyopenms as oms
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0)
        real_spec = oms.MSSpectrum()
        real_spec.set_peaks((np.array([101.0073]), np.array([1000.0])))
        with patch('app.utils.spectrum_download.download_spectra_to_openms') as mock_dl, \
             patch('app.utils.spectrum_download.lock_mass_correct') as mock_cl, \
             patch('app.utils.spectrum_download.average_spectrum', return_value=real_spec), \
             patch('app.utils.spectrum_download.filter_centroid_peaks', side_effect=lambda s, **kw: s), \
             patch('app.utils.spectrum_download.downsample_profile', side_effect=lambda s, **kw: s), \
             patch('app.utils.spectrum_download.auto_annotate_sample', return_value=1), \
             patch('app.utils.spectrum_download.os.replace') as mock_replace, \
             patch('app.utils.spectrum_download.oms.MzMLFile') as mock_mzml_cls:
            mock_dl.return_value = MagicMock()
            mock_cl.return_value = (MagicMock(), MagicMock())
            result = download_spectrum_for_sample(sample, _ds_config(), [_make_item()],
                                                  upload_folder=str(tmp_path))
            assert result['ok'] is True
            # store() appelé avec le fichier .tmp, jamais directement le final
            store_args = mock_mzml_cls.return_value.store.call_args[0]
            assert store_args[0].endswith('.mzML.tmp')
            # puis renommage atomique tmp -> final
            mock_replace.assert_called_once()
            src, dst = mock_replace.call_args[0]
            assert src == store_args[0]
            assert dst.endswith('.mzML') and not dst.endswith('.tmp')

class TestdownloadRoute:
    """POST /ms/sample/<id>/spectrum/download."""

    @pytest.fixture
    def admin_client(self, client, db, user_factory):
        admin = user_factory(username='dladmin', password='pass123', is_admin=True, teams='Admin')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(admin.id)
            sess['_fresh'] = True
        return client, admin

    @pytest.fixture
    def user_client(self, client, db, user_factory):
        user = user_factory(username='dluser', password='pass123', teams='Chem')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        return client, user

    def test_download_as_admin_launches_celery_task(self, admin_client, sample_factory):
        """La route délègue à la tâche Celery (ne bloque pas sur le réseau UNIFI)."""
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms')
        with patch('app.routes.ms_routes.download_spectrum_task') as mock_task:
            mock_task.delay.return_value = MagicMock(id='task-123')
            response = client.post(f'/ms/sample/{sample.id}/spectrum/download',
                                   follow_redirects=False)
            assert response.status_code == 302
            mock_task.delay.assert_called_once_with(sample.id)

    def test_download_denied_for_regular_user(self, user_client, sample_factory):
        client, user = user_client
        sample = sample_factory(user=user, analysis_type='ms')
        with patch('app.routes.ms_routes.download_spectrum_task') as mock_task:
            response = client.post(f'/ms/sample/{sample.id}/spectrum/download',
                                   follow_redirects=False)
            assert response.status_code == 302
            mock_task.delay.assert_not_called()

    def test_redownload_ajax_returns_task_id(self, admin_client, sample_factory):
        """Requête AJAX (X-Requested-With) -> JSON avec task_id pour le suivi JS."""
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms')
        with patch('app.routes.ms_routes.download_spectrum_task') as mock_task:
            mock_task.delay.return_value = MagicMock(id='task-abc')
            response = client.post(f'/ms/sample/{sample.id}/spectrum/download',
                                   headers={'X-Requested-With': 'XMLHttpRequest',
                                            'Accept': 'application/json'})
            assert response.status_code == 200
            data = response.get_json()
            assert data['task_id'] == 'task-abc'
            assert data['sample_id'] == sample.id


class TestRedownloadStatusRoute:
    """GET /ms/sample/<id>/spectrum/download/status/<task_id>."""

    @pytest.fixture
    def admin_client(self, client, db, user_factory):
        admin = user_factory(username='statadmin', password='pass123', is_admin=True, teams='Admin')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(admin.id)
            sess['_fresh'] = True
        return client, admin

    def test_status_pending(self, admin_client, sample_factory):
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms')
        with patch('app.routes.ms_routes._celery.AsyncResult') as mock_ar:
            mock_ar.return_value.state = 'PENDING'
            mock_ar.return_value.result = None
            response = client.get(f'/ms/sample/{sample.id}/spectrum/download/status/task-x')
            assert response.status_code == 200
            data = response.get_json()
            assert data['state'] == 'PENDING'
            assert data['ok'] is None

    def test_status_success(self, admin_client, sample_factory):
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms')
        with patch('app.routes.ms_routes._celery.AsyncResult') as mock_ar:
            mock_ar.return_value.state = 'SUCCESS'
            mock_ar.return_value.result = {'ok': True, 'reason': None, 'num_annotations': 5}
            response = client.get(f'/ms/sample/{sample.id}/spectrum/download/status/task-y')
            data = response.get_json()
            assert data['state'] == 'SUCCESS'
            assert data['ok'] is True
            assert data['num_annotations'] == 5

    def test_status_failure(self, admin_client, sample_factory):
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms')
        with patch('app.routes.ms_routes._celery.AsyncResult') as mock_ar:
            mock_ar.return_value.state = 'FAILURE'
            mock_ar.return_value.result = Exception('boom')
            response = client.get(f'/ms/sample/{sample.id}/spectrum/download/status/task-z')
            data = response.get_json()
            assert data['state'] == 'FAILURE'
            assert data['ok'] is False
            assert 'boom' in data['reason']

    def test_status_denied_for_regular_user(self, client, db, user_factory, sample_factory):
        user = user_factory(username='statuser', password='pass123', teams='Chem')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        sample = sample_factory(user=user, analysis_type='ms')
        response = client.get(f'/ms/sample/{sample.id}/spectrum/download/status/task-x')
        assert response.status_code == 403

    def test_download_non_unifi_source(self, admin_client, sample_factory, app):
        client, admin = admin_client
        sample = sample_factory(user=admin, analysis_type='ms')
        with app.app_context():
            services = dict(app.config['SERVICES'])
            ms = dict(services['ms'])
            ms['data_source'] = {'type': 'other'}
            services['ms'] = ms
            app.config['SERVICES'] = services
        with patch('app.routes.ms_routes.download_spectrum_task') as mock_task:
            response = client.post(f'/ms/sample/{sample.id}/spectrum/download',
                                   follow_redirects=False)
            assert response.status_code == 302
            mock_task.delay.assert_not_called()

    def test_download_as_ms_service_admin(self, client, db, user_factory, sample_factory):
        ms_admin = user_factory(username='msdl', admin_service='ms')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(ms_admin.id)
            sess['_fresh'] = True
        sample = sample_factory(user=ms_admin, analysis_type='ms')
        with patch('app.routes.ms_routes.download_spectrum_task') as mock_task:
            mock_task.delay.return_value = MagicMock(id='task-456')
            response = client.post(f'/ms/sample/{sample.id}/spectrum/download',
                                   follow_redirects=False)
            assert response.status_code == 302
            mock_task.delay.assert_called_once_with(sample.id)


class TestdownloadCeleryTask:
    """Tâche download_spectrum (app.tasks.download_spectra)."""

    def test_task_sample_not_found(self, app):
        from app.tasks.download_spectra import download_spectrum
        with app.app_context():
            result = download_spectrum.run(99999)
            assert result['ok'] is False
            assert 'not found' in result['reason'].lower()

    def test_task_delegates_with_force(self, app, db, user_factory, sample_factory):
        """La tâche appelle download_spectrum_for_sample avec force=True."""
        from app.tasks.download_spectra import download_spectrum
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        fake = {'ok': True, 'mzml_file': '/tmp/x.mzML', 'num_annotations': 1, 'reason': None}
        with app.app_context(), \
             patch('app.tasks.download_spectra.UNIFIAPI') as mock_api_cls, \
             patch('app.tasks.download_spectra.download_spectrum_for_sample', return_value=fake) as mock_dl:
            mock_api = MagicMock()
            mock_api_cls.return_value = mock_api
            folder = MagicMock()
            folder.items = MagicMock(return_value=[])
            mock_api.get_folder_by_path.return_value = folder
            result = download_spectrum.run(sample.id)
            assert result['ok'] is True
            mock_dl.assert_called_once()
            _, kwargs = mock_dl.call_args
            assert kwargs.get('force') is True

    def test_task_non_unifi(self, app, db, user_factory, sample_factory):
        from app.tasks.download_spectra import download_spectrum
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        with app.app_context():
            services = dict(app.config['SERVICES'])
            ms = dict(services['ms'])
            ms['data_source'] = {'type': 'other'}
            services['ms'] = ms
            app.config['SERVICES'] = services
            result = download_spectrum.run(sample.id)
            assert result['ok'] is False


class TestSampleSpectrumPageRender:
    """GET /ms/sample/<id>/spectrum : la page doit se rendre sans erreur Jinja
    (régression : %(num)s dans une chaîne _() sans variable -> KeyError)."""

    def test_page_renders_with_admin_buttons(self, client, db, user_factory, sample_factory, app, tmp_path):
        admin = user_factory(username='renderadmin', password='pass123', is_admin=True, teams='Admin')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(admin.id)
            sess['_fresh'] = True
        sample = sample_factory(user=admin, analysis_type='ms', mass=100.0)
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            spectra_dir = tmp_path / 'ms' / 'spectra'
            spectra_dir.mkdir(parents=True)
            (spectra_dir / f'{sample.id}.mzML').write_text('<mzML/>')
        fake_spectra = {
            '+': {'centroid': [], 'profile': [], 'scan_window': None, 'bpi': None},
            '-': {'centroid': [], 'profile': [], 'scan_window': None, 'bpi': None},
            'method': 'ESI',
        }
        with patch('app.routes.ms_routes.load_mzml_spectra', return_value=fake_spectra):
            response = client.get(f'/ms/sample/{sample.id}/spectrum')
            assert response.status_code == 200
            html = response.get_data(as_text=True)
            assert 'id="download-spectrum"' in html
            assert 'data-target="download-spectrum"' in html
            assert "getElementById('download-spectrum')" in html         # JS de suivi émis

    def test_page_hides_admin_buttons_for_regular_user(self, client, db, user_factory, sample_factory, app, tmp_path):
        user = user_factory(username='renderuser', password='pass123', teams='Chem')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id)
            sess['_fresh'] = True
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0)
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            spectra_dir = tmp_path / 'ms' / 'spectra'
            spectra_dir.mkdir(parents=True)
            (spectra_dir / f'{sample.id}.mzML').write_text('<mzML/>')
        fake_spectra = {
            '+': {'centroid': [], 'profile': [], 'scan_window': None, 'bpi': None},
            '-': {'centroid': [], 'profile': [], 'scan_window': None, 'bpi': None},
            'method': 'ESI',
        }
        with patch('app.routes.ms_routes.load_mzml_spectra', return_value=fake_spectra):
            response = client.get(f'/ms/sample/{sample.id}/spectrum')
            assert response.status_code == 200
            html = response.get_data(as_text=True)
            assert 'id="download-spectrum"' not in html
            assert 'data-target="download-spectrum"' not in html
            assert "getElementById('download-spectrum')" not in html     # JS de suivi non émis
            

class TestMaxIntensityWarning:
    """Affichage de l'intensité max en rouge si < intensity_warning_threshold (1e6)."""

    def _get_page(self, client, sample, app, tmp_path, peaks_pos, bpi):
        with app.app_context():
            app.config['UPLOAD_FOLDER'] = str(tmp_path)
            spectra_dir = tmp_path / 'ms' / 'spectra'
            spectra_dir.mkdir(parents=True, exist_ok=True)
            (spectra_dir / f'{sample.id}.mzML').write_text('<mzML/>')
        fake = {'+': {'centroid': peaks_pos, 'profile': [], 'scan_window': None, 'bpi': bpi},
                '-': {'centroid': [], 'profile': [], 'scan_window': None, 'bpi': bpi},
                'method': 'ESI'}
        with patch('app.routes.ms_routes.load_mzml_spectra', return_value=fake):
            return client.get(f'/ms/sample/{sample.id}/spectrum')

    def test_low_intensity_shown_in_red(self, client, db, user_factory, sample_factory, app, tmp_path):
        user = user_factory(username='lowint', password='p', teams='Chem')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id); sess['_fresh'] = True
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0, formula='C6H6')
        peaks = [{'x': 101.0, 'y': 1e4}]  
        response = self._get_page(client, sample, app, tmp_path, peaks, bpi=1e4)  # 1e4 < 1e6 -> rouge
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert 'max-intensity-warning' in html
        assert 'text-danger' in html

    def test_high_intensity_not_red(self, client, db, user_factory, sample_factory, app, tmp_path):
        user = user_factory(username='highint', password='p', teams='Chem')
        with client.session_transaction() as sess:
            sess['_user_id'] = str(user.id); sess['_fresh'] = True
        sample = sample_factory(user=user, analysis_type='ms', mass=100.0, formula='C6H6')
        peaks = [{'x': 101.0, 'y': 5e8}]
        response = self._get_page(client, sample, app, tmp_path, peaks, bpi=5e8)  # 5e8 > 1e6 -> normal
        html = response.get_data(as_text=True)
        assert 'id="max-intensity"' in html
        assert 'max-intensity-warning' not in html
            
            
class TestDownloadSpectraLock:
    """Régression : le lock Redis LOCK_KEY ne doit pas fuiter entre les tests.
    Si le lock est posé, download_spectra retourne {'status': 'skipped', ...}."""

    def test_lock_set_returns_skipped(self, app):
        from app.tasks.download_spectra import download_spectra, LOCK_KEY
        from app.tasks.celery_app import celery as celery_app
        with app.app_context():
            celery_app.backend.client.set(LOCK_KEY, '1', nx=True, ex=3600)
            result = download_spectra.run()
            assert result == {'status': 'skipped', 'reason': 'task already running'}
            celery_app.backend.client.delete(LOCK_KEY)

    def test_lock_cleaned_by_fixture(self, app):
        """Après le passage de la fixture autouse _clean_celery_locks, le lock est absent."""
        from app.tasks.download_spectra import LOCK_KEY
        from app.tasks.celery_app import celery as celery_app
        with app.app_context():
            assert celery_app.backend.client.get(LOCK_KEY) is None

    
class TestPerSampleLock:
    """Lock par échantillon (lock:spectrum:<id>) dans download_spectrum_for_sample."""

    def test_lock_held_returns_skipped(self, db, user_factory, sample_factory, tmp_path):
        """Si le lock de l'échantillon est déjà posé -> {'ok': False, reason: 'task already running'}."""
        from app.tasks.celery_app import celery as celery_app
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        lock_key = f'lock:spectrum:{sample.id}'
        celery_app.backend.client.set(lock_key, '1', nx=True, ex=600)
        try:
            result = download_spectrum_for_sample(sample, _ds_config(), [_make_item()],
                                                  upload_folder=str(tmp_path), use_lock=True)
            assert result['ok'] is False
            assert result['reason'] == 'task already running'
        finally:
            celery_app.backend.client.delete(lock_key)

    def test_lock_released_after_call(self, db, user_factory, sample_factory, tmp_path, app):
        """Après un appel (même en échec), le lock par échantillon est libéré."""
        import numpy as np
        import pyopenms as oms
        from app.tasks.celery_app import celery as celery_app
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms')
        real_spec = oms.MSSpectrum()
        real_spec.set_peaks((np.array([100.0]), np.array([1000.0])))
        lock_key = f'lock:spectrum:{sample.id}'
        with app.app_context(), \
             patch('app.utils.spectrum_download.download_spectra_to_openms') as mock_dl, \
             patch('app.utils.spectrum_download.lock_mass_correct') as mock_cl, \
             patch('app.utils.spectrum_download.average_spectrum', return_value=real_spec), \
             patch('app.utils.spectrum_download.filter_centroid_peaks', side_effect=lambda s, **kw: s), \
             patch('app.utils.spectrum_download.downsample_profile', side_effect=lambda s, **kw: s), \
             patch('app.utils.spectrum_download.auto_annotate_sample', return_value=0), \
             patch('app.utils.spectrum_download.os.replace'):
            mock_dl.return_value = MagicMock()
            mock_cl.return_value = (MagicMock(), MagicMock())
            result = download_spectrum_for_sample(sample, _ds_config(), [_make_item()],
                                                  upload_folder=str(tmp_path), use_lock=True)
            assert result['ok'] is True
            assert celery_app.backend.client.get(lock_key) is None  # lock libéré