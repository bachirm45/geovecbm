# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Extension QGIS
 Géoréférencement et vectorisation de cartes images
===============================================================================
 Auteur  : BACHIR Mourtala (CNSEE)

 Point d'entrée de l'extension : QGIS appelle classFactory() au chargement
 et reçoit l'objet GeoVecBMPlugin (fichier plugin.py), qui ajoute le bouton
 et le menu de l'extension.

 Contenu du dossier :
   plugin.py             - bouton, menu, ouverture de la fenêtre ;
   fenetre_principale.py - fenêtre de travail (5 onglets) ;
   vue_image.py          - visionneuse de la carte et saisie à la souris ;
   moteur_gdal.py        - lecture, géoréférencement, vectorisation (GDAL) ;
   geovecbm_core.py     - calculs communs avec la boîte à outils ArcGIS.
===============================================================================
"""


def classFactory(iface):
    from .plugin import GeoVecBMPlugin
    return GeoVecBMPlugin(iface)
