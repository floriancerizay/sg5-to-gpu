#!/usr/bin/env python3
"""
6. Légendes par règle des SLD classiques (result/slds/classiques), puis export au format gpu-site :

  GetLegendGraphic du GeoServer local, une image par règle SLD (couches factices point / ligne / polygone ;
  images servies depuis le disque), en dossier temporaire, puis bin/export_site_legends.py :
  result/legend/imgs/<couche>/…png   images au format gpu-site
  result/legend/config_legend.json   config du site, produite en entier depuis les SLD

SUP : les règles des SLD de toutes les catégories (sup/<catégorie>/assiette_sup_*.sld) sont réunies par couche.
Usage : bin/build_legends.py
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import export_site_legends

import geoserver
import sld
from config import GEOSERVER_CMP_IMG, SLDS_DIR, SVG_DIR, WORK_DIR

WS = "gpu_legend"
DUMMY_GPKG = WORK_DIR / "layer/legend_dummy.gpkg"
SIZE = 30
DUMMY = {  # géométrie des règles → couche factice (une entité, pour que la couche ait une emprise)
    "polygon": {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]},
    "line": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
    "point": {"type": "Point", "coordinates": [0, 0]},
}


def sources():
    """→ [(couche, nom du style GeoServer, fichier SLD)] : du hors *_psmv, sup par catégorie."""
    du = [
        (f.stem.removesuffix("_du"), f.stem, f)
        for f in sorted((SLDS_DIR / "classiques/notsup").glob("*.sld"))
        if not f.stem.endswith("_psmv")
    ]
    sup = [
        (f.stem, f"{f.parent.name}__{f.stem}", f)
        for f in sorted((SLDS_DIR / "classiques/sup").glob("*/assiette_sup_*.sld"))
    ]
    return du + sup


def geometry(rule):
    kinds = {etree.QName(e).localname for e in rule.iter() if isinstance(e.tag, str)}
    return "polygon" if "PolygonSymbolizer" in kinds else "line" if "LineSymbolizer" in kinds else "point"


def local_images(text):
    """Images du SLD (URL de production) → fichiers de GEOSERVER_CMP_IMG, copiés depuis work/svg."""
    img = Path(GEOSERVER_CMP_IMG)
    img.mkdir(parents=True, exist_ok=True)
    for f in SVG_DIR.glob("*"):
        shutil.copyfile(f, img / f.name)
    return re.sub(
        r'(xlink:href=")[^"?]*/([^/"?]+\.(?:svg|png))',
        lambda m: f"{m.group(1)}file://{img}/{m.group(2)}",
        text,
    )


def make_dummy():
    DUMMY_GPKG.parent.mkdir(parents=True, exist_ok=True)
    DUMMY_GPKG.unlink(missing_ok=True)
    for name, geom in DUMMY.items():
        gj = DUMMY_GPKG.with_suffix(f".{name}.geojson")
        gj.write_text(
            json.dumps(
                {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": geom}]}
            )
        )
        subprocess.run(
            [
                "ogr2ogr",
                "-f",
                "GPKG",
                "-update" if DUMMY_GPKG.exists() else "-overwrite",
                DUMMY_GPKG,
                gj,
                "-nln",
                name,
                "-a_srs",
                "EPSG:2154",
            ],
            check=True,
        )
        gj.unlink()


def legend(style, layer, rule):
    params = {
        "SERVICE": "WMS",
        "VERSION": "1.0.0",
        "REQUEST": "GetLegendGraphic",
        "FORMAT": "image/png",
        "WIDTH": SIZE,
        "HEIGHT": SIZE,
        "LAYER": f"{WS}:{layer}",
        "STYLE": f"{WS}:{style}",
        "RULE": rule,
    }
    url = f"{geoserver.BASE_URL}/{WS}/wms?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read()
    except urllib.error.URLError as e:
        return None, str(e)
    return (data, None) if data.startswith(b"\x89PNG") else (None, data[:200].decode(errors="replace"))


def render(legend_dir):
    code, body = geoserver.recreate_workspace(WS)
    if not geoserver.ok(code):
        sys.exit(f"❌ GeoServer injoignable ou refus ({code}) : {body[:200]!r}")
    make_dummy()
    code, body = geoserver.add_geopackage(WS, "dummy", DUMMY_GPKG)
    if not geoserver.ok(code):
        sys.exit(f"❌ couches factices : {code} {body[:200]!r}")
    done = failed = 0
    for layer, style, path in sources():
        text = local_images(path.read_text(encoding="utf-8"))
        code, body = geoserver.add_style(WS, style, text)
        if not geoserver.ok(code):
            print(f"  ⚠ style {style} refusé : {code} {body[:300]!r}")
            continue
        out = legend_dir / layer
        out.mkdir(parents=True, exist_ok=True)
        for rule in sld.rules(sld.parse(path)):
            name = next((e.text.strip() for e in rule if etree.QName(e).localname == "Name" and e.text), "")
            if not name:
                continue
            data, err = legend(style, geometry(rule), name)
            if data:
                (out / f"{export_site_legends.safe_filename(name)}.png").write_bytes(data)
                done += 1
            else:
                failed += 1
                print(f"  ⚠ {style} / {name} : {err}")
    geoserver.delete_workspace(WS)
    print(f"✅ {done} légende(s) rendues, {failed} échec(s)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args()
    sys.argv = [sys.argv[0]]
    with tempfile.TemporaryDirectory() as tmp:  # légendes par règle : intermédiaires, jetées après l'export
        export_site_legends.LEGEND = export_site_legends.pub.LEGEND_ROOT = Path(tmp)
        render(Path(tmp))
        export_site_legends.main()


if __name__ == "__main__":
    main()
