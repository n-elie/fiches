#!/usr/bin/env python3
"""Force la méthode d'ionisation ESI sur tous les spectres de tous les mzML d'un dossier,
et réenregistre chaque fichier modifié à la place de l'original."""

import os
import sys

import pyopenms as oms


def set_esi_in_file(path: str) -> bool:
    """Charge un mzML, passe tous les spectres en ESI, réenregistre. Retourne True si modifié."""
    exp = oms.MSExperiment()
    oms.MzMLFile().load(path, exp)

    changed = False
    inst = exp.getInstrument()
    source = oms.IonSource()
    source.setIonizationMethod(oms.IonSource.IonizationMethod.ESI)
    source.setOrder(1)
    inst.setIonSources([source])
    exp.setInstrument(inst)
    changed = True

    if changed:
        oms.MzMLFile().store(path, exp)  # réécrit le fichier d'origine
    return changed


def main(folder: str, backup: bool = False):
    count_ok = count_esi = 0
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(('.mzml', '.mzml.gz')):
            continue
        path = os.path.join(folder, name)
        try:
            if backup and not name.endswith('.bak'):
                import shutil
                shutil.copy2(path, path + '.bak')
            if set_esi_in_file(path):
                count_esi += 1
                print(f'[ESI]  {name}')
            else:
                print(f'[ok]   {name} (déjà ESI)')
            count_ok += 1
        except Exception as e:
            print(f'[ERREUR] {name}: {e}', file=sys.stderr)
    print(f'Terminé : {count_ok} fichiers traités, {count_esi} modifiés en ESI.')


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(f'Usage: {sys.argv[0]} <dossier_mzml> [--backup]')
    main(sys.argv[1], backup='--backup' in sys.argv)