# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Moteur commun (geovecbm_core.py)
===============================================================================
 Auteur      : BACHIR Mourtala (CNSEE)
 Version     : 1.0 - décembre 2026
 Licence     : usage libre au sein du CNSEE et de ses partenaires

 RÔLE DU MODULE
 --------------
 Ce module contient toute la logique de calcul partagée par les deux
 applications GeoVecBM :
   - l'extension QGIS  (dossier geovecbm/) ;
   - la boîte à outils ArcGIS (GeoVecBM.pyt).

 Il ne dépend que de numpy : aucune fonction de QGIS, d'ArcGIS ou de GDAL
 n'est appelée ici. Il fonctionne sous Python 2.7 (ArcMap 10.x) et sous
 Python 3 (ArcGIS Pro, QGIS 3).

 Il fournit :
   1. la lecture des coordonnées saisies (décimal, DMS « 2°13'30"E », etc.) ;
   2. le calcul des points de calage à partir du carroyage (graduations
      des méridiens et des parallèles portées sur le cadre de la carte) ;
   3. l'ajustement de la transformation image -> terrain (affine ou
      polynomiale d'ordre 2) par moindres carrés, avec résidus et RMS ;
   4. la classification des pixels selon les couleurs de la légende ;
   5. les filtres de nettoyage (filtre majoritaire, comblement des
      motifs pointillés ou hachurés, masques rectangulaires) ;
   6. la lecture et l'écriture des fichiers de configuration CSV et JSON
      (points de calage, classes de légende, masques), communs à QGIS et
      à ArcGIS : un projet préparé dans l'une des applications peut être
      repris dans l'autre.

 CONVENTION DES COORDONNÉES IMAGE
 --------------------------------
 Les positions dans l'image sont exprimées en (colonne, ligne), en pixels,
 avec l'origine au coin supérieur gauche de l'image : le centre du premier
 pixel est en (0.5, 0.5). C'est la convention du géoréférenceur de QGIS
 et de GDAL.
===============================================================================
"""
from __future__ import division, print_function, unicode_literals

import io
import json
import math
import re

import numpy as np

__author__ = "BACHIR Mourtala (CNSEE)"
__version__ = "2.5.2"

TYPES_CLASSE = ("Automatique", "Polygone", "Ligne", "Point", "Ignorer")


def _isin(a, valeurs):
    """Équivalent de numpy.isin, disponible aussi avec les anciennes
    versions de numpy livrées avec ArcMap 10.x."""
    a = np.asarray(a)
    v = np.asarray(list(valeurs))
    if hasattr(np, "isin"):
        return np.isin(a, v)
    return np.in1d(a.ravel(), v).reshape(a.shape)    # numpy ancien (ArcMap)


# =============================================================================
# 1. LECTURE DES COORDONNÉES
# =============================================================================
_DMS_RE = re.compile(
    r"^\s*([+-]?\d+(?:[.,]\d+)?)\s*(?:°|d|º|\s)\s*"
    r"(?:(\d+(?:[.,]\d+)?)\s*(?:'|’|′|m|\s)\s*)?"
    r"(?:(\d+(?:[.,]\d+)?)\s*(?:\"|”|″|''|s)?\s*)?"
    r"([NSEWO])?\s*$", re.IGNORECASE)


def lire_coordonnee(texte):
    """Convertit une coordonnée saisie en nombre décimal.

    Formats acceptés :
      - métrique (UTM ou autre projection) : « 313500 », « 1576000,25 »,
        « 1 576 000 » (espaces de milliers acceptés) ;
      - degrés décimaux : « 2.2167 », « -13,5 », « 13.35N », « 2.2 W » ;
      - degrés-minutes-secondes : « 2°13'30"E », « 13 21 30 N »,
        « N 13°21'30" », « 2d13m30sE » ;
      O ou W (Ouest) et S (Sud) donnent une valeur négative.
    """
    if texte is None:
        raise ValueError("coordonnée vide")
    s = ("%s" % texte).strip().replace("\u00a0", " ").replace("\u202f", " ")
    if not s:
        raise ValueError("coordonnée vide")
    try:
        return float(s.replace(",", "."))
    except ValueError:
        pass
    # hémisphère placé en tête : « N 13°21'30" »
    if s[0].upper() in "NSEWO" and len(s) > 1 and not s[1].isalpha():
        s = s[1:].strip() + s[0]
    m = _DMS_RE.match(s)
    if m:
        d = float(m.group(1).replace(",", "."))
        mi = float(m.group(2).replace(",", ".")) if m.group(2) else 0.0
        se = float(m.group(3).replace(",", ".")) if m.group(3) else 0.0
        if mi < 60 and se < 60:
            signe = -1.0 if d < 0 else 1.0
            val = abs(d) + mi / 60.0 + se / 3600.0
            h = (m.group(4) or "").upper()
            if h in ("S", "W", "O"):
                signe = -1.0
            return signe * val
    # nombre écrit avec des espaces de milliers (« 1 576 000 »)
    compact = s.replace(" ", "")
    signe = 1.0
    if compact and compact[-1].upper() in "NSEWO":
        if compact[-1].upper() in "SWO":
            signe = -1.0
        compact = compact[:-1]
    try:
        return signe * float(compact.replace(",", "."))
    except ValueError:
        raise ValueError("coordonnée illisible : %s" % texte)


def coordonnees_geographiques(points):
    """True si toutes les coordonnées X/Y des points ressemblent à des degrés
    (|X| <= 180 et |Y| <= 90), False si elles sont métriques (UTM, Lambert...).
    points : liste de (colonne, ligne, X, Y)."""
    if not points:
        return None
    return all(abs(p[2]) <= 180.0 and abs(p[3]) <= 90.0 for p in points)


def controler_coordonnees(points, scr_geographique):
    """Vérifie que les coordonnées saisies correspondent au système choisi.
    Renvoie un message d'erreur, ou None si tout est cohérent."""
    geo = coordonnees_geographiques(points)
    if geo is None:
        return None
    if geo and not scr_geographique:
        return ("Les coordonnées saisies sont en degrés (géographiques) alors que le "
                "système choisi est métrique (UTM ou projection). Choisissez « "
                "Géographiques (degrés) » ou saisissez des coordonnées en mètres.")
    if not geo and scr_geographique:
        return ("Les coordonnées saisies sont en mètres (UTM ou projection) alors que "
                "le système choisi est géographique (degrés). Choisissez « UTM (mètres) » "
                "avec la bonne zone, ou saisissez des coordonnées en degrés.")
    return None


def epsg_utm(zone, hemisphere="N"):
    """Code EPSG du système WGS 84 / UTM d'une zone (1 à 60) et d'un
    hémisphère (N ou S). Niger : zones 31 (ouest), 32 (centre) et 33 (est),
    hémisphère Nord."""
    zone = int(zone)
    if not 1 <= zone <= 60:
        raise ValueError("zone UTM entre 1 et 60")
    return (32700 if ("%s" % hemisphere).strip().upper().startswith("S") else 32600) + zone


# =============================================================================
# 2. POINTS DE CALAGE À PARTIR DU CARROYAGE
# =============================================================================
def intersections_carroyage(meridiens, paralleles):
    """Calcule les points de calage aux croisements du carroyage.

    Sur beaucoup de cartes, seules des graduations sont portées sur le cadre
    (ex. « 2°13'30"E » en haut et en bas, « 13°21'0"N » à gauche et à
    droite). Un clic sur une graduation ne donne qu'une coordonnée. On relie
    donc les deux graduations d'un même méridien (haut et bas) et celles
    d'un même parallèle (gauche et droite) ; chaque croisement d'un méridien
    et d'un parallèle donne un point de calage complet.

    meridiens  : liste de ((col1, lig1), (col2, lig2), longitude_ou_X)
    paralleles : liste de ((col1, lig1), (col2, lig2), latitude_ou_Y)
    Renvoie une liste de (colonne, ligne, X, Y).
    """
    pts = []
    for (a1, a2, x) in meridiens:
        for (b1, b2, y) in paralleles:
            p = _intersection(a1, a2, b1, b2)
            if p is not None:
                pts.append((p[0], p[1], float(x), float(y)))
    return pts


def _intersection(p1, p2, p3, p4):
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(d) < 1e-12:
        return None
    a = x1 * y2 - y1 * x2
    b = x3 * y4 - y3 * x4
    return ((a * (x3 - x4) - (x1 - x2) * b) / d,
            (a * (y3 - y4) - (y1 - y2) * b) / d)


# =============================================================================
# 3. TRANSFORMATION IMAGE -> TERRAIN
# =============================================================================
class Transformation(object):
    """Transformation (colonne, ligne) -> (X, Y) ajustée par moindres carrés.

    ordre 1 : affine (6 paramètres, au moins 3 points ; 4 ou plus
              recommandés pour contrôler les résidus) ;
    ordre 2 : polynomiale d'ordre 2 (12 paramètres, au moins 6 points),
              utile pour une carte scannée légèrement déformée.

    Les coordonnées sont centrées avant le calcul pour la stabilité
    numérique (coordonnées UTM de l'ordre de 10^6).
    """

    def __init__(self, ordre=1):
        if ordre not in (1, 2):
            raise ValueError("ordre de transformation 1 ou 2")
        self.ordre = ordre
        self.cx = self.cy = self.ox = self.oy = 0.0
        self.coef_x = self.coef_y = None
        self.residus = []
        self.rms = None
        self.points = []

    # -- termes du polynôme ---------------------------------------------------
    def _termes(self, c, l):
        c = np.asarray(c, dtype=float) - self.cx
        l = np.asarray(l, dtype=float) - self.cy
        un = np.ones_like(c)
        if self.ordre == 1:
            return np.column_stack([un, c, l])
        return np.column_stack([un, c, l, c * c, c * l, l * l])

    @property
    def nb_min_points(self):
        return 3 if self.ordre == 1 else 6

    def ajuster(self, points):
        """points : liste de (colonne, ligne, X, Y). Renvoie self."""
        pts = [tuple(float(v) for v in p[:4]) for p in points]
        if len(pts) < self.nb_min_points:
            raise ValueError("Il faut au moins %d points de calage pour une "
                             "transformation d'ordre %d (%d fournis)."
                             % (self.nb_min_points, self.ordre, len(pts)))
        a = np.array(pts, dtype=float)
        self.points = pts
        self.cx, self.cy = a[:, 0].mean(), a[:, 1].mean()
        self.ox, self.oy = a[:, 2].mean(), a[:, 3].mean()
        m = self._termes(a[:, 0], a[:, 1])
        self.coef_x = np.linalg.lstsq(m, a[:, 2] - self.ox, rcond=-1)[0]
        self.coef_y = np.linalg.lstsq(m, a[:, 3] - self.oy, rcond=-1)[0]
        xp, yp = self.appliquer(a[:, 0], a[:, 1])
        dx, dy = xp - a[:, 2], yp - a[:, 3]
        self.residus = list(zip(dx.tolist(), dy.tolist(),
                                np.hypot(dx, dy).tolist()))
        self.rms = float(np.sqrt(np.mean(dx * dx + dy * dy)))
        return self

    def appliquer(self, c, l):
        """Transforme des positions image (tableaux) en coordonnées terrain."""
        m = self._termes(np.atleast_1d(c), np.atleast_1d(l))
        return m.dot(self.coef_x) + self.ox, m.dot(self.coef_y) + self.oy

    def appliquer_point(self, c, l):
        x, y = self.appliquer([c], [l])
        return float(x[0]), float(y[0])

    def taille_pixel(self):
        """Taille moyenne d'un pixel sur le terrain (unités des coordonnées)."""
        c, l = self.cx, self.cy
        x0, y0 = self.appliquer_point(c, l)
        x1, y1 = self.appliquer_point(c + 1, l)
        x2, y2 = self.appliquer_point(c, l + 1)
        return 0.5 * (math.hypot(x1 - x0, y1 - y0) + math.hypot(x2 - x0, y2 - y0))

    def geotransform(self):
        """Géotransformation GDAL (affine seulement) :
        X = GT0 + col*GT1 + lig*GT2 ; Y = GT3 + col*GT4 + lig*GT5."""
        if self.ordre != 1:
            raise ValueError("géotransformation disponible pour l'ordre 1 seulement")
        x0, y0 = self.appliquer_point(0.0, 0.0)
        x1, y1 = self.appliquer_point(1.0, 0.0)
        x2, y2 = self.appliquer_point(0.0, 1.0)
        return (x0, x1 - x0, x2 - x0, y0, y1 - y0, y2 - y0)

    def fichier_monde(self):
        """Contenu d'un fichier de calage « world file » (.pgw, .tfw, .jgw...).
        Les fichiers de calage donnent le centre du pixel supérieur gauche."""
        gt = self.geotransform()
        c = gt[0] + 0.5 * gt[1] + 0.5 * gt[2]
        f = gt[3] + 0.5 * gt[4] + 0.5 * gt[5]
        return "%.12f\n%.12f\n%.12f\n%.12f\n%.10f\n%.10f\n" % (
            gt[1], gt[4], gt[2], gt[5], c, f)

    def rapport(self, unite=""):
        """Texte récapitulatif des résidus, affiché dans les journaux."""
        lignes = ["Transformation %s - %d points - RMS = %.6g %s"
                  % ("affine (ordre 1)" if self.ordre == 1 else "polynomiale (ordre 2)",
                     len(self.points), self.rms, unite)]
        for i, (p, r) in enumerate(zip(self.points, self.residus)):
            lignes.append("  P%-3d col=%9.2f lig=%9.2f  X=%14.6f Y=%14.6f  "
                          "résidu=%.4g" % (i + 1, p[0], p[1], p[2], p[3], r[2]))
        return "\n".join(lignes)


# =============================================================================
# 4. CLASSIFICATION DES COULEURS DE LA LÉGENDE
# =============================================================================
class Classe(object):
    """Une entrée de la légende à extraire.

    nom       : nom de la classe (champ CLASSE des fichiers de forme) ;
    rgb       : couleur de référence (R, G, B), relevée sur la carte ;
    tolerance : écart de couleur maximal accepté (distance euclidienne RVB,
                0 à 441 ; 40 à 60 convient à la plupart des cartes) ;
    type      : « Automatique » (par défaut : chaque objet de cette couleur
                devient point, ligne ou polygone selon sa forme),
                « Polygone », « Ligne » ou « Point » (type imposé), ou
                « Ignorer » (couleur reconnue mais non exportée : fond,
                texte, cadre).
    comblement: distance de comblement propre à la classe (pixels) ; vide
                = valeur générale. À augmenter pour une surface dessinée
                en hachures ou en pointillés espacés (la moitié de
                l'écartement des hachures suffit).
    Plusieurs lignes portant le même nom sont fusionnées : une classe
    hachurée peut ainsi être décrite par ses deux couleurs.
    """

    def __init__(self, nom, rgb, tolerance=45, type_="Automatique", comblement=None):
        self.nom = ("%s" % nom).strip() or "Classe"
        self.rgb = tuple(int(round(float(v))) for v in rgb)
        self.tolerance = float(tolerance)
        if type_ not in TYPES_CLASSE:
            raise ValueError("type de classe inconnu : %s" % type_)
        self.type = type_
        if comblement in ("", None):
            self.comblement = None
        else:
            self.comblement = int(float(comblement))

    def en_liste(self):
        return [self.nom, self.rgb[0], self.rgb[1], self.rgb[2],
                self.tolerance, self.type,
                "" if self.comblement is None else self.comblement]


def noms_classes(classes):
    """Liste ordonnée des noms distincts ; l'indice + 1 est le code raster."""
    noms = []
    for c in classes:
        if c.nom not in noms:
            noms.append(c.nom)
    return noms


def classifier(rgb, classes, masques=None, taille_bloc=512):
    """Attribue à chaque pixel le code de la classe dont la couleur est la
    plus proche, si l'écart est inférieur à la tolérance de cette classe.

    rgb     : tableau (lignes, colonnes, 3) d'entiers 0-255 ;
    classes : liste de Classe ;
    masques : liste de rectangles (col0, lig0, col1, lig1) exclus (légende,
              titre, échelle, cartouche...).
    Renvoie un tableau int16 : 0 = non classé, k = k-ième nom de classe.
    """
    h, w = rgb.shape[:2]
    noms = noms_classes(classes)
    ref = np.array([c.rgb for c in classes], dtype=np.float32)
    tol2 = np.array([c.tolerance ** 2 for c in classes], dtype=np.float32)
    code = np.array([noms.index(c.nom) + 1 for c in classes], dtype=np.int16)
    out = np.zeros((h, w), dtype=np.int16)
    for l0 in range(0, h, taille_bloc):
        bloc = rgb[l0:l0 + taille_bloc, :, :3].astype(np.float32)
        d2 = ((bloc[:, :, None, :] - ref[None, None, :, :]) ** 2).sum(axis=3)
        k = d2.argmin(axis=2)
        dmin = d2.min(axis=2)
        ok = dmin <= tol2[k]
        out[l0:l0 + taille_bloc] = np.where(ok, code[k], 0)
    appliquer_masques(out, masques)
    return out


def appliquer_masques(labels, masques):
    """Met à 0 les pixels des rectangles masqués (en place)."""
    if not masques:
        return labels
    h, w = labels.shape
    for m in masques:
        c0, l0, c1, l1 = [int(round(float(v))) for v in m[:4]]
        c0, c1 = sorted((max(0, c0), min(w, c1)))
        l0, l1 = sorted((max(0, l0), min(h, l1)))
        labels[l0:l1, c0:c1] = 0
    return labels


# =============================================================================
# 5. FILTRES DE NETTOYAGE
# =============================================================================
def _somme_fenetre(m, r):
    """Somme de m sur une fenêtre carrée (2r+1) centrée, par image intégrale."""
    h, w = m.shape
    p = np.zeros((h + 2 * r + 1, w + 2 * r + 1), dtype=np.int32)
    p[r + 1:r + 1 + h, r + 1:r + 1 + w] = m
    s = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    return s[k:, k:] - s[:-k, k:] - s[k:, :-k] + s[:-k, :-k]


def filtre_majoritaire(labels, taille=3, ignorer_zero=False):
    """Remplace chaque pixel par la classe la plus fréquente dans une fenêtre
    carrée de « taille » pixels (impair). Élimine les petits bruits : bords
    de texte, liserés, pixels isolés.
    ignorer_zero : le fond non classé ne participe pas au vote."""
    taille = int(taille)
    if taille < 3:
        return labels
    r = taille // 2
    codes = [v for v in np.unique(labels) if not (ignorer_zero and v == 0)]
    if not codes:
        return labels
    best = np.zeros(labels.shape, dtype=np.int32) - 1
    out = labels.copy()
    for v in codes:
        s = _somme_fenetre((labels == v).astype(np.uint8), r)
        plus = s > best
        out[plus] = v
        best[plus] = s[plus]
    return out


def _decaler(a, dl, dc, remplissage=0):
    """Décale un tableau 2D de (dl, dc) pixels."""
    h, w = a.shape
    out = np.empty_like(a)
    out[...] = remplissage
    ls = slice(max(dl, 0), h + min(dl, 0))
    ld = slice(max(-dl, 0), h + min(-dl, 0))
    cs = slice(max(dc, 0), w + min(dc, 0))
    cd = slice(max(-dc, 0), w + min(-dc, 0))
    out[ld, cd] = a[ls, cs]
    return out


def combler(labels, distance=3, codes=None):
    """Étend les classes dans les pixels non classés (0) voisins.

    distance : nombre de pixels (entier), ou dictionnaire {code: distance}
               pour donner à chaque classe sa propre distance ;
    codes    : liste des codes autorisés à s'étendre (None = tous).
    Sert à reconstituer les surfaces dessinées en pointillés ou en hachures
    (lit de sable, habitations) et à effacer le texte et les symboles posés
    sur une zone colorée."""
    out = labels.copy()
    if isinstance(distance, dict):
        dist = dict((int(k), int(v)) for k, v in distance.items())
    else:
        dist = None
        dmax = int(distance)
    if dist is not None:
        dmax = max(dist.values()) if dist else 0
    for i in range(dmax):
        vide = out == 0
        if not vide.any():
            break
        actifs = codes
        if dist is not None:
            actifs = [k for k, d in dist.items() if d > i and (codes is None or k in codes)]
            if not actifs:
                break
        cand = np.zeros_like(out)
        for dl, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            dec = _decaler(out, dl, dc)
            if actifs is not None:
                dec[~_isin(dec, actifs)] = 0
            prendre = (cand == 0) & (dec != 0)
            cand[prendre] = dec[prendre]
        prendre = vide & (cand != 0)
        if not prendre.any():
            break
        out[prendre] = cand[prendre]
    return out


def retracter(avant, apres, graines, distance):
    """Fermeture morphologique : les pixels ajoutés par le comblement
    (0 dans « avant », classés dans « apres ») sont rendus au fond s'ils
    sont à moins de « distance » pixels d'une graine de fond (graines :
    tableau booléen, en général le grand fond extérieur de la carte).
    Les bords des surfaces retrouvent ainsi leur position d'origine, tandis
    que les vides intérieurs (texte, symboles, hachures) restent comblés."""
    ajoute = (avant == 0) & (apres != 0)
    fond = graines.copy()
    for _ in range(int(distance)):
        voisin = np.zeros(fond.shape, dtype=bool)
        for dl, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            voisin |= _decaler(fond, dl, dc, False)
        retirer = ajoute & voisin & ~fond
        if not retirer.any():
            break
        fond |= retirer
    out = apres.copy()
    out[fond & ajoute] = 0
    return out


def nettoyer(labels, classes, taille_majoritaire=5, comblement=3,
             aire_min=0, tamis=None):
    """Chaîne de nettoyage appliquée avant la vectorisation :
    1) les classes « Ignorer » et les symboles ponctuels sont retirés ;
    2) comblement des vides (distance générale ou propre à chaque classe) ;
    3) rétraction des bords à partir du grand fond de la carte, pour que
       les surfaces ne débordent pas (nécessite la fonction de tamisage) ;
    4) filtre majoritaire ;
    5) tamisage : les taches et les trous de moins de « aire_min » pixels
       sont fondus dans la classe voisine.
    tamis : fonction tamis(tableau, seuil) -> tableau (GDAL dans QGIS,
            scipy dans ArcGIS Pro) ; None = étapes 3 et 5 non réalisées.
    Les symboles ponctuels sont renvoyés à part, non modifiés."""
    noms = noms_classes(classes)
    type_par_code = {}
    dist = {}
    for c in classes:
        k = noms.index(c.nom) + 1
        type_par_code[k] = c.type
        if c.type == "Polygone":
            d = c.comblement if c.comblement is not None else comblement
            dist[k] = max(dist.get(k, 0), int(d))
    pts = [k for k, t in type_par_code.items() if t == "Point"]
    out = labels.copy()
    points = _isin(labels, pts) if pts else np.zeros(labels.shape, bool)
    out[points] = 0
    # les couleurs « Ignorer » (fond, texte, cadre) redeviennent du vide :
    # elles ont seulement servi à ne pas être confondues avec une vraie classe
    for k, t in type_par_code.items():
        if t == "Ignorer":
            out[out == k] = 0
    avant = out.copy()
    if dist and max(dist.values()) > 0:
        out = combler(out, dist)
        if tamis is not None and aire_min > 1:
            vide = (out == 0).astype(np.int16)
            graines = tamis(vide, max(int(aire_min), 1)) == 1
            out = retracter(avant, out, graines, max(dist.values()))
    if taille_majoritaire >= 3:
        out = filtre_majoritaire(out, taille_majoritaire)
    if tamis is not None and aire_min > 1:
        out = tamis(out, int(aire_min))
    sortie_points = np.where(points, labels, 0).astype(np.int16)
    return out.astype(np.int16), sortie_points


def tamiser(labels, aire_min, connexite=8):
    """Supprime les taches (et les trous, valeur 0) de moins de « aire_min »
    pixels et les remplace par la classe voisine (comme l'outil « Tamiser »
    de GDAL). Évite les trous laissés par le texte ou les petits symboles.
    Nécessite scipy (présent dans ArcGIS Pro ; absent d'ArcMap 10.x) :
    sans scipy, le tableau est renvoyé tel quel et la fonction renvoie
    (labels, False)."""
    try:
        from scipy import ndimage
    except ImportError:
        return labels, False
    aire_min = int(aire_min)
    if aire_min <= 1:
        return labels, True
    out = labels.copy()
    struct = np.ones((3, 3)) if connexite == 8 else None
    petits = np.zeros(labels.shape, dtype=bool)
    for v in np.unique(labels):
        comp, n = ndimage.label(labels == v, structure=struct)
        if n == 0:
            continue
        tailles = np.bincount(comp.ravel())
        trop_petit = tailles < aire_min
        trop_petit[0] = False
        petits |= trop_petit[comp]
    out[petits] = 0
    # les pixels libérés prennent la classe voisine (comblement limité aux
    # pixels supprimés, le fond d'origine n'est pas modifié)
    out[petits] = -1
    vide = out == -1
    out[vide] = 0
    rempli = combler(out, distance=int(np.sqrt(aire_min)) + 2)
    out[vide] = rempli[vide]
    return out, True


def tamis_scipy(labels, aire_min):
    """Adaptateur de tamiser() au format attendu par nettoyer()."""
    return tamiser(labels, aire_min)[0]


def scipy_disponible():
    try:
        import scipy.ndimage  # noqa
        return True
    except ImportError:
        return False


def est_symbole_ponctuel(aire_px, larg_px, haut_px, aire_min, aire_max,
                         compacite_min=0.5):
    """Décide si une tache de couleur est un symbole ponctuel (cercle, carré,
    triangle) et non un caractère de texte ou un trait : aire comprise entre
    aire_min et aire_max (pixels), proportions proches d'un carré, et tache
    bien remplie (aire / aire du rectangle englobant >= compacite_min)."""
    if aire_px < aire_min or aire_px > aire_max or larg_px <= 0 or haut_px <= 0:
        return False
    rapport = float(larg_px) / float(haut_px)
    if rapport < 0.6 or rapport > 1.67:
        return False
    return aire_px / float(larg_px * haut_px) >= compacite_min


def couleur_mediane(rgb, col, lig, rayon=2):
    """Couleur médiane autour d'un pixel (sert au prélèvement des couleurs)."""
    h, w = rgb.shape[:2]
    c, l = int(col), int(lig)
    zone = rgb[max(0, l - rayon):min(h, l + rayon + 1),
               max(0, c - rayon):min(w, c + rayon + 1), :3].reshape(-1, 3)
    return tuple(int(v) for v in np.median(zone, axis=0))


def statistiques_classes(labels, classes):
    """Nombre de pixels par classe (contrôle de la classification)."""
    noms = noms_classes(classes)
    n = np.bincount(labels.ravel().astype(np.int64), minlength=len(noms) + 1)
    return [(nom, int(n[i + 1])) for i, nom in enumerate(noms)]


# =============================================================================
# 6. FICHIERS DE CONFIGURATION (CSV et JSON communs QGIS / ArcGIS)
# =============================================================================
def _ouvrir(chemin, mode):
    return io.open(chemin, mode, encoding="utf-8-sig" if "r" in mode else "utf-8",
                   newline="" if "w" in mode else None)


def _lire_lignes_csv(chemin):
    lignes = []
    with _ouvrir(chemin, "r") as f:
        for brut in f:
            s = brut.strip()
            if not s or s.startswith("#"):
                continue
            sep = ";" if s.count(";") >= s.count(",") else ","
            lignes.append([v.strip() for v in s.split(sep)])
    if lignes and not _est_nombre(lignes[0][1] if len(lignes[0]) > 1 else ""):
        if not _est_coord(lignes[0][0]):
            lignes = lignes[1:]          # en-tête
    return lignes


def _est_nombre(s):
    try:
        float(("%s" % s).replace(",", "."))
        return True
    except ValueError:
        return False


def _est_coord(s):
    try:
        lire_coordonnee(s)
        return True
    except ValueError:
        return False


def lire_points_csv(chemin):
    """CSV des points de calage : colonne;ligne;X;Y (X/Y en décimal ou DMS)."""
    pts = []
    for v in _lire_lignes_csv(chemin):
        if len(v) >= 4:
            pts.append((float(v[0].replace(",", ".")), float(v[1].replace(",", ".")),
                        lire_coordonnee(v[2]), lire_coordonnee(v[3])))
    return pts


def ecrire_points_csv(chemin, points):
    with _ouvrir(chemin, "w") as f:
        f.write("colonne;ligne;X;Y\n")
        for p in points:
            f.write("%.3f;%.3f;%.10f;%.10f\n" % tuple(p[:4]))


def lire_classes_csv(chemin):
    """CSV des classes : nom;R;G;B;tolerance;type;comblement
    (comblement facultatif, en pixels)."""
    cl = []
    for v in _lire_lignes_csv(chemin):
        if len(v) >= 4:
            tol = float(v[4].replace(",", ".")) if len(v) > 4 and v[4] else 45
            typ = v[5] if len(v) > 5 and v[5] in TYPES_CLASSE else "Automatique"
            comb = v[6] if len(v) > 6 and v[6] else None
            cl.append(Classe(v[0], (v[1], v[2], v[3]), tol, typ, comb))
    return cl


def ecrire_classes_csv(chemin, classes):
    with _ouvrir(chemin, "w") as f:
        f.write("nom;R;G;B;tolerance;type;comblement\n")
        for c in classes:
            f.write("%s;%d;%d;%d;%g;%s;%s\n" % (
                c.nom, c.rgb[0], c.rgb[1], c.rgb[2], c.tolerance, c.type,
                "" if c.comblement is None else c.comblement))


def lire_masques_csv(chemin):
    """CSV des masques : col0;lig0;col1;lig1."""
    return [tuple(float(x.replace(",", ".")) for x in v[:4])
            for v in _lire_lignes_csv(chemin) if len(v) >= 4]


def ecrire_masques_csv(chemin, masques):
    with _ouvrir(chemin, "w") as f:
        f.write("col0;lig0;col1;lig1\n")
        for m in masques:
            f.write("%.1f;%.1f;%.1f;%.1f\n" % tuple(m[:4]))


def enregistrer_projet(chemin, projet):
    """Enregistre un projet complet (dict) au format JSON :
    image, scr_points, scr_sortie, ordre, points, graduations, classes,
    masques, paramètres."""
    d = dict(projet)
    d["classes"] = [c.en_liste() if isinstance(c, Classe) else c
                    for c in projet.get("classes", [])]
    d["auteur_application"] = __author__
    with io.open(chemin, "w", encoding="utf-8") as f:
        txt = json.dumps(d, ensure_ascii=False, indent=2)
        f.write(txt if not isinstance(txt, bytes) else txt.decode("utf-8"))


def charger_projet(chemin):
    with io.open(chemin, "r", encoding="utf-8-sig") as f:
        d = json.load(f)
    d["classes"] = [Classe(c[0], c[1:4], c[4] if len(c) > 4 else 45,
                           c[5] if len(c) > 5 else "Automatique",
                           c[6] if len(c) > 6 else None)
                    for c in d.get("classes", [])]
    return d


def zone_utm_epsg(lon, lat):
    """Code EPSG de la zone UTM WGS 84 contenant (lon, lat). Sert au calcul
    des surfaces quand le système de sortie est géographique."""
    zone = int((lon + 180.0) // 6.0) + 1
    zone = min(max(zone, 1), 60)
    return (32600 if lat >= 0 else 32700) + zone


# =============================================================================
# 7. EXTRACTION AUTOMATIQUE (SANS LÉGENDE)
# =============================================================================
# Principe : les couleurs présentes sur la carte sont détectées
# automatiquement ; chaque tache de couleur (composante connexe) est ensuite
# reconnue par sa FORME :
#   - point    : petite tache compacte (rond, carré, triangle d'un symbole) ;
#   - ligne    : tache fine et allongée (piste, route, cours d'eau, limite),
#                réduite à son axe central (squelette) ;
#   - polygone : aplat de couleur ; une surface hachurée (réseau de traits
#                fins entourant des trous) devient le polygone de son contour ;
#                une surface en pointillés (nuage de petites taches) est
#                regroupée en polygone (« motif ») ;
#   - le reste (caractères de texte, fragments) est écarté.
# Les plateformes (QGIS/GDAL et ArcGIS) fournissent seulement la
# polygonisation des taches ; tout le reste est calculé ici.

PARAMETRES_AUTO = {
    "tolerance_palette": 40,   # écart RVB pour regrouper les teintes voisines
    "pixels_min_couleur": 1500,  # une couleur doit couvrir au moins n pixels
    "ignorer_fond": True,      # la couleur claire dominante (fond) est ignorée
    "aire_min": 400,           # surface minimale d'un polygone (pixels)
    "trou_min": 2500,          # trous plus petits comblés (texte, symboles)
    "point_min": 60,           # surface d'un symbole ponctuel (pixels)
    "point_max": 2500,
    "compacite_point": 0.5,    # remplissage minimal du rectangle englobant
    "epaisseur_max_ligne": 12,  # épaisseur maximale d'une ligne (pixels)
    "longueur_min_ligne": 60,  # longueur minimale d'une ligne (pixels)
    "allongement_ligne": 25,   # tracé jusqu'à 2,5 x l'épaisseur maxi pris pour
                               # une ligne s'il est au moins 25 fois plus long
                               # que large (piste, route à tirets)
    "ignorer_contours": True,  # écarter les traits qui bordent un polygone
    "motif_distance": 10,      # rayon de regroupement des pointillés (pixels)
    "motif_aire_min": 5000,    # surface minimale d'une zone en pointillés
    "simplification": 1.0,     # tolérance de simplification (pixels)
}


def parametres_auto(**kw):
    p = dict(PARAMETRES_AUTO)
    for k, v in kw.items():
        if v is not None:
            p[k] = v
    return p


def detecter_palette(rgb, masques=None, tolerance=40, pixels_min=1500,
                     ignorer_fond=True, max_couleurs=40):
    """Détecte automatiquement les couleurs de la carte.

    Les couleurs sont regroupées par teintes voisines (écart < tolérance),
    les couleurs de transition (pixels de bord, mélange de deux teintes) et
    les couleurs trop rares sont écartées. Renvoie une liste de Classe :
    « Couleur 01 », « Couleur 02 »... (type Automatique), la couleur claire
    dominante étant marquée « Fond (ignoré) » si ignorer_fond est vrai."""
    h, w = rgb.shape[:2]
    garde = np.ones((h, w), dtype=bool)
    if masques:
        z = np.ones((h, w), dtype=np.int16)
        appliquer_masques(z, masques)
        garde = z > 0
    pas = max(1, int(np.sqrt(h * w / 4e6)))          # sous-échantillonnage
    sous = rgb[::pas, ::pas, :3][garde[::pas, ::pas]].astype(np.int64)
    if sous.size == 0:
        return []
    q = (sous // 8)
    cle = (q[:, 0] << 10) | (q[:, 1] << 5) | q[:, 2]
    uniq, inv, nb = np.unique(cle, return_inverse=True, return_counts=True)
    somme = np.zeros((len(uniq), 3))
    for k in range(3):
        somme[:, k] = np.bincount(inv, weights=sous[:, k], minlength=len(uniq))
    moy = somme / nb[:, None]
    ordre = np.argsort(-nb)
    centres, poids = [], []
    seuil = max(1, pixels_min // (pas * pas))
    for i in ordre:
        c = moy[i]
        if centres:
            d = np.sqrt(((np.array(centres) - c) ** 2).sum(1))
            j = int(d.argmin())
            if d[j] <= tolerance:
                poids[j] += nb[i]
                centres[j] = centres[j] + (c - centres[j]) * (nb[i] / float(poids[j]))
                continue
        if nb[i] * 50 < seuil and len(centres) > 300:
            continue
        centres.append(c.copy())
        poids.append(int(nb[i]))
    retenus = [i for i in range(len(centres)) if poids[i] >= seuil]
    centres = [centres[i] for i in retenus]
    poids = [poids[i] for i in retenus]
    # écarter les couleurs de transition (mélange de deux couleurs plus fréquentes)
    garder = []
    for i, c in enumerate(centres):
        melange = False
        for a in range(len(centres)):
            for b in range(a + 1, len(centres)):
                if a == i or b == i or poids[a] < poids[i] or poids[b] < poids[i]:
                    continue
                ab = centres[b] - centres[a]
                t = float(np.dot(c - centres[a], ab) / max(np.dot(ab, ab), 1e-9))
                if 0.2 < t < 0.8 and np.sqrt(((centres[a] + t * ab - c) ** 2).sum()) < 7:
                    melange = True
        if not melange:
            garder.append(i)
    garder = sorted(garder, key=lambda i: -poids[i])[:max_couleurs]
    classes = []
    fond = None
    if ignorer_fond:
        clairs = [i for i in garder if centres[i].min() > 215]
        if clairs:
            fond = max(clairs, key=lambda i: poids[i])
    n = 0
    for i in garder:
        rgbi = tuple(int(round(v)) for v in centres[i])
        if i == fond:
            classes.append(Classe("Fond (ignoré)", rgbi, tolerance, "Ignorer"))
        else:
            n += 1
            classes.append(Classe("Couleur %02d" % n, rgbi, tolerance, "Automatique"))
    return classes


def couleur_hex(rgb):
    return "#%02X%02X%02X" % tuple(int(v) for v in rgb[:3])


# --- géométrie des anneaux (coordonnées pixel) -------------------------------
def aire_anneau(anneau):
    a = np.asarray(anneau, dtype=float)
    if len(a) < 3:
        return 0.0
    x, y = a[:, 0], a[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def longueur_anneau(anneau, ferme=True):
    a = np.asarray(anneau, dtype=float)
    if len(a) < 2:
        return 0.0
    if ferme:
        a = np.vstack([a, a[:1]])
    return float(np.hypot(*np.diff(a, axis=0).T).sum())


def rasteriser(anneaux, x0, y0, w, h):
    """Remplit (règle pair-impair) les anneaux sur une grille w x h dont le
    coin supérieur gauche est (x0, y0) ; teste le centre de chaque pixel."""
    m = np.zeros((h, w), dtype=bool)
    aretes = []
    for an in anneaux:
        a = np.asarray(an, dtype=float)
        if len(a) < 3:
            continue
        b = np.roll(a, -1, axis=0)
        aretes.append(np.column_stack([a, b]))
    if not aretes:
        return m
    e = np.vstack(aretes)
    e = e[e[:, 1] != e[:, 3]]
    ys = y0 + np.arange(h) + 0.5
    xs = x0 + np.arange(w) + 0.5
    for r, y in enumerate(ys):
        sel = ((e[:, 1] <= y) & (e[:, 3] > y)) | ((e[:, 3] <= y) & (e[:, 1] > y))
        if not sel.any():
            continue
        es = e[sel]
        xi = es[:, 0] + (y - es[:, 1]) * (es[:, 2] - es[:, 0]) / (es[:, 3] - es[:, 1])
        xi.sort()
        for k in range(0, len(xi) - 1, 2):
            c0 = int(np.ceil(xi[k] - x0 - 0.5))
            c1 = int(np.floor(xi[k + 1] - x0 - 0.5))
            if c1 >= c0:
                m[r, max(c0, 0):min(c1 + 1, w)] = True
    return m


def squelette(m):
    """Amincissement de Zhang-Suen : réduit une tache à son axe central
    d'un pixel d'épaisseur."""
    img = np.pad(m.astype(np.uint8), 1, mode="constant")
    while True:
        change = False
        for etape in (0, 1):
            p2 = img[:-2, 1:-1]
            p3 = img[:-2, 2:]
            p4 = img[1:-1, 2:]
            p5 = img[2:, 2:]
            p6 = img[2:, 1:-1]
            p7 = img[2:, :-2]
            p8 = img[1:-1, :-2]
            p9 = img[:-2, :-2]
            c = img[1:-1, 1:-1]
            voisins = [p2, p3, p4, p5, p6, p7, p8, p9]
            b = sum(v.astype(np.int16) for v in voisins)
            seq = voisins + [p2]
            a = sum(((seq[k] == 0) & (seq[k + 1] == 1)).astype(np.int16) for k in range(8))
            if etape == 0:
                cond = (p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0)
            else:
                cond = (p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0)
            suppr = (c == 1) & (b >= 2) & (b <= 6) & (a == 1) & cond
            if suppr.any():
                c[suppr] = 0
                change = True
        if not change:
            break
    return _amincir_escaliers(img[1:-1, 1:-1].astype(bool))


def _amincir_escaliers(sq):
    """Retire les pixels « en coin » d'un squelette : un pixel dont deux
    voisins directs (haut et droite, par exemple) se touchent déjà en
    diagonale est superflu et créerait de faux embranchements."""
    a = np.pad(sq, 1).astype(bool)
    h, w = a.shape
    ls, cs = np.nonzero(a)
    for l, c in zip(ls, cs):
        if not a[l, c]:
            continue
        n, s_, e, o = a[l - 1, c], a[l + 1, c], a[l, c + 1], a[l, c - 1]
        for v1, v2, opp1, opp2, diag in ((n, e, s_, o, a[l + 1, c - 1]),
                                         (e, s_, n, o, a[l - 1, c - 1]),
                                         (s_, o, n, e, a[l - 1, c + 1]),
                                         (o, n, s_, e, a[l + 1, c + 1])):
            if v1 and v2 and not opp1 and not opp2 and not diag:
                a[l, c] = False
                break
    return a[1:-1, 1:-1]


_VOISINS8 = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def tracer_squelette(sq, x0=0.0, y0=0.0, longueur_min=0):
    """Transforme un squelette (tableau booléen) en polylignes (listes de
    (col, lig) au centre des pixels). Les petites ramifications plus courtes
    que longueur_min sont supprimées."""
    pix = set(zip(*np.nonzero(sq)))
    if not pix:
        return []

    def voisins(p):
        return [(p[0] + dl, p[1] + dc) for dl, dc in _VOISINS8 if (p[0] + dl, p[1] + dc) in pix]

    deg = dict((p, len(voisins(p))) for p in pix)
    noeuds = set(p for p, d in deg.items() if d != 2)
    vus = set()
    lignes = []
    for n in list(noeuds):
        for v in voisins(n):
            if (n, v) in vus:
                continue
            chemin = [n, v]
            vus.add((n, v))
            vus.add((v, n))
            prec, cour = n, v
            while cour not in noeuds:
                suivants = [q for q in voisins(cour) if q != prec and (cour, q) not in vus]
                if not suivants:
                    break
                q = suivants[0]
                vus.add((cour, q))
                vus.add((q, cour))
                chemin.append(q)
                prec, cour = cour, q
            lignes.append(chemin)
    # boucles fermées sans nœud
    reste = pix - set(p for l in lignes for p in l)
    while reste:
        dep = reste.pop()
        chemin = [dep]
        prec, cour = None, dep
        while True:
            suivants = [q for q in voisins(cour) if q != prec and q in reste]
            if not suivants:
                break
            q = suivants[0]
            reste.discard(q)
            chemin.append(q)
            prec, cour = cour, q
        chemin.append(dep)
        if len(chemin) > 2:
            lignes.append(chemin)
    lignes = _fusionner_morceaux(lignes, longueur_min)
    out = []
    for l in lignes:
        pts = [(x0 + c + 0.5, y0 + r + 0.5) for (r, c) in l]
        if longueur_anneau(pts, ferme=False) > 0:
            out.append(pts)
    return out


def _longueur_pix(l):
    a = np.asarray(l, dtype=float)
    return float(np.hypot(*np.diff(a, axis=0).T).sum()) if len(a) > 1 else 0.0


def _fusionner_morceaux(lignes, longueur_min):
    """Supprime les petites ramifications (morceau court dont un bout est
    libre) et raccorde les morceaux qui ne se rencontrent qu'à deux : on
    obtient une polyligne continue par tronçon entre deux carrefours."""
    lignes = [list(l) for l in lignes if len(l) >= 2]
    while True:
        bouts = {}
        for i, l in enumerate(lignes):
            for b in (l[0], l[-1]):
                bouts.setdefault(b, []).append(i)
        # ramifications courtes
        retirer = set()
        if len(lignes) > 1:
            for i, l in enumerate(lignes):
                libre = len(bouts[l[0]]) == 1 or len(bouts[l[-1]]) == 1
                ferme = l[0] == l[-1]
                if libre and not ferme and _longueur_pix(l) < longueur_min:
                    autre = l[-1] if len(bouts[l[0]]) == 1 else l[0]
                    if len(bouts[autre]) > 1:
                        retirer.add(i)
        if retirer:
            lignes = [l for i, l in enumerate(lignes) if i not in retirer]
            continue
        # raccordement aux nœuds de degré 2
        fait = False
        for b, ids in bouts.items():
            if len(ids) == 2 and ids[0] != ids[1]:
                i, j = ids
                a, c = lignes[i], lignes[j]
                if a[-1] != b:
                    a = a[::-1]
                if c[0] != b:
                    c = c[::-1]
                lignes[i] = a + c[1:]
                del lignes[j]
                fait = True
                break
        if not fait:
            return lignes


def simplifier_ligne(pts, tol):
    """Simplification de Douglas-Peucker (tolérance en pixels)."""
    if tol <= 0 or len(pts) < 3:
        return list(pts)
    a = np.asarray(pts, dtype=float)
    garder = np.zeros(len(a), dtype=bool)
    garder[0] = garder[-1] = True
    pile = [(0, len(a) - 1)]
    while pile:
        i, j = pile.pop()
        if j <= i + 1:
            continue
        p, q = a[i], a[j]
        d = q - p
        n = np.hypot(*d)
        seg = a[i + 1:j]
        if n < 1e-12:
            dist = np.hypot(*(seg - p).T)
        else:
            dist = np.abs(d[0] * (seg[:, 1] - p[1]) - d[1] * (seg[:, 0] - p[0])) / n
        k = int(dist.argmax())
        if dist[k] > tol:
            garder[i + 1 + k] = True
            pile += [(i, i + 1 + k), (i + 1 + k, j)]
    return [tuple(v) for v in a[garder]]


def analyser_composantes(composantes, classes, params, forme_lab=None, masques=None):
    """Classe chaque tache de couleur en point, ligne, polygone ou écart.

    composantes : liste de (code, anneaux) en coordonnées pixel (col, lig),
                  anneaux[0] = contour extérieur, suivants = trous ;
    classes     : liste de Classe (code = rang du nom + 1) ;
    params      : dictionnaire (voir PARAMETRES_AUTO) ;
    forme_lab   : tableau des codes (sert à reconnaître les contours) ;
    masques     : rectangles exclus ; les traits qui longent leur bord (cadre,
                  bordure de légende coupés par le masque) sont écartés.
    Renvoie un dictionnaire :
      polygones : [(code, anneaux, origine)]  origine = aplat ou hachure ;
      lignes    : [(code, polyligne)] ;
      points    : [(code, (col, lig))] ;
      petits    : {code: [anneaux]} taches écartées, candidates aux motifs ;
      contours  : nombre de traits écartés parce qu'ils bordent un polygone.
    """
    noms = noms_classes(classes)
    type_code = {}
    for c in classes:
        type_code[noms.index(c.nom) + 1] = c.type
    p = params
    res = {"polygones": [], "lignes": [], "points": [], "petits": {}, "contours": 0}
    # 1er passage : mesures de forme de chaque tache
    mesures = []
    for code, anneaux in composantes:
        typ = type_code.get(code, "Automatique")
        if typ == "Ignorer" or not anneaux or len(anneaux[0]) < 3:
            continue
        ext, trous = anneaux[0], anneaux[1:]
        aire_trous = sum(aire_anneau(t) for t in trous)
        aire = aire_anneau(ext) - aire_trous
        if aire <= 0:
            continue
        perim = longueur_anneau(ext) + sum(longueur_anneau(t) for t in trous)
        a = np.asarray(ext, dtype=float)
        mesures.append((code, typ, anneaux, aire, aire_trous, perim,
                        float(np.ptp(a[:, 0])), float(np.ptp(a[:, 1]))))
    # couleurs « de surface » : celles qui forment au moins un grand aplat ;
    # leurs petites taches compactes sont des fragments, pas des symboles
    seuil_surface = max(p["aire_min"], 10 * p["point_max"])
    surfaces = set(m[0] for m in mesures if m[3] >= seuil_surface and
                   2.0 * m[3] / max(m[5], 1e-9) > p["epaisseur_max_ligne"])
    lab_surf = None
    if forme_lab is not None and p.get("ignorer_contours"):
        lab_surf = np.where(_isin(forme_lab, list(surfaces)), forme_lab, 0) if surfaces \
            else np.zeros(forme_lab.shape, dtype=forme_lab.dtype)
    # 2e passage : décision
    for code, typ, anneaux, aire, aire_trous, perim, larg, haut in mesures:
        ext, trous = anneaux[0], anneaux[1:]
        epaisseur = 2.0 * aire / max(perim, 1e-9)
        longueur = perim / 2.0
        mince = epaisseur <= p["epaisseur_max_ligne"]
        hachure = (mince and len(trous) >= 3 and
                   aire_trous / max(aire + aire_trous, 1e-9) >= 0.4 and
                   aire + aire_trous >= p["aire_min"])
        rond = (not trous and 4 * np.pi * aire / max(perim * perim, 1e-9) >= 0.45)
        ponctuel = rond and est_symbole_ponctuel(aire, larg, haut, p["point_min"],
                                                 p["point_max"], p["compacite_point"])
        if typ == "Point" or (typ == "Automatique" and ponctuel and code not in surfaces):
            if ponctuel or (typ == "Point" and p["point_min"] <= aire <= p["point_max"]):
                res["points"].append((code, _centre_anneau(ext)))
                continue
        if hachure and typ in ("Automatique", "Polygone"):
            res["polygones"].append((code, [ext], "hachure"))
            continue
        etendue = max(larg, haut)
        # tracé épais dont le milieu est souligné de tirets (piste, route) :
        # les tirets font des petits trous ; on les comble pour juger la forme
        gros_trous = [t for t in trous if aire_anneau(t) >= p["trou_min"]]
        aire_pleine = aire_anneau(ext) - sum(aire_anneau(t) for t in gros_trous)
        perim_plein = longueur_anneau(ext) + sum(longueur_anneau(t) for t in gros_trous)
        ep_pleine = 2.0 * aire_pleine / max(perim_plein, 1e-9)
        allonge = (perim_plein / 2.0) / max(ep_pleine, 1e-9)
        trace = (not hachure and ep_pleine <= 2.5 * p["epaisseur_max_ligne"] and
                 allonge >= p["allongement_ligne"] and code not in surfaces)
        # fragment court et trapu d'une couleur de surface (morceau de
        # fleuve, de bande de sol coupé par une étiquette) : polygone
        if typ == "Automatique" and mince and code in surfaces and \
                aire >= p["aire_min"] and allonge < p["allongement_ligne"]:
            res["polygones"].append((code, [ext] + gros_trous, "aplat"))
            continue
        if (typ == "Ligne" or (typ == "Automatique" and (mince or trace))) and \
                longueur >= p["longueur_min_ligne"] and etendue >= p["longueur_min_ligne"]:
            for l in _axe_composante([ext] + gros_trous, p):
                if typ == "Automatique" and lab_surf is not None and (
                        _est_contour(l, code, lab_surf) if ep_pleine <= p["epaisseur_max_ligne"]
                        else _borde_aplat(l, code, lab_surf, ep_pleine / 2.0 + 4)):
                    res["contours"] += 1
                    continue
                if masques and _longe_masque(l, masques):
                    res["contours"] += 1
                    continue
                if longueur_anneau(l, ferme=False) >= p["longueur_min_ligne"] / 2.0:
                    res["lignes"].append((code, l))
            continue
        epais = epaisseur > p["epaisseur_max_ligne"] / 2.0
        if aire >= p["aire_min"] and (typ == "Polygone" or (typ == "Automatique" and epais)):
            gardes = [t for t in trous if aire_anneau(t) >= p["trou_min"]]
            res["polygones"].append((code, [ext] + gardes, "aplat"))
            continue
        # seules les toutes petites taches (points d'un semis, tirets courts)
        # peuvent former un motif ; les caractères de texte, plus gros, non
        if aire < p["point_min"]:
            res["petits"].setdefault(code, []).append(anneaux)
    return res


def _longe_masque(ligne, masques, distance=15, seuil=0.6):
    """Vrai si le trait suit le bord d'un rectangle masqué (morceau de cadre
    ou de bordure de légende laissé par le masque)."""
    a = np.asarray(ligne, dtype=float)
    if len(a) < 2:
        return False
    # échantillonnage régulier le long du trait (et non aux seuls sommets,
    # qui peuvent être regroupés à une extrémité après simplification)
    lg = np.r_[0, np.cumsum(np.hypot(*np.diff(a, axis=0).T))]
    if lg[-1] <= 0:
        return False
    pos = np.arange(0, lg[-1] + 1e-9, 2.0)
    a = np.column_stack([np.interp(pos, lg, a[:, 0]), np.interp(pos, lg, a[:, 1])])
    proche = np.zeros(len(a), dtype=bool)
    for m in masques:
        c0, l0, c1, l1 = [float(v) for v in m[:4]]
        dans_c = (a[:, 0] >= c0 - distance) & (a[:, 0] <= c1 + distance)
        dans_l = (a[:, 1] >= l0 - distance) & (a[:, 1] <= l1 + distance)
        bord = ((np.abs(a[:, 0] - c0) <= distance) | (np.abs(a[:, 0] - c1) <= distance)) & dans_l
        bord |= ((np.abs(a[:, 1] - l0) <= distance) | (np.abs(a[:, 1] - l1) <= distance)) & dans_c
        proche |= bord
    return proche.mean() >= seuil


def _est_contour(ligne, code, lab, rayon=3, seuil=0.6):
    """Vrai si le trait borde un aplat de couleur (contour d'un polygone,
    liseré) : lab ne contient que les couleurs de surface (le reste à 0) ;
    autour de la majorité des points du trait on trouve un aplat d'un côté
    et autre chose de l'autre. Une piste ou une rivière tracée sur un fond
    uniforme, ou à l'intérieur d'un aplat, n'a qu'un seul voisinage."""
    h, w = lab.shape
    a = np.asarray(ligne, dtype=float)
    if len(a) < 2:
        return False
    # échantillonnage tous les 2 pixels le long du trait
    lg = np.r_[0, np.cumsum(np.hypot(*np.diff(a, axis=0).T))]
    pos = np.arange(0, lg[-1] + 1e-9, 2.0)
    xs = np.interp(pos, lg, a[:, 0])
    ys = np.interp(pos, lg, a[:, 1])
    n = 0
    for x, y in zip(xs, ys):
        c, l = int(x), int(y)
        v = lab[max(0, l - rayon):min(h, l + rayon + 1), max(0, c - rayon):min(w, c + rayon + 1)]
        autres = np.unique(v[v != code])
        if len(autres) >= 2 and (autres > 0).any():
            n += 1
    return n >= seuil * max(len(xs), 1)


def _borde_aplat(ligne, code, lab, decalage, seuil=0.5):
    """Pour un tracé épais : vrai si, de part et d'autre de son axe (à la
    distance « decalage »), on trouve d'un côté un aplat d'une autre couleur
    et de l'autre côté autre chose : c'est alors une bande de bordure et non
    une piste ou un cours d'eau, qui ont le même voisinage des deux côtés."""
    h, w = lab.shape
    a = np.asarray(ligne, dtype=float)
    if len(a) < 2:
        return False
    lg = np.r_[0, np.cumsum(np.hypot(*np.diff(a, axis=0).T))]
    if lg[-1] <= 0:
        return False
    pos = np.linspace(0, lg[-1], max(int(lg[-1] / 3.0), 3))
    xs = np.interp(pos, lg, a[:, 0])
    ys = np.interp(pos, lg, a[:, 1])
    dx = np.gradient(xs)
    dy = np.gradient(ys)
    nn = np.hypot(dx, dy) + 1e-9
    nx, ny = -dy / nn, dx / nn
    def lire(x, y):
        c = np.clip(x.astype(int), 0, w - 1)
        r = np.clip(y.astype(int), 0, h - 1)
        v = lab[r, c]
        return np.where(v == code, 0, v)
    g = lire(xs + nx * decalage, ys + ny * decalage)
    d = lire(xs - nx * decalage, ys - ny * decalage)
    bord = (g != d) & ((g > 0) | (d > 0))
    return bord.mean() >= seuil


def _centre_anneau(an):
    a = np.asarray(an, dtype=float)
    x, y = a[:, 0], a[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cr = x * y1 - x1 * y
    A = cr.sum() / 2.0
    if abs(A) < 1e-9:
        return float(x.mean()), float(y.mean())
    return float(((x + x1) * cr).sum() / (6 * A)), float(((y + y1) * cr).sum() / (6 * A))


def _axe_composante(anneaux, p):
    a = np.asarray(anneaux[0], dtype=float)
    x0, y0 = np.floor(a[:, 0].min()), np.floor(a[:, 1].min())
    w = int(np.ceil(a[:, 0].max() - x0)) + 1
    h = int(np.ceil(a[:, 1].max() - y0)) + 1
    m = rasteriser(anneaux, x0, y0, w, h)
    sq = squelette(m)
    lignes = tracer_squelette(sq, x0, y0, longueur_min=p["epaisseur_max_ligne"])
    return [simplifier_ligne(l, max(p["simplification"], 0.5)) for l in lignes if len(l) >= 2]


def masque_motifs(petits, forme, params, tamis=None):
    """Regroupe les petites taches d'une même couleur (pointillés, semis,
    tirets) en zones : renvoie {code: tableau int16} à polygoniser.
    forme : (hauteur, largeur) de l'image."""
    h, w = forme
    out = {}
    d = int(params["motif_distance"])
    for code, liste in petits.items():
        if len(liste) < 20:
            continue
        m = np.zeros((h, w), dtype=np.int16)
        for anneaux in liste:
            a = np.asarray(anneaux[0], dtype=float)
            x0, y0 = int(np.floor(a[:, 0].min())), int(np.floor(a[:, 1].min()))
            ww = int(np.ceil(a[:, 0].max())) - x0 + 1
            hh = int(np.ceil(a[:, 1].max())) - y0 + 1
            r = rasteriser(anneaux, x0, y0, ww, hh)
            sl = m[y0:y0 + hh, x0:x0 + ww]
            sl[r[:sl.shape[0], :sl.shape[1]]] = code
        rempli = combler(m, d)
        if tamis is not None:
            graines = tamis((rempli == 0).astype(np.int16), max(int(params["motif_aire_min"]), 1)) == 1
        else:
            graines = rempli == 0
        m = retracter(m, rempli, graines, d)
        if (m > 0).sum() >= params["motif_aire_min"]:
            out[code] = m
    return out


def polygones_motifs(composantes, params):
    """Polygones issus des zones de motifs, filtrés par surface."""
    res = []
    for code, anneaux in composantes:
        if not anneaux:
            continue
        aire = aire_anneau(anneaux[0]) - sum(aire_anneau(t) for t in anneaux[1:])
        if aire >= params["motif_aire_min"]:
            gardes = [t for t in anneaux[1:] if aire_anneau(t) >= params["trou_min"]]
            res.append((code, [anneaux[0]] + gardes, "motif"))
    return res
