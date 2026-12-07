"""
Valeurs admises par les configurations du validateur GPU (dépôt IGNF/validator-config-gpu, sous-module
validator-config-gpu/, ou VALIDATOR_DIR) : types / sous-types de prescriptions et d'informations (PLU, PSMV),
zones, secteurs de CC, assiettes SUP.

Versions des standards : listes de codes « Prescription[SLP]UrbaType.csv » (PLU 2017 / 2022 : liste commune à toutes
les géométries ; PLU 2024, PSMV 2022 : une liste par géométrie) ; avant, seul le type est validé (énumération de
TYPEPSC / TYPEINF dans types/*.json), signalé « type seul ».
"""

import csv
import functools
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import VALIDATOR_DIR

GEOM_FILE = {"surf": "S", "lin": "L", "pct": "P"}
TYPE_JSON = {"surf": "SURF", "lin": "LIN", "pct": "PCT"}
ATTRS = {"prescription": ("TYPEPSC", "STYPEPSC"), "info": ("TYPEINF", "STYPEINF")}
FILE = re.compile(r"(Prescription|Information)([SLP])?(?:UrbaType|PSMVType)\.csv$")


def _rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _versions(prefix):
    """→ [(nom, dossier)] des configurations « cnig_<prefix>_<année> », par année."""
    return sorted(((d.name, d) for d in VALIDATOR_DIR.glob(f"cnig_{prefix}_[0-9]*") if d.is_dir()), key=lambda x: x[0])


def short(name):
    """cnig_PLU_2017 → 2017 ; « cnig_SUP_AC1_2016 (type) » → « 2016 (type) »."""
    return re.sub(r"^cnig_(?:PLU|PSMV|CC|SUP_[^_]+)_", "", name)


def latest(configs):
    """Nom de la configuration la plus récente d'un dict {nom: …} (dernière année)."""
    return max(configs, key=lambda n: n.rsplit("_", 1)[1], default=None)


def _enum(path, column):
    if not path.is_file():
        return None
    for col in json.loads(path.read_text(encoding="utf-8"))["columns"]:
        if col["name"] == column:
            return col.get("constraints", {}).get("enum")
    return None


@functools.cache
def du_types(domain, kind, geom):
    """→ {configuration: (ensemble de (type, sous-type ou None), type_seul, liste_par_géométrie)} pour
    « prescription » / « info » (domaine plu ou psmv, géométrie surf / lin / pct)."""
    tattr, sattr = ATTRS[kind]
    out = {}
    for name, d in _versions("PLU" if domain == "plu" else "PSMV"):
        pairs, per_geom = set(), False
        for f in (d / "codes").glob("*.csv"):
            m = FILE.match(f.name)
            if m and m[1].lower().startswith(kind[:4]) and m[2] in (None, GEOM_FILE[geom]):
                pairs |= {(r[tattr], r[sattr]) for r in _rows(f)}
                per_geom = per_geom or m[2] is not None
        if pairs:
            out[name] = (pairs, False, per_geom)
            continue
        enum = _enum(d / "types" / f"{kind.upper()}_{TYPE_JSON[geom]}.json", tattr)
        if enum:
            out[name] = ({(t, None) for t in enum}, True, False)
    return out


def du_versions(domain, kind, geom, type_, sub, per_geom=False):
    """Configurations où (type, sous-type) est admis ; « … (type) » quand seul le type est validé. per_geom : seulement
    les listes propres à la géométrie (les listes communes à toutes les géométries n'en disent rien)."""
    found = []
    for name, (pairs, type_only, geom_list) in du_types(domain, kind, geom).items():
        if per_geom and not geom_list:
            continue
        if type_only or not sub:
            if any(t == type_ for t, _ in pairs):
                found.append(f"{name} (type)" if type_only and sub else name)
        elif (type_, sub) in pairs:
            found.append(name)
    return found


@functools.cache
def zone_types(domain):
    """→ {configuration: ensemble de TYPEZONE}."""
    out = {}
    for name, d in _versions("PLU" if domain == "plu" else "PSMV"):
        f = d / "codes" / "ListeTypezonePLU.csv"
        values = (
            {r["TYPEZONE"] for r in _rows(f)}
            if f.is_file()
            else set(_enum(d / "types/ZONE_URBA.json", "TYPEZONE") or [])
        )
        if values:
            out[name] = values
    return out


@functools.cache
def sector_types():
    """→ {configuration: ensemble de TYPESECT} (cartes communales)."""
    out = {}
    for name, d in _versions("CC"):
        f = d / "codes" / "ListeTypesectCC.csv"
        values = (
            {r["TYPESECT"] for r in _rows(f)}
            if f.is_file()
            else set(_enum(d / "types/SECTEUR_CC.json", "TYPESECT") or [])
        )
        if values:
            out[name] = values
    return out


@functools.cache
def sup_codes():
    """→ {code SUP en minuscules: {configuration: {géométrie d'assiette: énumération de TYPEASS ou None}}}."""
    out = {}
    for d in VALIDATOR_DIR.glob("cnig_SUP_*_[0-9]*"):
        code = d.name.split("_")[2]
        geoms = out.setdefault(code.lower(), {}).setdefault(d.name, {})
        for f in (d / "types").glob("*_ASSIETTE_SUP_?.json"):
            geoms[f.stem[-1].lower()] = _enum(f, "TYPEASS")
    return out


def entry_configs(entry):
    """Configurations du validateur où le code CNIG (entrée de l'index) est admis ; None si la couche n'est pas
    contrôlée."""
    layer, attrs = entry["layer"], entry["attrs"]
    if entry["domain"] == "sup":
        return sorted(sup_codes().get(attrs["suptype"], {}))
    kind, _, geom = layer.partition("_")
    if kind in ATTRS:
        a, b = (attrs.get("typepsc") or attrs.get("typeinf")), (attrs.get("stypepsc") or attrs.get("stypeinf"))
        return du_versions(entry["domain"], kind, geom, a, b)
    if layer == "zone_urba":
        return sorted(n for n, v in zone_types(entry["domain"]).items() if attrs["typezone"] in v)
    if layer == "secteur_cc":
        return sorted(n for n, v in sector_types().items() if attrs["typesect"] in v)
    return None


@functools.cache
def du_catalog(domain, kind):
    """→ {(type, sous-type): {"label": libellé, "configs": [configurations]}} de toutes les listes de codes
    (prescriptions / informations, toutes géométries)."""
    tattr, sattr = ATTRS[kind]
    out = {}
    for name, d in _versions("PLU" if domain == "plu" else "PSMV"):
        for f in sorted((d / "codes").glob("*.csv")):
            m = FILE.match(f.name)
            if not (m and m[1].lower().startswith(kind[:4])):
                continue
            for r in _rows(f):
                item = out.setdefault((r[tattr], r[sattr]), {"label": "", "configs": []})
                item["label"] = item["label"] or (r.get("LIBELLE") or "")
                if name not in item["configs"]:
                    item["configs"].append(name)
    return out


def obsolete_types(domain, kind):
    """→ {type: [configurations]} des types validés seulement par une énumération de types (anciennes versions) et
    absents de toutes les listes complètes : obsolètes, mais potentiellement encore présents dans les données."""
    full = {t for t, _ in du_catalog(domain, kind)}
    out = {}
    for geom in ("surf", "lin", "pct"):
        for name, (pairs, type_only, _) in du_types(domain, kind, geom).items():
            if type_only:
                for t, _ in pairs:
                    if t not in full and name not in out.setdefault(t, []):
                        out[t].append(name)
    return out


def off_standard(entry):
    """True si le code CNIG (prescription / information) n'est dans aucune liste de aucun standard officiel
    (ni liste complète, ni énumération de types) : le validateur est conforme, c'est le dépôt CNIG qui va plus loin."""
    kind = entry["layer"].partition("_")[0]
    if kind not in ATTRS:
        return False
    a, b = (
        (entry["attrs"].get("typepsc") or entry["attrs"].get("typeinf")),
        (entry["attrs"].get("stypepsc") or entry["attrs"].get("stypeinf")),
    )
    if (a, b) in du_catalog(entry["domain"], kind):
        return False
    return not any(du_versions(entry["domain"], kind, g, a, b) for g in ("surf", "lin", "pct"))


def values_catalog(values_by_config):
    """{configuration: valeurs} → {valeur: [configurations]}."""
    out = {}
    for name, values in values_by_config.items():
        for v in values:
            out.setdefault(v, []).append(name)
    return out


@functools.cache
def sup_catalog():
    """→ {code SUP en minuscules: [configurations avec une assiette surfacique]}."""
    return {c: sorted(n for n, g in cfgs.items() if "s" in g) for c, cfgs in sup_codes().items()}
