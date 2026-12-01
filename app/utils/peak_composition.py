import itertools
import math
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pyopenms as oms

from numba import njit
from numba.core import types
from numba.typed import List
from rdkit import Chem

_PERIODIC_TABLE = Chem.GetPeriodicTable()
_VALENCE_CACHE = {}

def _default_valence(sym: str) -> int:
    '''Valence par défaut d'un élément via rdkit (Chem.GetPeriodicTable().GetDefaultValence),
    0 si inconnue ou non définie (ex. métaux sans valence par défaut). Mise en cache.'''
    if sym not in _VALENCE_CACHE:
        try:
            v = int(_PERIODIC_TABLE.GetDefaultValence(sym))
        except Exception:
            v = 0
        _VALENCE_CACHE[sym] = v if v > 0 else 0
    return _VALENCE_CACHE[sym]

ELEMENT_DB = oms.ElementDB.getInstance()
# Ensemble CHNSOP + halogènes (F Cl Br I) + Si (jeu d'éléments des Seven Golden Rules)
SUPPORTED_ELEMENTS = ('C', 'H', 'N', 'O', 'P', 'S', 'F', 'Cl', 'Br', 'I', 'Si')
ISOTOPE_SPACING = 1.00335  # écart de masse 13C-12C (Da)

# Règles de filtrage (Seven Golden Rules) activables individuellement :
# 'hc' = plage du ratio H/C,
# 'nops_c' = ratios N/C, O/C, P/C, S/C,
# 'nops' = nombre absolu d'hétéroatomes N+O+P+S
# 'rdbe' = plage du RDBE,
# 'integer_rdbe' = RDBE entier (règle LEWIS/SENIOR : H + halogènes + N + P pair)
FORMULA_RULES = ('hc', 'nops_c', 'nops', 'rdbe', 'integer_rdbe')
DEFAULT_RULES = frozenset(FORMULA_RULES)

# Ordre de parcours de l'énumération : éléments par masse décroissante, H en dernier
_ELEMENT_ORDER = [s for s in sorted(SUPPORTED_ELEMENTS,
                                    key=lambda s: ELEMENT_DB.getElement(s).getMonoWeight(),
                                    reverse=True) if s != 'H'] + ['H']

_FORMULA_PART_RE = re.compile(r'([A-Z][a-z]?)(\d*)')

def parse_formula_counts(formula: str) -> dict:
    '''Parse une formule brute (ex. 'C6H12O6') en dict {symbole: effectif}.

    Tout élément connu de la base pyopenms est accepté, y compris hors SUPPORTED_ELEMENTS
    (ex. 'B') : ces éléments supplémentaires seront énumérés s'ils figurent dans
    min_formula/max_formula, comptés dans la masse.
    Lève ValueError si la formule est invalide ou contient un élément inconnu de pyopenms.
    '''
    if not isinstance(formula, str):
        raise ValueError('Formula must be a string')
    s = formula.strip()
    if not s or not re.fullmatch(r'(?:[A-Z][a-z]?\d*)+', s):
        raise ValueError(f'Invalid formula: {formula!r}')
    counts = {}
    for sym, num in _FORMULA_PART_RE.findall(s):
        # getElement renvoie None (sans lever) pour un élément inconnu ; 'Xx' est factice
        if sym == 'Xx' or ELEMENT_DB.getElement(sym) is None:
            raise ValueError(f'Unknown element {sym!r} in formula {formula!r}')
        counts[sym] = counts.get(sym, 0) + (int(num) if num else 1)
    return counts

def hill_notation(counts: dict[str, int]):
    sorted_counts = {key: value for key, value in sorted(counts.items())}
    n_C = sorted_counts.pop('C', 0)
    n_H = sorted_counts.pop('H', 0)
    hill_sorted_counts = {'C': n_C, 'H': n_H}
    hill_sorted_counts.update(sorted_counts)
    return ''.join(f'{s}{hill_sorted_counts[s] if hill_sorted_counts[s] > 1 else ""}' for s in hill_sorted_counts if hill_sorted_counts.get(s))

def default_max_counts(mass: float) -> dict:
    '''Bornes de comptage élémentaire selon la masse (règle 1 des Seven Golden Rules).'''
    if mass < 500:
        caps = {'C': 40, 'H': 80, 'N': 20, 'O': 20, 'P': 10, 'S': 10, 'F': 20, 'Cl': 10, 'Br': 5, 'Si': 10}
    elif mass < 1000:
        caps = {'C': 80, 'H': 130, 'N': 30, 'O': 30, 'P': 10, 'S': 15, 'F': 40, 'Cl': 15, 'Br': 10, 'Si': 15}
    elif mass < 2000:
        caps = {'C': 160, 'H': 250, 'N': 40, 'O': 70, 'P': 10, 'S': 15, 'F': 50, 'Cl': 15, 'Br': 10, 'Si': 15}
    else:
        caps = {'C': 180, 'H': 300, 'N': 60, 'O': 90, 'P': 10, 'S': 10, 'F': 20, 'Cl': 15, 'Br': 10, 'Si': 15}
    caps.update({
        'I': min(1, int(mass // 127)),
    })
    return caps

def _element_arrays(max_counts: dict, min_counts: dict = None):
    '''Construit (symboles, masses, valences, caps, mins) pour l'énumération : les éléments
    supportés dans l'ordre _ELEMENT_ORDER, plus les éventuels éléments supplémentaires
    présents dans max_counts/min_counts mais hors SUPPORTED_ELEMENTS (ex. 'B'), insérés
    avant H. Les indices des éléments supportés hors H restent donc 0..9 dans les noyaux
    numba, et H reste le dernier élément (résolu directement à la feuille).
    valences[i] = valence par défaut de symbols[i] via rdkit (0 si inconnue).
    Pour un élément supplémentaire : cap = max_counts[e] si présent, sinon min_counts[e]
    (effectif fixé), et min = min_counts[e] (défaut 0).
    Lève ValueError si un élément est inconnu de pyopenms.'''
    min_counts = min_counts or {}
    extra = sorted((set(max_counts) | set(min_counts)) - set(SUPPORTED_ELEMENTS))
    for s in extra:
        if s == 'Xx' or ELEMENT_DB.getElement(s) is None:
            raise ValueError(f'Unknown element {s!r}')
    extra.sort(key=lambda s: ELEMENT_DB.getElement(s).getMonoWeight(), reverse=True)
    base = list(_ELEMENT_ORDER[:-1])  # éléments supportés hors H, indices inchangés
    symbols = base + extra + ['H']
    masses = np.array([ELEMENT_DB.getElement(s).getMonoWeight() for s in symbols], dtype=np.float64)
    valences = np.array([_default_valence(s) for s in symbols], dtype=np.int64)
    caps = np.array([int(max_counts.get(s, 0)) for s in base]
                    + [int(max_counts.get(s, min_counts.get(s, 0))) for s in extra]
                    + [int(max_counts.get('H', 0))], dtype=np.int64)
    mins = np.array([int(min_counts.get(s, 0)) for s in base]
                    + [int(min_counts.get(s, 0)) for s in extra]
                    + [int(min_counts.get('H', 0))], dtype=np.int64)
    return symbols, masses, valences, caps, mins

def _hetero_max_array(symbols, max_hetero_ratios):
    '''Vecteur float64 parallèle à symbols : ratio max autorisé (count / tétravalents)
    pour chaque hétéroatome (valence 2 ou 3), -1.0 sinon (ignoré par le noyau).'''
    if max_hetero_ratios is None:
        max_hetero_ratios = {'N': 4, 'O': 3, 'P': 2, 'S': 3, 'Si': 1, 'F': 6, 'Cl': 2, 'Br': 2}
    out = np.full(len(symbols), -1.0, dtype=np.float64)
    for i, sym in enumerate(symbols):
        v = _default_valence(sym)
        if v == 2 or v == 3:
            out[i] = float(max_hetero_ratios.get(sym, 4.0))
    return out

_NTOP = 4  # niveaux aplatis pour la parallélisation (les 4 éléments les plus lourds : I, Br, Cl, S)

@njit(cache=True, nogil=True)
def _fused_rec(i, rem, tol_da, masses, valences, hetero_max, caps, mins, max_fill, counts, out,
               target, tol_ppm, hc_min, hc_max, rdbe_min, rdbe_max, max_nops, mask):
    """Backtracking JIT : à la feuille (H, dernier élément), applique le filtre inline
    (_leaf_ok) et, si retenu, ajoute une copie du comptage à la liste out."""
    n = counts.shape[0]
    if i == n - 1:
        nh = int(np.round(rem / masses[i]))
        if mins[i] <= nh <= caps[i] and abs(rem - nh * masses[i]) <= tol_da:
            counts[i] = nh
            if _leaf_ok(counts, masses, valences, hetero_max, target, tol_ppm, hc_min, hc_max,
                        rdbe_min, rdbe_max, max_nops, mask):
                out.append(counts.copy())
        return
    em = masses[i]
    cap = caps[i]
    kmax = min(cap, int((rem + tol_da) / em))
    kmin = max(mins[i], max(0, int(math.ceil((rem - tol_da - max_fill[i + 1]) / em))))
    for k in range(kmin, kmax + 1):
        rem2 = rem - k * em
        if rem2 < -tol_da:
            break
        counts[i] = k
        _fused_rec(i + 1, rem2, tol_da, masses, valences, hetero_max, caps, mins, max_fill, counts, out,
                   target, tol_ppm, hc_min, hc_max, rdbe_min, rdbe_max, max_nops, mask)
    counts[i] = 0


@njit(cache=True, nogil=True)
def _enumerate_from(level, rem, counts0, masses, valences, hetero_max, tol_da, caps, mins,
                    target, tol_ppm, hc_min, hc_max, rdbe_min, rdbe_max, max_nops, mask):
    """Énumération + filtrage fondus à partir du niveau `level` (counts0 pré-rempli pour les
    niveaux < level), en une seule passe. Retourne une typed.List de vecteurs int64 retenus.
    Libère le GIL : appelable depuis plusieurs threads Python en parallèle."""
    n = masses.shape[0]
    max_fill = np.zeros(n + 1, dtype=np.float64)
    for i in range(n - 1, -1, -1):
        max_fill[i] = max_fill[i + 1] + masses[i] * caps[i]
    out = List.empty_list(types.int64[:])
    counts = counts0.copy()
    _fused_rec(level, rem, tol_da, masses, valences, hetero_max, caps, mins, max_fill, counts, out,
               target, tol_ppm, hc_min, hc_max, rdbe_min, rdbe_max, max_nops, mask)
    return out

def _enumerate_filtered_serial(mass, masses, valences, hetero_max, tol_da, caps, mins, target,
                               tol_ppm, hc_min, hc_max, rdbe_min, rdbe_max, max_nops, mask):
    """Énumération + filtrage fondus, monotâche. Retourne un buffer int64 (ntot, n)."""
    n = masses.shape[0]
    counts0 = np.zeros(n, dtype=np.int64)
    out = _enumerate_from(0, float(mass), counts0, masses, valences, hetero_max, float(tol_da),
                          caps, mins, target, tol_ppm, hc_min, hc_max, rdbe_min, rdbe_max,
                          max_nops, mask)
    if len(out) == 0:
        return np.zeros((0, n), dtype=np.int64)
    return np.array([np.asarray(r) for r in out], dtype=np.int64)

def _enumerate_filtered_parallel(mass, masses, valences, hetero_max, tol_da, caps, mins, target,
                                 tol_ppm, hc_min, hc_max, rdbe_min, rdbe_max, max_nops, mask,
                                 n_threads=None):
    """Énumération + filtrage fondus, parallélisés : les _NTOP premiers niveaux (I, Br, Cl, S)
    sont aplatis en tâches exécutées par un pool de threads Python (le noyau njit libère le GIL).
    Retourne un buffer int64 (ntot, n)."""
    n = masses.shape[0]
    dims = [int(caps[j]) + 1 for j in range(_NTOP)]
    tasks = list(itertools.product(*[range(d) for d in dims]))

    def run(task):
        counts0 = np.zeros(n, dtype=np.int64)
        rem = float(mass)
        for j, k in enumerate(task):
            counts0[j] = k
            rem -= k * masses[j]
        if rem < -tol_da:
            return []
        return list(_enumerate_from(_NTOP, rem, counts0, masses, valences, hetero_max,
                                    float(tol_da), caps, mins, target, tol_ppm,
                                    hc_min, hc_max, rdbe_min, rdbe_max, max_nops, mask))

    with ThreadPoolExecutor(max_workers=n_threads) as ex:
        parts = list(ex.map(run, tasks))
    rows = [r for part in parts for r in part]
    if not rows:
        return np.zeros((0, n), dtype=np.int64)
    return np.array(rows, dtype=np.int64)

def _rules_mask(rules):
    '''Masque booléen des règles actives, dans l'ordre FORMULA_RULES.'''
    if rules is None:
        rules = DEFAULT_RULES
    rules = set(rules)
    return np.array([name in rules for name in FORMULA_RULES], dtype=np.bool_)

@njit(cache=True)
def _golden_rules_core(c, masses, valences, hetero_max, target_mass, tol_ppm, hc_min, hc_max,
                       rdbe_min, rdbe_max, max_nops, mask):
    '''Noyau de filtrage (Seven Golden Rules) généralisé par valence, sur un vecteur de
    comptages c (ordre des symboles ; H = dernier élément).
    - masse exacte par produit scalaire (pas d'appel pyopenms)
    - RDBE = 1 + Σ (valence−2)×effectif / 2  (formule mspy), sur tous les éléments de valence > 0
    - parité LEWIS/SENIOR : Σ valence×effectif doit être pair
    - H/C et NOPS/C : dénominateur = effectif des éléments de valence 4 (C, Si, ...)
    - NOPS absolu : effectif des hétéroatomes (valence 2 ou 3 : O, S, N, P, B, ...)
    Retourne (ok, rdbe, hc) ; ok=False si rejeté.'''
    n = c.shape[0]
    H = c[n - 1]  # H est toujours le dernier élément du vecteur
    exact = 0.0
    rdbe_sum = 0.0
    vsum = 0
    tetra = 0
    hetero = 0
    for i in range(n):
        ci = c[i]
        exact += ci * masses[i]
        v = valences[i]
        if v > 0:
            rdbe_sum += (v - 2) * ci
            vsum += v * ci
            if v == 4:
                tetra += ci
            elif v == 2 or v == 3:
                hetero += ci
    delta_ppm = (exact - target_mass) / target_mass * 1e6
    if abs(delta_ppm) > tol_ppm:
        return False, 0.0, 0.0
    hc = -1.0
    if tetra > 0:
        hc = H / tetra
        if mask[0] and not (hc_min <= hc <= hc_max):
            return False, 0.0, 0.0
        if mask[1]:
            for i in range(n):
                hm = hetero_max[i]
                if hm >= 0.0 and c[i] / tetra > hm:
                    return False, 0.0, 0.0
    if mask[2] and hetero > max_nops:
        return False, 0.0, 0.0
    rdbe = rdbe_sum / 2.0 + 1.0
    if mask[3] and not (rdbe_min <= rdbe <= rdbe_max):
        return False, 0.0, 0.0
    if mask[4] and (vsum % 2 != 0):
        return False, 0.0, 0.0
    return True, rdbe, hc

@njit(cache=True)
def _leaf_ok(c, masses, valences, hetero_max, target, tol_ppm, hc_min, hc_max,
             rdbe_min, rdbe_max, max_nops, mask):
    """Filtre inline du noyau fondu : True si la composition passe les règles actives."""
    ok, rdbe, hc = _golden_rules_core(c, masses, valences, hetero_max, target, tol_ppm,
                                      hc_min, hc_max, rdbe_min, rdbe_max, max_nops, mask)
    return ok

def golden_rules_filter(counts: dict, target_mass: float, tol_ppm: float = 5.0,
                        hc_range=(0.1, 3.0), rdbe_range=(-1, 40), max_hetero_ratios=None,
                        max_nops: int = 20, rules=None):
    '''Filtre une composition élémentaire selon les Seven Golden Rules de Fiehn,
    généralisées par valence (RDBE = 1 + Σ (valence−2)×effectif/2, parité Σ valence×effectif
    paire, H/C et X/C sur les éléments de valence 4, NOPS sur les hétéroatomes de valence 2-3) :
    erreur ppm max, ratio H/C, ratios hétéroatomes X/C, RDBE dans sa plage, et RDBE
    entier (règle LEWIS/SENIOR).

    Args:
        counts: dict {symbole: effectif}, ex. {'C': 6, 'H': 12, 'O': 6}
        target_mass: masse exacte cible (Da, monoisotopique, neutre)
        tol_ppm: erreur ppm max acceptée
        hc_range: plage du ratio H/C (appliquée si au moins un élément de valence 4)
        rdbe_range: plage du RDBE (double bond equivalents)
        max_hetero_ratios: ratios max X/C par hétéroatome (défaut N/C<=4, O/C<=3, P/C<=2, S/C<=3)
        max_nops: nombre max d'hétéroatomes (valence 2 ou 3) (règle 'nops')
        rules: itérable de noms de règles actives parmi FORMULA_RULES
            ('hc', 'nops_c', 'nops', 'rdbe', 'integer_rdbe') ; défaut = toutes.
            La tolérance ppm (tol_ppm) est toujours appliquée, ce n'est pas une règle.

    Returns:
        dict {'formula', 'neutral_mass', 'delta_mda', 'delta_ppm', 'rdbe', 'hc', 'counts'}, ou None si rejeté
    '''
    if max_hetero_ratios is None:
        max_hetero_ratios = {'N': 4, 'O': 3, 'P': 2, 'S': 3, 'Si': 1, 'F': 6, 'Cl': 2, 'Br': 2}
    symbols, masses, valences, _, _ = _element_arrays(dict(counts), None)
    hetero_max = _hetero_max_array(symbols, max_hetero_ratios)
    formula_str = hill_notation(counts)
    if not formula_str:
        return None
    c = np.zeros(len(symbols), dtype=np.int64)
    for i, s in enumerate(symbols):
        c[i] = int(counts.get(s, 0))
    ok, rdbe, hc = _golden_rules_core(
        c, masses, valences, hetero_max, float(target_mass), float(tol_ppm),
        float(hc_range[0]), float(hc_range[1]),
        float(rdbe_range[0]), float(rdbe_range[1]),
        int(max_nops), _rules_mask(rules))
    if not ok:
        return None
    ef = oms.EmpiricalFormula(formula_str)
    exact = ef.getMonoWeight()
    delta_da = exact - target_mass
    delta_ppm = delta_da / target_mass * 1e6
    if abs(delta_ppm) > tol_ppm:
        return None
    return {
        'formula': ef.toString(),
        'neutral_mass': exact,
        'delta_ppm': delta_ppm,
        'delta_mda': delta_da * 1000,
        'rdbe': rdbe,
        'hc': hc if hc >= 0 else None,
        'counts': dict(counts),
    }

def possible_formulas(mass: float, tolerance_ppm: float = 5.0, max_counts: dict = None,
                      min_counts: dict = None, limit: int = 1000, rules=None,
                      use_parallel: bool = True, **rule_kwargs) -> list:
    """Formules brutes possibles pour une masse exacte (Da, monoisotopique, neutre),
    filtrées par les Seven Golden Rules de Fiehn généralisées par valence
    (voir golden_rules_filter).

    L'énumération et le filtrage sont fondus dans un noyau numba (nogil) ; use_parallel=True
    (défaut) répartit les premiers niveaux d'éléments sur un pool de threads.

    Args:
        mass: masse exacte cible
        tolerance_ppm: tolérance de masse en ppm
        max_counts: bornes de comptage par élément (défaut: paliers selon la masse)
        min_counts: bornes inf de comptage par élément (défaut: 0), ex. {'C': 6}
        limit: nombre max de résultats renvoyés (None = tout), triés par |ppm| croissant
        rules: règles actives parmi FORMULA_RULES (défaut: toutes, voir golden_rules_filter)
        use_parallel: énumération multi-threads si True, séquentielle sinon
        **rule_kwargs: hc_range, rdbe_range, max_hetero_ratios, max_nops (voir golden_rules_filter)

    Returns:
        list de dicts {'formula', 'neutral_mass', 'delta_mda', 'delta_ppm', 'rdbe', 'hc', 'counts'},
        triés par erreur ppm croissante
    """
    tol_da = mass * tolerance_ppm * 1e-6
    if max_counts is None:
        max_counts = default_max_counts(mass)
    hc_range = rule_kwargs.get('hc_range', (0.1, 3.0))
    rdbe_range = rule_kwargs.get('rdbe_range', (-1, 40))
    max_hetero_ratios = rule_kwargs.get('max_hetero_ratios') or {'N': 4, 'O': 3, 'P': 2, 'S': 3, 'Si': 1, 'F': 6, 'Cl': 2, 'Br': 2}
    max_nops = rule_kwargs.get('max_nops', 20)
    symbols, masses, valences, caps, mins = _element_arrays(max_counts, min_counts)
    hetero_max = _hetero_max_array(symbols, max_hetero_ratios)
    mask = _rules_mask(rules)
    fargs = (float(mass), masses, valences, hetero_max, float(tol_da), caps, mins,
             float(mass), float(tolerance_ppm),
             float(hc_range[0]), float(hc_range[1]), float(rdbe_range[0]), float(rdbe_range[1]),
             int(max_nops), mask)
    if use_parallel:
        buf = _enumerate_filtered_parallel(*fargs)
    else:
        buf = _enumerate_filtered_serial(*fargs)
    results = []
    for c in buf:
        cd = {s: int(v) for s, v in zip(symbols, c) if v > 0}
        formula_str = hill_notation(cd)
        if not formula_str:
            continue
        ef = oms.EmpiricalFormula(formula_str)
        exact = ef.getMonoWeight()
        delta_da = exact - mass
        delta_ppm = delta_da / mass * 1e6
        if abs(delta_ppm) > tolerance_ppm:
            continue
        ok, rdbe, hc = _golden_rules_core(
            c, masses, valences, hetero_max, float(mass), float(tolerance_ppm),
            float(hc_range[0]), float(hc_range[1]), float(rdbe_range[0]), float(rdbe_range[1]),
            int(max_nops), mask)
        results.append({
            'formula': ef.toString(),
            'neutral_mass': exact,
            'delta_ppm': delta_ppm,
            'delta_mda': delta_da * 1000,
            'rdbe': rdbe,
            'hc': hc if hc >= 0 else None,
            'counts': cd,
        })
    results.sort(key=lambda r: abs(r['delta_ppm']))
    if limit is not None:
        results = results[:limit]
    return results

def theoretical_isotope_pattern(formula: str, max_isotopes: int = 10):
    '''Massif isotopique théorique (coarse) d'une formule neutre, via pyopenms.

    Args:
        formula: formule brute, ex. 'C8H10N4O2'
        max_isotopes: nombre max d'isotopes générés

    Returns:
        (offsets, intensities): offsets en Da par rapport au monoisotopique et
        intensités normalisées au pic monoisotopique (= 1)
    '''
    ef = oms.EmpiricalFormula(formula)
    gen = oms.CoarseIsotopePatternGenerator()
    gen.setMaxIsotope(max_isotopes)
    dist = gen.run(ef)
    mono = ef.getMonoWeight()
    peaks = sorted((p.getMZ() - mono, p.getIntensity()) for p in dist.getContainer())
    base = peaks[0][1] if peaks and peaks[0][1] > 0 else 1.0
    return [off for off, _ in peaks], [inten / base for _, inten in peaks]

def experimental_isotope_pattern(spectrum: oms.MSSpectrum, mz: float, charge: int = 1,
                                 mz_tolerance: float = 0.02, max_isotopes: int = 10) -> list:
    '''Intensités expérimentales du massif isotopique autour de mz, normalisées au
    monoisotopique. Sur spectre profile : max d'intensité dans chaque fenêtre de
    mz_tolerance ; sur spectre centroidé : pic le plus proche dans la tolérance.

    Args:
        spectrum: MSSpectrum (profile ou centroidé) contenant le pic à mz
        mz: m/z du pic monoisotopique
        charge: charge de l'ion (l'écart entre isotopes est 1.00335/|z|)
        mz_tolerance: demi-largeur de fenêtre (Da)
        max_isotopes: nombre d'isotopes extraits

    Returns:
        list d'intensités normalisées (longueur max_isotopes)
    '''
    z = abs(charge) or 1
    mzs, intens = spectrum.get_peaks()
    profile = spectrum.getType() == oms.SpectrumSettings.SpectrumType.PROFILE
    out = []
    for k in range(max_isotopes):
        target = mz + k * ISOTOPE_SPACING / z
        if profile:
            mask = (mzs >= target - mz_tolerance) & (mzs <= target + mz_tolerance)
            val = float(intens[mask].max()) if mask.any() else 0.0
        else:
            if mzs.size == 0:
                val = 0.0
            else:
                d = np.abs(mzs - target)
                val = float(intens[int(d.argmin())]) if d.min() <= mz_tolerance else 0.0
        out.append(val)
    base = out[0] if out and out[0] > 0 else (max(out) if out else 1.0)
    return [v / base for v in out]

def isotope_pattern_rms(theo_intensities: list, exp_intensities: list):
    '''RMS entre deux massifs isotopiques normalisés (tronqués à la longueur commune).
    0 = massifs identiques, plus la valeur est grande plus les massifs diffèrent.
    Retourne None si aucun isotope commun.'''
    n = min(len(theo_intensities), len(exp_intensities))
    if n == 0:
        return None
    return float(np.sqrt(np.mean([(t - e) ** 2 for t, e in zip(theo_intensities[:n], exp_intensities[:n])])))

def match_formulas_isotopes(results: list, spectrum: oms.MSSpectrum, mz: float, charge: int = 1,
                            mz_tolerance: float = 0.02, max_isotopes: int = 10) -> list:
    '''Ajoute à chaque candidat (dict de possible_formulas) le champ 'rms' : déviation
    RMS entre le massif isotopique théorique de la formule et le massif expérimental
    extrait du spectre autour de mz (équivalent pyopenms de mspy.matchpattern).

    Args:
        results: liste de dicts {'formula', ...} renvoyée par possible_formulas
        spectrum: MSSpectrum (profile ou centroidé) contenant le pic à mz
        mz: m/z du pic annoté
        charge: charge de l'ion
        mz_tolerance: tolérance d'extraction des isotopes (Da)
        max_isotopes: nombre d'isotopes comparés

    Returns:
        la liste des candidats (copiés) avec le champ 'rms', triée par rms croissant
    '''
    exp = experimental_isotope_pattern(spectrum, mz, charge, mz_tolerance, max_isotopes)
    out = []
    for r in results:
        _, theo = theoretical_isotope_pattern(r['formula'], max_isotopes)
        r = dict(r)
        rms = isotope_pattern_rms(theo, exp)
        r['rms'] = (1. - rms) * 100
        out.append(r)
    out.sort(key=lambda r: r['rms'] if r['rms'] is not None else float('inf'), reverse=True)
    return out

def isotope_ratios_by_index(formula: str, gen, max_isotopes: int = 6) -> dict:
    '''Ratios isotopiques M+k/M d'une formule, lus dans son pattern coarse pyopenms.'''
    ef = oms.EmpiricalFormula(formula)
    gen.setMaxIsotope(max_isotopes)
    dist = gen.run(ef)
    mono = ef.getMonoWeight()
    by_k = {}
    for p in dist.getContainer():
        k = int(round(p.getMZ() - mono))
        by_k[k] = by_k.get(k, 0.0) + p.getIntensity()
    base = by_k.get(0, 1.0)
    return {k: v / base for k, v in by_k.items()}

def estimate_halogens_sulfur_from_m2(ratio_m2_m: float, ratio_m1_m: float = None, nC: int = None,
                                      nC_tolerance: int = 10, max_cl: int = 4, max_br: int = 2,
                                      max_s: int = 6) -> dict:
    '''Estime les nombres de Cl, Br et S à partir du ratio isotopique M+2/M.

    Pour chaque combinaison (nC, nCl, nBr, nS), le ratio M+2/M théorique de
    C_nC Cl_nCl Br_nBr S_nS est calculé via pyopenms (CoarseIsotopePatternGenerator ;
    H/N/O négligés car leur contribution à M+2 est négligeable) ; la combinaison
    minimisant |ratio_theo - ratio_observé| est retenue.
    Si nC n'est pas fourni : estimé à partir de ratio_m1_m (M+1/M ~ nC * 0.0108),
    sinon nC = 20 par défaut. Dans les deux cas, nC est balayé dans
    [nC - nC_tolerance, nC + nC_tolerance].

    Args:
        ratio_m2_m: ratio expérimental M+2/M (ex. isotopes[2][1] / isotopes[0][1])
        ratio_m1_m: ratio expérimental M+1/M (optionnel, sert à estimer nC)
        nC: nombre de carbones connu (optionnel, prioritaire sur ratio_m1_m)
        nC_tolerance: demi-plage de balayage de nC
        max_cl, max_br, max_s: bornes supérieures de recherche

    Returns:
        {'Cl': nCl, 'Br': nBr, 'S': nS, 'nC': nC, 'ratio_theo': r, 'score': |r - ratio_m2_m|}
    '''
    gen = oms.CoarseIsotopePatternGenerator()
    if nC is None:
        if ratio_m1_m is not None:
            per_c_m1 = isotope_ratios_by_index('C1', gen).get(1, 0.0108)
            nC = int(ratio_m1_m // per_c_m1) if per_c_m1 > 0 else 20
        else:
            nC = 20
    best = None
    for c in range(max(0, nC - nC_tolerance), nC + nC_tolerance + 1):
        for cl in range(max_cl + 1):
            for br in range(max_br + 1):
                for s in range(max_s + 1):
                    parts = [f'C{c}'] if c else []
                    if cl:
                        parts.append(f'Cl{cl}')
                    if br:
                        parts.append(f'Br{br}')
                    if s:
                        parts.append(f'S{s}')
                    formula = ''.join(parts) if parts else 'C1'
                    r = isotope_ratios_by_index(formula, gen).get(2, 0.0)
                    score = abs(r - ratio_m2_m)
                    if best is None or score < best[0]:
                        best = (score, c, cl, br, s, r)
    score, c, cl, br, s, r = best
    return {'Cl': cl, 'Br': br, 'S': s, 'nC': c, 'ratio_theo': r, 'score': score}

def compute_formulas(spectrum: oms.MSSpectrum, mz: float,
                     neutral_mass: float, charge: int,
                     tolerance:int=5, tolerance_unit:str="ppm",
                     custom_composition:dict={}, limit:int=1000,
                     rules=None, min_formula:str=None, max_formula:str=None):
    # Estimate Cl/Br/S from isotopic ratios
    isotopes_int = experimental_isotope_pattern(spectrum, mz, charge=charge)
    ratio_m2_m = isotopes_int[2] / isotopes_int[0]
    ratio_m1_m = isotopes_int[1] / isotopes_int[0]
    estimated_counts = estimate_halogens_sulfur_from_m2(ratio_m2_m, ratio_m1_m)
    max_counts = default_max_counts(neutral_mass)
    for el in ('Cl', 'Br', 'S'):
        max_counts[el] = estimated_counts[el]
        
    # Bornes de formules brutes min/max (comparaison élément par élément)
    min_counts = parse_formula_counts(min_formula) if min_formula else {'C': 1, 'H': 1}
    if max_formula:
        max_formula_counts = parse_formula_counts(max_formula)
        for el in list(max_counts):
            max_counts[el] = min(max_counts[el], max_formula_counts.get(el, 0))
        # éléments supplémentaires hors SUPPORTED_ELEMENTS (ex. B) : cap = effectif de max_formula
        for el, cnt in max_formula_counts.items():
            if el not in max_counts:
                max_counts[el] = cnt
    
    # Tolérance de masse : ppm par défaut, Da converti en ppm sinon
    if str(tolerance_unit).lower() == "ppm":
        tol_ppm = float(tolerance)
    else:
        tol_ppm = float(tolerance) / neutral_mass * 1e6 if neutral_mass else 5.0

    # Get possibles candidates
    candidates = possible_formulas(neutral_mass, tolerance_ppm=tol_ppm,
                                   max_counts=max_counts, min_counts=min_counts,
                                   limit=limit, rules=rules)

    # Rank formula by RMS
    ranked = match_formulas_isotopes(candidates, spectrum, mz=mz, charge=charge)
    return ranked