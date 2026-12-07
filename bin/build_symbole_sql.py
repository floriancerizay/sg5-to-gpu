#!/usr/bin/env python3
"""
SQL de mise à jour du champ « symbole » des données, pour les SLD « symboles » (filtre symbole = <code>) :
result/sql/symbole.sql

Le champ symbole est calculé depuis les attributs métier, comme les filtres des SLD classiques :
  zone_urba                      typezone                   → ZONE_x_001 (sans suffixe d'échelle _ge / _pe)
  secteur_cc                     typesect                   → SECTEUR_xx_001
  info_* / prescription_*        type + sous-type           → code de la variante _001 ; sous-type absent du CNIG :
                                                              code du sous-type 00 du type (repli des SLD classiques)
  assiette_sup_s                 suptype (+ typeass)        → code SUP des règles d'assiette (source/gpu/sup.json)
PLU et PSMV partagent les tables : un code PSMV seul (PSC-S_26-01, typezone UV…) est ajouté aux correspondances.
Les variantes 110…200 (et 002) ne se déduisent pas des attributs métier : elles ne sont pas affectées.

Usage : bin/build_symbole_sql.py
"""

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import CNIG_INDEX, RESULT_DIR, SCRIPT_DIR, read_json
from qgis2sld import ogc_conditions

OUT = RESULT_DIR / "sql" / "symbole.sql"
KEYS = {  # couche → (attribut du type, attribut du sous-type ou None)
    "zone_urba": ("typezone", None),
    "secteur_cc": ("typesect", None),
    "info_surf": ("typeinf", "stypeinf"),
    "info_lin": ("typeinf", "stypeinf"),
    "info_pct": ("typeinf", "stypeinf"),
    "prescription_surf": ("typepsc", "stypepsc"),
    "prescription_lin": ("typepsc", "stypepsc"),
    "prescription_pct": ("typepsc", "stypepsc"),
}
WIDTH = {"zone_urba": 20, "secteur_cc": 20}  # symbole varchar(20) dans SCHEMA/DU.sql ; SUP : 50


def q(value):
    return "'" + str(value).replace("'", "''") + "'"


def base_code(entry):
    """Code sans suffixe d'échelle (ZONE_U_001_pe → ZONE_U_001)."""
    code = entry["code"]
    return code[:-3] if entry.get("scale") and code.endswith(("_ge", "_pe")) else code


def du_mapping(entries, layer):
    """→ {(type, sous-type ou None): code} : variante 001 (à défaut la plus basse), PLU et PSMV réunis."""
    tattr, sattr = KEYS[layer]
    best = {}
    for e in entries:
        if e["layer"] != layer or e["domain"] not in ("plu", "psmv"):
            continue
        key = (e["attrs"][tattr], e["attrs"].get(sattr) if sattr else None)
        rank = (e["variant"] != "001", e["variant"], e["domain"] != "plu")
        if key not in best or rank < best[key][0]:
            best[key] = (rank, base_code(e))
    return {k: v[1] for k, v in best.items()}


def values(rows):
    return ",\n".join("    (" + ", ".join(q(c) for c in r) + ")" for r in rows)


def du_block(layer, mapping):
    tattr, sattr = KEYS[layer]
    width = WIDTH.get(layer, 20)
    lines = [f"-- {layer}", f"ALTER TABLE {layer} ADD COLUMN IF NOT EXISTS symbole character varying({width});"]
    if sattr is None:
        rows = sorted((t, c) for (t, _), c in mapping.items())
        lines += [
            f"UPDATE {layer} AS d SET symbole = m.symbole",
            f"FROM (VALUES\n{values(rows)}\n) AS m({tattr}, symbole)",
            f"WHERE d.{tattr} = m.{tattr} AND d.symbole IS DISTINCT FROM m.symbole;",
        ]
    else:
        rows = sorted((t, s, c) for (t, s), c in mapping.items())
        lines += [
            f"UPDATE {layer} AS d SET symbole = m.symbole",
            f"FROM (VALUES\n{values(rows)}\n) AS m({tattr}, {sattr}, symbole)",
            f"WHERE d.{tattr} = m.{tattr} AND d.{sattr} = m.{sattr} AND d.symbole IS DISTINCT FROM m.symbole;",
        ]
        base = sorted((t, c) for (t, s), c in mapping.items() if s == "00")
        lines += [
            "-- sous-types absents du CNIG : symbole du sous-type 00 du type (repli des SLD classiques)",
            f"UPDATE {layer} AS d SET symbole = m.symbole",
            f"FROM (VALUES\n{values(base)}\n) AS m({tattr}, symbole)",
            f"WHERE d.{tattr} = m.{tattr} AND d.symbole IS NULL;",
        ]
    lines.append("")
    return lines


def sup_block(rules):
    """assiette_sup_s : règles de work/symbols/script/sup_rules.json (suptype, attribut/valeur → code)."""
    lines = [
        "-- assiette_sup_s (codes SUP jusqu'à 38 caractères)",
        "ALTER TABLE assiette_sup_s ADD COLUMN IF NOT EXISTS symbole character varying(50);",
    ]
    lines.append(
        "UPDATE assiette_sup_s SET symbole = NULL WHERE symbole IS NOT NULL;  -- repart de zéro (règles modifiées)"
    )
    by_type = defaultdict(list)
    for r in rules:
        by_type[r["suptype"]].append(r)
    for suptype, rs in sorted(by_type.items()):
        # règles avec attribut d'abord, puis la règle sans attribut (code principal) pour les autres valeurs
        for r in sorted(rs, key=lambda r: not r["attrs"]):
            cond = " AND ".join(f"{k} = {q(v)}" for k, v in ogc_conditions(suptype, r["attrs"]))
            cond += " AND symbole IS NULL"  # première règle qui convient (mêmes dessins pour les codes équivalents)
            lines.append(f"UPDATE assiette_sup_s SET symbole = {q(r['code'])} WHERE {cond};")
    lines.append("")
    return lines


def main():
    entries = read_json(CNIG_INDEX)["entries"]
    rules = read_json(SCRIPT_DIR / "sup_rules.json")
    out = [
        "-- Champ « symbole » des couches GPU, calculé depuis les attributs métier (bin/build_symbole_sql.py).",
        '-- Exécuter dans le schéma des données : SET search_path TO "schema_…";',
        "-- Idempotent : relançable après chaque mise à jour des SLD / des règles.",
        "",
        "BEGIN;",
        "",
    ]
    total = 0
    for layer in KEYS:
        mapping = du_mapping(entries, layer)
        total += len(mapping)
        out += du_block(layer, mapping)
    out += sup_block(rules)
    total += len(rules)
    out += [
        "COMMIT;",
        "",
        "-- Contrôle : valeurs sans symbole (hors types absents des SLD « symboles », ex. zones Ah / Nh / Nd)",
    ]
    for layer, (tattr, sattr) in KEYS.items():
        cols = tattr + (f", {sattr}" if sattr else "")
        out.append(f"-- SELECT {cols}, count(*) FROM {layer} WHERE symbole IS NULL GROUP BY 1{', 2' if sattr else ''};")
    out.append("-- SELECT suptype, typeass, count(*) FROM assiette_sup_s WHERE symbole IS NULL GROUP BY 1, 2;")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"✅ {OUT.relative_to(OUT.parent.parent)} : {total} correspondances")


if __name__ == "__main__":
    main()
