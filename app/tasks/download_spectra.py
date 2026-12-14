from flask import current_app
from celery import shared_task

import os
import redis
import logging
import requests
import urllib3

from ..models import db, Sample, SampleStatus, MSSample
from ..utils.data_processing import UNIFIAPI, extract_trace_name
from ..utils.errors import sanitize_log, log_error
from ..utils.spectrum_download import download_spectrum_for_sample
from .celery_app import celery

LOCK_KEY = 'lock:download_spectra'

logger = logging.getLogger(__name__)

def round_floats(obj, precision=2):
    if isinstance(obj, float):
        return round(obj, precision)
    if isinstance(obj, dict):
        return {k: round_floats(v, precision) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [round_floats(x, precision) for x in obj]
    return obj

@celery.task(bind=True)
def download_spectra(self):
    """
    Tâche Celery pour récupérer les spectres depuis l'instrument.
    """

    r = celery.backend.client

    lock_acquired = False
    if r.get(LOCK_KEY) is None:
        r.set(LOCK_KEY, '1', nx=True, ex=3600)
        lock_acquired = r.get(LOCK_KEY) == '1'
    if not lock_acquired:
        logger.info("Task already running, execution of this task will be ignored.")
        return {'status': 'skipped', 'reason': 'task already running'}
    
    try:
        data_source_config = current_app.config['SERVICES']['ms']['data_source']
        if data_source_config['type'] != 'unifi':
            return {'status': 'skipped', 'reason': f'Data Source unsupported: {data_source_config["type"]}'}

        stmt = db.select(Sample) \
            .where(Sample.status == SampleStatus.analysing) \
            .where(Sample.analysis_type == 'ms')
        samples = db.session.scalars(stmt)
        total = db.session.scalar(db.select(db.func.count()).select_from(stmt.subquery()))

        if total == 0:
            logger.warning("No MS samples in analysing status found.")
            return {'status': 'success'}
        else:
            logger.info(f"{total} MS sample(s) in analysing status found.")

        api = UNIFIAPI(data_source_config['server'], certificate=data_source_config['certificate'])

        # Check that samples have results
        try:
            api.connect(data_source_config['username'], data_source_config['password'])
            data_folder = api.get_folder_by_path(data_source_config['data_folder'])
            uuids = {str(sample.uuid): sample for sample in samples}
            all_sample_items = [(item.description, item) for item in data_folder.items() if item.type == "SampleResult" and item.description in uuids]
            if not all_sample_items:
                logger.info(f"No spectra found for the requested uuids.")
                return {'status': 'skipped', 'reason': 'No spectra found for the requested uuids.'}
        except (requests.exceptions.ConnectTimeout, urllib3.exceptions.MaxRetryError) as e:
            log_error(e, "Connection to UNIFI server failed during spectra checking.")
            return {'status': 'failed', 'reason': 'Connection to UNIFI server failed during spectra checking.'}

        for sample in uuids.values():
            try:
                api.connect(data_source_config['username'], data_source_config['password'])
            except (requests.exceptions.ConnectTimeout, urllib3.exceptions.MaxRetryError) as e:
                log_error(e, f"Connection to UNIFI server failed for {sanitize_log(sample.reference)}")
                continue

            sample_items = [item for uuid, item in all_sample_items if uuid == str(sample.uuid)]
            if sample_items:
                logger.info(f"{len(sample_items)} sample item(s) found for sample reference: {sanitize_log(sample.reference)}.")
            download_spectrum_for_sample(sample, data_source_config, sample_items)

        return {'status': 'success'}
    finally:
        r.delete(LOCK_KEY)


@celery.task(bind=True)
def download_spectrum(self, sample_id):
    """Tâche Celery : Télécharge le spectre d'un échantillon depuis UNIFI (force=True)."""
    
    r = celery.backend.client

    lock_acquired = False
    if r.get(LOCK_KEY) is None:
        r.set(LOCK_KEY, '1', nx=True, ex=3600)
        lock_acquired = r.get(LOCK_KEY) == '1'
    if not lock_acquired:
        logger.info("Task already running, execution of this task will be ignored.")
        return {'status': 'skipped', 'reason': 'task already running'}
    
    try:
        sample = db.session.get(MSSample, sample_id)
        if not sample:
            logger.error(f"Update spectrum: sample {sample_id} not found")
            return {'ok': False, 'reason': 'Sample not found'}

        data_source_config = current_app.config['SERVICES']['ms']['data_source']
        if data_source_config.get('type') != 'unifi':
            return {'ok': False, 'reason': f'Data Source unsupported: {data_source_config.get("type")}'}

        try:
            api = UNIFIAPI(data_source_config['server'], certificate=data_source_config.get('certificate'))
            api.connect(data_source_config['username'], data_source_config['password'])
            data_folder = api.get_folder_by_path(data_source_config['data_folder'])
            sample_items = [item for item in data_folder.items()
                            if item.type == "SampleResult" and item.description == str(sample.uuid)]
        except (requests.exceptions.ConnectTimeout, urllib3.exceptions.MaxRetryError) as e:
            log_error(e, f"Spectrum update: UNIFI connection failed for {sanitize_log(sample.reference)}")
            return {'ok': False, 'reason': 'Connection to UNIFI server failed'}

        result = download_spectrum_for_sample(sample, data_source_config, sample_items, force=True)
        logger.info(f"Re-download sample {sanitize_log(sample.reference)} (ID={sample.id}): ok={result['ok']}")
        return result
    finally:
        r.delete(LOCK_KEY)