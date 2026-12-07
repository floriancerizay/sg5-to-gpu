#!/usr/bin/env python3
"""
Proposition de grille_sup.csv enrichie pour le dépôt CNIG : result/grille_sup.csv

La grille actuelle (cnig/__outils-agp-python-gdb__/grille_sup.csv) donne un code par symbole mais pas le lien avec
la donnée : quelle valeur d'attribut sélectionne quel code, sur quelle table, à quelles échelles. Ce lien est
aujourd'hui tenu dans source/gpu/sup.json. Ce script le ramène dans la grille, pour que le dépôt CNIG suffise :

  colonnes d'origine (typesup … application) +
  table        assiette_sup_s | assiette_sup_l | assiette_sup_p
  attribut     champ de la donnée qui sélectionne le symbole (typeass, type…), vide si typesup suffit
  valeur       valeur exacte de cet attribut (hérité du symbole principal pour les « sous-code »)
  echelle_min, echelle_max   échelles d'affichage (dénominateurs) de l'assiette surfacique
  remarque     écart constaté entre la grille et la production

Lignes ajoutées (classement « manquant ») : assiettes linéaires / ponctuelles sans symbole CNIG, et valeurs de
donnée sans code. Sortie en UTF-8 (la grille d'origine est en Windows-1252).
Usage : bin/propose_grille_sup.py
"""

import csv
import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import CNIG_GRILLES, RESULT_DIR, SUP_FILE, read_json

SOURCE = CNIG_GRILLES / "grille_sup.csv"
OUT = RESULT_DIR / "grille_sup.csv"
NEW = ("table", "attribut", "valeur", "echelle_min", "echelle_max", "remarque")
CODE = re.compile(r"[A-Za-z0-9]+\|[A-Za-z0-9_]+\|[A-Za-z0-9_]+")


def main():
    text = SOURCE.read_bytes().decode("cp1252", errors="replace")
    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    rows = list(reader)
    sup = read_json(SUP_FILE)
    rules = {r["code"]: r for o in sup.values() for r in o["regles"] if r.get("code")}
    codes = {r["symb_sup"] for r in rows}

    # sous-codes : variantes du dessin d'un symbole principal, listées dans sa colonne « application »
    parent = {}
    for r in rows:
        if r["classement"] == "symbole":
            for c in CODE.findall((r["application"] or "").replace("\\n", " ")):  # « \n » littéraux
                parent.setdefault(c, r["symb_sup"])

    out = []
    for r in rows:
        suptype = r["typesup"].lower()
        rule = rules.get(parent.get(r["symb_sup"], r["symb_sup"]), {})
        scale = sup.get(suptype, {}).get("echelle", {})
        remark = []
        if r["classement"] == "attente":
            remark.append("symbole en attente côté CNIG")
        if rule.get("remarque") and "production" in rule["remarque"]:
            remark.append("reprise de la production")
        out.append(
            {
                **r,
                "table": "assiette_sup_s",
                "attribut": rule.get("attribut", ""),
                "valeur": rule.get("valeur", ""),
                "echelle_min": scale.get("min", ""),
                "echelle_max": scale.get("max", ""),
                "remarque": "; ".join(remark),
            }
        )

    # lignes manquantes
    blank = dict.fromkeys([*reader.fieldnames, *NEW], "")
    for suptype, o in sup.items():
        out.extend(
            {
                **blank,
                "typesup": suptype.upper(),
                "classement": "manquant",
                "table": table,
                "remarque": "assiette non surfacique : aucun symbole CNIG, la production est reprise",
            }
            for table in o["tables"]
            if table != "assiette_sup_s"
        )
        out.extend(
            {
                **blank,
                "typesup": suptype.upper(),
                "classement": "manquant",
                "table": "assiette_sup_s",
                "attribut": r["attribut"],
                "valeur": r["valeur"],
                "remarque": "valeur de donnée sans code CNIG, la production est reprise",
            }
            for r in o["regles"]
            if r.get("attribut") and not r.get("code")
        )

    unknown = sorted(c for c in rules if c not in codes)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, [*reader.fieldnames, *NEW], delimiter=";", lineterminator="\n")
        writer.writeheader()
        writer.writerows(out)

    filled = sum(bool(r["attribut"]) for r in out)
    print(
        f"✅ {OUT.relative_to(OUT.parent.parent)} : {len(rows)} lignes d'origine, {len(out) - len(rows)} ajoutées, "
        f"{filled} avec attribut / valeur"
    )
    if unknown:
        print(f"  ⚠ codes de source/gpu/sup.json absents de la grille : {', '.join(unknown)}")


if __name__ == "__main__":
    main()
