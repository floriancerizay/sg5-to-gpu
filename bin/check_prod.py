#!/usr/bin/env python3
"""Contrôle de non-régression : chaque règle des SLD de production reste-t-elle couverte par les SLD générés ?

Pour chaque couche (notsup + sup/<catégorie>), les filtres de production et générés sont évalués sur un univers
d'entités possibles (couples type / sous-type des standards, des symboles CNIG et des filtres ; valeurs de zones,
secteurs ; suptype / typeass), à quelques échelles. Une règle de production est :
  - couverte    : toute entité qu'elle sélectionne, à toute échelle de sa plage, l'est par une règle générée ;
  - perdue      : au moins une entité / échelle n'est plus dessinée (listée) ;
  - sans objet  : aucune entité de l'univers ne la sélectionne.

Les SLD de production sont lus à la révision git PROD_SLDS_REF du dépôt de PROD_SLDS_DIR (origin/main par défaut),
pas dans l'arbre de travail, qui peut déjà contenir les SLD générés.

Sortie : result/report/prod_coverage.json (+ résumé sur la sortie standard). Les SLD générés sont ceux de
result/slds/classiques.
"""

import io
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import validator

import sld
from config import PROD_SLDS_DIR, PROD_SLDS_REF, REPORT_DIR, SLDS_DIR, write_json

OUT = REPORT_DIR / "prod_coverage.json"
SCALES = [500, 2000, 5000, 10000, 15000, 20000, 50000, 100000, 150000, 200000, 500000, 2000000]
INF = float("inf")
OTHER = "__autre__"  # valeur absente de tous les standards (règles « autres » de la production)


def compile_filter(flt):
    """Élément ogc:Filter → fonction(entité) -> bool ; None = toujours vrai."""
    if flt is None or not len(flt):
        return lambda f: True
    return _node(flt[0])


def _node(el):
    name = sld.local(el)
    if name == "And":
        subs = [_node(c) for c in el]
        return lambda f: all(s(f) for s in subs)
    if name == "Or":
        subs = [_node(c) for c in el]
        return lambda f: any(s(f) for s in subs)
    if name == "Not":
        sub = _node(el[0])
        return lambda f: not sub(f)
    if name == "PropertyIsEqualTo":
        attr, value = (sld.child(el, "PropertyName").text or "").strip(), (sld.child(el, "Literal").text or "").strip()
        return lambda f: f.get(attr) == value
    if name == "PropertyIsNotEqualTo":
        attr, value = (sld.child(el, "PropertyName").text or "").strip(), (sld.child(el, "Literal").text or "").strip()
        return lambda f: f.get(attr) != value
    if name == "PropertyIsNull":
        attr = (sld.child(el, "PropertyName").text or "").strip()
        return lambda f: f.get(attr) is None
    raise ValueError(f"filtre non géré : {name}")


def literals(flt, out):
    """Ajoute à out {attribut: {valeurs}} les égalités d'un filtre."""
    if flt is None:
        return
    for el in flt.iter():
        if sld.local(el) in ("PropertyIsEqualTo", "PropertyIsNotEqualTo"):
            attr = (sld.child(el, "PropertyName").text or "").strip()
            out.setdefault(attr, set()).add((sld.child(el, "Literal").text or "").strip())


def bound(rule, tag, default):
    """Borne d'échelle d'une règle (MinScaleDenominator / MaxScaleDenominator)."""
    el = sld.child(rule, tag)
    return float(el.text) if el is not None and (el.text or "").strip() else default


def read_rules(path):
    """→ [{name, flt (fonction), min, max, raw}] d'un fichier SLD."""
    rules, lits = [], {}
    for r in sld.rules(sld.parse(path)):
        node = sld.child(r, "Filter")
        literals(node, lits)

        rules.append(
            {
                "name": " ".join(
                    ((sld.child(r, "Name").text if sld.child(r, "Name") is not None else "") or "").split()
                ),
                "flt": compile_filter(node),
                "else": sld.child(r, "ElseFilter") is not None,
                "min": bound(r, "MinScaleDenominator", 0.0),
                "max": bound(r, "MaxScaleDenominator", INF),
            }
        )
    return rules, lits


def universe(stem, lits):
    """Entités possibles d'une couche, d'après son nom de fichier (stem) et les littéraux des filtres."""
    layer = stem.removesuffix("_du").removesuffix("_psmv")
    domain = "psmv" if stem.endswith("_psmv") else "plu"
    if layer.startswith(("prescription", "info")):
        kind = layer.partition("_")[0]
        tattr, sattr = ("typepsc", "stypepsc") if kind == "prescription" else ("typeinf", "stypeinf")
        pairs = {(t, s) for t, s in validator.du_catalog(domain, kind)}
        types = set(lits.get(tattr, ())) | {t for t, _ in pairs} | set(validator.obsolete_types(domain, kind))
        subs = set(lits.get(sattr, ())) | {"00"}
        pairs |= {(t, "00") for t in types} | {(t, OTHER) for t in types}
        pairs |= {(t, s) for t in types for s in subs if s in lits.get(sattr, ()) or (t, s) in pairs}
        return [{tattr: t, sattr: s} for t, s in sorted(pairs)] + [{tattr: OTHER, sattr: "00"}]
    if layer == "zone_urba":
        values = set(lits.get("typezone", ())) | set(validator.values_catalog(validator.zone_types(domain)))
        return [{"typezone": v} for v in sorted(values)] + [{"typezone": OTHER}]
    if layer == "secteur_cc":
        values = set(lits.get("typesect", ())) | set(validator.values_catalog(validator.sector_types()))
        return [{"typesect": v} for v in sorted(values)] + [{"typesect": OTHER}]
    return None


def sup_universe(pairs_by_type):
    """suptype + attribut de sous-type (typeass, type…) : toutes les valeurs rencontrées pour chaque suptype, plus
    l'absence de valeur et une valeur inconnue."""
    out = []
    for suptype, pairs in sorted(pairs_by_type.items()):
        out.append({"suptype": suptype})
        out += [{"suptype": suptype, attr: v} for attr, v in sorted(pairs)] + [{"suptype": suptype, "typeass": OTHER}]
    return out


def sup_pairs(path):
    """→ {suptype: {(attribut, valeur)}} d'après les règles d'un fichier de SUP."""
    out = {}
    for r in sld.rules(sld.parse(path)):
        node = sld.child(r, "Filter")
        if node is None:
            continue
        lits = {}
        literals(node, lits)
        for s in lits.get("suptype", ()):
            out.setdefault(s, set()).update((a, v) for a, vs in lits.items() if a != "suptype" for v in vs)
    return out


def covered(entity, scale, rules):
    """Une règle par défaut (ElseFilter) active à cette échelle dessine ce qu'aucune autre ne sélectionne."""
    return any(r["min"] <= scale < r["max"] and (r["else"] or r["flt"](entity)) for r in rules)


def prod_dir(tmp):
    """Dossier des SLD de production : PROD_SLDS_DIR à la révision PROD_SLDS_REF, extrait dans tmp ; l'arbre de
    travail si PROD_SLDS_REF est vide ou si la révision est illisible (signalé)."""
    if not PROD_SLDS_REF:
        print(f"production : {PROD_SLDS_DIR} (arbre de travail)")
        return PROD_SLDS_DIR
    git = ["git", "-C", str(PROD_SLDS_DIR)]
    try:
        top = subprocess.run([*git, "rev-parse", "--show-toplevel"], check=True, capture_output=True, text=True)
        rel = PROD_SLDS_DIR.resolve().relative_to(top.stdout.strip())
        sha = subprocess.run(
            [*git, "rev-parse", "--short", PROD_SLDS_REF], check=True, capture_output=True, text=True
        ).stdout.strip()
        archive = subprocess.run([*git, "archive", PROD_SLDS_REF, "."], check=True, capture_output=True).stdout
    except (subprocess.CalledProcessError, ValueError) as e:
        print(f"⚠ production : révision {PROD_SLDS_REF} illisible ({e}) — arbre de travail de {PROD_SLDS_DIR}")
        return PROD_SLDS_DIR
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(tmp, filter="data")
    print(f"production : {rel} à la révision {PROD_SLDS_REF} ({sha})")
    return Path(tmp)  # git archive depuis le sous-dossier : chemins relatifs à celui-ci


def check(prod_path, gen_path, stem):
    """→ [{rule, status, lost: [...]}] pour les règles d'un fichier de production."""
    prod, plits = read_rules(prod_path)
    gen, glits = read_rules(gen_path) if gen_path.is_file() else ([], {})
    if stem.startswith("assiette_sup") or "sup" in prod_path.parts[-3:-1]:
        merged = sup_pairs(prod_path)
        for k, v in sup_pairs(gen_path).items() if gen_path.is_file() else ():
            merged.setdefault(k, set()).update(v)
        entities = sup_universe(merged)
    else:
        lits = {k: plits.get(k, set()) | glits.get(k, set()) for k in set(plits) | set(glits)}
        entities = universe(stem, lits)
    if entities is None:
        return None
    results = []
    for rule in prod:
        scales = [s for s in SCALES if rule["min"] <= s < rule["max"]]
        matched = [e for e in entities if rule["flt"](e)]
        lost = []
        for e in matched:
            missing = [s for s in scales if not covered(e, s, gen)]
            if missing:
                lost.append({"entity": e, "scales": missing})
        status = "sans objet" if not matched else "perdue" if lost else "couverte"
        results.append({"rule": rule["name"], "status": status, "matched": len(matched), "lost": lost})
    return results


def main():
    with tempfile.TemporaryDirectory() as tmp:
        return run(prod_dir(tmp))


def run(prod):
    report = {}
    pairs = [(p, SLDS_DIR / "classiques/notsup" / p.name, p.stem) for p in sorted((prod / "notsup").glob("*.sld"))]
    pairs += [
        (cat / "assiette_sup_s.sld", SLDS_DIR / "classiques/sup" / cat.name / "assiette_sup_s.sld", f"sup/{cat.name}")
        for cat in sorted(p for p in (prod / "sup").iterdir() if p.is_dir())
    ]
    for prod_path, gen_path, stem in pairs:
        if not prod_path.is_file():
            continue
        res = check(prod_path, gen_path, stem.split("/")[-1] if not stem.startswith("sup/") else "assiette_sup_s")
        if res is None:
            continue
        report[stem] = res
        n = {s: sum(r["status"] == s for r in res) for s in ("couverte", "perdue", "sans objet")}
        print(f"{stem:55} {n['couverte']:4} couvertes {n['perdue']:4} perdues {n['sans objet']:4} sans objet")
    write_json(OUT, report)
    print(f"→ {OUT}")


if __name__ == "__main__":
    sys.exit(main())
