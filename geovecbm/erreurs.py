# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Messages d'erreur explicites (erreurs.py)
===============================================================================
 Auteur  : BACHIR Mourtala (CNSEE)

 RÔLE
 ----
 Transforme une erreur technique (exception Python, GDAL...) en un message
 clair : ce qui s'est passé, la cause la plus probable et ce qu'il faut
 faire pour corriger. Le détail technique reste disponible (bouton « Show
 Details... / Afficher les détails ») et est copié dans le journal des
 messages de QGIS (onglet « GeoVecBM »).
===============================================================================
"""
from __future__ import unicode_literals

import errno
import traceback

from qgis.PyQt.QtWidgets import QMessageBox

from . import geovecbm_auto as auto
from .compat import executer

TITRE = "GeoVecBM"


def _journal_qgis(texte, critique=True):
    try:
        from qgis.core import Qgis, QgsMessageLog
        if hasattr(Qgis, "MessageLevel"):
            niveau = Qgis.MessageLevel.Critical if critique else Qgis.MessageLevel.Warning
        else:
            niveau = Qgis.Critical if critique else Qgis.Warning
        QgsMessageLog.logMessage(texte, TITRE, niveau)
    except Exception:
        pass


def expliquer(exc, details=""):
    """(cause probable, [conseils]) : voir geovecbm_auto.expliquer_erreur."""
    return auto.expliquer_erreur(exc, details)


def afficher(parent, quoi, conseils=None, exc=None, details=None, grave=True, journal=None,
             conseils_auto=True):
    """Boîte de message : quoi (ce qui ne va pas), conseils (que faire),
    détail technique repliable."""
    tb = details or (traceback.format_exc() if exc is not None else "")
    cause = None
    if exc is not None:
        cause, auto = expliquer(exc, tb)
        if conseils_auto:
            deja = " ".join(conseils or []).lower()
            conseils = list(conseils or []) + [c for c in auto if c.lower()[:25] not in deja]
    texte = "<b>%s</b>" % ("%s" % quoi).replace("\n", "<br>")
    if cause:
        texte += "<br><br><i>Cause probable :</i> %s" % cause
    if conseils:
        texte += "<br><br><b>Que faire :</b><ul>%s</ul>" % "".join(
            "<li>%s</li>" % c for c in conseils)
    if journal is not None:
        journal("ERREUR : %s%s" % (quoi, (" - " + cause) if cause else ""))
        for c in conseils or []:
            journal("   -> %s" % c)
    if tb:
        _journal_qgis("%s\n%s\n%s" % (quoi, cause or "", tb), critique=grave)
    m = QMessageBox(parent)
    m.setWindowTitle(TITRE)
    m.setIcon(QMessageBox.Icon.Critical if hasattr(QMessageBox, "Icon") and grave
              else (QMessageBox.Icon.Warning if hasattr(QMessageBox, "Icon")
                    else (QMessageBox.Critical if grave else QMessageBox.Warning)))
    m.setText(texte)
    if tb:
        m.setDetailedText(tb)
    executer(m)


def avertir(parent, quoi, conseils=None, journal=None):
    """Erreur de saisie (pas d'exception) : message et marche à suivre."""
    afficher(parent, quoi, conseils, grave=False, journal=journal)
