import re
import pyopenms as oms

from .mol import _split_charge, _to_openms_formula

REFERENCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\- ]{0,99}$")

def is_valid_reference(reference):
    return bool(reference) and bool(REFERENCE_RE.fullmatch(reference))

FORMULA_RE = re.compile(r'[A-Za-z0-9()\[\]+\-.* ]+')

def is_valid_formula(formula_str: str) -> bool:
    # 1. Basic type and length check
    if not isinstance(formula_str, str) or not formula_str.strip() or len(formula_str) > 256:
        return False

    # 2. Security check: Reject any disallowed characters like '<', '>', ';', etc.
    if not FORMULA_RE.fullmatch(formula_str):
        return False

    # 3. Chemical validation: charge et isotopes gérées avant de parser avec OpenMS
    base, _charge = _split_charge(formula_str)
    try:
        oms.EmpiricalFormula(_to_openms_formula(base))
        return True
    except RuntimeError:
        return False