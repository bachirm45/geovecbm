# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Fenêtre principale de l'extension QGIS
 (fenetre_principale.py)
===============================================================================
 Auteur  : BACHIR Mourtala (CNSEE)

 RÔLE DE LA FENÊTRE
 ------------------
 Deux tâches, avec le moins de saisie possible :

   TÂCHE 1 - GÉORÉFÉRENCEMENT (onglet « 1. Géoréférencement »)
     Bouton « Géoréférencer automatiquement » :
       - carte déjà calée (GeoTIFF, fichier .tfw/.pgw/.jgw) : calage repris ;
       - sinon, le cadre et ses graduations sont trouvés, les étiquettes
         (2°13'30"E, 13°21'N, 416000...) sont lues et les points de calage
         sont créés aux croisements du carroyage.
     Sinon : 5 points d'appui. Mode « Point d'appui », clic sur un point
     connu de la carte, saisie de ses coordonnées (degrés décimaux, DMS ou
     mètres UTM). Le type de coordonnées est reconnu automatiquement.

   TÂCHE 2 - VECTORISATION (onglet « 2. Vectorisation »)
     Polygones : « Nouvelle unité » (nom de l'unité, ex. Sol sableux), puis
     « Numériser une zone d'entraînement » et dessiner sur la carte une ou
     plusieurs zones à l'intérieur de cette unité. Seules les unités ainsi
     indiquées sont vectorisées. Sans aucune unité, les polygones sont
     produits automatiquement d'après les couleurs.
     Points et lignes : extraits automatiquement (cases à cocher).
     La légende, le cadre et les textes sont exclus automatiquement.

 La carte s'affiche à gauche (molette = zoom, glisser = déplacer en mode
 « Naviguer »). Un bandeau jaune rappelle en permanence la tâche à faire.
===============================================================================
"""
from __future__ import division, unicode_literals

import os
import traceback

from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QRadioButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
    QScrollArea, QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget)
from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.gui import QgsProjectionSelectionWidget

from . import geovecbm_auto as auto
from . import geovecbm_core as core
from . import erreurs
from . import moteur_gdal
from .compat import (SANS_CADRE, TEXTE_A_COTE, ATTENTE, BOUTON_MAX, BOUTON_MIN, EDITABLE, ETIRER, HORIZONTAL,
                     LIGNES, NON, OK_ANNULER, OUI, E, executer)
from .vue_image import (MODE_CALAGE, MODE_MASQUE, MODE_NAVIGUER, MODE_ZONE, VueImage)
import logging
_LOG = logging.getLogger("geovecbm")


def _executer_qprocess(cmd, delai_ms=20000):
    """Lance Tesseract (programme + arguments, sans interpréteur de commandes)
    avec QProcess et renvoie sa sortie (octets)."""
    from qgis.PyQt.QtCore import QProcess
    proc = QProcess()
    proc.setProcessChannelMode(E(QProcess, "ProcessChannelMode", "MergedChannels"))
    proc.start(cmd[0], list(cmd[1:]))
    if not proc.waitForFinished(delai_ms):
        proc.kill()
        raise RuntimeError("Tesseract ne répond pas")
    return bytes(proc.readAllStandardOutput())

AUTEUR = "BACHIR Mourtala (CNSEE)"
FILTRE_IMAGES = ("Cartes et images (" + " ".join(
    "*.%s *.%s" % (e, e.upper()) for e in moteur_gdal.EXTENSIONS_IMAGES) + ");;"
    "PNG (*.png);;JPEG (*.jpg *.jpeg *.jpe *.jfif);;TIFF (*.tif *.tiff);;BMP (*.bmp);;"
    "GIF (*.gif);;JPEG 2000 (*.jp2 *.j2k);;WEBP (*.webp);;PDF (*.pdf);;Tous les fichiers (*.*)")
TYPES_COORD = ["Automatique (degrés ou mètres reconnus)", "Géographiques - degrés (WGS 84)",
               "UTM WGS 84 - mètres", "Autre système"]
TYPES_SORTIE = ["UTM automatique (zone du site)", "Identique aux points d'appui",
                "Géographiques - degrés (WGS 84)", "Autre système"]
COULEURS_UNITES = [(230, 25, 75), (60, 180, 75), (255, 225, 25), (0, 130, 200),
                   (245, 130, 48), (145, 30, 180), (70, 240, 240), (240, 50, 230),
                   (210, 245, 60), (250, 190, 190), (0, 128, 128), (170, 110, 40)]

CONSIGNES = [
    "<b>Tâche 1 - Géoréférencement.</b> Cliquez sur « Géoréférencer automatiquement ». "
    "Si la carte n'a pas de cadre gradué lisible, choisissez le mode « Point d'appui » et "
    "cliquez sur 5 points connus de la carte (croisements du quadrillage, bornes, coins), "
    "puis tapez leurs coordonnées.",
    "<b>Tâche 2 - Vectorisation.</b> Pour chaque unité à vectoriser en polygones : "
    "« Nouvelle unité », puis « Numériser une zone d'entraînement » et dessinez une zone "
    "dans l'unité (clic = sommet, double-clic = fermer). Une zone par unité suffit, deux "
    "ou trois si l'unité est hétérogène. Cliquez ensuite sur « Vectoriser ».",
]
CONSIGNES_MODE = {
    MODE_NAVIGUER: "Main : glissez pour déplacer la carte ; molette ou loupes + / - pour "
                   "zoomer. Dans tous les modes : bouton du milieu ou barre d'espace + glisser.",
    MODE_CALAGE: "Mode Point d'appui : cliquez sur un point dont vous connaissez les "
                 "coordonnées, puis tapez-les (2.225, 2°13'30\"E ou 313500).",
    MODE_ZONE: "Mode Zone d'entraînement : cliquez les sommets à l'intérieur de l'unité "
               "choisie ; double-clic, clic droit ou Entrée pour fermer, Échap pour annuler.",
    MODE_MASQUE: "Mode Zone à exclure : glissez pour tracer un rectangle (titre, logo, "
                 "texte...) qui ne doit pas être vectorisé.",
}

AIDE_HTML = """
<h2>GeoVecBM - notice</h2>
<p>Auteur : <b>BACHIR Mourtala (CNSEE)</b>. Extension QGIS 3 et QGIS 4.</p>
<h3>1. Ouvrir la carte</h3>
<p>Bouton <b>Ouvrir une carte...</b> : PNG, JPEG, TIFF, IMG, BMP, GIF, JP2. La carte
s'affiche à gauche. <b>Main</b> : glisser = déplacer la carte. Dans tous les modes, le
bouton du milieu de la souris ou la barre d'espace + glisser déplace aussi la carte.
<b>Loupes</b> + et - (ou molette, touches + et -) : zoom avant et arrière ;
<b>1:1</b> : taille réelle ; <b>Vue entière</b> : toute la carte.</p>
<h3>2. Tâche 1 : géoréférencement</h3>
<p><b>Géoréférencer automatiquement</b> :</p>
<ul><li>si l'image est déjà calée (GeoTIFF, fichier monde .tfw/.pgw/.jgw), le calage est
repris tel quel ;</li>
<li>sinon le cadre de la carte et ses graduations sont repérés, les étiquettes sont lues
(degrés-minutes-secondes, degrés décimaux ou mètres) et les points de calage sont placés
aux croisements des méridiens et des parallèles. Une étiquette mal lue est corrigée par
la régularité du carroyage. Le journal indique ce qui a été lu.</li></ul>
<p><b>Points d'appui</b> (si la carte n'a pas de cadre gradué) : mode <i>Point d'appui</i>,
cliquez sur un point connu, tapez ses coordonnées. 5 points bien répartis (4 coins et le
centre) sont conseillés ; 3 suffisent. Avec 6 points ou plus, une transformation
polynomiale d'ordre 2 corrige les déformations du scan. Le résidu de chaque point et le RMS
s'affichent : un résidu très supérieur aux autres signale une erreur de saisie.</p>
<p>Le type de coordonnées est reconnu automatiquement : degrés = WGS 84, mètres = UTM WGS 84
de la zone indiquée (Niger : 31 ouest, 32 centre, 33 est). Pour un autre système (Lambert,
Clarke 1880...), choisissez « Autre système ».</p>
<h3>3. Tâche 2 : vectorisation</h3>
<p><b>Polygones par zones d'entraînement</b> : <i>Nouvelle unité</i> (nom), puis
<i>Numériser une zone d'entraînement</i> et dessinez une zone dans l'unité. Recommencez
pour chaque unité à vectoriser. Le programme apprend la « signature » de chaque unité
(proportion de chaque couleur autour d'un pixel), ce qui reconnaît les aplats comme les
hachures et les pointillés, puis classe toute la carte. Les textes et symboles posés sur
une unité ne la coupent pas. Seules les unités indiquées sont vectorisées.
<i>Aperçu</i> montre le résultat avant d'écrire les fichiers.</p>
<p>Sans aucune unité, les polygones sont produits automatiquement d'après les couleurs.</p>
<p><b>Points et lignes</b> : extraits automatiquement (symboles ponctuels, traits fins).</p>
<p><b>Zones exclues</b> : l'extérieur du cadre, la légende (case encadrée) et les lignes de
texte sont exclus automatiquement. Le mode <i>Zone à exclure</i> permet d'en ajouter.</p>
<h3>Précision des limites</h3>
<p>Les limites des polygones sont recalées sur les pixels de la carte : chaque pixel
d'aplat revient à son unité, même dans les parties étroites (chenaux, bandes) ; un trait
de contour, un texte ou les pixels de transition sont partagés entre les unités voisines,
si bien que la limite passe au milieu du trait, comme une digitalisation soignée. Chaque
limite commune à deux unités est tracée une seule fois et utilisée par les deux
polygones : ni trou, ni chevauchement. Le tracé passe entre les pixels (sans marches
d'escalier) et reste à moins d'un demi-pixel + un lissage de 0,5 px de la limite de
la carte. Avec le même calage, les polygones se superposent exactement à la carte
géoréférencée écrite par l'extension.</p>
<h3>4. Résultats</h3>
<ul><li><b>Polygones.shp</b> : CLASSE (unité), COULEUR, SURF_HA, PERIM_M ;</li>
<li><b>Lignes.shp</b> : CLASSE (couleur), LONG_M ; <b>Points.shp</b> : CLASSE, NOM, X, Y ;</li>
<li><b>Bilan_unites.csv</b> : surface et pourcentage de chaque unité ;</li>
<li>la carte géoréférencée (GeoTIFF) et le projet (.json), réutilisable dans ArcGIS.</li></ul>
<h3>5. Fenêtre</h3>
<p>La fenêtre peut être réduite : le panneau de droite défile, les boutons du bas restent
visibles. Les modes <i>Zone d'entraînement</i> et <i>Zone à exclure</i> n'apparaissent que
dans l'onglet « 2. Vectorisation ».</p>
"""


def _icone(nom):
    """Icône du thème QGIS (main, loupes...)."""
    try:
        from qgis.core import QgsApplication
        return QgsApplication.getThemeIcon(nom)
    except Exception:
        return QIcon()


def _bouton(texte, fonction, aide=None):
    b = QPushButton(texte)
    b.clicked.connect(fonction)
    if aide:
        b.setToolTip(aide)
    return b


def _cellule(texte, editable=True):
    it = QTableWidgetItem("%s" % texte)
    if not editable:
        it.setFlags(it.flags() & ~EDITABLE)
    return it


class DialogueCoordonnees(QDialog):
    """Saisie des coordonnées d'un point d'appui (deux champs)."""

    def __init__(self, parent, titre, exemple_x, exemple_y):
        super(DialogueCoordonnees, self).__init__(parent)
        self.setWindowTitle(titre)
        f = QFormLayout(self)
        f.addRow(QLabel("Formats : 2.225 ; 2°13'30\"E ; 13 21 30 N ; 313500 ; 1 576 000"))
        self.x = QLineEdit()
        self.x.setPlaceholderText(exemple_x)
        self.y = QLineEdit()
        self.y.setPlaceholderText(exemple_y)
        f.addRow("X / Longitude / Est :", self.x)
        f.addRow("Y / Latitude / Nord :", self.y)
        bb = QDialogButtonBox(OK_ANNULER)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


class DialogueGraduations(QDialog):
    """Saisie assistée des valeurs des graduations : pour chaque graduation
    trouvée, l'image de son étiquette et la valeur lue (à corriger ou à
    compléter). Deux méridiens et deux parallèles suffisent."""

    def __init__(self, parent, info, etiquettes):
        super(DialogueGraduations, self).__init__(parent)
        self.setWindowTitle("Valeurs des graduations - GeoVecBM")
        self.resize(720, 620)
        v = QVBoxLayout(self)
        lab = QLabel("<b>Les valeurs des graduations n'ont pas toutes été lues.</b><br>"
                     "Pour chaque étiquette ci-dessous, vérifiez ou tapez la valeur lue sur la "
                     "carte (ex. 2°13'30\"E, 13°21'N, 2.225, 416000). <b>Deux méridiens et deux "
                     "parallèles suffisent</b> : les autres sont déduits de la régularité du "
                     "carroyage. Laissez vide une valeur que vous ne savez pas lire.")
        lab.setWordWrap(True)
        v.addWidget(lab)
        defile = QScrollArea()
        defile.setWidgetResizable(True)
        corps = QWidget()
        grille = QFormLayout(corps)
        self.champs = []
        lus = dict((c, dict((p, t) for p, x, t in lst if x is not None)) for c, lst in etiquettes.items())
        vign = info.get("vignettes", {})
        noms = {"haut": "Méridien (haut du cadre)", "bas": "Méridien (bas du cadre)",
                "gauche": "Parallèle (gauche du cadre)", "droite": "Parallèle (droite du cadre)"}
        # un côté par famille : celui qui a le plus de graduations
        cotes = []
        for a, b in (("haut", "bas"), ("gauche", "droite")):
            na = len(info["graduations"].get(a, []))
            nb = len(info["graduations"].get(b, []))
            cotes.append(a if na >= nb else b)
        for cote in cotes:
            grille.addRow(QLabel("<b>%ss</b>" % noms[cote].split(" (")[0]))
            for p, img in sorted(vign.get(cote, []), key=lambda e: e[0]):
                ligne = QHBoxLayout()
                im = QLabel()
                if img is not None and img.size:
                    im.setPixmap(_pixmap_etiquette(img))
                else:
                    im.setText("(pas d'image)")
                champ = QLineEdit(lus.get(cote, {}).get(p, ""))
                champ.setPlaceholderText("valeur lue sur la carte")
                ligne.addWidget(im, 2)
                ligne.addWidget(champ, 1)
                w = QWidget()
                w.setLayout(ligne)
                grille.addRow("%s, position %d :" % (noms[cote], p), w)
                self.champs.append((cote, p, champ))
        defile.setWidget(corps)
        v.addWidget(defile, 1)
        bb = QDialogButtonBox(OK_ANNULER)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def saisies(self):
        out = {}
        for cote, p, champ in self.champs:
            t = champ.text().strip()
            if not t:
                continue
            val = auto.valeur_etiquette(t)
            if val is None:
                try:
                    val = core.lire_coordonnee(t)
                except Exception:
                    val = None
            if val is not None:
                out.setdefault(cote, []).append((p, val))
        return out


def _pixmap_etiquette(b):
    """Image booléenne d'une étiquette -> vignette affichable."""
    import numpy as np
    from qgis.PyQt.QtGui import QImage, QPixmap
    from .compat import FORMAT_GRIS8
    a = np.where(np.pad(b, 4), 0, 255).astype(np.uint8)
    h, w = a.shape
    if h > 60:
        pas = int(np.ceil(h / 60.0))
        a = a[::pas, ::pas]
        h, w = a.shape
    a = np.ascontiguousarray(a)
    img = QImage(a.data, w, h, w, FORMAT_GRIS8).copy()
    return QPixmap.fromImage(img)


class FenetrePrincipale(QDialog):
    """Fenêtre de travail de l'extension (voir l'en-tête du module)."""

    def __init__(self, iface=None, parent=None):
        super(FenetrePrincipale, self).__init__(parent)
        self.iface = iface
        self.setWindowTitle("GeoVecBM v%s - %s" % (core.__version__, AUTEUR))
        self.setWindowFlags(self.windowFlags() | BOUTON_MAX | BOUTON_MIN)
        self.setMinimumSize(640, 420)
        self._taille_ecran()
        self.chemin_image = None        # image de travail (lue par GDAL)
        self.chemin_original = None     # fichier choisi par l'utilisateur
        self.chemin_projet = None       # dernier projet (.json) ouvert ou enregistré
        self.rgb = None
        self.transformation = None
        self.scr_calage = None          # système imposé par une carte déjà calée
        self.unites = []                # [nom]
        self.zones = []                 # [(n° unité, anneau)]
        self.masques_auto = []
        self.cadre = None
        self._modeles = None
        self._construire()

    # ================================================================ interface
    def _construire(self):
        racine = QVBoxLayout(self)
        self.bandeau = QLabel()
        self.bandeau.setWordWrap(True)
        self.bandeau.setStyleSheet("background:#fff6c8;border:1px solid #d9b300;padding:4px;"
                                   "font-size:11px;")
        racine.addWidget(self.bandeau)

        haut = QHBoxLayout()
        haut.addWidget(_bouton("Ouvrir une carte...", self.choisir_image,
                               "Choisir l'image de la carte à traiter"))
        self.champ_image = QLineEdit()
        self.champ_image.setReadOnly(True)
        self.champ_image.setPlaceholderText("Aucune carte ouverte")
        haut.addWidget(self.champ_image, 1)
        racine.addLayout(haut)

        sep = QSplitter(HORIZONTAL)
        gauche = QWidget()
        g = QVBoxLayout(gauche)
        g.setContentsMargins(0, 0, 0, 0)
        modes = QHBoxLayout()
        self.groupe_modes = QButtonGroup(self)
        self.groupe_modes.setExclusive(True)
        for i, (txt, mode, icone, aide) in enumerate([
                ("Main", MODE_NAVIGUER, "/mActionPan.svg",
                 "Déplacer la carte : cliquer-glisser (dans tous les modes : bouton du milieu "
                 "ou barre d'espace + glisser)"),
                ("Point d'appui", MODE_CALAGE, "/mActionAddGCPPoint.svg",
                 "Cliquer sur un point connu de la carte, puis taper ses coordonnées"),
                ("Zone d'entraînement", MODE_ZONE, "/mActionCapturePolygon.svg",
                 "Dessiner une zone dans l'unité choisie (double-clic pour fermer)"),
                ("Zone à exclure", MODE_MASQUE, "/mActionSelectRectangle.svg",
                 "Tracer un rectangle à ne pas vectoriser")]):
            b = QToolButton()
            b.setText(txt)
            b.setCheckable(True)
            b.setToolTip(aide)
            b.setIcon(_icone(icone))
            b.setToolButtonStyle(TEXTE_A_COTE)
            b.setProperty("mode", mode)
            self.groupe_modes.addButton(b, i)
            modes.addWidget(b)
            if i == 0:
                b.setChecked(True)
        self.groupe_modes.buttonClicked.connect(self._changer_mode)
        modes.addSpacing(12)
        for icone, aide, fct in [("/mActionZoomIn.svg", "Zoom avant (molette ou +)", lambda: self.vue.zoom_avant()),
                                 ("/mActionZoomOut.svg", "Zoom arrière (molette ou -)", lambda: self.vue.zoom_arriere()),
                                 ("/mActionZoomActual.svg", "Taille réelle (1 pixel = 1 pixel)", lambda: self.vue.zoom_reel()),
                                 ("/mActionZoomFullExtent.svg", "Vue entière", lambda: self.vue.ajuster())]:
            b = QToolButton()
            b.setIcon(_icone(icone))
            b.setToolTip(aide)
            b.setAutoRaise(True)
            b.clicked.connect(fct)
            modes.addWidget(b)
        self.label_zoom = QLabel("")
        modes.addWidget(self.label_zoom)
        modes.addStretch(1)
        self.case_apercu = QCheckBox("Aperçu de la classification")
        self.case_apercu.toggled.connect(self._basculer_apercu)
        modes.addWidget(self.case_apercu)
        g.addLayout(modes)
        self.vue = VueImage()
        self.vue.clicCalage.connect(self._clic_appui)
        self.vue.zoneTracee.connect(self._zone_tracee)
        self.vue.masqueTrace.connect(self._masque_trace)
        self.vue.positionCurseur.connect(self._afficher_position)
        self.vue.zoomChange.connect(lambda f: self.label_zoom.setText("Zoom %d %%" % round(100 * f)))
        g.addWidget(self.vue, 1)
        self.etat = QLabel("Ouvrez une carte.")
        g.addWidget(self.etat)
        sep.addWidget(gauche)

        self.onglets = QTabWidget()
        self.onglets.addTab(self._onglet_georef(), "1. Géoréférencement")
        self.onglets.addTab(self._onglet_vecto(), "2. Vectorisation")
        self.onglets.currentChanged.connect(self._onglet_change)
        # panneau de droite dans une zone défilante : la fenêtre peut être
        # réduite sans cacher les boutons du bas
        defile = QScrollArea()
        defile.setWidgetResizable(True)
        defile.setFrameShape(SANS_CADRE)
        defile.setWidget(self.onglets)
        defile.setMinimumWidth(260)
        sep.addWidget(defile)
        sep.setChildrenCollapsible(False)
        sep.setStretchFactor(0, 3)
        sep.setStretchFactor(1, 2)
        sep.setSizes([840, 560])
        racine.addWidget(sep, 1)

        bas = QHBoxLayout()
        bas.addWidget(_bouton("Aide", self.aide, "Notice d'utilisation complète"))
        bas.addWidget(_bouton("Ouvrir un projet...", self.ouvrir_projet))
        bas.addWidget(_bouton("Enregistrer le projet...", self.enregistrer_projet))
        b = _bouton("Supprimer le projet...", self.supprimer_projet,
                    "Ferme le travail en cours et, au choix, supprime le fichier projet (.json) "
                    "et les résultats (shapefiles, carte calée, bilan)")
        b.setIcon(_icone("/mActionDeleteSelected.svg"))
        bas.addWidget(b)
        bas.addWidget(_bouton("À propos", self.a_propos))
        bas.addStretch(1)
        bas.addWidget(_bouton("Fermer", self.close))
        racine.addLayout(bas)
        self._onglet_change(0)

    def _onglet_georef(self):
        w = QWidget()
        v = QVBoxLayout(w)
        b = _bouton("Géoréférencer automatiquement", self.georeferencer_auto,
                    "Calage repris de l'image, ou lu sur le cadre gradué de la carte")
        b.setStyleSheet("font-weight:bold;padding:8px;")
        v.addWidget(b)
        self.label_georef = QLabel("Aucun calage.")
        self.label_georef.setWordWrap(True)
        v.addWidget(self.label_georef)

        gb = QGroupBox("Points d'appui (5 conseillés : 4 coins et le centre)")
        gv = QVBoxLayout(gb)
        self.table_points = QTableWidget(0, 5)
        self.table_points.setHorizontalHeaderLabels(["Colonne", "Ligne", "X / Longitude",
                                                     "Y / Latitude", "Résidu"])
        self.table_points.horizontalHeader().setSectionResizeMode(ETIRER)
        self.table_points.setSelectionBehavior(LIGNES)
        self.table_points.itemChanged.connect(self._points_modifies)
        gv.addWidget(self.table_points)
        hb = QHBoxLayout()
        hb.addWidget(_bouton("Saisir des points", self._mode_appui,
                             "Active le mode « Point d'appui » : cliquez sur la carte"))
        hb.addWidget(_bouton("Supprimer", self._supprimer_points))
        hb.addWidget(_bouton("Tout effacer", self._effacer_points))
        hb.addWidget(_bouton("Importer...", self._importer_points))
        hb.addWidget(_bouton("Exporter...", self._exporter_points))
        gv.addLayout(hb)
        v.addWidget(gb, 1)

        gs = QGroupBox("Système des coordonnées des points")
        f = QFormLayout(gs)
        self.type_coord = QComboBox()
        self.type_coord.addItems(TYPES_COORD)
        self.type_coord.currentIndexChanged.connect(self._type_coord_change)
        f.addRow("Type :", self.type_coord)
        zh = QHBoxLayout()
        self.zone_utm = QSpinBox()
        self.zone_utm.setRange(1, 60)
        self.zone_utm.setValue(31)
        self.zone_utm.valueChanged.connect(self._type_coord_change)
        self.hemisphere = QComboBox()
        self.hemisphere.addItems(["Nord", "Sud"])
        self.hemisphere.currentIndexChanged.connect(self._type_coord_change)
        zh.addWidget(self.zone_utm)
        zh.addWidget(QLabel("Hémisphère"))
        zh.addWidget(self.hemisphere)
        zh.addStretch(1)
        f.addRow("Zone UTM (Niger 31, 32, 33) :", zh)
        self.scr_points = QgsProjectionSelectionWidget()
        self.scr_points.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self.scr_points.crsChanged.connect(lambda *a: self._calculer(silencieux=True))
        f.addRow("Autre système :", self.scr_points)
        self.case_ordre2 = QCheckBox("Polynomiale d'ordre 2 dès 6 points (corrige les scans déformés)")
        self.case_ordre2.setChecked(True)
        self.case_ordre2.toggled.connect(lambda *a: self._calculer(silencieux=True))
        f.addRow(self.case_ordre2)
        v.addWidget(gs)
        self._type_coord_change()

        hb = QHBoxLayout()
        hb.addWidget(_bouton("Afficher la carte calée dans QGIS",
                             self.afficher_carte_calee,
                             "Écrit la carte géoréférencée (GeoTIFF) dans le dossier de sortie "
                             "et l'affiche dans la fenêtre principale de QGIS"))
        v.addLayout(hb)
        return w

    def _onglet_vecto(self):
        w = QWidget()
        v = QVBoxLayout(w)
        gb = QGroupBox("Unités à vectoriser en polygones (zones d'entraînement)")
        gv = QVBoxLayout(gb)
        self.table_unites = QTableWidget(0, 3)
        self.table_unites.setHorizontalHeaderLabels(["Unité", "Couleur", "Zones"])
        self.table_unites.horizontalHeader().setSectionResizeMode(ETIRER)
        self.table_unites.setSelectionBehavior(LIGNES)
        self.table_unites.itemChanged.connect(self._unite_renommee)
        self.table_unites.cellDoubleClicked.connect(self._choisir_couleur)
        gv.addWidget(self.table_unites)
        hb = QHBoxLayout()
        hb.addWidget(_bouton("Nouvelle unité", self.nouvelle_unite, "Ajoute une unité (nom)"))
        b = _bouton("Numériser une zone d'entraînement", self.numeriser_zone,
                    "Dessinez sur la carte une zone à l'intérieur de l'unité sélectionnée")
        b.setStyleSheet("font-weight:bold;")
        hb.addWidget(b)
        gv.addLayout(hb)
        hb = QHBoxLayout()
        hb.addWidget(_bouton("Supprimer la dernière zone", self._supprimer_zone))
        hb.addWidget(_bouton("Supprimer l'unité", self._supprimer_unite))
        gv.addLayout(hb)
        v.addWidget(gb, 1)

        go = QGroupBox("Objets à produire")
        gl = QVBoxLayout(go)
        self.case_points = QCheckBox("Points : symboles ponctuels (sondages, profils, villages...)")
        self.case_points.setChecked(True)
        self.case_lignes = QCheckBox("Lignes : traits fins (pistes, cours d'eau, limites...)")
        self.case_lignes.setChecked(True)
        gl.addWidget(self.case_points)
        gl.addWidget(self.case_lignes)
        self.label_masques = QLabel("Zones exclues : détectées à l'ouverture de la carte.")
        self.label_masques.setWordWrap(True)
        gl.addWidget(self.label_masques)
        hb = QHBoxLayout()
        hb.addWidget(_bouton("Ajouter une zone à exclure",
                             lambda: self._activer_mode(MODE_MASQUE)))
        hb.addWidget(_bouton("Effacer les zones ajoutées", self._effacer_masques))
        gl.addLayout(hb)
        v.addWidget(go)

        gs = QGroupBox("Sortie")
        f = QFormLayout(gs)
        hb = QHBoxLayout()
        self.champ_sortie = QLineEdit()
        hb.addWidget(self.champ_sortie, 1)
        hb.addWidget(_bouton("...", self._choisir_sortie))
        f.addRow("Dossier :", hb)
        self.champ_prefixe = QLineEdit()
        self.champ_prefixe.setPlaceholderText("facultatif, ex. NDounga_")
        f.addRow("Préfixe :", self.champ_prefixe)
        self.type_sortie = QComboBox()
        self.type_sortie.addItems(TYPES_SORTIE)
        f.addRow("Système :", self.type_sortie)
        self.scr_sortie = QgsProjectionSelectionWidget()
        self.scr_sortie.setCrs(QgsCoordinateReferenceSystem("EPSG:32631"))
        f.addRow("Autre système :", self.scr_sortie)
        v.addWidget(gs)


        hb = QHBoxLayout()
        hb.addWidget(_bouton("Aperçu", self.apercu, "Classification affichée sur la carte"))
        b = _bouton("Vectoriser", self.vectoriser, "Écrit les fichiers de forme")
        b.setStyleSheet("font-weight:bold;padding:8px;")
        hb.addWidget(b)
        v.addLayout(hb)
        self.progres = QProgressBar()
        v.addWidget(self.progres)
        self.journal = QPlainTextEdit()
        self.journal.setReadOnly(True)
        self.journal.setMaximumBlockCount(5000)
        self.journal.setMinimumHeight(60)
        v.addWidget(self.journal, 1)
        return w

    def _spin(self, a, b, val, aide):
        s = QSpinBox()
        s.setRange(a, b)
        s.setValue(int(val))
        if aide:
            s.setToolTip(aide)
        return s

    def _taille_ecran(self):
        """Fenêtre à 85 % de l'écran au plus (petits écrans, portables)."""
        larg, haut = 1400, 880
        try:
            ecran = QApplication.primaryScreen().availableGeometry()
            larg = min(larg, int(ecran.width() * 0.85))
            haut = min(haut, int(ecran.height() * 0.85))
        except Exception:
            _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
        self.resize(larg, haut)

    # ==================================================================== modes
    def _onglet_change(self, i):
        """Les modes « Zone d'entraînement » et « Zone à exclure » ne sont
        disponibles que dans l'onglet « 2. Vectorisation »."""
        vecto = (i == 1)
        for b in self.groupe_modes.buttons():
            if b.property("mode") in (MODE_ZONE, MODE_MASQUE):
                b.setVisible(vecto)
                b.setEnabled(vecto)
        if not vecto and self.vue.mode in (MODE_ZONE, MODE_MASQUE):
            self._activer_mode(MODE_NAVIGUER)
        self._maj_consigne()

    def _changer_mode(self, b):
        self.vue.definir_mode(b.property("mode"))
        self._maj_consigne()

    def _activer_mode(self, mode):
        for b in self.groupe_modes.buttons():
            if b.property("mode") == mode:
                b.setChecked(True)
        self.vue.definir_mode(mode)
        self._maj_consigne()

    def _mode_appui(self):
        self.onglets.setCurrentIndex(0)
        self._activer_mode(MODE_CALAGE)

    def _maj_consigne(self, *a):
        i = max(self.onglets.currentIndex(), 0) if hasattr(self, "onglets") else 0
        self.bandeau.setText(CONSIGNES[i] + "<br><i>" + CONSIGNES_MODE.get(self.vue.mode, "")
                             + "</i>")

    def _log(self, txt):
        self.journal.appendPlainText("%s" % txt)
        QApplication.processEvents()

    def _progres(self, v):
        self.progres.setValue(int(max(0, min(100, v))))
        QApplication.processEvents()

    # ==================================================================== image
    def choisir_image(self):
        ch, _ = QFileDialog.getOpenFileName(self, "Carte à traiter", "", FILTRE_IMAGES)
        if ch:
            self.charger_image(ch)

    def charger_image(self, chemin):
        QApplication.setOverrideCursor(ATTENTE)
        try:
            self.rgb = moteur_gdal.lire_image_rvb(chemin)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            erreurs.afficher(self, "La carte « %s » n'a pas pu être ouverte." % os.path.basename(chemin),
                             ["Formats acceptés : PNG, JPG/JPEG, TIFF, BMP, GIF, JP2, WEBP, IMG, "
                              "ECW, PDF (lu à 300 dpi), PPM..."],
                             exc=e, journal=self._log)
            return
        try:
            self.chemin_image = moteur_gdal.preparer_image(chemin, self.rgb)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            erreurs.afficher(self, "La carte a été lue mais sa copie de travail n'a pas pu être "
                             "écrite dans le dossier temporaire.", exc=e, journal=self._log)
            return
        self.chemin_original = chemin
        if self.chemin_image != chemin:
            self._log("Format converti pour le traitement : %s" % self.chemin_image)
        self.champ_image.setText(chemin)
        self.transformation = None
        self.scr_calage = None
        self.case_apercu.setChecked(False)
        self.vue.afficher(self.rgb)
        base = os.path.splitext(chemin)[0]
        if not self.champ_sortie.text().strip():
            self.champ_sortie.setText(base + "_GeoVecBM")
        # zones exclues automatiques : hors cadre, légende, textes
        try:
            self.masques_auto, self.cadre = auto.masques_auto(self.rgb)
        except Exception:
            self.masques_auto, self.cadre = [], None
        self._textes = None
        self.vue.masques_auto = list(self.masques_auto)
        self.vue.redessiner()
        QApplication.restoreOverrideCursor()
        h, w = self.rgb.shape[:2]
        self.etat.setText("Carte ouverte : %d x %d pixels." % (w, h))
        self.label_masques.setText(
            "Zones exclues automatiquement : %s (pointillés gris sur la carte)."
            % ("extérieur du cadre et %d case(s) encadrée(s)" % max(len(self.masques_auto) - 4, 0)
               if self.cadre is not None else "aucun cadre trouvé"))
        self.label_georef.setText("Carte ouverte. Cliquez sur « Géoréférencer automatiquement ».")

    def _afficher_position(self, c, l):
        if self.rgb is None:
            return
        h, w = self.rgb.shape[:2]
        txt = "Colonne %.1f  Ligne %.1f" % (c, l)
        if 0 <= c < w and 0 <= l < h:
            r, g, b = self.rgb[int(l), int(c), :3]
            txt += "   RVB (%d, %d, %d)" % (r, g, b)
            if self.transformation is not None:
                x, y = self.transformation.appliquer_point(c, l)
                txt += "   X %.6f  Y %.6f" % (x, y)
        self.etat.setText(txt)

    # ========================================================== géoréférencement
    def _lecteurs(self):
        """Lecteurs d'étiquettes, du plus sûr au plus large : modèles dessinés
        avec les polices du poste + modèles intégrés à l'application (89
        polices), puis Tesseract OCR s'il est installé."""
        if self._modeles is None:
            qt = {}
            try:
                from .ocr_qt import modeles_qt
                qt = modeles_qt()
            except Exception as e:
                self._log("Modèles Qt indisponibles (%s) : modèles intégrés utilisés." % e)
            self._modeles = auto.fusion_modeles(qt, auto.modeles_integres())
            if not self._modeles:
                self._modeles = auto.modeles_pil()
            self._log("Lecture des étiquettes : %d modèles de caractères."
                      % sum(len(v) for v in self._modeles.values()))
        mod = self._modeles
        lecteurs = [lambda b: auto.lire_texte(b, mod)]
        exe = auto.tesseract_disponible()
        if exe:
            def tess(b):
                t = auto.lire_tesseract(b, exe, moteur_gdal.ecrire_png, _executer_qprocess)
                return t, (2.0 if auto.valeur_etiquette(t) is not None else 0.0)
            lecteurs.append(tess)
        return lecteurs

    def _nom_carte(self):
        ch = self.chemin_original or self.chemin_image or "carte"
        return os.path.splitext(os.path.basename(ch))[0]

    def _sans_carte(self):
        erreurs.avertir(self, "Aucune carte n'est ouverte.",
                        ["Cliquez sur « Ouvrir une carte... » en haut de la fenêtre et choisissez "
                         "l'image de la carte (PNG, JPEG, TIFF...)."])

    def georeferencer_auto(self):
        if self.rgb is None:
            self._sans_carte()
            return
        self.onglets.setCurrentIndex(0)
        self.journal.clear()
        QApplication.setOverrideCursor(ATTENTE)
        try:
            ex = moteur_gdal.georef_existant(self.chemin_original or self.chemin_image)
            if ex is not None and ex[1]:
                pts, scr = ex
                self._remplir_points(pts)
                crs = QgsCoordinateReferenceSystem(scr) if scr.upper().startswith("EPSG:") \
                    else QgsCoordinateReferenceSystem.fromWkt(scr)
                self.type_coord.setCurrentIndex(3)
                self.scr_points.setCrs(crs)
                self.case_ordre2.setChecked(False)
                self._calculer(silencieux=True)
                self.label_georef.setText("La carte est déjà géoréférencée (%s) : calage repris."
                                          % (crs.authid() or crs.description()))
                QApplication.restoreOverrideCursor()
                self.afficher_carte_calee()
                return
            lecteurs = self._lecteurs()
            res = auto.georeferencer_auto(self.rgb, lecteurs[0], journal=self._log,
                                          lecteurs=lecteurs)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            erreurs.afficher(self, "Le géoréférencement automatique a échoué.",
                             ["Utilisez les points d'appui : mode « Point d'appui », cliquez sur "
                              "5 points connus de la carte (4 coins et centre) et tapez leurs "
                              "coordonnées."], exc=e, journal=self._log)
            self._activer_mode(MODE_CALAGE)
            return
        finally:
            QApplication.restoreOverrideCursor()
        if not res.get("points") and res.get("info") is not None and \
                any(res["info"]["graduations"].values()):
            pts = self._saisie_graduations(res)
            if pts:
                res = dict(res, points=pts, message="%d points de calage créés aux croisements du "
                           "carroyage (valeurs des graduations saisies)." % len(pts))
        if not res.get("points"):
            self.label_georef.setText(res.get("message", "") +
                                      "\nSaisissez 5 points d'appui : mode « Point d'appui ».")
            self._activer_mode(MODE_CALAGE)
            msg = res.get("message", "")
            if "cadre" in msg.lower() and "illisible" not in msg.lower():
                conseils = ["La carte n'a pas de cadre gradué complet (trait du cadre avec "
                            "petites graduations et leurs valeurs), ou l'image est rognée.",
                            "Vérifiez que l'image contient bien tout le cadre, les 4 coins compris.",
                            "Sinon : mode « Point d'appui » (activé), cliquez sur 5 points "
                            "connus (4 coins et centre) et tapez leurs coordonnées."]
            else:
                conseils = ["Les graduations ont été trouvées, mais leurs valeurs n'ont pas pu "
                            "être lues (écriture trop petite, floue ou décorée).",
                            "Installez Tesseract OCR (gratuit) : il sera utilisé automatiquement "
                            "à la prochaine tentative.",
                            "Ou passez par les points d'appui : mode « Point d'appui » (activé), "
                            "5 clics sur des croisements du quadrillage dont vous lisez les "
                            "valeurs sur le cadre.",
                            "Le journal (onglet 2) indique ce qui a été lu pour chaque graduation."]
            erreurs.avertir(self, msg or "Calage automatique impossible.", conseils,
                            journal=self._log)
            return
        self._remplir_points(res["points"])
        self.type_coord.setCurrentIndex(0)
        self.case_ordre2.setChecked(True)
        t = self._calculer(silencieux=True)
        txt = res["message"]
        if t is not None:
            txt += " RMS : %s." % self.label_rms_texte
            self.afficher_carte_calee()
        self.label_georef.setText(txt + " La carte calée est affichée dans QGIS. Passez à "
                                  "l'onglet « 2. Vectorisation ».")

    def _saisie_graduations(self, res):
        """Lecture incomplète : la fenêtre montre l'image de chaque étiquette
        avec ce qui a été lu ; l'utilisateur corrige ou complète au moins 2
        méridiens et 2 parallèles, le reste est déduit du carroyage."""
        info = res["info"]
        etiq = res.get("etiquettes") or {}
        d = DialogueGraduations(self, info, etiq)
        while executer(d):
            saisies = d.saisies()
            nm = max(len(saisies.get("haut", [])), len(saisies.get("bas", [])))
            npar = max(len(saisies.get("gauche", [])), len(saisies.get("droite", [])))
            if nm < 2 or npar < 2:
                erreurs.avertir(self, "Il faut la valeur d'au moins 2 méridiens et de 2 parallèles "
                                "(%d méridien(s), %d parallèle(s) indiqué(s))." % (nm, npar),
                                ["Lisez les valeurs sur le cadre de la carte (à côté de chaque "
                                 "image d'étiquette) et tapez-les, par exemple 2°13'30\"E ou "
                                 "13°21'N ou 2.225."])
                continue
            pts = auto.points_depuis_saisies(info, saisies)
            if len(pts) >= 3:
                self._log("Valeurs saisies : %s" % saisies)
                return pts
            erreurs.avertir(self, "Ces valeurs ne permettent pas de créer les points de calage.",
                            ["Vérifiez que les valeurs d'un même côté sont régulièrement espacées "
                             "(ex. 2°13'E, 2°14'E, 2°15'E) et qu'elles correspondent bien aux "
                             "images des étiquettes."])
        return None

    def _remplir_points(self, pts):
        self.table_points.blockSignals(True)
        self.table_points.setRowCount(0)
        for c, l, x, y in pts:
            self._ajouter_ligne_point(c, l, x, y)
        self.table_points.blockSignals(False)
        self._maj_points_vue()

    def _ajouter_ligne_point(self, c, l, x, y):
        r = self.table_points.rowCount()
        self.table_points.insertRow(r)
        for k, v in enumerate((c, l)):
            self.table_points.setItem(r, k, _cellule("%.2f" % v))
        for k, v in ((2, x), (3, y)):
            self.table_points.setItem(r, k, _cellule(("%.8f" % v).rstrip("0").rstrip(".")
                                                     if isinstance(v, float) else v))
        self.table_points.setItem(r, 4, _cellule("", False))

    def _clic_appui(self, c, l):
        geo = self.type_coord.currentIndex() in (0, 1) and not self._points_en_metres()
        ex = ("2°13'30\"E ou 2.225", "13°21'0\"N ou 13.35") if geo else ("313500", "1576000")
        d = DialogueCoordonnees(self, "Point d'appui P%d (colonne %.0f, ligne %.0f)"
                                % (self.table_points.rowCount() + 1, c, l), *ex)
        if not executer(d):
            return
        x, y = d.x.text().strip(), d.y.text().strip()
        try:
            core.lire_coordonnee(x)
            core.lire_coordonnee(y)
        except Exception:
            erreurs.avertir(self, "Coordonnées du point d'appui illisibles : « %s » ; « %s »." % (x, y),
                            ["Formats acceptés : degrés décimaux 2.225 ou 2,225 ; DMS 2°13'30\"E "
                             "ou 2 13 30 E ; mètres 313500 ou 1 576 000.",
                             "X = longitude (ou Est en mètres), Y = latitude (ou Nord).",
                             "Pour l'ouest ou le sud, ajoutez W/O/S ou un signe moins."])
            return
        self.table_points.blockSignals(True)
        self._ajouter_ligne_point(c, l, x, y)
        self.table_points.blockSignals(False)
        self._maj_points_vue()
        n = self.table_points.rowCount()
        self._calculer(silencieux=True)
        if n < 5:
            self.label_georef.setText("%d point(s) d'appui. Encore %d conseillé(s)." % (n, 5 - n))

    def _points_en_metres(self):
        pts = self.lire_points()
        return bool(pts) and core.coordonnees_geographiques(pts) is False

    def lire_points(self):
        pts = []
        for r in range(self.table_points.rowCount()):
            try:
                vals = [self.table_points.item(r, k).text() for k in range(4)]
                pts.append((float(vals[0].replace(",", ".")), abs(float(vals[1].replace(",", "."))),
                            core.lire_coordonnee(vals[2]), core.lire_coordonnee(vals[3])))
            except Exception:
                _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
                continue
        return pts

    def _points_modifies(self, *a):
        self._maj_points_vue()
        self._calculer(silencieux=True)

    def _maj_points_vue(self):
        self.vue.points = [(p[0], p[1]) for p in self.lire_points()]
        self.vue.redessiner()

    def _supprimer_points(self):
        for r in sorted(set(i.row() for i in self.table_points.selectedItems()), reverse=True):
            self.table_points.removeRow(r)
        self._points_modifies()

    def _effacer_points(self):
        self.table_points.setRowCount(0)
        self._points_modifies()

    def _importer_points(self):
        ch, _ = QFileDialog.getOpenFileName(self, "Points d'appui", "", "CSV (*.csv *.txt)")
        if ch:
            self._remplir_points(core.lire_points_csv(ch))
            self._calculer(silencieux=True)

    def _exporter_points(self):
        ch, _ = QFileDialog.getSaveFileName(self, "Points d'appui", "points_appui.csv", "CSV (*.csv)")
        if ch:
            core.ecrire_points_csv(ch, self.lire_points())

    def _type_coord_change(self, *a):
        i = self.type_coord.currentIndex()
        self.zone_utm.setEnabled(i in (0, 2))
        self.hemisphere.setEnabled(i in (0, 2))
        self.scr_points.setEnabled(i == 3)
        self._calculer(silencieux=True)

    def scr_points_texte(self):
        """Système des points (texte EPSG ou WKT)."""
        i = self.type_coord.currentIndex()
        zone = core.epsg_utm(self.zone_utm.value(), self.hemisphere.currentText())
        if i == 0:
            pts = self.lire_points()
            geo = core.coordonnees_geographiques(pts) if pts else True
            return "EPSG:4326" if geo is not False else "EPSG:%d" % zone
        if i == 1:
            return "EPSG:4326"
        if i == 2:
            return "EPSG:%d" % zone
        crs = self.scr_points.crs()
        a = crs.authid()
        return a if a and a.upper().startswith("EPSG:") else crs.toWkt()

    def _calculer(self, silencieux=False):
        """Ajuste la transformation, affiche résidus et RMS."""
        if not hasattr(self, "table_points"):
            return None
        pts = self.lire_points()
        self.transformation = None
        self.label_rms_texte = ""
        if len(pts) < 3:
            if not silencieux:
                n = self.table_points.rowCount()
                erreurs.avertir(self, "Il faut au moins 3 points d'appui valides (5 conseillés) ; "
                                "il y en a %d%s." % (len(pts), "" if n == len(pts) else
                                                     " (%d ligne(s) illisible(s))" % (n - len(pts))),
                                ["Cliquez sur « Géoréférencer automatiquement » si la carte a un "
                                 "cadre gradué.",
                                 "Sinon : mode « Point d'appui », cliquez sur un point connu de la "
                                 "carte puis tapez ses coordonnées ; recommencez jusqu'à 5 points.",
                                 "Les lignes marquées « illisible » dans la colonne Résidu ont des "
                                 "coordonnées mal écrites : corrigez-les dans le tableau."])
            return None
        doublons = len(set((round(p[0]), round(p[1])) for p in pts)) < len(pts)
        scr = self.scr_points_texte()
        geo = scr == "EPSG:4326" or (self.type_coord.currentIndex() == 3 and
                                     self.scr_points.crs().isGeographic())
        err = core.controler_coordonnees(pts, geo)
        if err:
            if not silencieux:
                erreurs.avertir(self, err,
                                ["Dans « Système des coordonnées des points », choisissez le bon "
                                 "type : « Géographiques - degrés » pour des longitudes / latitudes, "
                                 "« UTM WGS 84 - mètres » pour des coordonnées en mètres (zone 31, "
                                 "32 ou 33 au Niger).",
                                 "Vérifiez que X (longitude / Est) et Y (latitude / Nord) n'ont pas "
                                 "été inversés.",
                                 "Tous les points doivent être dans le même système."])
            self.label_georef.setText(err)
            return None
        ordre = 2 if (self.case_ordre2.isChecked() and len(pts) >= 6) else 1
        try:
            t = core.Transformation(ordre).ajuster(pts)
        except Exception as e:
            self.label_georef.setText("Calcul impossible : %s" % e)
            if not silencieux:
                erreurs.afficher(self, "Le calage n'a pas pu être calculé avec ces points.",
                                 (["Deux points ont la même position sur la carte : supprimez le "
                                   "doublon."] if doublons else []) +
                                 ["Répartissez les points sur toute la carte (4 coins et centre) "
                                  "et évitez qu'ils soient alignés."], exc=e, journal=self._log)
            return None
        self.transformation = t
        self.table_points.blockSignals(True)
        res = t.residus
        lignes_ok = [r for r in range(self.table_points.rowCount())]
        k = 0
        for r in lignes_ok:
            v = ""
            try:
                core.lire_coordonnee(self.table_points.item(r, 2).text())
                core.lire_coordonnee(self.table_points.item(r, 3).text())
                if k < len(res):
                    v = "%.4g" % res[k][2]
                k += 1
            except Exception:
                v = "illisible"
            self.table_points.setItem(r, 4, _cellule(v, False))
        self.table_points.blockSignals(False)
        unite = "degré" if geo else "m"
        px = t.rms / max(t.taille_pixel(), 1e-12)
        if geo:
            self.label_rms_texte = "%.3g %s (≈ %.2f m ; %.2f pixel)" % (t.rms, unite, t.rms * 111320.0, px)
        else:
            self.label_rms_texte = "%.3g %s (%.2f pixel)" % (t.rms, unite, px)
        txt = ("%d points, transformation %s, RMS %s, système %s."
               % (len(pts), "affine" if ordre == 1 else "polynomiale d'ordre 2",
                  self.label_rms_texte or "-", scr if len(scr) < 20 else "défini"))
        # point suspect : résidu bien plus grand que les autres
        try:
            rr = [r[2] for r in t.residus]
            taille = max(t.taille_pixel(), 1e-12)
            k = max(range(len(rr)), key=lambda i: rr[i])
            med = sorted(rr)[len(rr) // 2]
            if len(rr) >= 4 and rr[k] / taille > 3 and rr[k] > 4 * max(med, 1e-12):
                txt += (" ATTENTION : le point n° %d a un résidu de %.1f pixels, bien plus grand "
                        "que les autres : sa position ou ses coordonnées sont probablement "
                        "fausses (vérifiez-le ou supprimez-le)." % (k + 1, rr[k] / taille))
                if not silencieux:
                    self.table_points.selectRow(k)
        except Exception:
            _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
        self.label_georef.setText(txt)
        return t

    def afficher_carte_calee(self):
        """Écrit la carte géoréférencée dans le dossier de sortie et l'affiche
        dans la fenêtre principale de QGIS (groupe « GeoVecBM - <carte> »)."""
        if self.rgb is None:
            self._sans_carte()
            return None
        t = self._calculer(silencieux=False)
        if t is None:
            return None
        dossier = self._dossier_sortie()
        if dossier is None:
            return None
        base = self._nom_carte()
        tif = os.path.join(dossier, self.champ_prefixe.text().strip() + base + "_georef.tif")
        self._retirer_couches([tif])
        QApplication.setOverrideCursor(ATTENTE)
        try:
            moteur_gdal.georeferencer(self.chemin_image, t, self.scr_points_texte(), tif,
                                      journal=self._log)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            erreurs.afficher(self, "La carte géoréférencée n'a pas pu être écrite :\n%s" % tif,
                             exc=e, journal=self._log)
            return None
        QApplication.restoreOverrideCursor()
        c = QgsRasterLayer(tif, base + " (géoréférencée)")
        if not c.isValid():
            erreurs.avertir(self, "La carte calée a été écrite mais QGIS ne peut pas l'afficher :\n%s"
                            % tif, ["Ajoutez-la à la main : Couche > Ajouter une couche raster."])
            return None
        self._ajouter_couche(c, en_bas=True)
        self._zoomer_sur(c)
        self._message_qgis("Carte géoréférencée affichée : %s" % os.path.basename(tif))
        return tif

    # ----------------------------------------- fenêtre principale de QGIS
    def _groupe(self):
        """Groupe de couches « GeoVecBM - <carte> » dans le panneau Couches."""
        racine = QgsProject.instance().layerTreeRoot()
        nom = "GeoVecBM - %s" % self._nom_carte()
        g = racine.findGroup(nom)
        if g is None:
            g = racine.insertGroup(0, nom)
        return g

    def _ajouter_couche(self, couche, en_bas=False):
        projet = QgsProject.instance()
        projet.addMapLayer(couche, False)
        g = self._groupe()
        if en_bas:
            g.addLayer(couche)
        else:
            g.insertLayer(0, couche)
        if not projet.crs().isValid() or len(projet.mapLayers()) == 1:
            projet.setCrs(couche.crs())

    def _retirer_couches(self, chemins):
        """Retire du projet les couches qui utilisent ces fichiers (sinon,
        sous Windows, ils restent verrouillés et ne peuvent être remplacés)."""
        cibles = set(os.path.normcase(os.path.abspath(c)) for c in chemins)
        projet = QgsProject.instance()
        for cid, c in list(projet.mapLayers().items()):
            src = c.source().split("|")[0]
            if os.path.normcase(os.path.abspath(src)) in cibles:
                projet.removeMapLayer(cid)
        QApplication.processEvents()

    def _zoomer_sur(self, couche):
        try:
            from qgis.core import QgsCoordinateTransform
            canevas = self.iface.mapCanvas()
            ext = couche.extent()
            dest = canevas.mapSettings().destinationCrs()
            if dest.isValid() and couche.crs().isValid() and dest != couche.crs():
                ext = QgsCoordinateTransform(couche.crs(), dest, QgsProject.instance()) \
                    .transformBoundingBox(ext)
            ext.scale(1.05)
            canevas.setExtent(ext)
            canevas.refresh()
        except Exception:
            _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)

    def _message_qgis(self, texte):
        """Message dans la barre de messages de la fenêtre principale de QGIS."""
        try:
            self.iface.messageBar().pushSuccess("GeoVecBM", texte)
        except Exception:
            _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)

    def _dossier_sortie(self):
        """Dossier de sortie existant et accessible en écriture, sinon None
        (avec un message qui dit quoi faire)."""
        dossier = self.champ_sortie.text().strip()
        if not dossier:
            base = os.path.splitext(self.chemin_original or self.chemin_image)[0]
            dossier = base + "_GeoVecBM"
            self.champ_sortie.setText(dossier)
        try:
            if not os.path.isdir(dossier):
                os.makedirs(dossier)
            essai = os.path.join(dossier, ".geovecbm_essai")
            with open(essai, "w") as f:
                f.write("ok")
            os.remove(essai)
        except Exception as e:
            erreurs.afficher(self, "Le dossier de sortie n'est pas accessible en écriture :\n%s"
                             % dossier,
                             ["Onglet « 2. Vectorisation » > Sortie > « ... » : choisissez un "
                              "dossier dans Documents ou sur le Bureau.",
                              "Évitez les CD, les dossiers protégés (Program Files) et les clés "
                              "USB verrouillées.",
                              "Vérifiez que le disque ou la clé USB du dossier est bien branché."],
                             exc=e, journal=self._log, conseils_auto=False)
            return None
        return dossier

    # ============================================================ unités, zones
    def nouvelle_unite(self, nom=None):
        if not nom:
            nom, ok = QInputDialog.getText(self, "Nouvelle unité",
                                           "Nom de l'unité (ex. Sol sableux, Fleuve, Habitations) :")
            if not ok or not nom.strip():
                return None
        self.unites.append(nom.strip())
        self._maj_unites()
        self.table_unites.selectRow(len(self.unites) - 1)
        return len(self.unites)

    def _couleur_unite(self, i):
        return QColor(*COULEURS_UNITES[i % len(COULEURS_UNITES)])

    def _maj_unites(self):
        self.table_unites.blockSignals(True)
        sel = self._unite_choisie()
        self.table_unites.setRowCount(0)
        for i, nom in enumerate(self.unites):
            self.table_unites.insertRow(i)
            self.table_unites.setItem(i, 0, _cellule(nom))
            c = _cellule("", False)
            c.setBackground(self._couleur_unite(i))
            self.table_unites.setItem(i, 1, c)
            n = sum(1 for u, _ in self.zones if u == i + 1)
            self.table_unites.setItem(i, 2, _cellule(n, False))
        self.table_unites.blockSignals(False)
        if sel:
            self.table_unites.selectRow(sel - 1)
        self.vue.zones = [(an, self._couleur_unite(u - 1), self.unites[u - 1])
                          for u, an in self.zones if u <= len(self.unites)]
        self.vue.redessiner()

    def _unite_choisie(self):
        rows = sorted(set(i.row() for i in self.table_unites.selectedItems()))
        return rows[0] + 1 if rows else None

    def _unite_renommee(self, it):
        if it.column() == 0 and it.row() < len(self.unites):
            self.unites[it.row()] = it.text().strip() or self.unites[it.row()]
            self._maj_unites()

    def _choisir_couleur(self, r, c):
        if c != 1:
            return
        col = QColorDialog.getColor(self._couleur_unite(r), self, "Couleur d'affichage")
        if col.isValid():
            COULEURS_UNITES[r % len(COULEURS_UNITES)] = (col.red(), col.green(), col.blue())
            self._maj_unites()

    def numeriser_zone(self):
        if self.rgb is None:
            self._sans_carte()
            return
        if not self.unites or self._unite_choisie() is None:
            if self.nouvelle_unite() is None:
                return
        self.onglets.setCurrentIndex(1)
        self._activer_mode(MODE_ZONE)
        self.etat.setText("Dessinez une zone dans l'unité « %s »."
                          % self.unites[self._unite_choisie() - 1])

    def _zone_tracee(self, pts):
        u = self._unite_choisie()
        if u is None:
            u = self.nouvelle_unite()
            if u is None:
                return
        self.zones.append((u, [(float(a), float(b)) for a, b in pts]))
        self._maj_unites()
        self.etat.setText("Zone ajoutée à « %s ». Dessinez une autre zone, ou choisissez/créez "
                          "une autre unité." % self.unites[u - 1])

    def _supprimer_zone(self):
        u = self._unite_choisie()
        for i in range(len(self.zones) - 1, -1, -1):
            if u is None or self.zones[i][0] == u:
                del self.zones[i]
                break
        self._maj_unites()

    def _supprimer_unite(self):
        u = self._unite_choisie()
        if u is None:
            return
        del self.unites[u - 1]
        self.zones = [(uu if uu < u else uu - 1, an) for uu, an in self.zones if uu != u]
        self.table_unites.clearSelection()
        self._maj_unites()

    def _masque_trace(self, c0, l0, c1, l1):
        self.vue.masques.append((c0, l0, c1, l1))
        self.vue.redessiner()

    def _effacer_masques(self):
        self.vue.masques = []
        self.vue.redessiner()

    def masques(self, avec_textes=False):
        m = list(self.masques_auto) + list(self.vue.masques)
        return m

    def reglages_courants(self):
        """Réglages de la reconnaissance : valeurs par défaut (adaptées à une
        carte de 150 à 300 dpi), limites recalées au pixel et lissées."""
        return {"limites_exactes": True, "lissage": 0.5}

    def _choisir_sortie(self):
        d = QFileDialog.getExistingDirectory(self, "Dossier de sortie", self.champ_sortie.text())
        if d:
            self.champ_sortie.setText(d)

    def _scr_sortie_texte(self, scr_points):
        i = self.type_sortie.currentIndex()
        if i == 0:
            return None
        if i == 1:
            return scr_points
        if i == 2:
            return "EPSG:4326"
        crs = self.scr_sortie.crs()
        a = crs.authid()
        return a if a and a.upper().startswith("EPSG:") else crs.toWkt()

    # ============================================================ vectorisation
    def _masques_points_lignes(self):
        """Zones exclues pour les points et lignes : + lignes de texte."""
        m = self.masques()
        if self._textes is None:
            try:
                p = core.parametres_auto()
                pal = core.detecter_palette(self.rgb, m, p["tolerance_palette"],
                                            p["pixels_min_couleur"], False)
                lab = core.classifier(self.rgb, pal, None)
                self._textes = auto.masques_texte(lab, moteur_gdal.code_fond(pal))
            except Exception:
                self._textes = []
        return m + self._textes

    def apercu(self):
        if self.rgb is None:
            return
        QApplication.setOverrideCursor(ATTENTE)
        try:
            if self.zones:
                img = moteur_gdal.apercu_unites(self.chemin_image, self.unites, self.zones,
                                                self.masques(), self.reglages_courants())
            else:
                img = moteur_gdal.apercu(self.chemin_image, None, self.masques())
            self._img_apercu = img
            self.case_apercu.blockSignals(True)
            self.case_apercu.setChecked(True)
            self.case_apercu.blockSignals(False)
            self.vue.remplacer_image(img)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            erreurs.afficher(self, "L'aperçu de la classification n'a pas pu être calculé.",
                             ["Vérifiez que chaque zone d'entraînement est bien à l'intérieur de "
                              "son unité (et non sur une limite ou un texte)."],
                             exc=e, journal=self._log)
        finally:
            QApplication.restoreOverrideCursor()

    def _basculer_apercu(self, actif):
        if self.rgb is None:
            return
        if actif and getattr(self, "_img_apercu", None) is None:
            self.apercu()
            return
        self.vue.remplacer_image(self._img_apercu if actif else self.rgb)

    def _controler_avant_vectorisation(self):
        """Vérifie tout ce qui peut l'être avant de lancer le calcul ; renvoie
        False (après un message qui dit quoi faire) si quelque chose manque."""
        if self.rgb is None:
            self._sans_carte()
            return False
        if len(self.lire_points()) < 3:
            erreurs.avertir(self, "La carte n'est pas encore géoréférencée (tâche 1).",
                            ["Onglet « 1. Géoréférencement » : cliquez sur « Géoréférencer "
                             "automatiquement ».",
                             "Ou saisissez au moins 3 points d'appui (5 conseillés) avec le mode "
                             "« Point d'appui »."])
            self.onglets.setCurrentIndex(0)
            return False
        sans_zone = [n for i, n in enumerate(self.unites)
                     if not any(u == i + 1 for u, _ in self.zones)]
        if sans_zone:
            erreurs.avertir(self, "Unité(s) sans zone d'entraînement : %s." % ", ".join(
                "« %s »" % n for n in sans_zone),
                ["Sélectionnez l'unité dans le tableau, cliquez sur « Numériser une zone "
                 "d'entraînement » et dessinez une zone à l'intérieur de cette unité sur la carte.",
                 "Ou supprimez l'unité avec « Supprimer l'unité »."])
            return False
        noms = [n.strip().lower() for n in self.unites]
        doubles = sorted(set(n for n in noms if noms.count(n) > 1))
        if doubles:
            erreurs.avertir(self, "Deux unités portent le même nom : %s." % ", ".join(doubles),
                            ["Donnez un nom différent à chaque unité (double-clic sur le nom "
                             "dans le tableau), ou dessinez toutes les zones de cette unité sous "
                             "une seule unité."])
            return False
        h, w = self.rgb.shape[:2]
        for u, an in self.zones:
            cs = [p[0] for p in an]
            ls = [p[1] for p in an]
            aire = abs(sum(an[i][0] * an[(i + 1) % len(an)][1] - an[(i + 1) % len(an)][0] * an[i][1]
                           for i in range(len(an)))) / 2.0
            if max(cs) < 0 or min(cs) > w or max(ls) < 0 or min(ls) > h:
                erreurs.avertir(self, "Une zone d'entraînement de « %s » est en dehors de la carte."
                                % self.unites[u - 1],
                                ["Supprimez-la (« Supprimer la dernière zone ») et redessinez-la "
                                 "sur la carte."])
                return False
            if aire < 100:
                erreurs.avertir(self, "Une zone d'entraînement de « %s » est trop petite (%d pixels)."
                                % (self.unites[u - 1], aire),
                                ["Dessinez une zone plus grande (au moins 20 x 20 pixels), bien à "
                                 "l'intérieur de l'unité, sans toucher ses limites ni les textes."])
                return False
            for m in self.masques():
                if m[0] <= min(cs) and m[1] <= min(ls) and m[2] >= max(cs) and m[3] >= max(ls):
                    erreurs.avertir(self, "Une zone d'entraînement de « %s » est dans une zone "
                                    "exclue (légende, cadre, texte ou zone à exclure)."
                                    % self.unites[u - 1],
                                    ["Dessinez les zones d'entraînement sur la carte elle-même, et "
                                     "non sur les cases de la légende."])
                    return False
        return True

    def vectoriser(self):
        if not self._controler_avant_vectorisation():
            return
        t = self._calculer(silencieux=False)
        if t is None:
            self.onglets.setCurrentIndex(0)
            return
        if not self.zones and QMessageBox.question(
                self, "GeoVecBM", "Aucune unité n'a de zone d'entraînement : les polygones "
                "seront produits automatiquement d'après les couleurs de la carte.\n\n"
                "Pour choisir les unités à vectoriser : « Non », puis « Nouvelle unité » et "
                "« Numériser une zone d'entraînement ».\n\nContinuer en automatique ?",
                OUI | NON) != OUI:
            return
        dossier = self._dossier_sortie()
        if dossier is None:
            return
        prefixe = self.champ_prefixe.text().strip()
        base = self._nom_carte()
        tif = os.path.join(dossier, prefixe + base + "_georef.tif")
        # libère les fichiers d'un essai précédent encore affichés dans QGIS
        anciens = [os.path.join(dossier, prefixe + n + e) for n in ("Polygones", "Lignes", "Points")
                   for e in (".shp", ".dbf", ".shx")] + [tif]
        self._retirer_couches(anciens)
        self.journal.clear()
        self._log("GeoVecBM v%s - %s" % (core.__version__, AUTEUR))
        scr_in = self.scr_points_texte()
        scr_out = self._scr_sortie_texte(scr_in)
        etape = "préparation"
        QApplication.setOverrideCursor(ATTENTE)
        try:
            etape = "repérage des textes à exclure"
            masques_pl = self._masques_points_lignes()
            etape = "vectorisation"
            fichiers = moteur_gdal.vectoriser(
                self.chemin_image, t, scr_in, dossier, unites=list(self.unites),
                zones=list(self.zones), masques=self.masques(), reglages=self.reglages_courants(),
                scr_sortie=scr_out, prefixe=prefixe, points=self.case_points.isChecked(),
                lignes=self.case_lignes.isChecked(), journal=self._log, progression=self._progres,
                masques_points_lignes=masques_pl)
            etape = "écriture de la carte géoréférencée"
            moteur_gdal.georeferencer(self.chemin_image, t, scr_in, tif, journal=self._log)
            etape = "enregistrement du projet"
            self.chemin_projet = os.path.join(dossier, prefixe + "projet_GeoVecBM.json")
            core.enregistrer_projet(self.chemin_projet, self.projet_courant())
        except Exception as e:
            QApplication.restoreOverrideCursor()
            erreurs.afficher(self, "La vectorisation a échoué pendant l'étape : %s." % etape,
                             exc=e, journal=self._log)
            return
        QApplication.restoreOverrideCursor()
        n = self._charger_resultats(fichiers, tif)
        self._message_qgis("Vectorisation terminée : %d couches affichées dans le groupe "
                           "« GeoVecBM - %s » (%s)." % (n, base, dossier))
        self._log("Résultats affichés dans la fenêtre principale de QGIS (groupe « GeoVecBM - %s »)."
                  % base)

    def _charger_resultats(self, fichiers, tif):
        """Affiche les résultats dans la fenêtre principale de QGIS : carte
        calée en dessous, puis polygones, lignes et points, symbolisés avec la
        couleur de chaque classe ; zoom sur les polygones."""
        n = 0
        if tif and os.path.exists(tif):
            r = QgsRasterLayer(tif, self._nom_carte()
                               + " (géoréférencée)")
            if r.isValid():
                self._ajouter_couche(r, en_bas=True)
                n += 1
        ordre = {"Polygones": 0, "Lignes": 1, "Points": 2}
        shp = [ch for ch in fichiers if ch.lower().endswith(".shp")]
        shp.sort(key=lambda ch: ordre.get(os.path.splitext(os.path.basename(ch))[0].split("_")[-1], 0))
        zoom = None
        for ch in shp:
            c = QgsVectorLayer(ch, os.path.splitext(os.path.basename(ch))[0], "ogr")
            if not c.isValid():
                self._log("Couche non affichable : %s" % ch)
                continue
            couleurs = {}
            try:
                for f in c.getFeatures():
                    couleurs[f["CLASSE"]] = (int(f["R"]), int(f["G"]), int(f["B"]))
            except Exception:
                _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
            _styler(c, couleurs)
            self._ajouter_couche(c)
            n += 1
            if zoom is None or ch.endswith("Polygones.shp"):
                zoom = c
        if zoom is not None:
            self._zoomer_sur(zoom)
        return n

    # ================================================================== projet
    def projet_courant(self):
        return {"image": self.chemin_original or self.chemin_image, "points": self.lire_points(),
                "type_coord": self.type_coord.currentIndex(), "zone_utm": self.zone_utm.value(),
                "hemisphere": self.hemisphere.currentText(),
                "scr_points": self.scr_points_texte(),
                "ordre": self.transformation.ordre if self.transformation else 1,
                "unites": list(self.unites), "zones": [[u, an] for u, an in self.zones],
                "masques": list(self.vue.masques), "masques_auto": list(self.masques_auto),
                "type_sortie": self.type_sortie.currentIndex(),
                "parametres": self.reglages_courants(), "points_actifs": self.case_points.isChecked(),
                "lignes_actives": self.case_lignes.isChecked(), "version": core.__version__,
                "auteur_application": AUTEUR, "classes": [], "graduations": []}

    def enregistrer_projet(self):
        ch, _ = QFileDialog.getSaveFileName(self, "Enregistrer le projet", "projet_GeoVecBM.json",
                                            "Projet GeoVecBM (*.json)")
        if ch:
            core.enregistrer_projet(ch, self.projet_courant())
            self.chemin_projet = ch

    def ouvrir_projet(self, chemin=None):
        if not chemin:
            chemin, _ = QFileDialog.getOpenFileName(self, "Ouvrir un projet", "",
                                                    "Projet GeoVecBM (*.json)")
        if not chemin:
            return
        import io
        import json
        self.chemin_projet = chemin
        with io.open(chemin, encoding="utf-8") as f:
            d = json.load(f)
        img = d.get("image") or ""
        if img and not os.path.isabs(img):
            img = os.path.join(os.path.dirname(chemin), img)
        if img and os.path.exists(img):
            self.charger_image(img)
        self.type_coord.setCurrentIndex(int(d.get("type_coord", 0)) if d.get("version") else 0)
        self.zone_utm.setValue(int(d.get("zone_utm", 31)))
        self.hemisphere.setCurrentText(d.get("hemisphere", "Nord"))
        self._remplir_points([tuple(p[:4]) for p in d.get("points", [])])
        self.unites = list(d.get("unites", []))
        self.zones = [(int(u), [tuple(p) for p in an]) for u, an in d.get("zones", [])]
        self.vue.masques = [tuple(m) for m in d.get("masques", [])]
        self.type_sortie.setCurrentIndex(int(d.get("type_sortie", 0)) if d.get("version") else 0)
        self._maj_unites()
        self._calculer(silencieux=True)

    # ======================================================= suppression
    def _fichiers_resultats(self):
        """Fichiers écrits par GeoVecBM dans le dossier de sortie."""
        import glob
        dossier = self.champ_sortie.text().strip()
        if not dossier or not os.path.isdir(dossier):
            return dossier, []
        pre = self.champ_prefixe.text().strip()
        motifs = ["Polygones.*", "Lignes.*", "Points.*", "*_georef.tif", "*_georef.tfw",
                  "*_georef.tif.aux.xml", "*_georef.tif.geovecbm.json", "Bilan_unites.csv",
                  "Palette_couleurs.csv", "Palette_points_lignes.csv", "projet_GeoVecBM.json"]
        out = []
        for m in motifs:
            out += glob.glob(os.path.join(dossier, pre + m))
        return dossier, sorted(set(out))

    def supprimer_projet(self):
        """Ferme le travail en cours ; au choix, supprime le fichier projet et
        les résultats (avec confirmation : la suppression est définitive)."""
        d = QDialog(self)
        d.setWindowTitle("Supprimer le projet - GeoVecBM")
        v = QVBoxLayout(d)
        v.addWidget(QLabel("<b>Que voulez-vous supprimer ?</b>"))
        c_travail = QCheckBox("Fermer le travail en cours : carte, points d'appui, unités, zones "
                              "d'entraînement et zones à exclure")
        c_travail.setChecked(True)
        v.addWidget(c_travail)
        projet = [self.chemin_projet] if self.chemin_projet and os.path.isfile(self.chemin_projet) else []
        c_projet = QCheckBox()
        lab_projet = QLabel()
        lab_projet.setWordWrap(True)

        def maj_projet():
            c_projet.setEnabled(bool(projet))
            c_projet.setText("Supprimer le fichier projet : %s" % (projet[0] if projet else
                                                                     "(aucun projet ouvert)"))
        maj_projet()
        v.addWidget(c_projet)

        def choisir():
            ch, _ = QFileDialog.getOpenFileName(d, "Projet à supprimer", "",
                                                "Projet GeoVecBM (*.json)")
            if ch:
                projet[:] = [ch]
                maj_projet()
                c_projet.setChecked(True)
        v.addWidget(_bouton("Choisir un autre fichier projet (.json)...", choisir))
        dossier, fichiers = self._fichiers_resultats()
        c_res = QCheckBox("Supprimer les résultats (%d fichiers : Polygones, Lignes, Points, carte "
                          "calée, bilans) du dossier :\n%s\net retirer leurs couches de QGIS"
                          % (len(fichiers), dossier or "-"))
        c_res.setEnabled(bool(fichiers))
        v.addWidget(c_res)
        avert = QLabel("<i>La suppression des fichiers est définitive (ils ne vont pas dans la "
                       "corbeille). La carte d'origine n'est jamais supprimée.</i>")
        avert.setWordWrap(True)
        v.addWidget(avert)
        bb = QDialogButtonBox(OK_ANNULER)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        v.addWidget(bb)
        if not executer(d):
            return
        a_suppr = []
        if c_projet.isChecked() and projet:
            a_suppr += projet
        if c_res.isChecked():
            a_suppr += fichiers
        a_suppr = [f for f in a_suppr if os.path.abspath(f) != os.path.abspath(
            self.chemin_original or "")]
        if a_suppr:
            liste = "\n".join(os.path.basename(f) for f in a_suppr[:15])
            if len(a_suppr) > 15:
                liste += "\n... et %d autres" % (len(a_suppr) - 15)
            if QMessageBox.question(self, "Confirmer la suppression",
                                    "%d fichier(s) vont être supprimés définitivement :\n\n%s\n\n"
                                    "Continuer ?" % (len(a_suppr), liste), OUI | NON) != OUI:
                return
            self._retirer_couches(a_suppr)
            echecs = []
            for f in a_suppr:
                try:
                    os.remove(f)
                except Exception as e:
                    echecs.append((f, e))
            if c_res.isChecked() and dossier and os.path.isdir(dossier):
                try:
                    if not os.listdir(dossier):
                        os.rmdir(dossier)
                except Exception:
                    _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
            if echecs:
                erreurs.afficher(self, "%d fichier(s) n'ont pas pu être supprimés :\n%s"
                                 % (len(echecs), "\n".join(os.path.basename(f) for f, _ in echecs)),
                                 ["Fermez-les dans les autres logiciels (Excel, ArcGIS, autre "
                                  "QGIS), puis recommencez."], exc=echecs[0][1], journal=self._log)
            else:
                self._message_qgis("%d fichier(s) supprimé(s)." % len(a_suppr))
            if projet and projet[0] in a_suppr:
                self.chemin_projet = None
        if c_travail.isChecked():
            self.fermer_travail()

    def fermer_travail(self):
        """Remet la fenêtre à zéro (le travail en cours est abandonné)."""
        racine = QgsProject.instance().layerTreeRoot()
        if self.chemin_original or self.chemin_image:
            g = racine.findGroup("GeoVecBM - %s" % self._nom_carte())
            if g is not None and not g.children():
                racine.removeChildNode(g)
        self.rgb = None
        self.chemin_image = self.chemin_original = None
        self.transformation = None
        self.unites, self.zones = [], []
        self.masques_auto, self.cadre, self._textes = [], None, None
        self._img_apercu = None
        self.table_points.setRowCount(0)
        self.vue.masques, self.vue.masques_auto, self.vue.points = [], [], []
        self._maj_unites()
        self.champ_image.clear()
        self.champ_sortie.clear()
        self.champ_prefixe.clear()
        self.journal.clear()
        self.progres.setValue(0)
        self.case_apercu.setChecked(False)
        try:
            self.vue.scene().clear()
            self.vue._dessins = []
            self.vue.item_image = None
        except Exception:
            _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
        self.label_georef.setText("Aucun calage.")
        self.etat.setText("Ouvrez une carte.")
        self.onglets.setCurrentIndex(0)

    # =================================================================== divers
    def aide(self):
        d = QDialog(self)
        d.setWindowTitle("Aide - GeoVecBM")
        d.resize(760, 680)
        v = QVBoxLayout(d)
        t = QTextBrowser()
        t.setHtml(AIDE_HTML)
        v.addWidget(t)
        v.addWidget(_bouton("Fermer", d.close))
        d.show()
        self._dialogue_aide = d

    def a_propos(self):
        QMessageBox.about(self, "GeoVecBM", (
            "<h3>GeoVecBM v%s</h3><p>Auteur : <b>%s</b></p>"
            "<p>Géoréférencement automatique (cadre gradué) ou par points d'appui, puis "
            "vectorisation : polygones par zones d'entraînement, points et lignes "
            "automatiques.</p><p>Boîte à outils ArcGIS équivalente : GeoVecBM.pyt.</p>")
            % (core.__version__, AUTEUR))


def _styler(couche, couleurs):
    """Symbolise une couche de résultats avec la couleur de chaque classe."""
    try:
        from qgis.core import QgsCategorizedSymbolRenderer, QgsRendererCategory, QgsSymbol
        idx = couche.fields().indexOf("CLASSE")
        if idx < 0:
            return
        cats = []
        for v in sorted(couche.uniqueValues(idx)):
            sym = QgsSymbol.defaultSymbol(couche.geometryType())
            if v in couleurs:
                sym.setColor(QColor(*couleurs[v]))
            cats.append(QgsRendererCategory(v, sym, "%s" % v))
        couche.setRenderer(QgsCategorizedSymbolRenderer("CLASSE", cats))
    except Exception:
        _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
