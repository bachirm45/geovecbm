# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Boîte à outils Python pour ArcGIS (GeoVecBM.pyt)
===============================================================================
 Auteur      : BACHIR Mourtala (CNSEE)
 Version     : 2.5 - décembre 2026
 Compatible  : ArcGIS Pro 2.x / 3.x (Python 3) et ArcMap 10.1 à 10.8
               (Python 2.7). Licence Basic suffisante ; Spatial Analyst
               n'est pas nécessaire.

 RÔLE DE LA BOÎTE À OUTILS
 -------------------------
 Deux tâches, avec le moins de saisie possible :
   1. Géoréférencer une carte image (PNG, JPEG, TIFF, IMG, BMP, GIF...) :
      automatiquement (calage existant repris, ou cadre gradué lu :
      étiquettes 2°13'30"E, 13°21'N, 416000... lues par reconnaissance de
      caractères) ou par 5 points d'appui (degrés, DMS ou mètres UTM).
   2. Vectoriser la carte : pour les polygones, l'utilisateur dessine dans
      la fenêtre de l'outil une zone d'entraînement par unité (champ UNITE) ;
      seules ces unités sont vectorisées. Points et lignes sont extraits
      automatiquement. Légende, cadre, échelle et textes sont exclus
      automatiquement.
 Même moteur de calcul que l'extension QGIS GeoVecBM du même auteur
 (geovecbm_core.py et geovecbm_auto.py, à garder dans le même dossier que
 ce fichier).

 LES FENÊTRES (OUTILS)
 ---------------------
   0. Notice d'utilisation
   1. Géoréférencer la carte (automatique ou 5 points d'appui)
   2. Vectoriser la carte (zones d'entraînement par unité)
   Outils complémentaires : A. Préparer la carte (repère pixel, pour lire
   colonne et ligne des points d'appui) ; B. Détecter les couleurs ;
   C. Prélever une couleur ; D. Points depuis le carroyage (saisie
   manuelle) ; E. Géoréférencer avec un fichier de points ; F. Extraction
   automatique sans zones.
 L'aide de chaque paramètre s'affiche dans la fenêtre de l'outil (fichiers
 GeoVecBM.<outil>.pyt.xml placés à côté de ce fichier).

 CONVENTION
 ----------
 Positions dans l'image en (colonne, ligne), origine au coin supérieur
 gauche. Une ligne saisie négative (valeur Y lue sur la carte préparée par
 l'outil 1) est automatiquement prise en valeur absolue.
===============================================================================
"""
from __future__ import division, print_function, unicode_literals

import io
import os
import shutil
import subprocess
import sys

import arcpy
import numpy as np

_DOSSIER = os.path.dirname(os.path.abspath(__file__))
if _DOSSIER not in sys.path:
    sys.path.insert(0, _DOSSIER)
import geovecbm_core as core  # noqa: E402
import geovecbm_auto as auto  # noqa: E402

AUTEUR = "BACHIR Mourtala (CNSEE)"
EXT_MONDE = {".png": ".pgw", ".jpg": ".jgw", ".jpeg": ".jgw", ".tif": ".tfw",
             ".tiff": ".tfw", ".bmp": ".bpw", ".gif": ".gfw", ".img": ".igw",
             ".jp2": ".j2w"}
MONDE_PIXEL = "1.0\n0.0\n0.0\n-1.0\n0.5\n-0.5\n"   # X = colonne, Y = - ligne

TYPES_COORD = ["Automatique (selon les valeurs saisies)",
               "Géographiques - degrés (WGS 84)",
               "UTM WGS 84 - mètres (préciser la zone)",
               "Autre système (choisir ci-dessous)"]
TYPES_SORTIE = ["UTM automatique (zone du site)",
                "Identique aux points de calage",
                "Géographiques - degrés (WGS 84)",
                "Autre système (choisir ci-dessous)"]

NOTICE = """
NOTICE D'UTILISATION - GeoVecBM v2 (auteur : BACHIR Mourtala, CNSEE)

TÂCHE 1 - Outil « 1. Géoréférencer la carte »
  Donnez la carte. Mode Automatique (par défaut) :
   - image déjà calée (GeoTIFF, fichier monde) : calage repris ;
   - sinon le cadre et ses graduations sont repérés et les étiquettes lues
     (Tesseract s'il est installé, sinon lecteur intégré) : points de
     calage aux croisements du carroyage, transformation d'ordre 2.
  Mode Points d'appui (carte sans cadre gradué) : outil « A. Préparer la
  carte », ajoutez la copie _pixels à la carte, relevez colonne et ligne
  (barre d'état : X = colonne, Y = - ligne) de 5 points connus (4 coins et
  le centre) et saisissez-les avec leurs coordonnées (2.225 ; 2°13'30"E ;
  313500). Type de coordonnées : Automatique (degrés ou mètres reconnus).
  Résultat : <carte>_georef.tif (+ fichier .geovecbm.json du calage).

TÂCHE 2 - Outil « 2. Vectoriser la carte »
  Ajoutez la carte géoréférencée à la carte ArcGIS, ouvrez l'outil :
   - Carte : la carte géoréférencée ;
   - Zones d'entraînement : cliquez sur le crayon, dessinez sur la carte
     une zone à l'intérieur de chaque unité à vectoriser (sol, fleuve,
     habitations...), puis tapez son nom dans la colonne UNITE. Plusieurs
     zones peuvent porter le même nom. Seules ces unités sont vectorisées.
     Sans zone : polygones automatiques d'après les couleurs ;
   - Points / Lignes : extraction automatique (cochés par défaut) ;
   - Dossier et système de sortie (UTM automatique conseillé).
  Résultats : Polygones.shp (CLASSE = unité, SURF_HA, PERIM_M),
  Bilan_unites.csv (surfaces, %), Lignes.shp, Points.shp.

RÉGLAGES AVANCÉS (outil 2) : voisinage (10 px, l'augmenter pour des
hachures larges), tolérance (2,5 : l'augmenter si une unité a des vides, la
diminuer si elle déborde), surface minimale, trous comblés, épaisseur des
lignes, taille des symboles ponctuels, zones à exclure supplémentaires.
"""


# =============================================================================
# Fonctions utilitaires communes aux outils
# =============================================================================
def msg(texte):
    arcpy.AddMessage(texte)


def chemin_raster(valeur):
    """Chemin du fichier image désigné par un paramètre raster."""
    try:
        return arcpy.Describe(valeur).catalogPath
    except Exception:
        return "%s" % valeur


EXT_ARCGIS = (".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".img", ".jp2")


def lire_image_rvb(chemin):
    """Lit la carte en tableau (lignes, colonnes, 3) d'octets, quel que soit
    son format : PIL (PNG, JPG/JPEG, BMP, GIF, TIFF, WEBP, palette,
    transparence sur fond blanc), puis arcpy (IMG, JP2, ECW, TIFF 16 bits...)."""
    if not os.path.isfile(chemin):
        raise IOError(2, "Fichier introuvable", chemin)
    erreurs = []
    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        im = Image.open(chemin)
        if im.mode in ("RGBA", "LA", "P", "PA"):
            im = im.convert("RGBA")
            a = np.array(im).astype(np.float32)
            al = a[:, :, 3:4] / 255.0
            return (a[:, :, :3] * al + 255.0 * (1 - al)).clip(0, 255).astype(np.uint8)
        if im.mode in ("RGB", "L", "CMYK", "YCbCr", "1"):
            return np.array(im.convert("RGB"))
    except MemoryError:
        raise
    except Exception as e:
        erreurs.append("PIL : %s" % e)
    try:
        a = arcpy.RasterToNumPyArray(chemin)
        if a.ndim == 3 and a.shape[0] >= 3:
            return _octets(np.dstack([a[0], a[1], a[2]]))
        if a.ndim == 2:
            g = _octets(a)
            return np.dstack([g, g, g])
    except MemoryError:
        raise
    except Exception as e:
        erreurs.append("ArcGIS : %s" % e)
    raise ValueError("Impossible d'ouvrir l'image « %s » : format non reconnu ou fichier abîmé (%s)"
                     % (os.path.basename(chemin), " ; ".join(erreurs)))


def preparer_image_arc(src, rgb, dossier=None):
    """Copie TIFF de travail pour les formats qu'ArcGIS ne lit pas (WEBP...)
    ou les images transparentes / à palette ; sinon l'original."""
    if os.path.splitext(src)[1].lower() in EXT_ARCGIS:
        try:
            from PIL import Image
            if Image.open(src).mode in ("RGB", "L"):
                return src
        except Exception:
            return src
    from PIL import Image
    sortie = os.path.join(dossier or arcpy.env.scratchFolder,
                          os.path.splitext(os.path.basename(src))[0] + "_image_travail.tif")
    Image.fromarray(rgb).save(sortie, compression="tiff_lzw")
    return sortie


def _octets(a):
    if a.dtype == np.uint8:
        return a
    a = a.astype(np.float64)
    lo, hi = np.percentile(a, 0.5), np.percentile(a, 99.5)
    return ((a - lo) / max(hi - lo, 1e-9) * 255).clip(0, 255).astype(np.uint8)


def sr_depuis(valeur, texte=None):
    """SpatialReference depuis la valeur d'un paramètre « système de
    coordonnées » (objet, code EPSG, nom ou chaîne WKT/ESRI)."""
    if isinstance(valeur, arcpy.SpatialReference):
        return valeur
    t = ("%s" % (texte if texte is not None else valeur)).strip()
    if t.upper().startswith("EPSG:"):
        t = t[5:]
    try:
        return arcpy.SpatialReference(int(t))
    except (ValueError, RuntimeError):
        pass
    s = arcpy.SpatialReference()
    s.loadFromString(t)
    return s


def est_geographique(sr):
    return ("%s" % sr.type).lower().startswith("geo")


def meme_systeme(a, b):
    if a.factoryCode and b.factoryCode:
        return a.factoryCode == b.factoryCode
    return a.name == b.name


def valeurs_table(parametre):
    """Lignes d'une table de valeurs (liste de listes), vide si non renseignée."""
    try:
        v = parametre.values
    except Exception:
        v = None
    return v or []


def _ligne(v):
    return abs(float(("%s" % v).replace(",", ".")))


def points_de_calage(p_table, p_csv):
    """Points de calage saisis dans la table et/ou lus dans un CSV."""
    pts = []
    for r in valeurs_table(p_table):
        pts.append((float(("%s" % r[0]).replace(",", ".")), _ligne(r[1]),
                    core.lire_coordonnee(r[2]), core.lire_coordonnee(r[3])))
    if p_csv.valueAsText:
        pts += [(p[0], abs(p[1]), p[2], p[3]) for p in core.lire_points_csv(p_csv.valueAsText)]
    return pts


def classes_legende(p_table, p_csv):
    cl = []
    for r in valeurs_table(p_table):
        comb = r[6] if len(r) > 6 and ("%s" % r[6]).strip() not in ("", "None", "#") else None
        cl.append(core.Classe(r[0], (r[1], r[2], r[3]), r[4] or 40, r[5] or "Automatique", comb))
    if p_csv.valueAsText:
        cl += core.lire_classes_csv(p_csv.valueAsText)
    return cl


def masques(p_table, p_csv, p_entites):
    m = []
    for r in valeurs_table(p_table):
        c0, l0, c1, l1 = float(r[0]), _ligne(r[1]), float(r[2]), _ligne(r[3])
        m.append((min(c0, c1), min(l0, l1), max(c0, c1), max(l0, l1)))
    if p_csv.valueAsText:
        m += [(a, abs(b), c, abs(d)) for a, b, c, d in core.lire_masques_csv(p_csv.valueAsText)]
    if p_entites.valueAsText:
        # rectangles dessinés sur la carte préparée (repère pixel : Y = - ligne)
        with arcpy.da.SearchCursor(p_entites.valueAsText, ["SHAPE@"]) as cur:
            for (g,) in cur:
                e = g.extent
                m.append((e.XMin, -e.YMax, e.XMax, -e.YMin))
    return m


def ecrire_fichier_monde(chemin_image, contenu):
    ext = os.path.splitext(chemin_image)[1].lower()
    monde = os.path.splitext(chemin_image)[0] + EXT_MONDE.get(ext, ".wld")
    with io.open(monde, "w", encoding="ascii") as f:
        f.write(contenu)
    return monde


def ecrire_prj(chemin, sr):
    with io.open(os.path.splitext(chemin)[0] + ".prj", "w", encoding="utf-8") as f:
        f.write("%s" % sr.exportToString())


def nom_fichier(nom):
    rep = {"à": "a", "â": "a", "é": "e", "è": "e", "ê": "e", "ë": "e", "î": "i",
           "ï": "i", "ô": "o", "ù": "u", "û": "u", "ç": "c", "É": "E", "'": "_", "’": "_"}
    s = "".join(rep.get(ch, ch) for ch in nom)
    s = "".join(ch if (ch.isalnum() and ord(ch) < 128) else "_" for ch in s)
    while "__" in s:
        s = s.replace("__", "_")
    return s.strip("_")[:50] or "classe"


def param(nom, libelle, type_, direction="Input", obligatoire=True, multi=False,
          categorie=None):
    if obligatoire == "Derived":
        genre = "Derived"
    else:
        genre = "Required" if obligatoire else "Optional"
    p = arcpy.Parameter(name=nom, displayName=libelle, datatype=type_,
                        parameterType=genre, direction=direction, multiValue=multi)
    if categorie:
        p.category = categorie
    return p


def par_nom(parametres):
    return dict((p.name, p) for p in parametres)


# --- paramètres « points de calage » communs aux outils 4 et 5 ---------------
def params_points():
    t = param("points", "Points de calage (colonne, ligne, X ou longitude, Y ou latitude)",
              "GPValueTable", obligatoire=False)
    t.columns = [["GPDouble", "Colonne"], ["GPDouble", "Ligne"],
                 ["GPString", "X / Longitude / Est"], ["GPString", "Y / Latitude / Nord"]]
    c = param("points_csv", "ou fichier CSV des points de calage (colonne;ligne;X;Y)",
              "DEFile", obligatoire=False)
    c.filter.list = ["csv", "txt"]
    ty = param("type_coord", "Type des coordonnées des points de calage", "GPString")
    ty.filter.type = "ValueList"
    ty.filter.list = TYPES_COORD
    ty.value = TYPES_COORD[0]
    z = param("zone_utm", "Zone UTM (Niger : 31 ouest, 32 centre, 33 est)", "GPLong",
              obligatoire=False)
    z.filter.type = "Range"
    z.filter.list = [1, 60]
    z.value = 31
    h = param("hemisphere", "Hémisphère UTM", "GPString", obligatoire=False)
    h.filter.type = "ValueList"
    h.filter.list = ["Nord", "Sud"]
    h.value = "Nord"
    s = param("scr_points", "Système des points (si « Autre système »)",
              "GPCoordinateSystem", obligatoire=False)
    tr = param("transformation", "Transformation", "GPString")
    tr.filter.type = "ValueList"
    tr.filter.list = ["Affine (ordre 1)", "Polynomiale (ordre 2)"]
    tr.value = "Affine (ordre 1)"
    return [t, c, ty, z, h, s, tr]


def lire_points_parametres(P):
    """Points lus sans erreur bloquante (pour la validation des fenêtres)."""
    try:
        return points_de_calage(P["points"], P["points_csv"])
    except Exception:
        return []


def systeme_points(P, points):
    """Système des points de calage selon le type choisi : (SpatialReference, texte)."""
    choix = P["type_coord"].valueAsText or TYPES_COORD[0]
    zone = int(P["zone_utm"].value or 31)
    hem = P["hemisphere"].valueAsText or "Nord"
    if choix == TYPES_COORD[0]:
        geo = core.coordonnees_geographiques(points)
        if geo is None:
            raise arcpy.ExecuteError("Aucun point de calage.")
        if geo:
            return arcpy.SpatialReference(4326), "coordonnées détectées en degrés : WGS 84 (EPSG:4326)"
        e = core.epsg_utm(zone, hem)
        return arcpy.SpatialReference(e), ("coordonnées détectées en mètres : WGS 84 / UTM "
                                           "zone %d%s (EPSG:%d)" % (zone, hem[0], e))
    if choix == TYPES_COORD[1]:
        return arcpy.SpatialReference(4326), "WGS 84 géographique (EPSG:4326)"
    if choix == TYPES_COORD[2]:
        e = core.epsg_utm(zone, hem)
        return arcpy.SpatialReference(e), "WGS 84 / UTM zone %d%s (EPSG:%d)" % (zone, hem[0], e)
    if not P["scr_points"].valueAsText:
        raise arcpy.ExecuteError("Choisissez le système des points de calage.")
    sr = sr_depuis(P["scr_points"].value, P["scr_points"].valueAsText)
    return sr, sr.name


def maj_points(P):
    """Active ou grise zone, hémisphère et système selon le type choisi."""
    choix = P["type_coord"].valueAsText or TYPES_COORD[0]
    P["zone_utm"].enabled = choix in (TYPES_COORD[0], TYPES_COORD[2])
    P["hemisphere"].enabled = choix in (TYPES_COORD[0], TYPES_COORD[2])
    P["scr_points"].enabled = choix == TYPES_COORD[3]


def messages_points(P):
    """Contrôle de cohérence affiché dans la fenêtre avant l'exécution."""
    pts = lire_points_parametres(P)
    if not pts:
        return
    choix = P["type_coord"].valueAsText or TYPES_COORD[0]
    if choix == TYPES_COORD[0]:
        return
    if choix == TYPES_COORD[3]:
        if not P["scr_points"].valueAsText:
            P["scr_points"].setErrorMessage("Choisissez un système pour « Autre système ».")
            return
        try:
            geo_scr = est_geographique(sr_depuis(P["scr_points"].value, P["scr_points"].valueAsText))
        except Exception:
            return
    else:
        geo_scr = choix == TYPES_COORD[1]
    err = core.controler_coordonnees(pts, geo_scr)
    if err:
        P["type_coord"].setErrorMessage(err)


def transformation_parametres(P):
    """Lit les points, détermine leur système, contrôle et ajuste."""
    pts = points_de_calage(P["points"], P["points_csv"])
    ordre = 1 if (P["transformation"].valueAsText or "Affine").startswith("Affine") else 2
    sr, texte = systeme_points(P, pts)
    err = core.controler_coordonnees(pts, est_geographique(sr))
    if err:
        raise arcpy.ExecuteError(err)
    t = core.Transformation(ordre).ajuster(pts)
    return t, sr, texte


def systeme_sortie(P, sr_points, t, largeur, hauteur):
    """Système des fichiers de forme selon le choix de l'utilisateur."""
    choix = P["type_sortie"].valueAsText or TYPES_SORTIE[0]
    if choix == TYPES_SORTIE[1]:
        return sr_points
    if choix == TYPES_SORTIE[2]:
        return arcpy.SpatialReference(4326)
    if choix == TYPES_SORTIE[3]:
        if not P["scr_sortie"].valueAsText:
            raise arcpy.ExecuteError("Choisissez le système de sortie.")
        return sr_depuis(P["scr_sortie"].value, P["scr_sortie"].valueAsText)
    # UTM automatique : zone du centre de la carte
    cx, cy = t.appliquer_point(largeur / 2.0, hauteur / 2.0)
    pc = arcpy.PointGeometry(arcpy.Point(cx, cy), sr_points).projectAs(arcpy.SpatialReference(4326))
    return arcpy.SpatialReference(core.zone_utm_epsg(pc.firstPoint.X, pc.firstPoint.Y))


# =============================================================================
# Boîte à outils
# =============================================================================
class Toolbox(object):
    def __init__(self):
        self.label = "GeoVecBM"
        self.alias = "geovecbm"
        self.description = ("Géoréférencement automatique (cadre gradué) ou par 5 points d'appui "
                            "de cartes images, puis vectorisation : polygones par zones "
                            "d'entraînement, points et lignes automatiques. Auteur : " + AUTEUR)
        self.tools = [Notice, GeoreferencerAuto, VectoriserCarte, PreparerCarte,
                      DetecterCouleurs, PreleverCouleur, Carroyage, Georeferencer, Vectoriser]


class _Outil(object):
    """Base commune : licence, validation par défaut."""
    canRunInBackground = False

    def isLicensed(self):
        return True

    def updateParameters(self, parametres):
        return

    def updateMessages(self, parametres):
        return


# -----------------------------------------------------------------------------
# Outil 0 - Notice
# -----------------------------------------------------------------------------
class Notice(_Outil):
    """FENÊTRE 0 - Affiche dans les messages la marche à suivre complète."""

    def __init__(self):
        self.label = "0. Notice d'utilisation (à lire d'abord)"
        self.description = ("Affiche la marche à suivre complète de GeoVecBM, étape par "
                            "étape, dans la fenêtre des messages. " + AUTEUR)

    def getParameterInfo(self):
        return []

    def execute(self, parametres, messages):
        for ligne in NOTICE.strip().split("\n"):
            msg(ligne)


# -----------------------------------------------------------------------------
# Outil 1 - Préparer la carte (repère pixel)
# -----------------------------------------------------------------------------
class PreparerCarte(_Outil):
    """FENÊTRE 1 - Copie la carte avec un fichier de calage « pixel »."""

    def __init__(self):
        self.category = "Outils complémentaires"
        self.label = "A. Préparer la carte (repère pixel, pour les points d'appui)"
        self.description = ("Copie la carte avec un fichier de calage en pixels : la barre d'état "
                            "d'ArcGIS affiche alors X = colonne et Y = - ligne. Relevez-y les "
                            "points de calage, les graduations du cadre, les couleurs (outil "
                            "Identifier) et dessinez les zones à masquer. " + AUTEUR)

    def getParameterInfo(self):
        return [param("image", "Carte à traiter (PNG, JPEG, TIFF, IMG, BMP...)", "DERasterDataset"),
                param("dossier", "Dossier de travail", "DEFolder"),
                param("sortie", "Carte en repère pixel", "DERasterDataset", "Output", "Derived")]

    def execute(self, parametres, messages):
        src = chemin_raster(parametres[0].valueAsText)
        base, ext = os.path.splitext(os.path.basename(src))
        dst = os.path.join(parametres[1].valueAsText, base + "_pixels" + ext)
        shutil.copyfile(src, dst)
        ecrire_fichier_monde(dst, MONDE_PIXEL)
        parametres[2].value = dst
        msg("Carte préparée : %s" % dst)
        msg("Ajoutez-la à la carte (sans système de coordonnées). Barre d'état : "
            "X = colonne, Y = - ligne. Les lignes peuvent être saisies en négatif.")
        msg("Masques : créez une classe d'entités polygones sans système, dessinez des "
            "rectangles sur la légende, le titre et le cartouche, puis donnez-la aux outils 2 et 6.")


# -----------------------------------------------------------------------------
# Outil 2 - Prélever une couleur
# -----------------------------------------------------------------------------
class PreleverCouleur(_Outil):
    """FENÊTRE 2 - Couleur médiane (5 x 5 pixels) et ajout au CSV des classes."""

    def __init__(self):
        self.category = "Outils complémentaires"
        self.label = "C. Prélever une couleur sur la carte"
        self.description = ("Donne la couleur RVB médiane autour d'une position (colonne, ligne) "
                            "de la carte et peut l'ajouter, avec un nom, au fichier CSV des "
                            "couleurs (pour nommer une couleur ou en ajouter une que la détection "
                            "automatique n'a pas retenue). " + AUTEUR)

    def getParameterInfo(self):
        typ = param("type", "Type de la classe", "GPString", obligatoire=False)
        typ.filter.type = "ValueList"
        typ.filter.list = list(core.TYPES_CLASSE)
        typ.value = "Automatique"
        tol = param("tolerance", "Tolérance de couleur (30 à 60)", "GPDouble", obligatoire=False)
        tol.value = 45
        csv = param("csv", "Fichier CSV des classes à compléter (créé s'il n'existe pas)",
                    "DEFile", obligatoire=False)
        csv.filter.list = ["csv"]
        return [param("image", "Carte d'origine", "DERasterDataset"),
                param("colonne", "Colonne", "GPDouble"),
                param("ligne", "Ligne (Y négatif accepté)", "GPDouble"),
                param("nom", "Nom de la classe", "GPString", obligatoire=False),
                typ, tol, csv]

    def execute(self, parametres, messages):
        P = par_nom(parametres)
        rgb = lire_image_rvb(chemin_raster(P["image"].valueAsText))
        c, l = float(P["colonne"].value), abs(float(P["ligne"].value))
        col = core.couleur_mediane(rgb, c, l, 2)
        msg("Couleur médiane en colonne %.1f, ligne %.1f : R=%d  G=%d  B=%d"
            % (c, l, col[0], col[1], col[2]))
        nom, chemin = P["nom"].valueAsText, P["csv"].valueAsText
        if nom and chemin:
            cl = core.lire_classes_csv(chemin) if os.path.exists(chemin) else []
            cl.append(core.Classe(nom, col, P["tolerance"].value or 40,
                                  P["type"].valueAsText or "Automatique"))
            core.ecrire_classes_csv(chemin, cl)
            msg("Classe « %s » ajoutée à %s (%d classes)." % (nom, chemin, len(cl)))
        elif nom or chemin:
            arcpy.AddWarning("Pour ajouter la classe au CSV, renseignez à la fois le nom et le fichier.")


# -----------------------------------------------------------------------------
# Outil 3 - Points de calage depuis le carroyage
# -----------------------------------------------------------------------------
class Carroyage(_Outil):
    """FENÊTRE 3 - Croisements des méridiens et parallèles gradués."""

    def __init__(self):
        self.category = "Outils complémentaires"
        self.label = "D. Points de calage depuis le carroyage (saisie manuelle)"
        self.description = ("Pour une carte qui ne porte que des graduations sur son cadre : "
                            "indiquez pour chaque méridien ses graduations du haut et du bas, et "
                            "pour chaque parallèle celles de gauche et de droite (ou les lignes "
                            "X / Y d'un quadrillage UTM). Les croisements donnent les points de "
                            "calage. " + AUTEUR)

    def getParameterInfo(self):
        t = param("graduations", "Graduations (type, col 1, lig 1, col 2, lig 2, valeur)",
                  "GPValueTable")
        t.columns = [["GPString", "Type (Méridien ou X / Parallèle ou Y)"],
                     ["GPDouble", "Colonne 1"], ["GPDouble", "Ligne 1"],
                     ["GPDouble", "Colonne 2"], ["GPDouble", "Ligne 2"],
                     ["GPString", "Valeur (2°13'30\"E, 13°21'0\"N, 313500...)"]]
        try:
            t.filters[0].type = "ValueList"
            t.filters[0].list = ["Méridien", "Parallèle"]
        except Exception:
            pass
        out = param("csv", "Fichier CSV des points de calage", "DEFile", "Output")
        out.filter.list = ["csv"]
        return [t, out]

    def execute(self, parametres, messages):
        mer, par = [], []
        for r in valeurs_table(parametres[0]):
            ligne = ((float(r[1]), _ligne(r[2])), (float(r[3]), _ligne(r[4])),
                     core.lire_coordonnee(r[5]))
            typ = ("%s" % r[0]).strip().lower()
            (mer if typ.startswith("m") or typ.startswith("x") else par).append(ligne)
        if not mer or not par:
            raise arcpy.ExecuteError("Il faut au moins un méridien (ou ligne X) et un parallèle "
                                     "(ou ligne Y).")
        pts = core.intersections_carroyage(mer, par)
        core.ecrire_points_csv(parametres[1].valueAsText, pts)
        geo = core.coordonnees_geographiques(pts)
        msg("%d méridiens x %d parallèles = %d points de calage écrits dans %s"
            % (len(mer), len(par), len(pts), parametres[1].valueAsText))
        msg("Coordonnées reconnues : %s" % ("degrés (géographiques)" if geo else "mètres (UTM ou projection)"))
        for i, p in enumerate(pts):
            msg("  P%-3d col=%8.1f lig=%8.1f  X=%.6f  Y=%.6f" % ((i + 1,) + tuple(p)))


# -----------------------------------------------------------------------------
# Outil 4 - Géoréférencer
# -----------------------------------------------------------------------------
class Georeferencer(_Outil):
    """FENÊTRE 4 - Ajuste la transformation et écrit la carte calée."""

    def __init__(self):
        self.category = "Outils complémentaires"
        self.label = "E. Géoréférencer avec un fichier de points (avancé)"
        self.description = ("Ajuste une transformation affine (au moins 3 points) ou polynomiale "
                            "d'ordre 2 (au moins 6 points) sur les points de calage, en degrés, "
                            "en UTM ou dans tout autre système. Affiche les résidus et le RMS et "
                            "écrit la carte géoréférencée (GeoTIFF + fichier de calage + .prj). "
                            + AUTEUR)

    def getParameterInfo(self):
        p = [param("image", "Carte d'origine (non géoréférencée)", "DERasterDataset")]
        p += params_points()
        p.append(param("sortie", "Carte géoréférencée en sortie (.tif)", "DERasterDataset", "Output"))
        return p

    def updateParameters(self, parametres):
        maj_points(par_nom(parametres))

    def updateMessages(self, parametres):
        messages_points(par_nom(parametres))

    def execute(self, parametres, messages):
        P = par_nom(parametres)
        src = chemin_raster(P["image"].valueAsText)
        t, sr, texte = transformation_parametres(P)
        msg("Système des points de calage : %s" % texte)
        msg(t.rapport("degré" if est_geographique(sr) else "m"))
        sortie = P["sortie"].valueAsText
        if not os.path.splitext(sortie)[1]:
            sortie += ".tif"
        base, ext = os.path.splitext(os.path.basename(src))
        tmp = os.path.join(arcpy.env.scratchFolder, base + "_cv_tmp" + ext)
        shutil.copyfile(src, tmp)
        if t.ordre == 1:
            ecrire_fichier_monde(tmp, t.fichier_monde())     # copie exacte des pixels
            ecrire_prj(tmp, sr)
            arcpy.CopyRaster_management(tmp, sortie)
        else:
            ecrire_fichier_monde(tmp, MONDE_PIXEL)            # déformation par Warp
            source = ";".join("'%r %r'" % (p[0], -p[1]) for p in t.points)
            cible = ";".join("'%r %r'" % (p[2], p[3]) for p in t.points)
            arcpy.Warp_management(tmp, source, cible, sortie, "POLYORDER2", "NEAREST")
        arcpy.DefineProjection_management(sortie, sr)
        if t.ordre == 1 and os.path.splitext(sortie)[1].lower() in EXT_MONDE:
            ecrire_fichier_monde(sortie, t.fichier_monde())
        msg("Carte géoréférencée : %s" % sortie)


# -----------------------------------------------------------------------------
# Outil - Détecter les couleurs
# -----------------------------------------------------------------------------
def params_masques(categorie=None):
    mt = param("masques", "Zones exclues (col 0, lig 0, col 1, lig 1)", "GPValueTable",
               obligatoire=False, categorie=categorie)
    mt.columns = [["GPDouble", "Colonne 0"], ["GPDouble", "Ligne 0"],
                  ["GPDouble", "Colonne 1"], ["GPDouble", "Ligne 1"]]
    mc = param("masques_csv", "ou fichier CSV des masques", "DEFile", obligatoire=False,
               categorie=categorie)
    mc.filter.list = ["csv", "txt"]
    me = param("masques_entites", "ou rectangles dessinés sur la carte en repère pixel",
               "GPFeatureLayer", obligatoire=False, categorie=categorie)
    return [mt, mc, me]


class DetecterCouleurs(_Outil):
    """FENÊTRE - Détection automatique des couleurs de la carte (sans légende)."""

    def __init__(self):
        self.category = "Outils complémentaires"
        self.label = "B. Détecter les couleurs de la carte"
        self.description = ("Analyse la carte (hors zones masquées) et liste ses couleurs : "
                            "Couleur 01, Couleur 02... avec leur valeur RVB. Le fichier CSV "
                            "produit peut être modifié (noms, type imposé, Ignorer) puis donné à "
                            "l'outil d'extraction. Cette étape est facultative : sans fichier, "
                            "l'extraction détecte elle-même les couleurs. " + AUTEUR)

    def getParameterInfo(self):
        p = [param("image", "Carte d'origine", "DERasterDataset")]
        p += params_masques()
        tol = param("tolerance", "Tolérance des couleurs (écart RVB, 20 à 60)", "GPLong",
                    obligatoire=False)
        tol.value = core.PARAMETRES_AUTO["tolerance_palette"]
        fond = param("ignorer_fond", "Ignorer la couleur de fond (claire dominante)",
                     "GPBoolean", obligatoire=False)
        fond.value = True
        out = param("csv", "Fichier CSV des couleurs détectées", "DEFile", "Output")
        out.filter.list = ["csv"]
        return p + [tol, fond, out]

    def execute(self, parametres, messages):
        P = par_nom(parametres)
        rgb = lire_image_rvb(chemin_raster(P["image"].valueAsText))
        mq = masques(P["masques"], P["masques_csv"], P["masques_entites"])
        cl = core.detecter_palette(rgb, mq, int(P["tolerance"].value or 40),
                                   core.PARAMETRES_AUTO["pixels_min_couleur"],
                                   P["ignorer_fond"].value not in (False, "false"))
        core.ecrire_classes_csv(P["csv"].valueAsText, cl)
        msg("%d couleurs détectées (fichier %s) :" % (len(cl), P["csv"].valueAsText))
        for c in cl:
            msg("   %-24s %s  RVB (%d, %d, %d)  %s" % ((c.nom, core.couleur_hex(c.rgb)) + c.rgb + (c.type,)))
        msg("Vous pouvez ouvrir ce fichier (Excel, Bloc-notes) pour renommer les couleurs, "
            "imposer un type (Polygone, Ligne, Point) ou mettre « Ignorer » sur le texte.")


# -----------------------------------------------------------------------------
# Outil - Extraire les points, lignes et polygones
# -----------------------------------------------------------------------------
class Vectoriser(_Outil):
    """FENÊTRE - Extraction automatique des points, lignes et polygones."""

    def __init__(self):
        self.category = "Outils complémentaires"
        self.label = "F. Extraction automatique sans zones (avancé)"
        self.description = ("Produit les fichiers de forme de tout ce que contient la carte, sans "
                            "légende : les couleurs sont détectées et chaque objet est reconnu "
                            "par sa forme (symbole = point, trait = ligne réduite à son axe, "
                            "aplat, hachure ou pointillé = polygone). Résultats : Polygones.shp, "
                            "Lignes.shp, Points.shp et Palette_couleurs.csv. " + AUTEUR)

    def getParameterInfo(self):
        p = [param("image", "Carte d'origine (non géoréférencée)", "DERasterDataset")]
        for q in params_points():
            q.category = "1 - Calage"
            p.append(q)
        cl = param("classes", "Couleurs imposées (facultatif : nom, R, G, B, tolérance, type)",
                   "GPValueTable", obligatoire=False, categorie="2 - Couleurs (facultatif)")
        cl.columns = [["GPString", "Nom"], ["GPLong", "R"], ["GPLong", "G"], ["GPLong", "B"],
                      ["GPDouble", "Tolérance"],
                      ["GPString", "Type (Automatique / Polygone / Ligne / Point / Ignorer)"]]
        try:
            cl.filters[5].type = "ValueList"
            cl.filters[5].list = list(core.TYPES_CLASSE)
        except Exception:
            pass
        clc = param("classes_csv", "ou fichier CSV des couleurs (outil 2)", "DEFile",
                    obligatoire=False, categorie="2 - Couleurs (facultatif)")
        clc.filter.list = ["csv", "txt"]
        p += [cl, clc] + params_masques("3 - Masques")
        d = param("dossier", "Dossier de sortie des fichiers de forme", "DEFolder")
        ts = param("type_sortie", "Système des fichiers de sortie", "GPString")
        ts.filter.type = "ValueList"
        ts.filter.list = TYPES_SORTIE
        ts.value = TYPES_SORTIE[0]
        s = param("scr_sortie", "Système de sortie (si « Autre système »)", "GPCoordinateSystem",
                  obligatoire=False)
        pre = param("prefixe", "Préfixe des fichiers (facultatif)", "GPString", obligatoire=False)
        pc = param("par_classe", "Un fichier par couleur (sinon 3 fichiers)", "GPBoolean",
                   obligatoire=False)
        pc.value = False
        p += [d, ts, s, pre, pc]
        P = core.PARAMETRES_AUTO
        for nom, lib, typ, v in [
                ("tolerance_palette", "Tolérance des couleurs (écart RVB)", "GPLong", P["tolerance_palette"]),
                ("aire_min", "Surface minimale d'un polygone (pixels)", "GPLong", P["aire_min"]),
                ("epaisseur_max_ligne", "Épaisseur maximale d'une ligne (pixels)", "GPLong", P["epaisseur_max_ligne"]),
                ("longueur_min_ligne", "Longueur minimale d'une ligne (pixels)", "GPLong", P["longueur_min_ligne"]),
                ("point_min", "Surface minimale d'un symbole ponctuel (pixels)", "GPLong", P["point_min"]),
                ("point_max", "Surface maximale d'un symbole ponctuel (pixels)", "GPLong", P["point_max"]),
                ("motif_distance", "Distance de regroupement des pointillés (pixels)", "GPLong", P["motif_distance"]),
                ("motif_aire_min", "Surface minimale d'une zone en pointillés (pixels)", "GPLong", P["motif_aire_min"]),
                ("simplification", "Simplification des contours (pixels, 0 = aucune)", "GPDouble", P["simplification"]),
                ("ignorer_fond", "Ignorer la couleur de fond (claire dominante)", "GPBoolean", True),
                ("ignorer_contours", "Ignorer les traits qui bordent les polygones", "GPBoolean", True)]:
            q = param(nom, lib, typ, obligatoire=False, categorie="4 - Réglages de la reconnaissance")
            q.value = v
            p.append(q)
        return p

    def updateParameters(self, parametres):
        P = par_nom(parametres)
        maj_points(P)
        P["scr_sortie"].enabled = (P["type_sortie"].valueAsText == TYPES_SORTIE[3])

    def updateMessages(self, parametres):
        P = par_nom(parametres)
        messages_points(P)
        if P["type_sortie"].valueAsText == TYPES_SORTIE[3] and not P["scr_sortie"].valueAsText:
            P["scr_sortie"].setErrorMessage("Choisissez le système de sortie.")

    # --- polygonisation par ArcGIS (repère pixel : X = colonne, Y = - ligne) --
    @staticmethod
    def _composantes(tableau, nom):
        h = tableau.shape[0]
        ras = arcpy.NumPyArrayToRaster(tableau.astype(np.int32), arcpy.Point(0.0, -float(h)),
                                       1.0, 1.0, 0)
        tmp = os.path.join(arcpy.env.scratchGDB, nom)
        if arcpy.Exists(tmp):
            arcpy.Delete_management(tmp)
        arcpy.RasterToPolygon_conversion(ras, tmp, "NO_SIMPLIFY", "Value")
        champs = [f.name.lower() for f in arcpy.ListFields(tmp)]
        champ = "gridcode" if "gridcode" in champs else "grid_code"
        out = []
        with arcpy.da.SearchCursor(tmp, ["SHAPE@", champ]) as cur:
            for g, code in cur:
                for partie in g:                       # une partie = une tache
                    anneaux, courant = [], []
                    for pt in partie:
                        if pt is None:
                            if courant:
                                anneaux.append(courant)
                            courant = []
                        else:
                            courant.append((pt.X, -pt.Y))
                    if courant:
                        anneaux.append(courant)
                    anneaux = [a[:-1] if len(a) > 1 and a[0] == a[-1] else a for a in anneaux]
                    if anneaux:
                        out.append((int(code), anneaux))
        arcpy.Delete_management(tmp)
        return out

    def execute(self, parametres, messages):
        arcpy.env.overwriteOutput = True
        P = par_nom(parametres)
        src = chemin_raster(P["image"].valueAsText)
        msg("Étape 1/6 - Calage")
        t, sr_in, texte = transformation_parametres(P)
        msg("   Système des points de calage : %s" % texte)
        msg(t.rapport("degré" if est_geographique(sr_in) else "m"))
        prm = {}
        for k in ("tolerance_palette", "aire_min", "epaisseur_max_ligne", "longueur_min_ligne",
                  "point_min", "point_max", "motif_distance", "motif_aire_min", "simplification"):
            if P[k].value is not None:
                prm[k] = float(P[k].value) if k == "simplification" else int(P[k].value)
        for k in ("ignorer_fond", "ignorer_contours"):
            prm[k] = P[k].value not in (False, "false")
        p = core.parametres_auto(**prm)
        mq = masques(P["masques"], P["masques_csv"], P["masques_entites"])
        dossier = P["dossier"].valueAsText
        prefixe = P["prefixe"].valueAsText or ""
        par_classe = P["par_classe"].value in (True, "true")
        if not os.path.isdir(dossier):
            os.makedirs(dossier)

        extraction_auto(src, t, sr_in, P, dossier, prefixe, classes_legende(P["classes"], P["classes_csv"]),
                        mq, p, par_classe)


def composantes_arc(tableau, nom):
    """Polygonise un tableau de codes avec ArcGIS (repère pixel : X = colonne,
    Y = - ligne) : [(code, [anneau extérieur, trous...])] en (col, lig)."""
    h = tableau.shape[0]
    ras = arcpy.NumPyArrayToRaster(tableau.astype(np.int32), arcpy.Point(0.0, -float(h)),
                                   1.0, 1.0, 0)
    tmp = os.path.join(arcpy.env.scratchGDB, nom)
    if arcpy.Exists(tmp):
        arcpy.Delete_management(tmp)
    arcpy.RasterToPolygon_conversion(ras, tmp, "NO_SIMPLIFY", "Value")
    champs = [f.name.lower() for f in arcpy.ListFields(tmp)]
    champ = "gridcode" if "gridcode" in champs else "grid_code"
    out = []
    with arcpy.da.SearchCursor(tmp, ["SHAPE@", champ]) as cur:
        for g, code in cur:
            for partie in g:
                anneaux, courant = [], []
                for pt in partie:
                    if pt is None:
                        if courant:
                            anneaux.append(courant)
                        courant = []
                    else:
                        courant.append((pt.X, -pt.Y))
                if courant:
                    anneaux.append(courant)
                anneaux = [a[:-1] if len(a) > 1 and a[0] == a[-1] else a for a in anneaux]
                if anneaux:
                    out.append((int(code), anneaux))
    arcpy.Delete_management(tmp)
    return out


def extraction_auto(src, t, sr_in, P, dossier, prefixe, classes, mq, p, par_classe,
                    garder=("Polygones", "Lignes", "Points"), nom_csv="Palette_couleurs.csv",
                    sr_out=None):
    """Extraction automatique (couleurs détectées, forme de chaque tache)."""
    msg("Étape 2/6 - Lecture de la carte et couleurs")
    rgb = lire_image_rvb(src)
    h, w = rgb.shape[:2]
    if not classes:
        classes = core.detecter_palette(rgb, mq, p["tolerance_palette"],
                                        p["pixels_min_couleur"], p["ignorer_fond"])
        msg("   Couleurs détectées automatiquement :")
    for c in classes:
        msg("   %-24s %s  RVB (%d, %d, %d)  %s" % ((c.nom, core.couleur_hex(c.rgb)) + c.rgb + (c.type,)))
    lab = core.classifier(rgb, classes, mq)
    del rgb
    sr_out = systeme_sortie(P, sr_in, t, w, h) if sr_out is None else sr_out
    msg("   Système de sortie : %s" % sr_out.name)

    msg("Étape 3/6 - Analyse de la forme des taches (points, lignes, polygones)")
    comps = composantes_arc(lab, "cv_taches")
    msg("   %d taches de couleur" % len(comps))
    res = core.analyser_composantes(comps, classes, p, forme_lab=lab, masques=mq)
    msg("   %d traits de contour ou de cadre écartés" % res["contours"])
    if "Polygones" in garder:
        msg("Étape 4/6 - Regroupement des pointillés et semis")
        tamis = core.tamis_scipy if core.scipy_disponible() else None
        for code, m in core.masque_motifs(res["petits"], (h, w), p, tamis=tamis).items():
            res["polygones"] += core.polygones_motifs(composantes_arc(m, "cv_motifs"), p)
    else:
        res["polygones"] = []
    if "Lignes" not in garder:
        res["lignes"] = []
    if "Points" not in garder:
        res["points"] = []
    del lab

    msg("Étape 5/6 - Écriture des fichiers de forme")
    sr_aire = None
    if est_geographique(sr_out):
        cx, cy = t.appliquer_point(w / 2.0, h / 2.0)
        pc = arcpy.PointGeometry(arcpy.Point(cx, cy), sr_in).projectAs(arcpy.SpatialReference(4326))
        sr_aire = arcpy.SpatialReference(core.zone_utm_epsg(pc.firstPoint.X, pc.firstPoint.Y))
    ecr = _EcrivainArcGIS(dossier, prefixe, sr_out, par_classe)
    noms = core.noms_classes(classes)
    couleur = {}
    for c in classes:
        couleur.setdefault(noms.index(c.nom) + 1, c.rgb)
    reprojeter = not meme_systeme(sr_in, sr_out)
    bilan = dict((n, [0, 0.0, 0, 0.0, 0]) for n in noms)

    def base(code):
        r = couleur[code]
        return noms[code - 1], [core.couleur_hex(r), int(r[0]), int(r[1]), int(r[2])]

    def tableau(pts):
        a = np.asarray(pts, dtype=float)
        xs, ys = t.appliquer(a[:, 0], a[:, 1])
        return arcpy.Array([arcpy.Point(float(x), float(y)) for x, y in zip(xs, ys)])

    for code, anneaux, origine in res["polygones"]:
        anneaux = [core.simplifier_ligne(list(a) + [a[0]], p["simplification"]) for a in anneaux]
        anneaux = [a for a in anneaux if len(a) >= 4]
        if not anneaux:
            continue
        g = arcpy.Polygon(arcpy.Array([tableau(a) for a in anneaux]), sr_in)
        if reprojeter:
            g = g.projectAs(sr_out)
        ga = g.projectAs(sr_aire) if sr_aire is not None else g
        nom, v = base(code)
        ha = ga.area / 1e4
        ecr.ajouter("Polygones", nom, g, v + [origine, round(ha, 4), round(ga.length, 2)])
        bilan[nom][0] += 1
        bilan[nom][1] += ha
    for code, ligne in res["lignes"]:
        g = arcpy.Polyline(tableau(ligne), sr_in)
        if reprojeter:
            g = g.projectAs(sr_out)
        ga = g.projectAs(sr_aire) if sr_aire is not None else g
        nom, v = base(code)
        ecr.ajouter("Lignes", nom, g, v + [round(ga.length, 2)])
        bilan[nom][2] += 1
        bilan[nom][3] += ga.length / 1000.0
    for code, (c, l) in res["points"]:
        x, y = t.appliquer_point(c, l)
        g = arcpy.PointGeometry(arcpy.Point(x, y), sr_in)
        if reprojeter:
            g = g.projectAs(sr_out)
        nom, v = base(code)
        ecr.ajouter("Points", nom, g, v + ["", g.firstPoint.X, g.firstPoint.Y])
        bilan[nom][4] += 1
    ecr.fermer()
    msg("   %d polygones, %d lignes, %d points" % (len(res["polygones"]), len(res["lignes"]),
                                                 len(res["points"])))

    msg("Étape 6/6 - Tableau des couleurs et projet")
    csv = os.path.join(dossier, prefixe + nom_csv)
    tot = sum(b[1] for b in bilan.values()) or 1.0
    with io.open(csv, "w", encoding="utf-8-sig") as f:
        f.write("classe;couleur;R;G;B;type;nb_polygones;surface_ha;pourcentage_surface;"
                "nb_lignes;longueur_km;nb_points\n")
        for c in classes:
            if c.nom not in bilan:
                continue
            b = bilan.pop(c.nom)
            f.write("%s;%s;%d;%d;%d;%s;%d;%.4f;%.2f;%d;%.3f;%d\n" % (
                c.nom, core.couleur_hex(c.rgb), c.rgb[0], c.rgb[1], c.rgb[2], c.type,
                b[0], b[1], 100.0 * b[1] / tot, b[2], b[3], b[4]))
    projet = {"image": src, "scr_points": sr_in.exportToString(),
              "scr_sortie": sr_out.exportToString(), "ordre": t.ordre, "points": t.points,
              "classes": classes, "masques": mq, "parametres": dict(p, dossier=dossier,
                                                                     prefixe=prefixe)}
    if "Polygones" in garder:
        core.enregistrer_projet(os.path.join(dossier, prefixe + "projet_GeoVecBM.json"), projet)
    for ch in ecr.fichiers:
        msg("   %s" % ch)
    return ecr.fichiers + [csv]




CHAMPS_ARC = {
    "Polygones": [("COULEUR", "TEXT", 7), ("R", "SHORT", None), ("G", "SHORT", None),
                  ("B", "SHORT", None), ("ORIGINE", "TEXT", 10), ("SURF_HA", "DOUBLE", None),
                  ("PERIM_M", "DOUBLE", None)],
    "Lignes": [("COULEUR", "TEXT", 7), ("R", "SHORT", None), ("G", "SHORT", None),
               ("B", "SHORT", None), ("LONG_M", "DOUBLE", None)],
    "Points": [("COULEUR", "TEXT", 7), ("R", "SHORT", None), ("G", "SHORT", None),
               ("B", "SHORT", None), ("NOM", "TEXT", 50), ("X", "DOUBLE", None),
               ("Y", "DOUBLE", None)],
}
GEOM_ARC = {"Polygones": "POLYGON", "Lignes": "POLYLINE", "Points": "POINT"}


class _EcrivainArcGIS(object):
    """Crée à la demande les fichiers de forme (3 fichiers, ou un par couleur
    et par type) et y insère les entités avec ID, CLASSE et les attributs."""

    def __init__(self, dossier, prefixe, sr, par_classe):
        self.dossier, self.prefixe, self.sr, self.par_classe = dossier, prefixe, sr, par_classe
        self.curseurs = {}
        self.compte = {}
        self.fichiers = []

    def ajouter(self, genre, classe, geom, valeurs):
        cle = (genre, classe if self.par_classe else None)
        if cle not in self.curseurs:
            nom = self.prefixe + (nom_fichier(classe) + "_" + genre if self.par_classe else genre)
            chemin = os.path.join(self.dossier, nom + ".shp")
            if arcpy.Exists(chemin):
                arcpy.Delete_management(chemin)
            arcpy.CreateFeatureclass_management(self.dossier, nom + ".shp", GEOM_ARC[genre],
                                                spatial_reference=self.sr)
            arcpy.AddField_management(chemin, "ID", "LONG")
            arcpy.AddField_management(chemin, "CLASSE", "TEXT", field_length=80)
            for n, typ, lg in CHAMPS_ARC[genre]:
                if lg:
                    arcpy.AddField_management(chemin, n, typ, field_length=lg)
                else:
                    arcpy.AddField_management(chemin, n, typ)
            champs = ["SHAPE@", "ID", "CLASSE"] + [c[0] for c in CHAMPS_ARC[genre]]
            self.curseurs[cle] = arcpy.da.InsertCursor(chemin, champs)
            self.compte[cle] = 0
            self.fichiers.append(chemin)
        self.compte[cle] += 1
        self.curseurs[cle].insertRow([geom, self.compte[cle], classe] + list(valeurs))

    def fermer(self):
        for c in self.curseurs.values():
            del c
        self.curseurs = {}


# =============================================================================
# OUTILS PRINCIPAUX v2 : 1. Géoréférencer   2. Vectoriser
# =============================================================================
MODES_GEOREF = ["Automatique (calage existant ou cadre gradué)",
                "Points d'appui (5 conseillés)"]
SUFFIXE_PROJET = ".geovecbm.json"



def _executer_tesseract(cmd):
    """Lance Tesseract (liste d'arguments, sans interpréteur de commandes)."""
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000      # pas de fenêtre console
    return subprocess.check_output(cmd, stderr=subprocess.STDOUT, **kw)

def lecteur_etiquettes():
    """Lecteurs des graduations : modèles de caractères intégrés (89 polices)
    et dessinés avec les polices du poste (PIL), puis Tesseract s'il est
    installé. Renvoie (liste des lecteurs, nombre de modèles)."""
    mod = auto.fusion_modeles(auto.modeles_integres(), auto.modeles_pil())
    lecteurs = [lambda b: auto.lire_texte(b, mod)]
    exe = auto.tesseract_disponible()
    if exe:
        def ecrire_png(chemin, a):
            from PIL import Image
            Image.fromarray(a).save(chemin)

        def tess(b):
            t = auto.lire_tesseract(b, exe, ecrire_png, _executer_tesseract)
            return t, (2.0 if auto.valeur_etiquette(t) is not None else 0.0)
        lecteurs.append(tess)
    return lecteurs, sum(len(v) for v in mod.values())


def georef_existant_arc(chemin):
    """Calage déjà présent (GeoTIFF, fichier monde, .aux.xml) : points des
    coins en (col, lig, X, Y) et système, sinon None."""
    try:
        d = arcpy.Describe(chemin)
        sr = d.spatialReference
        if sr is None or sr.name in ("", "Unknown"):
            return None
        e = d.extent
        w, h = int(d.width), int(d.height)
        if abs(e.XMin) < 1e-9 and abs(e.YMax) < 1e-9 and abs(e.width - w) < 1 + 1e-9:
            return None               # repère pixel (outil « Préparer la carte »)
        pts = [(0, 0, e.XMin, e.YMax), (w, 0, e.XMax, e.YMax), (w, h, e.XMax, e.YMin),
               (0, h, e.XMin, e.YMin), (w / 2.0, h / 2.0, (e.XMin + e.XMax) / 2.0,
                                       (e.YMin + e.YMax) / 2.0)]
        return pts, sr
    except Exception:
        return None


def ecrire_projet_calage(sortie, image, t, sr, masques, cadre):
    projet = {"image": image, "points": t.points, "ordre": t.ordre,
              "scr_points": sr.exportToString(), "masques_auto": masques,
              "cadre": list(cadre) if cadre is not None else None,
              "version": core.__version__, "auteur_application": AUTEUR}
    core.enregistrer_projet(sortie + SUFFIXE_PROJET, projet)


def lire_projet_calage(raster):
    """Projet écrit par l'outil 1 à côté de la carte calée."""
    import json
    for ch in (raster + SUFFIXE_PROJET, os.path.splitext(raster)[0] + SUFFIXE_PROJET):
        if os.path.isfile(ch):
            with io.open(ch, encoding="utf-8") as f:
                return json.load(f)
    return None


def echec(e, quoi, conseils=None):
    """Message d'erreur explicite dans la fenêtre des messages d'ArcGIS :
    ce qui a échoué, la cause probable, ce qu'il faut faire."""
    import traceback
    tb = traceback.format_exc()
    if isinstance(e, arcpy.ExecuteError) and not conseils:
        raise e
    cause, auto_c = auto.expliquer_erreur(e, tb)
    arcpy.AddError(quoi)
    arcpy.AddError("Cause probable : " + cause)
    arcpy.AddError("Que faire :")
    for c in list(conseils or []) + auto_c:
        arcpy.AddError("   - " + c)
    arcpy.AddMessage("Détail technique (à transmettre à l'auteur si l'erreur persiste) :\n" + tb)
    raise arcpy.ExecuteError(quoi)


def erreur_saisie(quoi, conseils):
    """Erreur de saisie : message et marche à suivre, sans détail technique."""
    arcpy.AddError(quoi)
    arcpy.AddError("Que faire :")
    for c in conseils:
        arcpy.AddError("   - " + c)
    raise arcpy.ExecuteError(quoi)


class GeoreferencerAuto(_Outil):
    """FENÊTRE 1 - Tâche 1 : géoréférencement automatique ou par points d'appui."""

    def __init__(self):
        self.label = "1. Géoréférencer la carte (automatique ou 5 points d'appui)"
        self.description = (
            "TÂCHE 1. Mode Automatique : si l'image est déjà calée, le calage est repris ; "
            "sinon le cadre de la carte et ses graduations sont repérés, les étiquettes "
            "(2°13'30\"E, 13°21'N, 416000...) sont lues et les points de calage sont placés "
            "aux croisements du carroyage. Mode Points d'appui : saisissez 5 points (colonne, "
            "ligne relevées sur la carte préparée par l'outil « A. Préparer la carte », puis "
            "X, Y en degrés, DMS ou mètres). Résultat : carte géoréférencée (GeoTIFF) à donner "
            "à l'outil 2. " + AUTEUR)

    def getParameterInfo(self):
        img = param("image", "Carte à géoréférencer (PNG, JPG, JPEG, TIFF, BMP, GIF, WEBP, IMG...)",
                    ["DERasterDataset", "DEFile"])
        mode = param("mode", "Mode", "GPString")
        mode.filter.type = "ValueList"
        mode.filter.list = MODES_GEOREF
        mode.value = MODES_GEOREF[0]
        pts = params_points()
        for q in pts:
            q.category = "Points d'appui (mode Points d'appui)"
        P = par_nom(pts)
        P["type_coord"].parameterType = "Optional"
        P["transformation"].parameterType = "Optional"
        P["transformation"].value = "Polynomiale (ordre 2)"
        sortie = param("sortie", "Carte géoréférencée en sortie (.tif)", "DERasterDataset",
                       "Output")
        secours = []
        for nom, lib in (("meridien1", "Valeur du 1er méridien gradué (à gauche)"),
                         ("meridien2", "Valeur du 2e méridien gradué"),
                         ("parallele1", "Valeur du 1er parallèle gradué (en haut)"),
                         ("parallele2", "Valeur du 2e parallèle gradué")):
            secours.append(param(nom, lib, "GPString", obligatoire=False,
                                 categorie="Si les étiquettes des graduations sont illisibles"))
        return [img, mode] + pts + [sortie] + secours

    def updateParameters(self, parametres):
        P = par_nom(parametres)
        maj_points(P)
        manuel = P["mode"].valueAsText == MODES_GEOREF[1]
        for k in ("points", "points_csv"):
            P[k].enabled = manuel
        if P["image"].altered and P["image"].valueAsText and not P["sortie"].altered:
            src = chemin_raster(P["image"].valueAsText)
            P["sortie"].value = os.path.splitext(src)[0] + "_georef.tif"

    def updateMessages(self, parametres):
        P = par_nom(parametres)
        if P["mode"].valueAsText == MODES_GEOREF[1]:
            messages_points(P)
            if not lire_points_parametres(P):
                P["points"].setWarningMessage("Saisissez au moins 3 points d'appui (5 conseillés).")

    def execute(self, parametres, messages):
        try:
            self._executer(parametres)
        except arcpy.ExecuteError:
            raise
        except Exception as e:
            echec(e, "Le géoréférencement a échoué.",
                  ["Vérifiez que la carte s'ouvre dans ArcGIS (format PNG, JPEG, TIFF...).",
                   "Si le cadre de la carte n'est pas gradué, relancez en mode « Points d'appui »."])

    def _executer(self, parametres):
        arcpy.env.overwriteOutput = True
        P = par_nom(parametres)
        src = chemin_raster(P["image"].valueAsText)
        sortie = P["sortie"].valueAsText
        if not os.path.splitext(sortie)[1]:
            sortie += ".tif"
        rgb = lire_image_rvb(src)
        try:
            mq, cadre = auto.masques_auto(rgb)
        except Exception:
            mq, cadre = [], None
        if P["mode"].valueAsText == MODES_GEOREF[1]:
            t, sr, texte = transformation_parametres_auto(P)
            msg("Points d'appui - système : %s" % texte)
        else:
            ex = georef_existant_arc(src)
            if ex is not None:
                pts, sr = ex
                t = core.Transformation(1).ajuster(pts)
                msg("La carte est déjà géoréférencée (%s) : calage repris." % sr.name)
            else:
                lecteurs, nmod = lecteur_etiquettes()
                msg("Lecture des étiquettes : %d modèles de caractères%s." % (
                    nmod, " + Tesseract" if len(lecteurs) > 1 else ""))
                res = auto.georeferencer_auto(rgb, lecteurs[0], journal=msg, lecteurs=lecteurs)
                saisies = valeurs_secours(P, res.get("info"))
                if saisies and res.get("info") is not None:
                    pts = auto.points_depuis_saisies(res["info"], saisies)
                    if len(pts) >= 3:
                        msg("Valeurs des graduations saisies utilisées : %s" % saisies)
                        res = dict(res, points=pts, message="%d points de calage créés avec les "
                                   "valeurs saisies." % len(pts))
                if not res["points"]:
                    erreur_saisie(res["message"], [
                        "Vérifiez que l'image contient tout le cadre gradué de la carte (4 coins).",
                        "Indiquez la valeur de 2 méridiens et de 2 parallèles (groupe « Si les "
                        "étiquettes des graduations sont illisibles ») : par ex. 2°13'0\"E, "
                        "2°13'30\"E, 13°22'0\"N, 13°21'30\"N ; le reste est déduit du carroyage.",
                        "Si les valeurs des graduations sont illisibles : installez Tesseract OCR "
                        "(gratuit), il sera utilisé automatiquement.",
                        "Sinon : relancez l'outil en mode « Points d'appui » ; l'outil « A. Préparer "
                        "la carte » donne la colonne et la ligne de chaque point (barre d'état : "
                        "X = colonne, Y = - ligne)."])
                pts = res["points"]
                geo = core.coordonnees_geographiques(pts)
                if geo:
                    sr = arcpy.SpatialReference(4326)
                else:
                    zone = int(P["zone_utm"].value or 31)
                    sr = arcpy.SpatialReference(core.epsg_utm(zone, P["hemisphere"].valueAsText or "Nord"))
                t = core.Transformation(2 if len(pts) >= 6 else 1).ajuster(pts)
                msg(res["message"])
        msg(t.rapport("degré" if est_geographique(sr) else "m"))
        travail = preparer_image_arc(src, rgb, os.path.dirname(os.path.abspath(sortie)))
        ecrire_carte_calee(travail, t, sr, sortie)
        ecrire_projet_calage(sortie, travail, t, sr, mq, cadre)
        msg("Zones exclues automatiquement : %d (extérieur du cadre, légende)" % len(mq))
        msg("Carte géoréférencée : %s" % sortie)
        msg("Étape suivante : outil « 2. Vectoriser la carte » avec cette carte.")


def valeurs_secours(P, info):
    """Valeurs de 2 méridiens et 2 parallèles tapées par l'utilisateur, placées
    sur les deux premières graduations (de gauche à droite, de haut en bas)."""
    if info is None:
        return {}
    out = {}
    for cle, (a, b) in (("meridien", ("haut", "bas")), ("parallele", ("gauche", "droite"))):
        g = info["graduations"]
        cote = a if len(g.get(a, [])) >= len(g.get(b, [])) else b
        pos = sorted(p for p, _ in g.get(cote, []))
        vals = []
        for i in (1, 2):
            t = (P[cle + "%d" % i].valueAsText or "").strip()
            if not t:
                continue
            v = auto.valeur_etiquette(t)
            if v is None:
                try:
                    v = core.lire_coordonnee(t)
                except Exception:
                    v = None
            if v is not None and len(pos) >= i:
                vals.append((pos[i - 1], v))
        if len(vals) >= 2:
            out[cote] = vals
    return out


def transformation_parametres_auto(P):
    """Comme transformation_parametres, ordre 2 dès 6 points si demandé."""
    pts = points_de_calage(P["points"], P["points_csv"])
    if len(pts) < 3:
        erreur_saisie("Il faut au moins 3 points d'appui (5 conseillés) ; %d lu(s)." % len(pts), [
            "Remplissez le tableau « Points d'appui » : colonne, ligne, X, Y pour chaque point.",
            "Colonne et ligne se lisent sur la copie « _pixels » de l'outil « A. Préparer la "
            "carte » (barre d'état : X = colonne, Y = - ligne).",
            "Formats acceptés pour X et Y : 2.225 ; 2°13'30\"E ; 313500."])
    sr, texte = systeme_points(P, pts)
    err = core.controler_coordonnees(pts, est_geographique(sr))
    if err:
        erreur_saisie(err, [
            "Choisissez le bon « Type des coordonnées » : géographiques (degrés) ou UTM (mètres, "
            "zone 31, 32 ou 33 au Niger).",
            "Vérifiez que X (longitude / Est) et Y (latitude / Nord) ne sont pas inversés."])
    ordre2 = (P["transformation"].valueAsText or "").startswith("Polynomiale")
    t = core.Transformation(2 if (ordre2 and len(pts) >= 6) else 1).ajuster(pts)
    return t, sr, texte


def ecrire_carte_calee(src, t, sr, sortie):
    base, ext = os.path.splitext(os.path.basename(src))
    tmp = os.path.join(arcpy.env.scratchFolder, base + "_cv_tmp" + ext)
    shutil.copyfile(src, tmp)
    for e in (".aux.xml",):
        if os.path.exists(tmp + e):
            os.remove(tmp + e)
    if t.ordre == 1:
        ecrire_fichier_monde(tmp, t.fichier_monde())
        ecrire_prj(tmp, sr)
        arcpy.CopyRaster_management(tmp, sortie)
    else:
        ecrire_fichier_monde(tmp, MONDE_PIXEL)
        source = ";".join("'%r %r'" % (p[0], -p[1]) for p in t.points)
        cible = ";".join("'%r %r'" % (p[2], p[3]) for p in t.points)
        arcpy.Warp_management(tmp, source, cible, sortie, "POLYORDER2", "NEAREST")
    arcpy.DefineProjection_management(sortie, sr)


def modele_zones():
    """Modèle (classe d'entités polygones, champ UNITE) des zones
    d'entraînement dessinées dans la fenêtre de l'outil 2."""
    ch = os.path.join(_DOSSIER, "Zones_entrainement_modele.shp")
    if os.path.exists(ch):
        return ch
    try:
        d = arcpy.env.scratchFolder
        ch = os.path.join(d, "Zones_entrainement_modele.shp")
        if not arcpy.Exists(ch):
            arcpy.CreateFeatureclass_management(d, "Zones_entrainement_modele.shp", "POLYGON")
            arcpy.AddField_management(ch, "UNITE", "TEXT", field_length=60)
        return ch
    except Exception:
        return None


def zones_en_pixels(p_zones, sr_points, t_inv):
    """Zones d'entraînement (entités) -> [(n° unité, anneau en pixels)] et
    noms des unités, dans l'ordre d'apparition."""
    noms, zones = [], []
    if not p_zones.valueAsText:
        return noms, zones
    champs = ["SHAPE@"]
    try:
        if "UNITE" in [f.name.upper() for f in arcpy.ListFields(p_zones.valueAsText)]:
            champs.append("UNITE")
    except Exception:
        pass
    with arcpy.da.SearchCursor(p_zones.valueAsText, champs) as cur:
        for k, row in enumerate(cur):
            g = row[0]
            if g is None:
                continue
            nom = ("%s" % row[1]).strip() if len(row) > 1 and row[1] not in (None, "") else ""
            if not nom:
                nom = "Unité %d" % (len(noms) + 1)
            if nom not in noms:
                noms.append(nom)
            try:
                if g.spatialReference is not None and g.spatialReference.name not in ("", "Unknown") \
                        and not meme_systeme(g.spatialReference, sr_points):
                    g = g.projectAs(sr_points)
            except Exception:
                pass
            for partie in g:
                pts = [(pt.X, pt.Y) for pt in partie if pt is not None]
                if len(pts) < 3:
                    continue
                a = np.asarray(pts, dtype=float)
                cs, ls = t_inv.appliquer(a[:, 0], a[:, 1])
                zones.append((noms.index(nom) + 1, list(zip(cs.tolist(), ls.tolist()))))
                break                       # anneau extérieur
    return noms, zones


def rectangles_en_pixels(p_ent, sr_points, t_inv):
    out = []
    if not p_ent.valueAsText:
        return out
    with arcpy.da.SearchCursor(p_ent.valueAsText, ["SHAPE@"]) as cur:
        for (g,) in cur:
            if g is None:
                continue
            try:
                if g.spatialReference is not None and g.spatialReference.name not in ("", "Unknown") \
                        and not meme_systeme(g.spatialReference, sr_points):
                    g = g.projectAs(sr_points)
            except Exception:
                pass
            pts = [(pt.X, pt.Y) for partie in g for pt in partie if pt is not None]
            a = np.asarray(pts, dtype=float)
            cs, ls = t_inv.appliquer(a[:, 0], a[:, 1])
            out.append((float(cs.min()), float(ls.min()), float(cs.max()), float(ls.max())))
    return out


class VectoriserCarte(_Outil):
    """FENÊTRE 2 - Tâche 2 : vectorisation (zones d'entraînement par unité)."""

    def __init__(self):
        self.label = "2. Vectoriser la carte (zones d'entraînement par unité)"
        self.description = (
            "TÂCHE 2. Polygones : dans le champ « Zones d'entraînement », cliquez sur le crayon "
            "et dessinez sur la carte géoréférencée une zone à l'intérieur de chaque unité à "
            "vectoriser ; tapez son nom dans la colonne UNITE (même nom pour plusieurs zones "
            "d'une même unité). Seules ces unités sont vectorisées. Sans zone, les polygones "
            "sont produits automatiquement d'après les couleurs. Points et lignes : extraits "
            "automatiquement. Légende, cadre et textes exclus automatiquement. " + AUTEUR)

    def getParameterInfo(self):
        carte = param("carte", "Carte géoréférencée (sortie de l'outil 1)", "DERasterDataset")
        zones = param("zones", "Zones d'entraînement (une ou plusieurs par unité ; champ UNITE)",
                      "GPFeatureRecordSetLayer", obligatoire=False)
        m = modele_zones()
        if m:
            zones.value = m
        pts = param("points", "Extraire les points (symboles ponctuels)", "GPBoolean",
                    obligatoire=False)
        pts.value = True
        lig = param("lignes", "Extraire les lignes (traits fins)", "GPBoolean", obligatoire=False)
        lig.value = True
        d = param("dossier", "Dossier de sortie", "DEFolder")
        ts = param("type_sortie", "Système des fichiers de sortie", "GPString")
        ts.filter.type = "ValueList"
        ts.filter.list = TYPES_SORTIE
        ts.value = TYPES_SORTIE[0]
        s = param("scr_sortie", "Système de sortie (si « Autre système »)", "GPCoordinateSystem",
                  obligatoire=False)
        pre = param("prefixe", "Préfixe des fichiers (facultatif)", "GPString", obligatoire=False)
        exc = param("exclusions", "Zones à exclure en plus (facultatif : titre, logo...)",
                    "GPFeatureRecordSetLayer", obligatoire=False, categorie="Réglages avancés")
        if m:
            exc.value = m
        out = [carte, zones, pts, lig, d, ts, s, pre, exc]
        for nom, lib in (("sortie_polygones", "Polygones (résultat)"),
                         ("sortie_lignes", "Lignes (résultat)"),
                         ("sortie_points", "Points (résultat)")):
            q = arcpy.Parameter(name=nom, displayName=lib, datatype="DEFeatureClass",
                                parameterType="Derived", direction="Output")
            out.append(q)
        for nom, lib, typ, v in [
                ("rayon_zone", "Voisinage d'analyse (pixels)", "GPLong", 10),
                ("tolerance_zone", "Tolérance des unités", "GPDouble", 2.5),
                ("aire_min_zone", "Surface minimale d'une tache (pixels)", "GPLong", 1500),
                ("trou_min_zone", "Trous comblés (pixels)", "GPLong", 6000),
                ("epaisseur_max_ligne", "Épaisseur maximale d'une ligne (pixels)", "GPLong",
                 core.PARAMETRES_AUTO["epaisseur_max_ligne"]),
                ("point_min", "Surface minimale d'un symbole ponctuel (pixels)", "GPLong",
                 core.PARAMETRES_AUTO["point_min"]),
                ("point_max", "Surface maximale d'un symbole ponctuel (pixels)", "GPLong",
                 core.PARAMETRES_AUTO["point_max"]),
                ("lissage", "Lissage des limites (pixels, 0 = marches des pixels)", "GPDouble",
                 0.5)]:
            q = param(nom, lib, typ, obligatoire=False, categorie="Réglages avancés")
            q.value = v
            out.append(q)
        return out

    def updateParameters(self, parametres):
        P = par_nom(parametres)
        P["scr_sortie"].enabled = (P["type_sortie"].valueAsText == TYPES_SORTIE[3])
        if P["carte"].altered and P["carte"].valueAsText and not P["dossier"].altered:
            ch = chemin_raster(P["carte"].valueAsText)
            P["dossier"].value = os.path.dirname(ch)

    def updateMessages(self, parametres):
        P = par_nom(parametres)
        if P["type_sortie"].valueAsText == TYPES_SORTIE[3] and not P["scr_sortie"].valueAsText:
            P["scr_sortie"].setErrorMessage("Choisissez le système de sortie.")

    def execute(self, parametres, messages):
        try:
            self._executer(parametres)
        except arcpy.ExecuteError:
            raise
        except Exception as e:
            echec(e, "La vectorisation a échoué.",
                  ["Vérifiez que chaque zone d'entraînement est dessinée à l'intérieur de son "
                   "unité, sur la carte géoréférencée (et non sur la légende).",
                   "Retirez de la carte ArcGIS les couches Polygones, Lignes et Points d'un essai "
                   "précédent : sinon les fichiers sont verrouillés.",
                   "Choisissez un dossier de sortie où vous pouvez écrire."])

    def _executer(self, parametres):
        arcpy.env.overwriteOutput = True
        P = par_nom(parametres)
        carte = chemin_raster(P["carte"].valueAsText)
        prj = lire_projet_calage(carte)
        if prj is not None and os.path.isfile(prj.get("image", "")):
            src = prj["image"]
            t = core.Transformation(int(prj.get("ordre", 1))).ajuster(prj["points"])
            sr_in = sr_depuis(prj["scr_points"])
            mq = [tuple(m) for m in prj.get("masques_auto") or []]
            msg("Carte d'origine : %s ; calage de l'outil 1 (%d points)." % (src, len(t.points)))
        else:
            ex = georef_existant_arc(carte)
            if ex is None:
                erreur_saisie("La carte « %s » n'est pas géoréférencée." % os.path.basename(carte), [
                    "Lancez d'abord l'outil « 1. Géoréférencer la carte ».",
                    "Puis donnez à cet outil la carte qu'il produit (<carte>_georef.tif)."])
            pts, sr_in = ex
            src = carte
            t = core.Transformation(1).ajuster(pts)
            mq = None
        rgb = lire_image_rvb(src)
        h, w = rgb.shape[:2]
        if mq is None:
            try:
                mq, _ = auto.masques_auto(rgb)
            except Exception:
                mq = []
        t_inv = core.Transformation(t.ordre).ajuster([(x, y, c, l) for c, l, x, y in t.points])
        mq = list(mq) + rectangles_en_pixels(P["exclusions"], sr_in, t_inv)
        reg = {}
        for k in ("rayon_zone", "aire_min_zone", "trou_min_zone", "epaisseur_max_ligne",
                  "point_min", "point_max"):
            if P[k].value is not None:
                reg[k] = int(P[k].value)
        reg["tolerance_zone"] = float(P["tolerance_zone"].value or 2.5)
        if P["lissage"].value is not None:
            reg["lissage"] = float(P["lissage"].value)
        p = core.parametres_auto(**dict((k, v) for k, v in reg.items() if k in core.PARAMETRES_AUTO))
        dossier = P["dossier"].valueAsText
        prefixe = P["prefixe"].valueAsText or ""
        if not os.path.isdir(dossier):
            os.makedirs(dossier)
        sr_out = systeme_sortie(P, sr_in, t, w, h)
        msg("Système de sortie : %s" % sr_out.name)
        noms, zones = zones_en_pixels(P["zones"], sr_in, t_inv)
        fichiers = []
        if not zones:
            msg("Aucune zone d'entraînement : polygones automatiques d'après les couleurs.")
            garder = ["Polygones"]
        else:
            msg("%d zones d'entraînement, %d unités : %s" % (len(zones), len(noms), ", ".join(noms)))
            fichiers += vectoriser_zones_arc(rgb, t, sr_in, sr_out, noms, zones, mq, reg, p,
                                             dossier, prefixe)
            garder = []
        del rgb
        if P["lignes"].value not in (False, "false"):
            garder.append("Lignes")
        if P["points"].value not in (False, "false"):
            garder.append("Points")
        if garder:
            msg("Extraction automatique : %s" % ", ".join(garder))
            mq_pl = list(mq)
            try:
                rgb = lire_image_rvb(src)
                pal = core.detecter_palette(rgb, mq, 40, 1500, False)
                lab = core.classifier(rgb, pal, None)
                fond = [i + 1 for i, c in enumerate(pal) if min(c.rgb) > 225]
                mq_pl += auto.masques_texte(lab, fond[0] if fond else None)
                del rgb, lab
            except Exception:
                pass
            fichiers += extraction_auto(src, t, sr_in, P, dossier, prefixe, [], mq_pl, p, False,
                                        garder=garder, sr_out=sr_out,
                                        nom_csv="Palette_couleurs.csv" if "Polygones" in garder
                                        else "Palette_points_lignes.csv")
        # sorties dérivées : ArcGIS les ajoute directement à la carte ouverte
        for nom, fin in (("sortie_polygones", "Polygones.shp"), ("sortie_lignes", "Lignes.shp"),
                         ("sortie_points", "Points.shp")):
            for ch in fichiers:
                if ch.endswith(prefixe + fin) or os.path.basename(ch) == prefixe + fin:
                    try:
                        P[nom].value = ch
                    except Exception:
                        pass
                    break
        msg("Terminé : fichiers écrits dans %s ; résultats ajoutés à la carte ouverte." % dossier)


def vectoriser_zones_arc(rgb, t, sr_in, sr_out, noms, zones, mq, reg, p, dossier, prefixe):
    """Classification par zones d'entraînement puis Polygones.shp et
    Bilan_unites.csv."""
    h, w = rgb.shape[:2]
    msg("Classification d'après les zones d'entraînement...")
    pal = core.detecter_palette(rgb, mq, p["tolerance_palette"], p["pixels_min_couleur"], False)
    lab = core.classifier(rgb, pal, None)
    fond = None
    for i, c in enumerate(pal):
        if min(c.rgb) > 225 and (max(c.rgb) - min(c.rgb)) < 40:
            fond = i + 1
            break
    cl, sig = auto.classer_par_zones(lab, len(pal), zones, rayon=int(reg.get("rayon_zone", 10)),
                                     tolerance=float(reg.get("tolerance_zone", 2.5)),
                                     masques=mq, code_fond=fond)
    cl = auto.filtre_mode(cl, 3, 2)
    rayon = int(reg.get("rayon_zone", 10))
    cl = auto.ouvrir_unites(cl, max(3, rayon // 2))
    aire_min = int(reg.get("aire_min_zone", 1500))

    def tamis(t, a):
        if core.scipy_disponible():
            return core.tamis_scipy(t, a).astype(np.int16)
        return core.tamiser(t, a).astype(np.int16)
    cl = tamis(cl, aire_min)
    msg("Recalage des limites sur les pixels de la carte...")
    cl = auto.affiner_limites(cl, lab, sig, fond, bande=rayon + 4)
    del lab
    cl = auto.combler_trous(cl, int(reg.get("trou_min_zone", 6000)))
    cl = tamis(cl, max(50, aire_min // 10))
    for m in mq:
        c0, l0, c1, l1 = [int(round(float(v))) for v in m[:4]]
        cl[max(l0, 0):max(l1, 0), max(c0, 0):max(c1, 0)] = 0
    # couleur de chaque unité : couleur dominante (hors fond) de ses zones
    couleurs = {}
    for u in range(1, len(noms) + 1):
        msk = np.zeros((h, w), dtype=bool)
        for uu, an in zones:
            if uu == u:
                msk |= auto.rasteriser_polygone(an, h, w)
        px = rgb[msk]
        if len(px):
            clair = px.min(axis=1) > 225
            if (~clair).sum() > 0.03 * len(px):
                px = px[~clair]
            q = (px // 16).astype(np.int32)
            cle = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
            sel = cle == np.bincount(cle).argmax()
            couleurs[u] = tuple(int(v) for v in px[sel].mean(axis=0))
        else:
            couleurs[u] = (200, 200, 200)
    msg("Polygonisation et lissage des limites communes (sans trou ni chevauchement)...")
    comps = composantes_arc(cl, "cv_unites")
    comps = auto.lisser_topologique(comps, cl, float(reg.get("lissage", 0.5)))
    del cl
    sr_aire = None
    if est_geographique(sr_out):
        cx, cy = t.appliquer_point(w / 2.0, h / 2.0)
        pc = arcpy.PointGeometry(arcpy.Point(cx, cy), sr_in).projectAs(arcpy.SpatialReference(4326))
        sr_aire = arcpy.SpatialReference(core.zone_utm_epsg(pc.firstPoint.X, pc.firstPoint.Y))
    reprojeter = not meme_systeme(sr_in, sr_out)
    ecr = _EcrivainArcGIS(dossier, prefixe, sr_out, False)
    trou_min = int(reg.get("trou_min_zone", 6000))
    bilan = dict((u, [0, 0.0]) for u in range(1, len(noms) + 1))

    def tableau(pts):
        a = np.asarray(pts, dtype=float)
        xs, ys = t.appliquer(a[:, 0], a[:, 1])
        return arcpy.Array([arcpy.Point(float(x), float(y)) for x, y in zip(xs, ys)])

    for code, anneaux in comps:
        if code <= 0 or code > len(noms):
            continue
        garde = [list(a) + [a[0]] for a in anneaux if len(a) >= 3]
        if not garde:
            continue
        g = arcpy.Polygon(arcpy.Array([tableau(a) for a in garde]), sr_in)
        if reprojeter:
            g = g.projectAs(sr_out)
        ga = g.projectAs(sr_aire) if sr_aire is not None else g
        r = couleurs[code]
        ha = ga.area / 1e4
        ecr.ajouter("Polygones", noms[code - 1], g,
                    [core.couleur_hex(r), int(r[0]), int(r[1]), int(r[2]), "zone",
                     round(ha, 4), round(ga.length, 2)])
        bilan[code][0] += 1
        bilan[code][1] += ha
    ecr.fermer()
    tot = sum(b[1] for b in bilan.values()) or 1.0
    csv = os.path.join(dossier, prefixe + "Bilan_unites.csv")
    with io.open(csv, "w", encoding="utf-8-sig") as f:
        f.write("unite;couleur;nb_polygones;surface_ha;pourcentage\n")
        for u in range(1, len(noms) + 1):
            b = bilan[u]
            f.write("%s;%s;%d;%.4f;%.2f\n" % (noms[u - 1], core.couleur_hex(couleurs[u]), b[0],
                                               b[1], 100.0 * b[1] / tot))
            msg("   %-30s %3d polygones  %10.2f ha  %6.2f %%" % (noms[u - 1], b[0], b[1],
                                                                 100.0 * b[1] / tot))
    return ecr.fichiers + [csv]
