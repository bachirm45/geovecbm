# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Intégration dans QGIS (plugin.py)
===============================================================================
 Auteur  : BACHIR Mourtala (CNSEE)

 RÔLE
 ----
 Ajoute à QGIS (versions 3 et 4) :
   - un bouton « GeoVecBM » dans la barre d'outils des extensions ;
   - un menu Extensions > GeoVecBM avec trois commandes :
       « Géoréférencer et vectoriser une carte » : ouvre la fenêtre de travail ;
       « Aide - notice d'utilisation »            : ouvre la notice ;
       « À propos »                                : version et auteur.
 La fenêtre reste ouverte à côté de la carte QGIS (fenêtre non modale).
 Si l'ouverture échoue, le message d'erreur complet est affiché et inscrit
 dans le journal de QGIS (onglet « GeoVecBM »), pour le diagnostic.
===============================================================================
"""
import os
import traceback

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QMessageBox

from .compat import E, QAction
import logging
_LOG = logging.getLogger("geovecbm")

MENU = "&GeoVecBM"
_ID = os.path.basename(os.path.dirname(os.path.abspath(__file__)))


def _journal(texte):
    try:
        from qgis.core import Qgis, QgsMessageLog
        niveau = E(Qgis, "MessageLevel", "Critical")
        QgsMessageLog.logMessage(texte, "GeoVecBM", niveau)
    except Exception:
        _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)


class GeoVecBMPlugin(object):
    def __init__(self, iface):
        self.iface = iface
        self.actions = []
        self.fenetre = None

    def initGui(self):
        # l'extension reste activée aux démarrages suivants de QGIS
        try:
            from qgis.core import QgsSettings
            QgsSettings().setValue("/PythonPlugins/" + _ID, True)
        except Exception:
            _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
        icone = QIcon(os.path.join(os.path.dirname(__file__), "icon.png"))
        parent = self.iface.mainWindow()
        a = QAction(icone, "Géoréférencer et vectoriser une carte", parent)
        a.setToolTip("GeoVecBM : géoréférencer une carte image (automatiquement ou "
                     "par 5 points d'appui) et la vectoriser (BACHIR Mourtala, CNSEE)")
        a.triggered.connect(self.ouvrir)
        self.iface.addToolBarIcon(a)
        self.iface.addPluginToMenu(MENU, a)
        b = QAction("Aide - notice d'utilisation", parent)
        b.triggered.connect(self.aide)
        self.iface.addPluginToMenu(MENU, b)
        c = QAction("À propos de GeoVecBM", parent)
        c.triggered.connect(self.a_propos)
        self.iface.addPluginToMenu(MENU, c)
        self.actions = [a, b, c]

    def unload(self):
        for a in self.actions:
            try:
                self.iface.removePluginMenu(MENU, a)
                self.iface.removeToolBarIcon(a)
            except Exception:
                _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
        if self.fenetre is not None:
            self.fenetre.close()
            self.fenetre = None

    def _fenetre(self):
        from .fenetre_principale import FenetrePrincipale
        if self.fenetre is None:
            self.fenetre = FenetrePrincipale(self.iface, self.iface.mainWindow())
        return self.fenetre

    def ouvrir(self, *args):
        try:
            f = self._fenetre()
            f.show()
            f.raise_()
            f.activateWindow()
        except Exception as e:
            err = traceback.format_exc()
            _journal(err)
            try:
                from . import erreurs
                erreurs.afficher(self.iface.mainWindow(), "La fenêtre de GeoVecBM n'a pas "
                                 "pu s'ouvrir.", ["Redémarrez QGIS, puis rouvrez l'extension.",
                                                  "Si le problème continue, réinstallez l'extension "
                                                  "depuis son fichier ZIP."], exc=e)
            except Exception:
                QMessageBox.critical(self.iface.mainWindow(), "GeoVecBM",
                                     "La fenêtre n'a pas pu s'ouvrir.\nMerci de transmettre ce "
                                     "message à l'auteur (BACHIR Mourtala, CNSEE) :\n\n" + err)

    def aide(self, *args):
        try:
            self._fenetre().aide()
        except Exception:
            err = traceback.format_exc()
            _journal(err)
            QMessageBox.critical(self.iface.mainWindow(), "GeoVecBM", err)

    def a_propos(self, *args):
        from . import geovecbm_core as core
        QMessageBox.about(self.iface.mainWindow(), "GeoVecBM",
                          "GeoVecBM v%s\nGéoréférencement et vectorisation de cartes"
                          "\n\nAuteur : BACHIR Mourtala (CNSEE)" % core.__version__)
