"""Configuration commune des scripts bin/ : chemins, GeoServer de test, sources CNIG et GPU.

Les réglages peuvent être surchargés par une variable d'environnement ou par le fichier .env
(voir .env.example) ; une variable déjà exportée prime sur .env.
"""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _load_env(path):
    """Charge les variables de `path` (KEY=valeur) sans écraser celles déjà définies."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env(ROOT / ".env")

# --- Sorties ---
SOURCE_DIR = ROOT / "source"  # entrées versionnées propres au projet (le dépôt CNIG est le sous-module cnig/)
RESULT_DIR = ROOT / "result"  # livrables : SLD, légendes, planche (ignoré par git, sauf report/ et index CNIG archivés)
WORK_DIR = ROOT / "work"  # fichiers de travail, hors livrable, non versionnés
CNIG_INDEX = WORK_DIR / "cnig_index.json"  # 1. index des codes CNIG
CNIG_ARCHIVES = RESULT_DIR  # index CNIG archivés par version (cnig_index.<sha>.json), versionnés
SVG_DIR = WORK_DIR / "svg"  # 3. pictogrammes et tuiles (à déployer avec les SLD : élagués par build_slds.py)
FONTS_DIR = SOURCE_DIR / "fonts"  # polices des symboles et des étiquettes (entrée, à installer avec les SLD)
SYMBOLS_DIR = WORK_DIR / "symbols"  # 3. diagnostics, 5. écarts au rendu QGIS
SCRIPT_DIR = SYMBOLS_DIR / "script"  # 3. un SLD par code
PROD_SLDS_DIR = Path(os.getenv("PROD_SLDS_DIR", str(ROOT.parent / "gpu-entrepot/STYLES/SLDS")))  # SLD de production
# Révision git du dépôt de PROD_SLDS_DIR lue par bin/check_prod.py : l'arbre de travail peut déjà contenir les SLD
# générés (le contrôle comparerait alors du généré à du généré) ; vide = lire l'arbre de travail
PROD_SLDS_REF = os.getenv("PROD_SLDS_REF", "origin/main")
SLDS_DIR = RESULT_DIR / "slds"  # 4. SLD par couche GPU (livrable)
GPKG = WORK_DIR / "layer/compare.gpkg"  # 5. grille de test
REPORT_DIR = RESULT_DIR / "report"  # 2. vignettes, 5. planche : versionnée, publiée sur GitHub Pages

# --- GeoServer local de la planche ---
GEOSERVER_URL = os.getenv("GEOSERVER_URL", "http://localhost:8080/geoserver")
GEOSERVER_USER = os.getenv("GEOSERVER_USER", "admin")
GEOSERVER_PASSWORD = os.getenv("GEOSERVER_PASSWORD", "geoserver")
GEOSERVER_STYLES_IMG = os.getenv("GEOSERVER_STYLES_IMG", "/usr/share/geoserver/data_dir/styles/img")
GEOSERVER_FONTS = os.getenv("GEOSERVER_FONTS", str(Path(GEOSERVER_STYLES_IMG).parent / "fonts"))
GEOSERVER_CMP_WORKSPACE = os.getenv("GEOSERVER_CMP_WORKSPACE", "gpu_cmp")  # supprimé puis recréé à chaque passe
GEOSERVER_CMP_IMG = os.getenv("GEOSERVER_CMP_IMG", str(Path(GEOSERVER_STYLES_IMG).parent / "gpu_cmp_img"))

# Attribut géométrique des couches GPU (fonctions startPoint / startAngle des SLD)
GEOMETRY_NAME = os.getenv("GEOMETRY_NAME", "the_geom")

# Préfixe des images dans les SLD livrés (data/slds) : dossier distinct des images de production,
# car 24 pictos de production portent le nom d'un SVG CNIG au dessin différent
SLD_IMG_URL = os.getenv("SLD_IMG_URL", "https://data.geopf.fr/annexes/gpu/geoserver/images/cnig/")

# --- Sources propres au GPU (versionnées, copiées de la production, à maintenir ici) ---
#   source/gpu/sld/<couche>.sld   SLD de production des couches DU : règles conservées pour les types absents du CNIG,
#                             et couches hors CNIG reprises telles quelles (document, municipality, scot, mec)
#   source/gpu/CouchesWMS.json    arborescence des couches SUP : catégories → suptypes
#   source/gpu/sup.json           par suptype : tables, échelles, règles d'assiette (attribut, valeur → code CNIG)
#   source/gpu/sld/sup/<suptype>/<table>.xml   règles SUP hors CNIG (4 fichiers)
#   source/fonts/             polices des symboles et des étiquettes (aussi à installer côté GeoServer)
GPU_SOURCE = SOURCE_DIR / "gpu"
SUP_FILE = GPU_SOURCE / "sup.json"

# --- Dépôt CNIG DDU-SG5-SYMBOLISATION : sous-module git cnig/ (version : ./bump.sh) ---
CNIG_DIR = Path(os.getenv("CNIG_DIR", str(ROOT / "cnig")))
CNIG_GRILLES = CNIG_DIR / "__outils-agp-python-gdb__"
VALIDATOR_DIR = (
    Path(os.getenv("VALIDATOR_DIR", str(ROOT / "validator-config-gpu"))) / "config"
)  # IGNF/validator-config-gpu

# Interpréteur ayant accès à PyQGIS (le .venv n'en hérite pas) : rendu de référence bin/render_qgis.py
QGIS_PYTHON = os.getenv("QGIS_PYTHON", "/usr/bin/python3")


def cnig_sha():
    """SHA du dépôt CNIG extrait dans CNIG_DIR, ou None hors git."""
    result = subprocess.run(["git", "-C", str(CNIG_DIR), "rev-parse", "HEAD"], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def read_json(path, default=None):
    """Contenu JSON de `path` ; `default` si le fichier est absent (sans `default`, le fichier est obligatoire)."""
    path = Path(path)
    if default is not None and not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
