"""
Téléchargement d'un spectre depuis UNIFI pour un échantillon MS.

Fonction partagée entre la tâche Celery `download_spectra` (téléchargement
automatique horaire) et la route admin de re-téléchargement manuel.
"""

import os
import logging

import pyopenms as oms
import requests
import urllib3
from flask import current_app

from ..models import db, SampleStatus
from .data_processing import (download_spectra_to_openms, extract_trace_name,
                              lock_mass_correct, average_spectrum, centroid_experiment,
                              RTRange, downsample_profile, filter_centroid_peaks)
from .errors import sanitize_log, log_error
from .peak_annotation import auto_annotate_sample

logger = logging.getLogger(__name__)


def download_spectrum_for_sample(sample, data_source_config, sample_items,
                                 force: bool = False,
                                 upload_folder: str = None,
                                 notify: bool = True,
                                 use_lock: bool = True) -> dict:
    """Télécharge le spectre d'un échantillon depuis UNIFI, l'enregistre en mzML,
    passe le statut à 'analysed' et lance l'annotation automatique des pics.
    Note : set_status ne rafraîchit analysed_at que si le statut change réellement,
    donc un re-download sur un échantillon déjà 'analysed' ne re-déclenche pas le mail.

    Args:
        sample: objet MSSample
        data_source_config: dict SERVICES['ms']['data_source'] (config UNIFI)
        sample_items: liste des items UNIFI (SampleResult) correspondant à sample.uuid
        force: si True, re-télécharge même si le fichier mzML existe déjà
        upload_folder: dossier de base des uploads (défaut: current_app.config)
        use_lock: si True, pose un lock par échantillon (lock:spectrum:<id>) pour éviter
                  qu'un re-download manuel et la tâche horaire n'écrivent le même
                  fichier en même temps. Mettre False dans les tests.

    Returns:
        {'ok': bool, 'mzml_file': str|None, 'num_annotations': int,
         'reason': str|None} — reason renseigné si ok=False
    """
    from ..tasks.celery_app import celery
    
    lock_key = f'lock:spectrum:{sample.id}'
    r = celery.backend.client

    lock_acquired = False
    if r.get(lock_key) is None:
        r.set(lock_key, '1', nx=True, ex=3600)
        lock_acquired = r.get(lock_key) in ('1', b'1')
    if not lock_acquired:
        logger.info("Task already running, execution of this task will be ignored.")
        return {'ok': False, 'status': 'skipped', 'reason': 'task already running'}
        
    try:
        upload_folder = upload_folder or current_app.config['UPLOAD_FOLDER']
        mzml_folder = os.path.join(upload_folder, sample.analysis_type, 'spectra')
        os.makedirs(mzml_folder, exist_ok=True)
        mzml_file = os.path.join(mzml_folder, f'{sample.id}.mzML')

        if os.path.exists(mzml_file) and not force:
            logger.info(f"Skipped spectra downloading for {sanitize_log(sample.reference)} as mzML file already exists.")
            return {'ok': False, 'status': 'skipped', 'mzml_file': mzml_file, 'num_annotations': 0,
                    'reason': 'mzML file already exists'}

        if not sample_items:
            logger.warning(f"No sample item found for sample reference: {sanitize_log(sample.reference)}.")
            return {'ok': False, 'mzml_file': None, 'num_annotations': 0,
                    'reason': 'No sample item found on UNIFI'}
        
        sample_items = sorted(sample_items, key=lambda item: item.createdAt, reverse=True)
        sample_results = [item.convert() for item in sample_items]

        # Retrieve lock mass corrected data in both polarity
        spectra = {}
        for sr in sample_results:
            specinfos = sr.spectruminfos()
            specinfos = {extract_trace_name(trace.name): trace for trace in specinfos}
            ionisation_mode = specinfos['DDA TOF MS'].analyticalTechnique.ionisationMode

            if ionisation_mode in spectra.keys():
                continue

            # Get data from server
            lock_exp = download_spectra_to_openms(specinfos['MS LockSpray Reference Data'])
            data_exp = download_spectra_to_openms(specinfos['DDA TOF MS'])

            # Centroid and Lock mass correct spectra
            data_corrected_profile_exp = lock_mass_correct(
                data_exp, lock_exp,
                lockmass_formula=data_source_config['lockmass']['formula'],
                tol_ppm=data_source_config['lockmass']['tolerance'],
                signal_to_noise=data_source_config['centroid']['signal_to_noise']
            )

            # Average spectra
            rt_range = RTRange(data_source_config['rt_range']['min'], data_source_config['rt_range']['max'])
            average_profile_spec = average_spectrum(data_corrected_profile_exp, rt_range=rt_range)
            average_centroid_spec = centroid_experiment(
                average_profile_spec,
                signal_to_noise=data_source_config['centroid']['signal_to_noise'])

            # Downsample profile spectrum
            centroid_mzs = average_centroid_spec.get_peaks()[0]
            average_profile_spec = downsample_profile(
                average_profile_spec,
                max_points=data_source_config['profile']['max_points'],
                centroid_mzs=centroid_mzs,
                peak_window=data_source_config['profile']['peak_window'])

            # Filter peaks below threshold, deisotope and remove uncharged peaks
            average_centroid_spec = filter_centroid_peaks(
                average_centroid_spec,
                abs_threshold=data_source_config['centroid']['threshold']['absolute'],
                rel_threshold=data_source_config['centroid']['threshold']['relative']
            )

            spectra[ionisation_mode] = {
                'centroid': average_centroid_spec,
                'profile': average_profile_spec,
            }

            if {'+', '-'} <= spectra.keys():
                break

        exp = oms.MSExperiment()
        for data in spectra.values():
            exp.addSpectrum(data['centroid'])
            exp.addSpectrum(data['profile'])
        opts = oms.PeakFileOptions()
        opts.setZstdCompression(True)
        opts.setMz32Bit(False)        # m/z en 32 bits (gain d'espace)
        opts.setIntensity32Bit(True)   # intensités en 32 bits (gain d'espace)
        mzml = oms.MzMLFile()
        mzml.setOptions(opts)
        # Écriture atomique : on écrit dans un fichier temporaire puis on renomme,
        # pour qu'un lecteur concurrent (page spectre) voie l'ancien ou le nouveau
        # fichier complet, jamais un fichier partiel en cours d'écriture.
        tmp_file = mzml_file + '.tmp'
        mzml.store(tmp_file, exp)
        os.replace(tmp_file, mzml_file)  # rename atomique

        sample.set_status(SampleStatus.analysed)
    except (requests.exceptions.ConnectTimeout, urllib3.exceptions.MaxRetryError) as e:
        log_error(e, f"Connection to UNIFI server failed during spectra downloading for {sanitize_log(sample.reference)}")
        return {'ok': False, 'mzml_file': None, 'num_annotations': 0,
                'reason': 'Connection to UNIFI server failed'}
    finally:
        r.delete(lock_key)

    num_annotations = 0
    try:
        num_annotations = auto_annotate_sample(sample, spectra, replace=True, commit=False)
        if num_annotations:
            logger.info(f"{num_annotations} peaks automatically annotated for {sanitize_log(sample.reference)}.")
    except Exception as e:
        log_error(e, f"Automatic peak annotation failed for {sanitize_log(sample.reference)}")

    try:
        db.session.commit()
        num_spectra = len(spectra)
        logger.info(f"{num_spectra} {'spectra' if num_spectra > 1 else 'spectrum'} successfully saved to '{mzml_file}'.")
        return {'ok': True, 'mzml_file': mzml_file, 'num_annotations': num_annotations, 'reason': None}
    except Exception as e:
        db.session.rollback()
        for f in (mzml_file, mzml_file + '.tmp'):
            if os.path.exists(f):
                os.remove(f)
        logger.warning(f"File was not saved because the following error occured: {e}")
        return {'ok': False, 'mzml_file': None, 'num_annotations': 0, 'reason': str(e)}