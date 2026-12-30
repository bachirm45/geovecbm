# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Modèles de caractères dessinés avec Qt (ocr_qt.py)
===============================================================================
 Auteur  : BACHIR Mourtala (CNSEE)

 RÔLE
 ----
 Le lecteur d'étiquettes intégré (geovecbm_auto.lire_texte) compare chaque
 caractère d'une graduation à des modèles. Ce module dessine ces modèles
 avec les polices installées sur le poste (Arial, Calibri, Tahoma, Verdana,
 Times New Roman, Segoe UI...), en normal et en gras, grâce à Qt : aucune
 bibliothèque supplémentaire n'est nécessaire dans QGIS.
 Si Tesseract OCR est installé, il est utilisé en premier.
===============================================================================
"""
import numpy as np
from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter

from . import geovecbm_auto as auto
from .compat import FORMAT_GRIS8, octets_qimage

FAMILLES = ["Arial", "Calibri", "Tahoma", "Verdana", "Times New Roman", "Segoe UI",
            "Arial Narrow", "Liberation Sans", "DejaVu Sans", "Helvetica"]


def _familles():
    try:
        dispo = QFontDatabase.families()            # Qt6
    except TypeError:
        dispo = QFontDatabase().families()          # Qt5
    dispo = set(dispo)
    out = [f for f in FAMILLES if f in dispo]
    return out or [QFont().defaultFamily()]


def modeles_qt():
    mod = {}
    for fam in _familles():
        for gras in (False, True):
            police = QFont(fam)
            police.setPixelSize(64)
            police.setBold(gras)
            for ch in auto.CARACTERES:
                img = QImage(120, 110, FORMAT_GRIS8)
                img.fill(0)
                p = QPainter(img)
                p.setFont(police)
                p.setPen(QColor(255, 255, 255))
                p.drawText(15, 85, ch)
                p.end()
                a = octets_qimage(img)[:, :120] > 127
                auto._ajouter_modele(mod, ch, a)
    return mod
