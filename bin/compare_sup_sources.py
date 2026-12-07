#!/usr/bin/env python3
"""
Comparaison des assiettes SUP entre source/gpu/sup.json, validator-config-gpu (sous-module, 2013 et 2016) (types
{CODE}_ASSIETTE_SUP_{S,L,P}.json) et les images de légende (gpu-site et result/legend/imgs).
Un tableau par catégorie (enfants de « sup » dans source/gpu/CouchesWMS.json) et par géométrie d'assiette.
Sortie : result/comparaison_sup.md
Usage : bin/compare_sup_sources.py [--site ~/gpu/gpu-site]
"""

import argparse
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import GPU_SOURCE, RESULT_DIR, SUP_FILE, VALIDATOR_DIR, read_json

GEOMS = {"s": "surfacique", "l": "linéaire", "p": "ponctuelle"}
YEARS = ("2013", "2016")


def natural(value):
    import re

    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", value.lower())]


def categories():
    """→ ({catégorie: [codes]}, codes en minuscules) depuis l'arbre CouchesWMS (descendants de chaque enfant de sup)."""
    root = next(n for n in read_json(GPU_SOURCE / "CouchesWMS.json") if n["domaine"] == "sup")

    def codes(node):
        out = list(node.get("tables", []))
        for child in node.get("childs", []):
            out += codes(child)
        return out

    return {c["nom"]: codes(c) for c in root["childs"]}


def config_types(site):
    """→ {(code minuscule, année): {géométries}} depuis les dossiers cnig_SUP_<code>_<année>/types."""
    out = defaultdict(set)
    for d in VALIDATOR_DIR.glob("cnig_SUP_*_20??"):
        _, _, code, year = d.name.split("_")
        out[(code.lower(), year)]  # le code existe même sans assiette
        for f in (d / "types").glob("*_ASSIETTE_SUP_?.json"):
            out[(code.lower(), year)].add(f.stem[-1].lower())
    return out


def config_details(site):
    """→ {(code, année, géométrie d'assiette): [valeurs enum de TYPEASS] | None}."""
    import json

    enums = {}
    for d in VALIDATOR_DIR.glob("cnig_SUP_*_20??"):
        _, _, code, year = d.name.split("_")
        code = code.lower()
        for f in (d / "types").glob("*_ASSIETTE_SUP_?.json"):
            col = next(c for c in json.loads(f.read_text(encoding="utf-8"))["columns"] if c["name"] == "TYPEASS")
            enums[(code, year, f.stem[-1].lower())] = col.get("constraints", {}).get("enum")
    return enums


def grille_values():
    """→ {(code, géométrie): {valeurs de typeass}} depuis result/grille_sup.csv (bin/propose_grille_sup.py)."""
    import csv

    out = defaultdict(set)
    with open(RESULT_DIR / "grille_sup.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f, delimiter=";"):
            if r["valeur"] and r["table"]:
                out[(r["typesup"].lower(), r["table"][-1])].add(r["valeur"])
    return out


def images(folder):
    """→ {(code minuscule, géométrie): [noms]}."""
    out = defaultdict(list)
    for geom in GEOMS:
        for f in sorted((folder / f"assiette_sup_{geom}").glob("*.png")):
            out[(f.stem.split("-")[0].lower(), geom)].append(f.stem)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=str(Path.home() / "gpu/gpu-site"))
    site = Path(ap.parse_args().site)
    sup = read_json(SUP_FILE)
    cats = categories()
    cfg = config_types(site)
    img_site = images(site / "assets/images/map_legend")
    img_gen = images(RESULT_DIR / "legend/imgs")
    enums = config_details(site)
    values = grille_values()
    in_tree = {c.lower() for codes in cats.values() for c in codes}
    all_codes = set(sup) | {c for c, _ in cfg} | {c for c, _ in img_site} | {c for c, _ in img_gen}
    cats["hors arborescence CouchesWMS"] = sorted(all_codes - in_tree, key=natural)
    names = {c.lower(): c for codes in cats.values() for c in codes}

    def mark(ok):
        return "✅" if ok else "—"

    lines = [
        "# Comparaison des assiettes SUP",
        "",
        "S surfacique, L linéaire, P ponctuelle.",
        "sup.json = `source/gpu/sup.json` (tables) ; 2013 / 2016 = validator-config-gpu (type `ASSIETTE_SUP_x`) ; "
        "« code absent » = pas de dossier de config pour cette année ; images = `assiette_sup_x/<CODE>*.png` "
        "de gpu-site (nombre de fichiers) et générées (`result/legend/imgs`).",
        "",
    ]
    totals = defaultdict(int)
    for cat, codes in cats.items():
        codes = sorted({c.lower() for c in codes}, key=natural)
        rows, vrows = [], []
        for c in codes:
            for geom in GEOMS:
                s = f"assiette_sup_{geom}" in sup.get(c, {}).get("tables", [])
                y = {yr: (c, yr) in cfg for yr in YEARS}
                g = {yr: geom in cfg.get((c, yr), ()) for yr in YEARS}
                a, b = img_site.get((c, geom), []), img_gen.get((c, geom), [])
                if not (s or any(g.values()) or a or b):
                    continue

                cell = {yr: (mark(g[yr]) if y[yr] else "code absent") for yr in YEARS}

                flag = "" if len({s, g["2013"] or not y["2013"], g["2016"] or not y["2016"], bool(a)}) == 1 else " ⚠"
                rows.append(
                    f"| {names.get(c, c.upper())} {geom.upper()} | {mark(s)} | {cell['2013']} | {cell['2016']} | "
                    f"{len(a) or '—'} | {len(b) or '—'} |{flag}"
                )

                def fmt(vals):
                    return "; ".join(sorted(vals)) if vals else "—"

                e13, e16 = enums.get((c, "2013", geom)), enums.get((c, "2016", geom))
                vg = values.get((c, geom), set())
                vi = {n.split("-", 1)[1].replace("_", " ") for n in a if "-" in n}
                vrows.append(
                    f"| {names.get(c, c.upper())} {geom.upper()} | "
                    f"{fmt(e13) if (c, '2013', geom) in enums else 'code absent'}"
                    f"{' (libre)' if (c, '2013', geom) in enums and not e13 else ''} | "
                    f"{fmt(e16) if (c, '2016', geom) in enums else 'code absent'}"
                    f"{' (libre)' if (c, '2016', geom) in enums and not e16 else ''} | {fmt(vg)} | {fmt(vi)} |"
                )
                for k, v in (
                    ("sup.json", s),
                    ("2013", g["2013"]),
                    ("2016", g["2016"]),
                    ("images site", bool(a)),
                    ("images générées", bool(b)),
                ):
                    totals[(geom, k)] += v
        if rows:
            lines += [
                f"## {cat}",
                "",
                "| code géom | sup.json | 2013 | 2016 | img site | img générées | écart |",
                "|---|---|---|---|---|---|---|",
                *[r.replace(" ⚠", "⚠") for r in rows],
                "",
                f"### {cat} — valeurs de TYPEASS",
                "",
                "| code géom | config 2013 (enum) | config 2016 (enum) | grille / sup.json | suffixes d'images site |",
                "|---|---|---|---|---|",
                *vrows,
                "",
            ]
    lines += [
        "## Totaux (codes par source)",
        "",
        "| géométrie | sup.json | 2013 | 2016 | images site | images générées |",
        "|---|---|---|---|---|---|",
    ]
    for geom, label in GEOMS.items():
        lines.append(
            f"| {label} | "
            + " | ".join(str(totals[(geom, k)]) for k in ("sup.json", "2013", "2016", "images site", "images générées"))
            + " |"
        )
    out = RESULT_DIR / "comparaison_sup.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"✅ {out.relative_to(out.parent.parent)}")


if __name__ == "__main__":
    main()
