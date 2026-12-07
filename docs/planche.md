# Planche de contrôle

Comment `./run.sh` construit la planche publiée sur GitHub Pages (`result/report/`). Elle ne sert qu’au contrôle : les styles livrés n’en dépendent pas ([chaine.md](chaine.md)).

## Vignettes du catalogue : `bin/cnig_plates.py`

Rastérise les catalogues PDF, repère chaque fiche par son texte et découpe la vignette « rendu attendu ». Sorties : `result/report/cnig/*.png` et `result/report/cnig/plates.json` (code → vignette).

## Rendus et planche : `bin/compare.py`

1. Grille de test `work/layer/compare.gpkg`, avec les géométries des vignettes du catalogue.
2. Publication sur le GeoServer local (workspace `gpu_cmp`, recréé à chaque passe) des SLD par code.
3. Rendus à ≈ 1:1 800 : GeoServer (GetMap), et QGIS pour les styles CNIG d’origine (`render_qgis.py` : symboles du style XML, QML non lus).

Les codes sans symbole propre dans le style XML portent une pastille à côté du code : `déduit` (symbole du code principal) ou `aucun` (pas de style) ; les variantes « transparent » (`_000`) sont listées dans la fiche de leur type et sous-type, avec la pastille `transp.`. Le filtre regroupe conversion incomplète et écart au rendu QGIS sous « problème de rendu ».
4. Écart au rendu QGIS par code (`work/symbols/scores.json`), signalé au-delà de 6, seulement si c’est la seule erreur « ⚠ » du code (sinon, il découle le plus souvent de l’erreur déjà signalée). Le contour du polygone de test est comparé tel quel, l’intérieur après recalage de la trame : QGIS cale ses motifs sur l’objet, GeoServer sur l’image, et ce déphasage, invisible sur une carte, ne compte pas comme un écart.
5. Planche `result/report/compare.html` : une ligne par fiche, filtre par type de problème (types et motifs reconnus : `PROBLEM_TYPES` dans `compare.py`), impression A4 paysage depuis le navigateur ; le filtre s’applique aussi à l’impression et se partage par l’adresse (`compare.html?type=absent`).

## Diagnostics

Écrits par `convert_symbols.py` dans `work/symbols/issues.json`, affichés dans la colonne « problème » : « ⚠ » défaut ou partie non reproductible, « ℹ » information. Un même problème relevé sur plusieurs géométries d’une fiche n’est affiché qu’une fois, préfixé des géométries (« surf., pct. ») et avec les codes réunis (`PSC-S/P_40-50_001_txt`). L’icône de fichier à côté du message affiche, au survol, les fichiers attendus ou en cause (chemins du dépôt CNIG, sauf `data/…` produits par sg5-to-gpu) : style XML où le symbole du code est attendu, `.lyrx`, catalogue PDF et fiche attendue, `__Ressources/` pour une police… Format de `issues.json` : `{"domaine:code": [{"text": message, "files": [[chemin, rôle], …]}]}`.

| Thème | Messages |
|-------|----------|
| Code absent du style XML | rattaché au code principal (⚠) ; aucun style (⚠) |
| Conversion | couche, picto ou marque QGIS non traduits ; motif presque jointif (picto qui déborde du pas, aussi sous QGIS) ; pictogramme manquant |
| Étiquettes | format de texte invisible (opacité nulle, ⚠) : pas d’étiquette. Les autres formats donnent une étiquette à réglage par défaut, non signalée (voir `docs/chaine.md`) |
| Polices | marque de police hors trame, rendu dépendant des polices de GeoServer (ℹ) |
| Rendu | écart au rendu QGIS > 6 (⚠, ajouté par `compare.py`, seulement sans autre « ⚠ » pour le code) ; fiche sans vignette dans le catalogue (ℹ) |

## Colonnes de la planche

`result/report/compare.html`, une ligne par fiche (type, sous-type, variante) :

| Colonne | Contenu |
|---|---|
| symboles | codes CNIG de la fiche par géométrie, y compris les variantes « transparent » `_000` |
| libellé | libellé de la grille CNIG et classement |
| code | filtre des SLD classiques qui sélectionne le symbole (`typepsc = '01' AND stypepsc = '00'`, `suptype = 'ac1' AND typeass = …`) |
| validateur | configurations de `validator-config-gpu` (sous-module, `VALIDATOR_DIR`) où le code est admis ; « (type) » : seul le type est validé ; « ⚠ absent » : le code n'existe dans aucune configuration (`bin/validator.py`) |
| catalogue | vignette du catalogue PDF CNIG |
| xml | rendu QGIS du style XML CNIG |
| SLD | rendu GeoServer du SLD produit |
| problème | problèmes du symbole d'origine, écart au rendu QGIS, écarts avec le validateur |

Des lignes sont ajoutées pour les valeurs du validateur sans symbole dans le dépôt CNIG (« ⚠ dans le validateur GPU, absent du dépôt CNIG ») : types / sous-types, zones, secteurs, assiettes SUP. Une valeur du validateur sans symbole pour une géométrie seulement est signalée en remarque « ⚠ » de la fiche. Une ligne « ⚠ règle de production … perdue » est ajoutée, dans la section concernée, pour chaque règle des SLD de production dont des entités ne sont plus dessinées par les SLD classiques (`bin/check_prod.py`, `result/report/prod_coverage.json`). Les types obsolètes (validés par les seules anciennes versions du standard) ont en plus une vignette dans la colonne des SLD : rendu des SLD classiques (`result/slds/classiques`) sur une entité du type, sous-type `00`, pour les géométries qu'admettent ces versions ; une vignette vide (« ⚠ ») signale un type qu'aucune règle ne dessine.

