#!/usr/bin/env python3
"""
Convertit les légendes générées (une image par règle SLD, nommée d'après la règle ;
dossier temporaire de build_legends.py)
au format attendu par gpu-site / gpu-client :

  {couche}/{VALEUR}[-{filter2}][-highscale|-lowscale].png   + config_legend.json à jour

Le nom des règles ne suffit pas (ex. règle « A-Ah » = typezone Ah, « N-Nh-Nd » = Nh et Nd) : la valeur est lue
dans le filtre de chaque règle. Seules les images des règles actuelles sont exportées (un dossier
de légendes peut contenir d'anciens PNG sans règle correspondante).

Règles appliquées
  zone_urba, secteur_cc : {VALEUR}-{highscale|lowscale}.png ; zone_urba en majuscules (casse du site).
  info_*                : {TYPE}.png ; image « autres » (sous-types non listés) sinon image du sous-type 00.
  prescription_*        : {TYPE}.png comme ci-dessus ; {TYPE}-{STYPE}.png pour chaque sous-type dont l'image
                          diffère de {TYPE}.png, listé dans hasfilter2.
  assiette_sup_*        : {SUPTYPE}.png ; {SUPTYPE}-{typeass nettoyé}.png + hasfilter2 si le SLD distingue typeass.
  document, municipality, mec, scot : image de chaque règle, nom conservé (mec → MEC).

Entrées : result/slds/classiques (bin/build_slds.py) et légendes de bin/build_legends.py (GetLegendGraphic).
Aucun fichier de départ : config_legend.json est produit en entier (valeurs lues dans les règles ; titres et échelles
que les SLD ne portent pas : table LAYERS ci-dessous).
Sortie (défaut) : result/legend/imgs/<couche>/ et result/legend/config_legend.json ;
--site <gpu-site> écrit directement dans gpu-site/assets/images/map_legend et resources/data/map-config.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from collections import OrderedDict, defaultdict
from pathlib import Path

from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import GPU_SOURCE, RESULT_DIR, SLDS_DIR

ROOT = Path(__file__).resolve().parent.parent
SLDS = SLDS_DIR / "classiques"  # SLD assemblés (bin/build_slds.py)
LEGEND = RESULT_DIR / "legend" / "rules"  # légendes par règle : dossier temporaire de bin/build_legends.py
DEFAULT_OUT = RESULT_DIR / "legend"  # sorties : imgs/<couche>/*.png, config_legend.json


def safe_filename(name: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", name)[:80]


def sld_files() -> list[tuple[str, Path]]:
    """→ [(couche, SLD)] : DU hors *_psmv (sans le suffixe _du), SUP de toutes les catégories."""
    out = [
        (f.stem.removesuffix("_du"), f) for f in sorted((SLDS / "notsup").glob("*.sld")) if not f.stem.endswith("_psmv")
    ]
    return out + [(f.stem, f) for f in sorted((SLDS / "sup").glob("*/assiette_sup_*.sld"))]


class pub:  # noqa: N801 - noms de l'ancien module de gpu-entrepot
    LEGEND_ROOT = LEGEND
    safe_filename = staticmethod(safe_filename)


# Métadonnées du config que les SLD ne portent pas (titres, échelles, valeurs d'images fixes), dans l'ordre du fichier.
# Pour les couches de FILTERS, allowedValues et hasfilter2 sont calculés depuis les règles SLD.
INFORMATION = {"type": "du", "sousType": "information", "sousTypeTitle": "Périmètres d'informations", "other": True}
PRESCRIPTION = {"type": "du", "sousType": "prescription", "other": True}
ZONAGE = {
    "type": "du",
    "sousType": "zonage",
    "sousTypeTitle": "Zonage(s)",
    "other": True,
    "visibility": {"highscale": [17, 21], "lowscale": [0, 16]},
}
LAYERS = {
    "municipality": {"type": "lowscale", "allowedValues": ["RNU-lowscaledenominator"]},
    "document": {
        "type": "lowscale",
        "allowedValues": ["PLU-highscale", "POS-highscale", "CC-highscale", "PSMV-highscale", "PLUI"],
    },
    "mec": {"type": "mec", "allowedValues": ["MEC"], "sousType": "mec", "sousTypeTitle": "Mise(s) en compatibilité(s)"},
    "zone_urba": ZONAGE,
    "secteur_cc": ZONAGE,
    "info_pct": INFORMATION,
    "info_lin": INFORMATION,
    "info_surf": INFORMATION,
    "prescription_pct": PRESCRIPTION,
    "prescription_lin": PRESCRIPTION,
    "prescription_surf": PRESCRIPTION,
    "assiette_sup_l": {"type": "sup"},
    "assiette_sup_s": {"type": "sup"},
    "scot": {"type": "scot", "allowedValues": ["SCOT_PUBLISHED", "SCOT_NOT_PUBLISHED", "SCOT_PERIMETER"]},
}  # assiette_sup_p : images seules, la couche n'est pas dans le config du site

FILTERS = {  # couche → (attribut du type, attribut du sous-type ou None)
    "zone_urba": ("typezone", None),
    "secteur_cc": ("typesect", None),
    "info_pct": ("typeinf", None),
    "info_lin": ("typeinf", None),
    "info_surf": ("typeinf", None),
    "prescription_pct": ("typepsc", "stypepsc"),
    "prescription_lin": ("typepsc", "stypepsc"),
    "prescription_surf": ("typepsc", "stypepsc"),
    "assiette_sup_l": ("suptype", "typeass"),
    "assiette_sup_p": ("suptype", "typeass"),
    "assiette_sup_s": ("suptype", "typeass"),
}
STATIC = {"document", "municipality", "mec", "scot"}
SCALED = {"zone_urba", "secteur_cc"}  # config avec « visibility » : suffixe d'échelle
CLEAN = re.compile(r"[^0-9A-Za-z\-_]+")  # même nettoyage que gpu-client / gpu-site pour filter2


def local(el) -> str:
    return etree.QName(el).localname


def rules_of(sld: Path):
    """→ [(nom, {attribut: [valeurs positives]}, a_un_not)] pour chaque règle du SLD."""
    out = []
    for rule in etree.parse(str(sld)).iter():
        if not isinstance(rule.tag, str) or local(rule) != "Rule":
            continue
        name = next((e.text.strip() for e in rule if local(e) == "Name" and e.text), "")
        pos, has_not = defaultdict(list), False
        for f in (e for e in rule if local(e) == "Filter"):
            _walk(f, False, pos)
            has_not = any(local(e) == "Not" for e in f.iter() if isinstance(e.tag, str))
        out.append((name, dict(pos), has_not))
    return out


def _walk(el, negated: bool, pos) -> None:
    for e in el:
        if not isinstance(e.tag, str):
            continue
        kind = local(e)
        if kind == "Not":
            _walk(e, True, pos)
        elif kind == "PropertyIsEqualTo" and not negated:
            prop = next((x.text for x in e if local(x) == "PropertyName"), None)
            lit = next((x.text for x in e if local(x) == "Literal"), None)
            if prop and lit is not None:
                pos[prop].append(lit)
        else:
            _walk(e, negated, pos)


def md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def collect():
    """→ {couche: (dossier de légendes, [règles])}"""
    layers = {}
    for layer, sld in sld_files():
        layers.setdefault(layer, (LEGEND / layer, []))[1].extend(rules_of(sld))
    return layers


def export_layer(layer, legend_dir, rules, out_dir, report):
    """Écrit les images de la couche ; → (allowedValues, hasfilter2), ou None si les valeurs sont fixes."""
    # SUP : le filtre est en minuscules (ac4bis), le code est en tête du nom de règle (« AC4bis - Servitudes… »)
    codes = {m[1].lower(): m[1] for name, _, _ in rules if (m := re.match(r"(\S+) - ", name))}
    if layer.startswith("assiette_sup"):

        def canon(v):
            return codes.get(v.lower(), v.upper())
    elif layer == "zone_urba":  # casse actuelle du site : AH, AUC, AUS, NH (images et allowedValues)

        def canon(v):
            return v.upper()
    else:

        def canon(v):
            return v

    dest = out_dir / layer
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)

    def copy(rule_name, target):
        src = legend_dir / f"{pub.safe_filename(rule_name)}.png"
        if not src.is_file():
            report.append(f"  ⚠ {layer}: image absente pour la règle {rule_name!r}")
            return None
        shutil.copyfile(src, dest / f"{target}.png")
        return src

    if layer in STATIC:
        for name, _, _ in (r for r in rules if r[0]):
            copy(name, "MEC" if layer == "mec" else pub.safe_filename(name))
        return None

    type_attr, sub_attr = FILTERS[layer]
    if layer in SCALED:
        values = OrderedDict()
        for name, pos, _ in rules:
            scale = "highscale" if name.endswith("highscale") else "lowscale" if name.endswith("lowscale") else None
            for v in map(canon, pos.get(type_attr, [])):
                if scale and copy(name, f"{v}-{scale}"):
                    values.setdefault(v, None)
        _copy_other(legend_dir, dest, layer, report)
        return list(values), None

    # rangement par type : base / autres / {sous-type: règle}
    per_type = OrderedDict()
    for name, pos, has_not in rules:
        types = pos.get(type_attr, [])
        subs = pos.get(sub_attr, []) if sub_attr else []
        for t in types:
            slot = per_type.setdefault(t, {"base": None, "autres": None, "subs": OrderedDict()})
            if has_not:
                slot["autres"] = slot["autres"] or name
            elif subs:
                for s in subs:
                    slot["subs"].setdefault(s, name)
            else:
                slot["base"] = slot["base"] or name

    allowed, hasfilter2 = [], {}
    for t0, slot in per_type.items():
        t = canon(t0)
        explicit = slot["base"] or slot["autres"] or slot["subs"].get("00")
        base_rule = explicit or next(iter(slot["subs"].values()), None)
        base = copy(base_rule, t) if base_rule else None
        if base is None:
            continue
        allowed.append(t)
        if not sub_attr:
            continue
        base_hash = md5(base)
        diff = []
        for s, rname in slot["subs"].items():
            if rname == base_rule and explicit:
                continue
            src = legend_dir / f"{pub.safe_filename(rname)}.png"
            # sans image générique (SUP : une règle par typeass), chaque sous-valeur a son image
            differs = not explicit or (src.is_file() and md5(src) != base_hash)
            if src.is_file() and differs and copy(rname, f"{t}-{CLEAN.sub('-', s)}"):
                diff.append(s)
        if diff:
            hasfilter2[t] = diff
    if not sub_attr:
        subs_differing = [
            t
            for t, slot in per_type.items()
            if len(
                {
                    md5(legend_dir / f"{pub.safe_filename(r)}.png")
                    for r in [slot["base"], slot["autres"], *slot["subs"].values()]
                    if r and (legend_dir / f"{pub.safe_filename(r)}.png").is_file()
                }
            )
            > 1
        ]
        if subs_differing:
            report.append(
                f"  ℹ {layer}: sous-types d'aspect différent non exportés (pas de filter2 dans le config) : "
                + ", ".join(subs_differing)
            )
    _copy_other(legend_dir, dest, layer, report)
    return allowed, hasfilter2


def _copy_other(legend_dir, dest, layer, report):
    """Image « Autres… » du site : règle « other » des SLD si elle existe, sinon image fixe source/gpu/legend_other/
    (copie de celle du site : aucun SLD ne porte de règle « autres types »)."""
    if layer.startswith("assiette_sup"):  # pas de légende « autres » pour les SUP
        return
    for src in (legend_dir / "other.png", GPU_SOURCE / "legend_other" / f"{layer}.png"):
        if src.is_file():
            shutil.copyfile(src, dest / "other.png")
            return
    report.append(f"  ⚠ {layer}: other.png absent de {legend_dir} et de source/gpu/legend_other")


def natural(value):
    """Clé de tri naturel : A2 < A10 < AC1."""
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", value)]


def dump(obj, indent=0) -> str:
    """JSON à 4 espaces, listes de scalaires sur une ligne (comme le fichier actuel)."""
    pad = " " * indent
    if isinstance(obj, dict):
        items = [f"{pad}    {json.dumps(k, ensure_ascii=False)}: {dump(v, indent + 4)}" for k, v in obj.items()]
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    if isinstance(obj, list):
        if all(not isinstance(x, (dict, list)) for x in obj):
            return "[" + ", ".join(json.dumps(x, ensure_ascii=False) for x in obj) + "]"
        items = [f"{pad}    {dump(x, indent + 4)}" for x in obj]
        return "[\n" + ",\n".join(items) + f"\n{pad}]"
    return json.dumps(obj, ensure_ascii=False)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--site",
        type=Path,
        help="racine de gpu-site : écrit images et config à leur emplacement final",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"dossier de sortie : imgs/ et config_legend.json (défaut {DEFAULT_OUT})",
    )
    ap.add_argument("--list-png", action="store_true", help="liste « couche nom-de-fichier » des légendes utilisées")
    args = ap.parse_args()

    if args.list_png:
        for layer, (_, rules) in sorted(collect().items()):
            for name in sorted({pub.safe_filename(r[0]) for r in rules if r[0]} | {"other"}):
                print(layer, name)
        return

    site = args.site
    if site:
        images_out = site / "assets/images/map_legend"
        config_out = site / "resources/data/map-config/config_legend.json"
    else:
        images_out, config_out = args.out / "imgs", args.out / "config_legend.json"
    images_out.mkdir(parents=True, exist_ok=True)

    config = []
    report = []
    exported = {}
    for layer, (legend_dir, rules) in sorted(collect().items()):
        if layer not in FILTERS and layer not in STATIC:
            report.append(f"  ⚠ couche ignorée (inconnue du site) : {layer}")
            continue
        res = export_layer(layer, legend_dir, rules, images_out, report)
        if res is not None:
            exported[layer] = res
            print(f"{layer}: {len(res[0])} valeur(s), {sum(len(v) for v in (res[1] or {}).values())} sous-valeur(s)")
    for layer, meta in LAYERS.items():
        entry = OrderedDict(name=layer, type=meta["type"])
        for key in ("sousType", "sousTypeTitle"):
            if key in meta:
                entry[key] = meta[key]
        if layer in exported:
            allowed, hasfilter2 = exported[layer]
            type_attr, sub_attr = FILTERS[layer]
            entry["filter"] = type_attr
            if sub_attr:
                entry["filter2"] = sub_attr
            ordered = allowed if layer in SCALED else sorted(allowed, key=natural)  # zonages : ordre des règles
            entry["allowedValues"] = ordered
            for key in ("other", "visibility"):
                if key in meta:
                    entry[key] = meta[key]
            if hasfilter2:
                entry["hasfilter2"] = {k: sorted(hasfilter2[k]) for k in sorted(hasfilter2, key=natural)}
        elif "allowedValues" in meta:
            entry["allowedValues"] = meta["allowedValues"]
        elif layer in FILTERS:
            report.append(f"  ⚠ {layer}: aucune légende, couche absente du config")
            continue
        config.append(entry)

    config_out.parent.mkdir(parents=True, exist_ok=True)
    config_out.write_text(dump(config) + "\n", encoding="utf-8")
    print(f"\nImages → {images_out}\nConfig → {config_out}")
    print("\n".join(report))


if __name__ == "__main__":
    main()
