from rdkit import Chem as rdChem
from rdkit.Chem import Draw as rdDraw
from rdkit.Chem.rdMolDescriptors import CalcMolFormula

import pyopenms as oms

import os
import io
import html
import hashlib
import re

_ISOTOPE_RE = re.compile(r'\[(\d+)([A-Z][a-z]?)\]')

def _to_openms_formula(formula: str) -> str:
    """Convertit la notation isotopique SMILES/RDKit '[2H]' / '[13C]' en notation
    OpenMS '(2)H' / '(13)C' comprise par oms.EmpiricalFormula."""
    return _ISOTOPE_RE.sub(r'(\1)\2', formula)

def read_mol(structure_file_path) -> rdChem.Mol:
    """
    Convertir un fichier de structure chimique en object RDKit.Chem.Mol
    Supporte les formats: .cdx, .cdxml, .mol, .sdf
    
    Args:
        structure_file_path: Chemin vers le fichier de structure
    
    Returns:
        RDKit.Chem.Mol object
    """

    if not structure_file_path or not os.path.exists(structure_file_path):
        return None
    
    _, ext = os.path.splitext(structure_file_path)
    
    mol = None
    match ext:
        case '.cdx' | '.cdxml':
            mols = rdChem.MolsFromCDXMLFile(structure_file_path)
            if not mols:
                raise RuntimeError(f'No structure found in {structure_file_path}')
            mol = mols[0]
        case '.sdf':
            mol_supplier = rdChem.SDMolSupplier(structure_file_path)
            try:
                return next(mol_supplier)
            except StopIteration:
                raise RuntimeError(f'No structure found in {structure_file_path}')
        case '.mol':
            mol = rdChem.MolFromMolFile(structure_file_path)
        case _:
            raise RuntimeError(f'Unknown file format for {structure_file_path}')
    
    if mol is None:
        raise RuntimeError(f'No structure found in {structure_file_path}')
        
    return mol

def mol_from_smiles(smiles: str) -> rdChem.Mol:
    """
    Créer un fichier MOL à partir de la représentation SMILES d'une moléculde
    
    Args:
        mol: Chem.Mol object
    
    Returns:
        SMILES de la molécule
    """
    
    return rdChem.MolFromSmiles(smiles)

def mol_to_smiles(mol: rdChem.Mol) -> str:
    """
    Extraire la représentation SMILES d'un fichier MOL
    
    Args:
        mol: Chem.Mol object
    
    Returns:
        SMILES de la molécule
    """

    return rdChem.MolToSmiles(mol)

def mol_to_formula(mol: rdChem.Mol) -> str:
    """
    Calculer la formule brute d'un fichier MOL
    
    Args:
        mol: Chem.Mol object
    
    Returns:
        Formula brute de la molécule
    """
    
    return CalcMolFormula(mol, separateIsotopes=True, abbreviateHIsotopes=False)
    
def mol_to_img(mol: rdChem.Mol, size=(400, 400)) -> io.BytesIO:
    """
    Dessiner la structure de la molécule
    
    Args:
        mol: Chem.Mol object
        size: taille de l'image en sortie
    
    Returns:
        io.BytesIO contenant l'image
        
    """
    
    img = rdDraw.MolToImage(mol, size=(400, 400))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return buf


def formula_to_mass(formula: str) -> float:
    """
    Calculer la masse exacte à partir d'une formule brute

    Args:
        formula: Chaine de caractère représentant une formule brute
            (notation isotopique '[2H]' acceptée)

    Returns:
        masse exacte de la molécule (float)
    """

    return oms.EmpiricalFormula(_to_openms_formula(formula)).getMonoWeight()


# From https://github.com/molshape/ChemFormula
# LICENSE: MIT
def text_charge(charge) -> str:
    """Returns the charge of the formula object as a text string, without the number "1" for charges of ±1."""
    
    # a charge of "1+" or "1-" is printed without the number "1"
    charge_output = ""
    if charge == 0:
        return charge_output
    if not(abs(charge) == 1):
        charge_output = str(abs(charge))
    charge_output += "+" if charge > 0 else "-"
    return charge_output


def html_formula(formula: str):
    """Returns an HTML representation of the chemical formula (including charge information) as a string.
    Accepte la notation isotopique '[2H]' / '[3H]' / '[13C]' (convertie en '(2)H' pour OpenMS)."""

    if formula is None:
        return '-'
    html_formula = html.escape(formula)     # start with original formula
    html_charge = text_charge(oms.EmpiricalFormula(_to_openms_formula(formula)).getCharge())
    # replace all numbers (0 - 9) by subscript numbers (for elemental frequencies)
    # and superscript numbers (for charge information)
    for number in range(0, 10):
        html_formula = html_formula.replace(str(number), f"<sub>{number}</sub>")
        html_charge = html_charge.replace(str(number), f"<sup>{number}</sup>")
    html_charge = html_charge.replace("+", "<sup>+</sup>")
    html_charge = html_charge.replace("-", "<sup>-</sup>")
    return html_formula + html_charge


def structure_image_path(smiles: str, cache_dir: str) -> str:
    """Chemin du PNG mis en cache pour un SMILES (clé = hash du contenu)."""
    digest = hashlib.sha256(smiles.encode('utf-8')).hexdigest()
    return os.path.join(cache_dir, f'{digest}.png')


def structure_image_file(smiles: str, cache_dir: str) -> str | None:
    """Renvoie le chemin du PNG de la structure, en le générant et en le mettant
    en cache s'il est absent (écriture atomique). None si le SMILES est invalide."""
    if not smiles:
        return None
    path = structure_image_path(smiles, cache_dir)
    if not os.path.exists(path):
        mol = mol_from_smiles(smiles)
        if mol is None:
            return None
        os.makedirs(cache_dir, exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(mol_to_img(mol).getvalue())
        os.replace(tmp, path)
    return path