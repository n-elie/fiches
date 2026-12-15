"""
Utilitaire pour exporter en PDF la page spectre MS d'un échantillon avec WeasyPrint.

Le rendu passe par un template HTML (app/templates/pdf/spectrum_report.html) :
en-tête avec les informations de l'échantillon, spectres profile (positif/négatif)
dessinés en SVG inline avec les annotations de pics (PeakAnnotation) en marqueurs,
puis le tableau des formules brutes trouvées (PeakFormula).
WeasyPrint intègre directement le SVG inline, aucune image externe n'est nécessaire
(le logo est encodé en data URI comme pour la fiche de dépôt).
"""

import io
from datetime import datetime
from xml.sax.saxutils import escape
import re

from flask import render_template, current_app
from flask_babel import gettext as _, format_datetime
from weasyprint import HTML

from ..mol import html_formula
from ..i18n import cfg_text
from .analysis_sheet import logo_data_uri, molecule_image_data_uri


def _normalize_profile(peaks):
    """Normalise les intensités d'un spectre profile à 100 (comme la page web)."""
    peaks = peaks or []
    if not peaks:
        return []
    ymax = max(p['y'] for p in peaks)
    if ymax > 0:
        return [{'x': p['x'], 'y': p['y'] / ymax * 100.0} for p in peaks]
    return [{'x': p['x'], 'y': p['y']} for p in peaks]

def _spectrum_svg(peaks, annotations, width=760, height=230, line_color='#2c7fb8',
                  annot_color='#e74c3c', id_prefix='spec'):
    """
    Dessine un spectre (liste de pics {'x', 'y'} normalisés 0-100) en SVG inline :
    le profile en ligne/aire, les axes avec graduations m/z et intensité (%),
    et pour chaque annotation un trait vertical pointillé avec son label (adduit, m/z).

    Args:
        peaks: pics {'x', 'y'} du spectre profile (déjà normalisés)
        annotations: liste de dicts {'mz', 'adduct_label'} pour cette polarité
        width, height: dimensions du viewBox SVG
        line_color: couleur du spectre ; annot_color: couleur des annotations
        id_prefix: préfixe unique pour les id SVG (clipPath)

    Returns:
        Chaîne SVG complète, ou '' s'il n'y a aucun pic.
    """
    if not peaks:
        return ''

    left, right, top, bottom = 46.0, 10.0, 42.0, 24.0
    plot_w = width - left - right
    plot_h = height - top - bottom
    base_y = top + plot_h

    xmin = min(p['x'] for p in peaks)
    xmax = max(p['x'] for p in peaks)
    if xmax <= xmin:
        xmax = xmin + 1.0
    xpad = (xmax - xmin) * 0.01
    xmin -= xpad
    xmax += xpad
    ymax = max(p['y'] for p in peaks)
    if ymax <= 0:
        ymax = 100.0

    def sx(x):
        return left + (x - xmin) / (xmax - xmin) * plot_w

    def sy(y):
        return base_y - y / ymax * plot_h

    pts = [(sx(p['x']), sy(p['y'])) for p in peaks]
    line_path = 'M' + 'L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    area_path = line_path + f'L{sx(xmax):.1f},{base_y:.1f}L{sx(xmin):.1f},{base_y:.1f}Z'

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="100%" font-family="DejaVu Sans, sans-serif">',
        f'<defs><clipPath id="{id_prefix}-clip"><rect x="{left}" y="{top}" '
        f'width="{plot_w:.1f}" height="{plot_h:.1f}"/></clipPath></defs>',
        # aire + ligne du spectre profile
        f'<path d="{area_path}" fill="{line_color}" fill-opacity="0.12" stroke="none"/>',
        f'<path d="{line_path}" fill="none" stroke="{line_color}" stroke-width="0.9"/>',
        # cadre du tracé
        f'<rect x="{left}" y="{top}" width="{plot_w:.1f}" height="{plot_h:.1f}" '
        f'fill="none" stroke="#bdc3c7" stroke-width="0.6"/>',
    ]

    # graduations axe x (m/z)
    xspan = xmax - xmin
    fmt = '%.0f' if xspan >= 200 else ('%.1f' if xspan >= 20 else '%.2f')
    for i in range(6):
        xv = xmin + xspan * i / 5
        xpx = sx(xv)
        parts.append(
            f'<line x1="{xpx:.1f}" y1="{base_y:.1f}" x2="{xpx:.1f}" y2="{base_y + 3:.1f}" '
            f'stroke="#7f8c8d" stroke-width="0.5"/>'
            f'<text x="{xpx:.1f}" y="{base_y + 11:.1f}" font-size="7.5" fill="#34495e" '
            f'text-anchor="middle">{fmt % xv}</text>'
        )
    # graduations axe y (intensité relative, %)
    for frac, label in ((0.0, '0'), (0.5, '50'), (1.0, '100')):
        ypx = sy(ymax * frac)
        parts.append(
            f'<line x1="{left - 3:.1f}" y1="{ypx:.1f}" x2="{left:.1f}" y2="{ypx:.1f}" '
            f'stroke="#7f8c8d" stroke-width="0.5"/>'
            f'<text x="{left - 5:.1f}" y="{ypx + 2.5:.1f}" font-size="7.5" fill="#34495e" '
            f'text-anchor="end">{label}%</text>'
        )
    # libellés des axes
    parts.append(
        f'<text x="{left + plot_w / 2:.1f}" y="{height - 4:.1f}" font-size="8" '
        f'fill="#34495e" text-anchor="middle">m/z</text>'
        f'<text x="10" y="{top + plot_h / 2:.1f}" font-size="8" fill="#34495e" '
        f'text-anchor="middle" transform="rotate(-90 10 {top + plot_h / 2:.1f})">'
        f'{_("Relative intensity")}(%)</text>'
    )

        # annotations : trait pointillé semi-transparent pleine hauteur + labels sur 2 lignes anti-chevauchement
    clip = f'url(#{id_prefix}-clip)'
    anns = []
    for ann in annotations or []:
        mz = ann.get('mz')
        if mz is None or mz < xmin or mz > xmax:
            continue
        adduct = escape(str(ann.get('adduct_label') or ann.get('adduct') or ''))
        mz_str = f'{mz:.4f}'
        anns.append({'xpx': sx(mz), 'adduct': adduct, 'mz_str': mz_str})
    anns.sort(key=lambda a: a['xpx'])

    # Placement sur plusieurs niveaux horizontaux pour éviter les chevauchements
    font_size = 7
    char_w = font_size * 0.62
    line_h = 8
    level_h = 2 * line_h + 2
    max_levels = 3
    levels = []
    for a in anns:
        w = max(len(a['adduct']), len(a['mz_str'])) * char_w
        x_left, x_right = a['xpx'] - w / 2, a['xpx'] + w / 2
        placed = False
        for li, occupied in enumerate(levels):
            if all(x_right < o_left or x_left > o_right for o_left, o_right in occupied):
                occupied.append((x_left, x_right))
                a['y_base'] = top + font_size + li * level_h
                placed = True
                break
        if not placed and len(levels) < max_levels:
            levels.append([(x_left, x_right)])
            a['y_base'] = top + font_size + (len(levels) - 1) * level_h
        elif not placed:
            li = len(levels) - 1
            levels[li].append((x_left, x_right))
            a['y_base'] = top + font_size + li * level_h

    for a in anns:
        parts.append(
            f'<g clip-path="{clip}">'
            f'<line x1="{a["xpx"]:.1f}" y1="{top:.1f}" x2="{a["xpx"]:.1f}" y2="{base_y:.1f}" '
            f'stroke="{annot_color}" stroke-width="0.7" stroke-dasharray="2.5,2" stroke-opacity="0.4"/>'
            f'</g>'
            f'<text x="{a["xpx"]:.1f}" y="{a["y_base"]:.1f}" font-size="{font_size}" fill="{annot_color}" '
            f'font-weight="bold" text-anchor="middle">{a["adduct"]}</text>'
            f'<text x="{a["xpx"]:.1f}" y="{a["y_base"] + line_h:.1f}" font-size="{font_size}" fill="{annot_color}" '
            f'text-anchor="middle">{a["mz_str"]}</text>'
        )

    parts.append('</svg>')
    return ''.join(parts)


def _wrap_formula(f):
    """Insère un espace de largeur nulle (U+200B) après chaque token (élément + compteur)
    pour permettre la césure des formules longues dans le PDF WeasyPrint."""
    return re.sub(r'([A-Z][a-z]?\d*)', lambda m: m.group(1) + '\u200b', f) if f else f
    

def build_spectrum_context(sample, annotations, formulas, spectra, base_url=None) -> dict:
    """
    Prépare le contexte du template PDF d'export spectre : infos échantillon,
    SVG des spectres profile positif/négatif avec annotations, tableaux d'annotations
    et de formules brutes.

    Args:
        sample: objet MSSample
        annotations: liste de dicts {'polarity', 'mz', 'adduct', 'adduct_label', 'neutral_mass'}
        formulas: liste de dicts (résultats de _saved_formulas_results : polarity, mz, adduct,
            adduct_label, formula, neutral_mass, mz_exp, mz_theo, delta_ppm, delta_mda, hc, rdbe, rms)
        spectra: dict {'+': {'profile': [...], 'tic': ...}, '-': {...}} (load_mzml_spectra)
        base_url: URL de base de l'application (non utilisé pour l'instant, conservé
            pour la cohérence avec la fiche de dépôt)
    """
    annotations = annotations or []
    pos_ann = [a for a in annotations if a.get('polarity') == '+']
    neg_ann = [a for a in annotations if a.get('polarity') == '-']

    pos = spectra.get('+', {}) if spectra else {}
    neg = spectra.get('-', {}) if spectra else {}
    ionisation_method = spectra.get('method') if spectra else None
    profile_pos = _normalize_profile(pos.get('profile'))
    profile_neg = _normalize_profile(neg.get('profile'))

    solvents_cfg = current_app.config['SERVICES'].get('ms', {}).get('solvents', {})
    solvents = [cfg_text(solvents_cfg.get(code, code))
    for code in (sample.solvents.split(', ') if sample.solvents else [])]
    if getattr(sample, 'other_solvent', None):
        solvents.append(sample.other_solvent)

    return {
        'title': _('HRMS analysis report - %(ref)s', ref=sample.reference),
        'sample': sample,
        'team': sample.team or _('Not specified'),
        'reference': sample.reference or 'N/A',
        'quantity': f"{sample.quantity} mg" if sample.quantity else 'N/A',
        'formula_html': html_formula(sample.formula) if sample.formula else 'N/A',
        'mass_text': f"{sample.mass:.4f} Da" if sample.mass else 'N/A',
        'solvents': ', '.join(solvents) if solvents else _('None'),
        'notes': sample.notes or _('None'),
        'created_at': format_datetime(sample.created_at) if sample.created_at else 'N/A',
        'structure_data_uri': molecule_image_data_uri(sample.smiles) if sample.smiles else None,
        'ionisation_method': ionisation_method,
        'has_pos': bool(profile_pos),
        'svg_pos': _spectrum_svg(profile_pos, pos_ann, line_color='#2c7fb8', id_prefix='spec-pos'),
        'bpi_pos': pos.get('bpi'),
        'has_neg': bool(profile_neg),
        'svg_neg': _spectrum_svg(profile_neg, neg_ann, line_color='#148f77', id_prefix='spec-neg'),
        'bpi_neg': neg.get('bpi'),
        'intensity_threshold' : current_app.config['SERVICES']['ms'].get('intensity_warning_threshold', 1e6),
        'annotations': annotations,
        'formulas': [dict(r, formula_display=_wrap_formula(r.get('formula'))) for r in (formulas or [])],
        'generated_on': format_datetime(datetime.now()),
    }


def create_spectrum_pdf(sample, annotations, formulas, spectra, instrument=None, logo_path=None, base_url=None) -> io.BytesIO:
    """
    Génère le PDF d'export du spectre MS d'un échantillon avec WeasyPrint :
    informations de l'échantillon, spectres profile positif/négatif avec les
    annotations (PeakAnnotation), et tableau des formules brutes (PeakFormula).

    Args:
        sample: objet MSSample
        annotations: annotations de pics (voir build_spectrum_context)
        formulas: formules brutes persistées (voir build_spectrum_context)
        spectra: dict {'+': ..., '-': ...} retourné par load_mzml_spectra(return_data=True)
        instrument: dict {'name': ..., 'type': ..., 'vendor': ...}
        logo_path: chemin du logo (encodé en data URI)
        base_url: URL de base de l'application (ex: "http://localhost:5000/")

    Returns:
        BytesIO: contenu du PDF
    """
    context = build_spectrum_context(sample, annotations, formulas, spectra, base_url=base_url)
    context['logo_data_uri'] = logo_data_uri(logo_path)
    context['instrument'] = instrument

    html = render_template('pdf/spectrum_report.html', **context)
    pdf_bytes = HTML(string=html, base_url=base_url or '').write_pdf()
    return io.BytesIO(pdf_bytes)