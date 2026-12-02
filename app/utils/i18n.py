from flask_babel import get_locale, gettext as _


def cfg_text(value):
    """Libellé de configuration localisé.

    Dans config.toml, une valeur peut être soit une simple chaîne :
        [services.ms]
        name = "Service HRMS"
        [services.ms.solvents]
        MeOH = "Methanol"
    soit une table par langue (clés en pointillé TOML) :
        [services.ms]
        name.en = "Mass Spectrometry Service"
        name.fr = "Service de spectrométrie de masse"
        [services.ms.solvents.MeOH]
        en = "Methanol"
        fr = "Méthanol"

    Si value est une table {lang: texte}, renvoie la traduction de la locale
    courante (repli sur 'default', puis sur la première valeur définie).
    Si c'est une chaîne, la renvoie éventuellement traduite via le catalogue
    gettext (utile pour les valeurs par défaut embarquées dans app/config.py).
    """
    if isinstance(value, dict):
        lang = str(get_locale())
        if lang in value:
            return value[lang]
        if 'default' in value:
            return value['default']
        return next(iter(value.values()), '')
    return _(value)