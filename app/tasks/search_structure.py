import json
import time
import logging

from celery.exceptions import SoftTimeLimitExceeded
from flask import current_app

from rdkit import Chem, DataStructs
from rdkit.Chem import rdFingerprintGenerator

from ..models import db, Sample
from .celery_app import celery

logger = logging.getLogger(__name__)

BATCH_SIZE = 200  # échantillons traités entre deux points de progression
SEARCH_CACHE_TTL = 900  # 15 min

_FP_GEN = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)

@celery.task(bind=True, queue='search', soft_time_limit=540, time_limit=600)  # 9 min soft / 10 min hard
def search_by_substructure(self, query_smarts: str, analysis_type: str | None = None,
                           cache_key: str | None = None):
    """Recherche de sous-structure (motif SMARTS) sur Samples.smiles, par batchs,
    avec prescreening par fingerprint Morgan et progression publiable (PROGRESS).
    Écrit le résultat final dans Redis (TTL SEARCH_CACHE_TTL) si cache_key fourni.

    analysis_type ('ms'/'nmr') restreint la recherche au service d'un admin
    de service ; None = tous les échantillons (admin global).
    """
    try:
        query = Chem.MolFromSmarts(query_smarts)
        if query is None:
            return {'ok': False, 'error': 'Invalid SMARTS query'}
        Chem.SanitizeMol(query)
        
        try:
            qfp_bits = set(_FP_GEN.GetFingerprint(query).GetNonzeroElements())
        except Exception:
            qfp_bits = None  # prescreen désactivé, matching complet pour tous

        stmt = db.select(
            Sample.id, Sample.reference, Sample.analysis_type,
            Sample.status, Sample.smiles, Sample.fp,
        ).where(Sample.smiles.isnot(None))
        if analysis_type in ('ms', 'nmr'):
            stmt = stmt.where(Sample.analysis_type == analysis_type)

        rows = db.session.execute(
            stmt.execution_options(yield_per=500)
        ).all()
        total = len(rows)
        results = []
        
        def bookkeeping(i):
            if (i + 1) % BATCH_SIZE == 0 or i + 1 == total:
                self.update_state(state='PROGRESS', meta={
                    'current': i + 1, 'total': total, 'found': len(results),
                    'results': results,
                })
                db.session.remove()  # libère la session entre les batchs
                time.sleep(0)        # rend la main à l'event loop du worker
        
        for i, (sid, ref, atype, status, smiles, fp) in enumerate(rows):
            # Prescreen : si un fp est stocké, plus besoin de parser le SMILES pour les non-candidats
            if fp is not None and qfp_bits is not None \
                    and not qfp_bits.issubset(fp_to_bits(fp)):
                bookkeeping(i)
                continue
            
            mol = Chem.MolFromSmiles(smiles)
            if mol is None:
                bookkeeping(i)
                continue
            
            if fp is None and qfp_bits is not None:
                if not qfp_bits.issubset(set(fp_generator.GetFingerprint(mol).GetNonzeroElements())):
                    bookkeeping(i)
                    continue
                    
            hit_ats = list(mol.GetSubstructMatch(query)) if mol is not None else ()
            if hit_ats:
                hit_bonds = []
                for bond in query.GetBonds():
                   aid1 = hit_ats[bond.GetBeginAtomIdx()]
                   aid2 = hit_ats[bond.GetEndAtomIdx()]
                   hit_bonds.append(mol.GetBondBetweenAtoms(aid1,aid2).GetIdx())
                results.append({
                    'id': sid,
                    'reference': ref,
                    'analysis_type': atype,
                    'status': status.name if status else None,
                    'hit_ats': hit_ats,   # indices des atomes qui matchent la sous-structure
                    'hit_bonds': hit_bonds,
                })
            bookkeeping(i)
        
        result = {'ok': True, 'total': total, 'found': len(results), 'results': results}
        if cache_key:
            try:
                from redis import Redis
                r = Redis.from_url(current_app.config['CELERY_RESULT_BACKEND'])
                r.setex(f'search:result:{cache_key}', SEARCH_CACHE_TTL, json.dumps(result))
            except Exception:
                pass  # le cache ne doit jamais faire échouer la recherche
        return result
    except SoftTimeLimitExceeded:
        logger.warning(f"Recherche interrompue (soft time limit) : {query_smarts[:80]}")
        return {'ok': False, 'error': 'Search timed out (soft time limit exceeded)'}
    

def invalidate_search_cache():
    """Vide le cache des résultats de recherche (à appeler quand un Sample change)."""
    try:
        from redis import Redis
        from flask import current_app
        r = Redis.from_url(current_app.config['CELERY_RESULT_BACKEND'])
        keys = list(r.scan_iter('search:result:*'))
        if keys:
            r.delete(*keys)
    except Exception:
        pass


@celery.task(queue='default')
def log_search_queue():
    """Log la longueur de la file 'search' (beat toutes les 60 s) ; warning si > 20."""
    from flask import current_app
    from redis import Redis
    r = Redis.from_url(current_app.config['CELERY_BROKER_URL'])
    n = r.llen('search')
    if n > 20:
        logger.warning(f"File 'search' longue : {n} tâche(s) en attente")
    else:
        logger.info(f"File 'search' : {n} tâche(s) en attente")
    return {'queue_length': n}