# GeoVecBM

**Auteur : BACHIR Mourtala (CNSEE)** — mourtalabachirrr@gmail.com — Licence GPL v2 ou ultérieure

GeoVecBM transforme une carte image (PNG, JPG, TIFF, BMP, GIF, JP2, WEBP, PDF...) en données SIG.

1. **Géoréférencement** : automatique, à partir du cadre gradué de la carte (étiquettes lues), ou par 5 points d'appui (degrés, DMS ou UTM).
2. **Vectorisation** : polygones par zones d'entraînement numérisées par unité (limites recalées au pixel, sans trou ni chevauchement), points et lignes extraits automatiquement. Les résultats s'affichent dans QGIS.

## Contenu
- `geovecbm/` : extension QGIS (QGIS 3.16 à QGIS 4).
- `arcgis/` : boîte à outils Python ArcGIS équivalente (`GeoVecBM.pyt`, ArcGIS Pro et ArcMap 10.x).

## Installation
- **QGIS** : Extensions > Installer/Gérer les extensions > rechercher « GeoVecBM » (une fois publiée), ou « Installer depuis un ZIP ».
- **ArcGIS** : ajouter `arcgis/GeoVecBM.pyt` dans le Catalogue (garder tous les fichiers du dossier ensemble).

## Signaler un problème
Onglet **Issues** de ce dépôt : décrivez l'erreur, joignez si possible la carte et le message affiché.

---

*GeoVecBM georeferences scanned maps (automatically from the graduated frame, or with 5 control points) and vectorizes them into shapefiles (training-area polygons, automatic points and lines). Interface in French.*
