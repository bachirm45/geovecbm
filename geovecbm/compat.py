# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Compatibilité Qt5 / Qt6 (compat.py)
===============================================================================
 Auteur  : BACHIR Mourtala (CNSEE)

 RÔLE
 ----
 QGIS 3 fonctionne avec Qt5 (PyQt5) et QGIS 4 avec Qt6 (PyQt6). Entre les
 deux, certaines classes ont changé de module (QAction est passée de
 QtWidgets à QtGui) et les constantes doivent être écrites avec leur
 « famille » (Qt.CursorShape.WaitCursor au lieu de Qt.WaitCursor).
 Ce module fournit ces éléments sous une forme valable dans les deux cas :
 l'extension s'installe et s'ouvre aussi bien dans QGIS 3 que dans QGIS 4.
===============================================================================
"""
from qgis.PyQt import QtCore, QtGui, QtWidgets

try:                                   # Qt6
    QAction = QtGui.QAction
except AttributeError:                 # Qt5
    QAction = QtWidgets.QAction


def E(classe, famille, nom):
    """Constante Qt valable en Qt5 et en Qt6 : E(Qt, "CursorShape", "WaitCursor")."""
    groupe = getattr(classe, famille, None)
    if groupe is not None and hasattr(groupe, nom):
        return getattr(groupe, nom)
    return getattr(classe, nom)


Qt = QtCore.Qt
# constantes utilisées par l'extension
ATTENTE = E(Qt, "CursorShape", "WaitCursor")
MAIN_OUVERTE = E(Qt, "CursorShape", "OpenHandCursor")
CROIX = E(Qt, "CursorShape", "CrossCursor")
HORIZONTAL = E(Qt, "Orientation", "Horizontal")
VERTICAL = E(Qt, "Orientation", "Vertical")
BOUTON_GAUCHE = E(Qt, "MouseButton", "LeftButton")
BOUTON_MILIEU = E(Qt, "MouseButton", "MiddleButton")
MAIN_FERMEE = E(Qt, "CursorShape", "ClosedHandCursor")
ANCRE_CENTRE = E(QtWidgets.QGraphicsView, "ViewportAnchor", "AnchorViewCenter")
TOUCHE_PLUS = E(Qt, "Key", "Key_Plus")
TOUCHE_MOINS = E(Qt, "Key", "Key_Minus")
TOUCHE_ESPACE = E(Qt, "Key", "Key_Space")
TEXTE_A_COTE = E(Qt, "ToolButtonStyle", "ToolButtonTextBesideIcon")
SANS_CADRE = E(QtWidgets.QFrame, "Shape", "NoFrame")
GARDER_PROPORTIONS = E(Qt, "AspectRatioMode", "KeepAspectRatio")
TRANSFO_RAPIDE = E(Qt, "TransformationMode", "FastTransformation")
TIRETS = E(Qt, "PenStyle", "DashLine")
HACHURES = E(Qt, "BrushStyle", "BDiagPattern")
EDITABLE = E(Qt, "ItemFlag", "ItemIsEditable")
BOUTON_MAX = E(Qt, "WindowType", "WindowMaximizeButtonHint")
BOUTON_MIN = E(Qt, "WindowType", "WindowMinimizeButtonHint")
FORMAT_RGB888 = E(QtGui.QImage, "Format", "Format_RGB888")
LISSAGE = E(QtGui.QPainter, "RenderHint", "SmoothPixmapTransform")
ANCRE_SOURIS = E(QtWidgets.QGraphicsView, "ViewportAnchor", "AnchorUnderMouse")
GLISSER_MAIN = E(QtWidgets.QGraphicsView, "DragMode", "ScrollHandDrag")
SANS_GLISSER = E(QtWidgets.QGraphicsView, "DragMode", "NoDrag")
IGNORER_ZOOM = E(QtWidgets.QGraphicsItem, "GraphicsItemFlag", "ItemIgnoresTransformations")
ETIRER = E(QtWidgets.QHeaderView, "ResizeMode", "Stretch")
INTERACTIF = E(QtWidgets.QHeaderView, "ResizeMode", "Interactive")
LIGNES = E(QtWidgets.QAbstractItemView, "SelectionBehavior", "SelectRows")
TOUCHE_ECHAP = E(Qt, "Key", "Key_Escape")
TOUCHE_ENTREE = E(Qt, "Key", "Key_Enter")
TOUCHE_RETOUR = E(Qt, "Key", "Key_Return")
ALIGNE_CENTRE = E(Qt, "AlignmentFlag", "AlignCenter")
FORMAT_GRIS8 = E(QtGui.QImage, "Format", "Format_Grayscale8")
OK_ANNULER = (E(QtWidgets.QDialogButtonBox, "StandardButton", "Ok") |
              E(QtWidgets.QDialogButtonBox, "StandardButton", "Cancel"))
OUI = E(QtWidgets.QMessageBox, "StandardButton", "Yes")
NON = E(QtWidgets.QMessageBox, "StandardButton", "No")


def position_souris(ev):
    """Position d'un événement souris (QPoint), en Qt5 comme en Qt6."""
    if hasattr(ev, "position"):
        return ev.position().toPoint()
    return ev.pos()


def octets_qimage(img):
    """Contenu d'une QImage en tableau numpy (lignes, octets par ligne)."""
    import numpy as np
    ptr = img.constBits()
    n = img.sizeInBytes() if hasattr(img, "sizeInBytes") else img.byteCount()
    try:
        ptr.setsize(n)
    except AttributeError:
        pass
    a = np.frombuffer(ptr, dtype=np.uint8, count=n) if not isinstance(ptr, (bytes, bytearray)) \
        else np.frombuffer(ptr, dtype=np.uint8)
    return a.reshape(img.height(), img.bytesPerLine()).copy()


def executer(dialogue):
    """Ouvre une fenêtre modale (exec_ en Qt5, exec en Qt6)."""
    f = getattr(dialogue, "exec", None) or getattr(dialogue, "exec_")
    return f()
