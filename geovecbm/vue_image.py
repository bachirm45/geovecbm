# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Visionneuse de la carte (vue_image.py)
===============================================================================
 Auteur  : BACHIR Mourtala (CNSEE)

 RÔLE DE CE COMPOSANT
 --------------------
 Zone d'affichage de la carte à traiter, située à gauche de la fenêtre
 principale. Elle affiche l'image en pixels (non géoréférencée) et permet
 d'y saisir à la souris tous les éléments nécessaires :

   Mode « Naviguer »             : déplacer la carte (glisser) ;
   Mode « Point de calage »      : cliquer sur un point dont on connaît les
                                   coordonnées (croisement du carroyage,
                                   borne, coin de cadre...) ;
   Mode « Graduation »           : cliquer successivement sur les deux
                                   graduations d'un même méridien (haut et
                                   bas du cadre) ou d'un même parallèle
                                   (gauche et droite) ;
   Mode « Prélever une couleur » : cliquer dans une case de la légende ou
                                   sur la carte pour créer une classe ;
   Main (déplacer)               : glisser = déplacer la carte. Dans tous
                                   les modes : bouton du milieu ou barre
                                   d'espace + glisser = main ; molette, + et -
                                   = zoom avant / arrière.
   Mode « Masque »               : tracer un rectangle (glisser) sur une zone
                                   à exclure : légende, titre, cartouche,
                                   échelle, flèche du nord, logos.
   Mode « Zone d'entraînement »  : dessiner un polygone à l'intérieur d'une
                                   unité (clic = sommet ; double-clic ou clic
                                   droit = fermer ; Échap = annuler).

 La molette zoome autour du curseur. La position (colonne, ligne) et la
 couleur RVB sous le curseur sont envoyées à la barre d'état de la fenêtre.
 Les points de calage (croix rouges), les graduations (traits bleus) et les
 masques (rectangles gris) sont dessinés par-dessus la carte.
===============================================================================
"""
from __future__ import division, unicode_literals

import numpy as np
from qgis.PyQt.QtCore import QPointF, QRectF, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QImage, QPen, QPixmap, QPolygonF
from qgis.PyQt.QtWidgets import (QGraphicsScene, QGraphicsView,
                                 QGraphicsPixmapItem)

from .compat import (ANCRE_SOURIS, BOUTON_GAUCHE, CROIX, FORMAT_RGB888,
                     GARDER_PROPORTIONS, GLISSER_MAIN, HACHURES, IGNORER_ZOOM,
                     LISSAGE, MAIN_OUVERTE, SANS_GLISSER, TIRETS, TOUCHE_ECHAP,
                     TOUCHE_ENTREE, TOUCHE_RETOUR, TRANSFO_RAPIDE, position_souris,
                     ANCRE_CENTRE, BOUTON_MILIEU, MAIN_FERMEE, TOUCHE_ESPACE, TOUCHE_MOINS,
                     TOUCHE_PLUS)

MODE_NAVIGUER = "naviguer"
MODE_CALAGE = "calage"
MODE_GRADUATION = "graduation"
MODE_COULEUR = "couleur"
MODE_MASQUE = "masque"
MODE_ZONE = "zone"


def tableau_vers_qimage(rgb):
    """Convertit un tableau numpy (lignes, colonnes, 3) en QImage."""
    rgb = np.ascontiguousarray(rgb[:, :, :3], dtype=np.uint8)
    h, w = rgb.shape[:2]
    img = QImage(rgb.data, w, h, 3 * w, FORMAT_RGB888)
    return img.copy()  # copie : l'image ne dépend plus du tableau numpy


class VueImage(QGraphicsView):
    """Visionneuse interactive (voir l'en-tête du module)."""

    # signaux envoyés à la fenêtre principale
    clicCalage = pyqtSignal(float, float)            # col, lig
    graduationSaisie = pyqtSignal(float, float, float, float)
    clicCouleur = pyqtSignal(float, float)
    masqueTrace = pyqtSignal(float, float, float, float)
    zoneTracee = pyqtSignal(list)                    # [(col, lig), ...]
    zoomChange = pyqtSignal(float)                   # facteur d'agrandissement
    positionCurseur = pyqtSignal(float, float)

    def __init__(self, parent=None):
        super(VueImage, self).__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(LISSAGE, True)
        self.setTransformationAnchor(ANCRE_SOURIS)
        self.setMouseTracking(True)
        self.setBackgroundBrush(QBrush(QColor(90, 90, 90)))
        self.item_image = None
        self.mode = MODE_NAVIGUER
        self.premier_point = None     # 1er clic d'une graduation
        self.depart_masque = None
        self.rect_temp = None
        self.points = []              # [(col, lig)]
        self.graduations = []         # [((c1, l1), (c2, l2), type)]
        self.masques = []             # [(c0, l0, c1, l1)] tracés à la main
        self.masques_auto = []        # zones exclues détectées automatiquement
        self.zones = []               # [(anneau, QColor, texte)]
        self.sommets = []             # zone en cours de tracé
        self.trace_temp = []
        self._dessins = []
        self._pan = None              # déplacement en cours (bouton du milieu / espace)
        self._espace = False
        self.definir_mode(MODE_NAVIGUER)

    # ------------------------------------------------------------------ image
    def afficher(self, rgb):
        """Affiche une nouvelle image (tableau RVB) et ajuste le zoom."""
        self.scene().clear()
        self._dessins = []
        self.item_image = QGraphicsPixmapItem(QPixmap.fromImage(tableau_vers_qimage(rgb)))
        self.item_image.setTransformationMode(TRANSFO_RAPIDE)
        self.scene().addItem(self.item_image)
        self.setSceneRect(QRectF(0, 0, rgb.shape[1], rgb.shape[0]))
        self.resetTransform()
        self.fitInView(self.sceneRect(), GARDER_PROPORTIONS)
        self.redessiner()

    def remplacer_image(self, rgb):
        """Remplace l'image affichée sans changer le zoom (aperçu)."""
        if self.item_image is not None:
            self.item_image.setPixmap(QPixmap.fromImage(tableau_vers_qimage(rgb)))

    def ajuster(self):
        """Vue entière : toute la carte dans la fenêtre."""
        self.fitInView(self.sceneRect(), GARDER_PROPORTIONS)
        self.zoomChange.emit(self.facteur())

    # ------------------------------------------------------------------ zoom
    def facteur(self):
        """Agrandissement actuel (1 = un pixel de la carte par pixel d'écran)."""
        return self.transform().m11()

    def zoomer(self, f, centre_vue=True):
        """Zoom avant (f > 1) ou arrière (f < 1), entre 1/50 et 64 fois."""
        nouveau = self.facteur() * f
        if nouveau > 64 or nouveau < 0.02:
            return
        if centre_vue:
            ancre = self.transformationAnchor()
            self.setTransformationAnchor(ANCRE_CENTRE)
            self.scale(f, f)
            self.setTransformationAnchor(ancre)
        else:
            self.scale(f, f)
        self.zoomChange.emit(self.facteur())

    def zoom_avant(self):
        self.zoomer(1.5)

    def zoom_arriere(self):
        self.zoomer(1 / 1.5)

    def zoom_reel(self):
        """Taille réelle : 1 pixel de la carte = 1 pixel d'écran."""
        self.zoomer(1.0 / max(self.facteur(), 1e-9))

    # ------------------------------------------------------------------ modes
    def definir_mode(self, mode):
        self.mode = mode
        self.premier_point = None
        self._annuler_zone()
        self.setDragMode(SANS_GLISSER)        # la main est gérée par _debut_pan
        self.viewport().setCursor(MAIN_OUVERTE if mode == MODE_NAVIGUER
                                  else CROIX)

    # ------------------------------------------------------------ événements
    def wheelEvent(self, ev):
        """Molette : zoom centré sur le curseur."""
        f = 1.25 if ev.angleDelta().y() > 0 else 0.8
        self.zoomer(f, centre_vue=False)

    # -------------------------------------------------- déplacement à la main
    def _debut_pan(self, ev):
        self._pan = position_souris(ev)
        self.viewport().setCursor(MAIN_FERMEE)

    def _deplacer_pan(self, ev):
        p = position_souris(ev)
        dx = p.x() - self._pan.x()
        dy = p.y() - self._pan.y()
        self._pan = p
        self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - dx))
        self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - dy))

    def _fin_pan(self):
        self._pan = None
        self.viewport().setCursor(MAIN_OUVERTE if (self.mode == MODE_NAVIGUER or self._espace)
                                  else CROIX)

    def keyReleaseEvent(self, ev):
        if ev.key() == TOUCHE_ESPACE and not ev.isAutoRepeat():
            self._espace = False
            self._fin_pan()
            return
        super(VueImage, self).keyReleaseEvent(ev)

    def _pos(self, ev):
        p = self.mapToScene(position_souris(ev))
        return p.x(), p.y()

    def mouseMoveEvent(self, ev):
        if self._pan is not None:
            self._deplacer_pan(ev)
            return
        c, l = self._pos(ev)
        self.positionCurseur.emit(c, l)
        if self.mode == MODE_ZONE and self.sommets:
            self._dessiner_trace((c, l))
        if self.mode == MODE_MASQUE and self.depart_masque is not None:
            c0, l0 = self.depart_masque
            if self.rect_temp is not None:
                self.scene().removeItem(self.rect_temp)
            self.rect_temp = self.scene().addRect(
                QRectF(QPointF(c0, l0), QPointF(c, l)).normalized(),
                QPen(QColor(255, 0, 0), 0), QBrush(QColor(120, 120, 120, 90)))
        super(VueImage, self).mouseMoveEvent(ev)

    def mousePressEvent(self, ev):
        # bouton du milieu (ou barre d'espace + clic) : la main, dans tous les modes
        if ev.button() == BOUTON_MILIEU or (self._espace and ev.button() == BOUTON_GAUCHE):
            self._debut_pan(ev)
            return
        if self.mode == MODE_NAVIGUER and ev.button() == BOUTON_GAUCHE:
            self._debut_pan(ev)
            return
        if self.mode == MODE_ZONE:
            if ev.button() == BOUTON_GAUCHE:
                self.sommets.append(self._pos(ev))
                self._dessiner_trace()
            elif self.sommets:                 # clic droit : fermer
                self._fermer_zone()
            return
        if ev.button() != BOUTON_GAUCHE or self.mode == MODE_NAVIGUER:
            return super(VueImage, self).mousePressEvent(ev)
        c, l = self._pos(ev)
        if self.mode == MODE_CALAGE:
            self.clicCalage.emit(c, l)
        elif self.mode == MODE_COULEUR:
            self.clicCouleur.emit(c, l)
        elif self.mode == MODE_GRADUATION:
            if self.premier_point is None:
                self.premier_point = (c, l)
                self._croix(c, l, QColor(0, 120, 255),
                            max(10.0, self.sceneRect().width() / 150.0))
            else:
                c1, l1 = self.premier_point
                self.premier_point = None
                self.graduationSaisie.emit(c1, l1, c, l)
        elif self.mode == MODE_MASQUE:
            self.depart_masque = (c, l)

    def mouseDoubleClickEvent(self, ev):
        if self.mode == MODE_ZONE and self.sommets:
            self._fermer_zone()
            return
        super(VueImage, self).mouseDoubleClickEvent(ev)

    def keyPressEvent(self, ev):
        if ev.key() == TOUCHE_ESPACE and not ev.isAutoRepeat():
            self._espace = True
            self.viewport().setCursor(MAIN_OUVERTE)
            return
        if ev.key() in (TOUCHE_PLUS,):
            self.zoom_avant()
            return
        if ev.key() in (TOUCHE_MOINS,):
            self.zoom_arriere()
            return
        if self.mode == MODE_ZONE and ev.key() == TOUCHE_ECHAP:
            self._annuler_zone()
            return
        if self.mode == MODE_ZONE and ev.key() in (TOUCHE_ENTREE, TOUCHE_RETOUR) and self.sommets:
            self._fermer_zone()
            return
        super(VueImage, self).keyPressEvent(ev)

    # ------------------------------------------------- tracé d'une zone
    def _effacer_trace(self):
        for it in self.trace_temp:
            try:
                self.scene().removeItem(it)
            except RuntimeError:
                pass
        self.trace_temp = []

    def _dessiner_trace(self, curseur=None):
        self._effacer_trace()
        pts = list(self.sommets) + ([curseur] if curseur else [])
        pen = QPen(QColor(255, 0, 255), 0)
        pen.setCosmetic(True)
        pen.setWidth(2)
        for (a, b), (c, d) in zip(pts[:-1], pts[1:]):
            self.trace_temp.append(self.scene().addLine(a, b, c, d, pen))
        t = max(4.0, self.sceneRect().width() / 400.0)
        for (a, b) in self.sommets:
            self.trace_temp.append(self.scene().addEllipse(a - t, b - t, 2 * t, 2 * t, pen,
                                                           QBrush(QColor(255, 0, 255))))

    def _fermer_zone(self):
        pts = [p for i, p in enumerate(self.sommets) if i == 0 or p != self.sommets[i - 1]]
        self._annuler_zone()
        if len(pts) >= 3:
            self.zoneTracee.emit(pts)

    def _annuler_zone(self):
        self.sommets = []
        if hasattr(self, "trace_temp"):
            self._effacer_trace()

    def mouseReleaseEvent(self, ev):
        if self._pan is not None:
            self._fin_pan()
            return
        if self.mode == MODE_MASQUE and self.depart_masque is not None:
            c0, l0 = self.depart_masque
            c1, l1 = self._pos(ev)
            self.depart_masque = None
            if self.rect_temp is not None:
                self.scene().removeItem(self.rect_temp)
                self.rect_temp = None
            if abs(c1 - c0) > 2 and abs(l1 - l0) > 2:
                self.masqueTrace.emit(min(c0, c1), min(l0, l1), max(c0, c1), max(l0, l1))
            return
        super(VueImage, self).mouseReleaseEvent(ev)

    # ------------------------------------------------------------- dessin
    def _croix(self, c, l, couleur, taille=10, texte=None):
        pen = QPen(couleur, 0)
        pen.setCosmetic(True)
        a = self.scene().addLine(c - taille, l, c + taille, l, pen)
        b = self.scene().addLine(c, l - taille, c, l + taille, pen)
        self._dessins += [a, b]
        if texte:
            t = self.scene().addSimpleText(texte)
            t.setBrush(QBrush(couleur))
            t.setPos(c + taille * 0.6, l + taille * 0.3)
            t.setFlag(IGNORER_ZOOM, True)
            self._dessins.append(t)

    def redessiner(self):
        """Redessine points de calage, graduations et masques."""
        for it in self._dessins:
            try:
                self.scene().removeItem(it)
            except RuntimeError:
                pass
        self._dessins = []
        if self.item_image is None:
            return
        for (c0, l0, c1, l1) in self.masques_auto:
            pen = QPen(QColor(120, 120, 120), 0)
            pen.setCosmetic(True)
            pen.setStyle(TIRETS)
            r = self.scene().addRect(QRectF(c0, l0, c1 - c0, l1 - l0), pen,
                                     QBrush(QColor(90, 90, 90, 60)))
            self._dessins.append(r)
        for anneau, couleur, texte in self.zones:
            pen = QPen(QColor(255, 0, 255), 0)
            pen.setCosmetic(True)
            pen.setWidth(2)
            f = QColor(couleur)
            f.setAlpha(110)
            poly = QPolygonF([QPointF(a, b) for a, b in anneau])
            it = self.scene().addPolygon(poly, pen, QBrush(f))
            self._dessins.append(it)
            if texte:
                t = self.scene().addSimpleText(texte)
                t.setBrush(QBrush(QColor(160, 0, 160)))
                t.setPos(anneau[0][0], anneau[0][1])
                t.setFlag(IGNORER_ZOOM, True)
                self._dessins.append(t)
        for (c0, l0, c1, l1) in self.masques:
            pen = QPen(QColor(200, 0, 0), 0)
            pen.setCosmetic(True)
            r = self.scene().addRect(QRectF(c0, l0, c1 - c0, l1 - l0), pen,
                                     QBrush(QColor(60, 60, 60, 110), HACHURES))
            self._dessins.append(r)
        for ((c1, l1), (c2, l2), typ) in self.graduations:
            pen = QPen(QColor(0, 120, 255) if typ == "Méridien" else QColor(0, 170, 90), 0)
            pen.setCosmetic(True)
            pen.setStyle(TIRETS)
            self._dessins.append(self.scene().addLine(c1, l1, c2, l2, pen))
        t = max(10.0, self.sceneRect().width() / 150.0)
        for i, (c, l) in enumerate(self.points):
            self._croix(c, l, QColor(230, 0, 0), t, "P%d" % (i + 1))
