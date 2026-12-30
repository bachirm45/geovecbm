# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Moteur GDAL/OGR de l'extension QGIS (moteur_gdal.py)
===============================================================================
 Auteur  : BACHIR Mourtala (CNSEE)

 RÔLE DU MODULE
 --------------
 Exécute les traitements lourds de l'extension QGIS avec les bibliothèques
 GDAL/OGR livrées avec QGIS :
   - lecture d'une image (PNG, JPEG, TIFF, IMG ERDAS, BMP, GIF, JP2...) en
     tableau RVB, y compris les images à palette et en niveaux de gris ;
   - écriture de la carte géoréférencée (GeoTIFF + fichier de calage) ;
   - extraction AUTOMATIQUE des objets de la carte, sans légende : les
     couleurs sont détectées, chaque tache est reconnue comme point, ligne
     ou polygone selon sa forme, puis trois fichiers de forme sont écrits :
       <préfixe>Polygones.shp, <préfixe>Lignes.shp, <préfixe>Points.shp
     (ou un fichier par couleur et par type si demandé), avec le tableau
     <préfixe>Palette_couleurs.csv (surfaces, longueurs, nombres).

 Ce module n'utilise pas l'interface de QGIS : il peut aussi être appelé
 depuis la console Python de QGIS ou un script autonome.
===============================================================================
"""
from __future__ import division, print_function, unicode_literals

import io
import os

import numpy as np
from osgeo import gdal, ogr, osr

from . import geovecbm_core as core
from . import geovecbm_auto as auto
import logging
_LOG = logging.getLogger("geovecbm")

gdal.UseExceptions()
ogr.UseExceptions()


# -----------------------------------------------------------------------------
# Systèmes de coordonnées
# -----------------------------------------------------------------------------
def srs_depuis(definition):
    """osr.SpatialReference depuis « EPSG:32631 », un entier EPSG ou un WKT."""
    srs = osr.SpatialReference()
    d = ("%s" % definition).strip()
    if d.upper().startswith("EPSG:"):
        srs.ImportFromEPSG(int(d.split(":")[1]))
    elif d.isdigit():
        srs.ImportFromEPSG(int(d))
    else:
        srs.SetFromUserInput(d)
    try:  # GDAL 3 : ordre longitude, latitude comme dans les SIG
        srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    except AttributeError:
        _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
    return srs


def _point_vers(x, y, ct):
    if ct is None:
        return x, y
    p = ogr.Geometry(ogr.wkbPoint)
    p.AddPoint_2D(x, y)
    p.Transform(ct)
    return p.GetX(), p.GetY()


def systeme_sortie_auto(transformation, srs_in, largeur, hauteur):
    """Zone UTM WGS 84 du centre de la carte (sortie « UTM automatique »)."""
    cx, cy = transformation.appliquer_point(largeur / 2.0, hauteur / 2.0)
    wgs = srs_depuis("EPSG:4326")
    lon, lat = _point_vers(cx, cy, None if srs_in.IsSame(wgs) else
                           osr.CoordinateTransformation(srs_in, wgs))
    return "EPSG:%d" % core.zone_utm_epsg(lon, lat)


# -----------------------------------------------------------------------------
# Lecture de l'image
# -----------------------------------------------------------------------------
EXTENSIONS_IMAGES = ["png", "jpg", "jpeg", "jpe", "jfif", "tif", "tiff", "gtif", "bmp", "dib",
                     "gif", "jp2", "j2k", "jpx", "webp", "img", "ecw", "sid", "pdf", "ppm", "pgm",
                     "pnm", "tga", "kap", "vrt", "rst", "asc"]


def _ouvrir_gdal(chemin):
    if chemin.lower().endswith(".pdf"):
        try:
            return gdal.OpenEx(chemin, gdal.OF_RASTER, open_options=["DPI=300"])
        except Exception:
            _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
    try:
        return gdal.Open(chemin)
    except Exception:
        return None


def _rvb_gdal(ds):
    n = ds.RasterCount
    b1 = ds.GetRasterBand(1)
    interp = [ds.GetRasterBand(i + 1).GetColorInterpretation() for i in range(n)]
    if n == 1 and b1.GetColorTable() is not None:
        ct = b1.GetColorTable()
        pal = np.full((256, 4), 255, dtype=np.uint8)
        for i in range(min(256, ct.GetCount())):
            e = ct.GetColorEntry(i)
            pal[i, :len(e)] = e[:4]
        p = pal[b1.ReadAsArray().astype(np.int64).clip(0, 255)]
        return _sur_blanc(p[:, :, :3], p[:, :, 3])
    if n in (1, 2):
        g = _vers_octet(b1.ReadAsArray())
        rgb = np.dstack([g, g, g])
        if n == 2:
            return _sur_blanc(rgb, _vers_octet(ds.GetRasterBand(2).ReadAsArray()))
        return rgb
    if n >= 4 and interp[0] == gdal.GCI_CyanBand:            # CMJN
        c, m, y, k = [ds.GetRasterBand(i + 1).ReadAsArray().astype(np.float32) / 255.0
                      for i in range(4)]
        return np.dstack([(255 * (1 - c) * (1 - k)), (255 * (1 - m) * (1 - k)),
                          (255 * (1 - y) * (1 - k))]).clip(0, 255).astype(np.uint8)
    rgb = np.dstack([_vers_octet(ds.GetRasterBand(i + 1).ReadAsArray()) for i in range(3)])
    if n >= 4 and interp[3] == gdal.GCI_AlphaBand:
        return _sur_blanc(rgb, _vers_octet(ds.GetRasterBand(4).ReadAsArray()))
    return rgb


def _sur_blanc(rgb, alpha):
    """Parties transparentes -> blanc (fond de carte)."""
    a = alpha.astype(np.float32)[:, :, None] / 255.0
    return (rgb.astype(np.float32) * a + 255.0 * (1 - a)).clip(0, 255).astype(np.uint8)


def _rvb_qt(chemin):
    from qgis.PyQt.QtGui import QImage, QImageReader
    from .compat import FORMAT_RGB888, octets_qimage
    lecteur = QImageReader(chemin)
    try:
        lecteur.setAutoTransform(True)       # orientation EXIF des photos
    except Exception:
        _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
    img = lecteur.read()
    if img.isNull():
        return None
    img = img.convertToFormat(FORMAT_RGB888)
    a = octets_qimage(img)
    return a[:, :img.width() * 3].reshape(img.height(), img.width(), 3).copy()


def _rvb_pil(chemin):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(chemin)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        a = np.array(im)
        return _sur_blanc(a[:, :, :3], a[:, :, 3])
    return np.array(im.convert("RGB"))


def lire_image_rvb(chemin):
    """Renvoie un tableau (lignes, colonnes, 3) uint8 en couleurs réelles,
    quel que soit le format : GDAL (PNG, JPEG, TIFF, BMP, GIF, JP2, IMG,
    WEBP, ECW, PDF à 300 dpi...), sinon Qt, sinon PIL. Palette, niveaux de
    gris, transparence (sur fond blanc), CMJN et 16 bits sont convertis."""
    if not os.path.isfile(chemin):
        raise IOError(2, "Fichier introuvable", chemin)
    erreurs = []
    ds = _ouvrir_gdal(chemin)
    if ds is not None:
        try:
            rgb = _rvb_gdal(ds)
            ds = None
            return rgb
        except MemoryError:
            raise
        except Exception as e:
            erreurs.append("GDAL : %s" % e)
    for nom, f in (("Qt", _rvb_qt), ("PIL", _rvb_pil)):
        try:
            rgb = f(chemin)
            if rgb is not None:
                return rgb
        except MemoryError:
            raise
        except Exception as e:
            erreurs.append("%s : %s" % (nom, e))
    raise ValueError("Impossible d'ouvrir l'image « %s » : format non reconnu ou fichier abîmé "
                     "(%s)" % (os.path.basename(chemin), " ; ".join(erreurs) or "aucun lecteur"))


def preparer_image(chemin, rgb):
    """Image de travail : l'original s'il est lisible tel quel par GDAL en
    8 bits RVB, palette ou gris ; sinon (PDF, WEBP lu par Qt, 16 bits, CMJN,
    transparence...) une copie TIFF fidèle dans le dossier temporaire, avec
    le calage d'origine s'il y en a un."""
    ds = _ouvrir_gdal(chemin)
    simple = False
    if ds is not None and not chemin.lower().endswith(".pdf"):
        n = ds.RasterCount
        b = ds.GetRasterBand(1)
        simple = b.DataType == gdal.GDT_Byte and (n == 3 or (n == 1 and True))
        if n == 3:
            simple = simple and ds.GetRasterBand(1).GetColorInterpretation() != gdal.GCI_CyanBand
    if simple:
        return chemin
    import tempfile
    d = os.path.join(tempfile.gettempdir(), "GeoVecBM")
    if not os.path.isdir(d):
        os.makedirs(d)
    base = os.path.splitext(os.path.basename(chemin))[0]
    sortie = os.path.join(d, base + "_image_travail.tif")
    h, w = rgb.shape[:2]
    out = gdal.GetDriverByName("GTiff").Create(sortie, w, h, 3, gdal.GDT_Byte,
                                               options=["COMPRESS=LZW", "PHOTOMETRIC=RGB"])
    for i in range(3):
        out.GetRasterBand(i + 1).WriteArray(rgb[:, :, i])
    if ds is not None:
        gt = ds.GetGeoTransform(can_return_null=True)
        if gt is not None and ds.RasterXSize == w and ds.RasterYSize == h:
            out.SetGeoTransform(gt)
            if ds.GetProjection():
                out.SetProjection(ds.GetProjection())
    out = None
    return sortie


def _vers_octet(a):
    if a.dtype == np.uint8:
        return a
    a = a.astype(np.float64)
    lo, hi = np.nanpercentile(a, 0.5), np.nanpercentile(a, 99.5)
    return ((a - lo) / max(hi - lo, 1e-9) * 255).clip(0, 255).astype(np.uint8)


# -----------------------------------------------------------------------------
# Géoréférencement de l'image
# -----------------------------------------------------------------------------
def georeferencer(chemin_image, transformation, scr_points, chemin_sortie, journal=print):
    """Écrit la carte géoréférencée en GeoTIFF (dans le système des points).
    Ordre 1 : copie exacte des pixels + géotransformation ; ordre 2 :
    déformation polynomiale (gdal.Warp)."""
    srs = srs_depuis(scr_points)
    if transformation.ordre == 1:
        ds = gdal.Translate(chemin_sortie, chemin_image, format="GTiff",
                            creationOptions=["COMPRESS=LZW", "TFW=YES"])
        ds.SetGeoTransform(transformation.geotransform())
        ds.SetProjection(srs.ExportToWkt())
        ds = None
    else:
        tmp = chemin_sortie + ".gcp.vrt"
        gcps = [gdal.GCP(p[2], p[3], 0.0, p[0], p[1]) for p in transformation.points]
        gdal.Translate(tmp, chemin_image, format="VRT", GCPs=gcps, outputSRS=srs.ExportToWkt())
        gdal.Warp(chemin_sortie, tmp, format="GTiff", polynomialOrder=2,
                  dstSRS=srs.ExportToWkt(), resampleAlg="near",
                  creationOptions=["COMPRESS=LZW", "TFW=YES"])
        try:
            os.remove(tmp)
        except OSError:
            _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
    with io.open(os.path.splitext(chemin_sortie)[0] + ".prj", "w", encoding="utf-8") as f:
        s2 = srs.Clone()
        s2.MorphToESRI()
        f.write(s2.ExportToWkt())
    journal("Carte géoréférencée écrite : %s" % chemin_sortie)
    return chemin_sortie


# -----------------------------------------------------------------------------
# Polygonisation et tamisage (GDAL)
# -----------------------------------------------------------------------------
def tamiser_gdal(labels, aire_min):
    """Outil « Tamiser » de GDAL : taches et trous de moins de aire_min
    pixels fusionnés avec la plus grande classe voisine."""
    h, w = labels.shape
    drv = gdal.GetDriverByName("MEM")
    src = drv.Create("", w, h, 1, gdal.GDT_Int16)
    src.GetRasterBand(1).WriteArray(labels.astype(np.int16))
    dst = drv.Create("", w, h, 1, gdal.GDT_Int16)
    gdal.SieveFilter(src.GetRasterBand(1), None, dst.GetRasterBand(1), int(aire_min), 8)
    return dst.GetRasterBand(1).ReadAsArray().astype(np.int16)


def composantes(labels):
    """Polygonise le tableau de codes (repère pixel col, lig) et renvoie la
    liste des taches : (code, [anneau extérieur, trous...])."""
    h, w = labels.shape
    mem = gdal.GetDriverByName("MEM").Create("", w, h, 1, gdal.GDT_Int16)
    mem.SetGeoTransform((0.0, 1.0, 0.0, 0.0, 0.0, 1.0))
    band = mem.GetRasterBand(1)
    band.WriteArray(labels.astype(np.int16))
    band.SetNoDataValue(0)
    drv = ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")
    dsv = drv.CreateDataSource("p")
    lyr = dsv.CreateLayer("p", geom_type=ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("code", ogr.OFTInteger))
    gdal.Polygonize(band, band, lyr, 0, [], callback=None)
    out = []
    for f in lyr:
        g = f.GetGeometryRef()
        anneaux = []
        for i in range(g.GetGeometryCount()):
            r = g.GetGeometryRef(i)
            anneaux.append([r.GetPoint_2D(k) for k in range(r.GetPointCount() - 1)])
        out.append((f.GetField("code"), anneaux))
    return out


# -----------------------------------------------------------------------------
# Écriture des fichiers de forme
# -----------------------------------------------------------------------------
def _nom_fichier(nom):
    rep = {"à": "a", "â": "a", "ä": "a", "é": "e", "è": "e", "ê": "e", "ë": "e",
           "î": "i", "ï": "i", "ô": "o", "ö": "o", "ù": "u", "û": "u", "ü": "u",
           "ç": "c", "À": "A", "É": "E", "È": "E", "Ç": "C", "'": "_", "’": "_"}
    s = "".join(rep.get(ch, ch) for ch in nom)
    s = "".join(ch if (ch.isalnum() and ord(ch) < 128) else "_" for ch in s)
    while "__" in s:
        s = s.replace("__", "_")
    return s.strip("_")[:50] or "classe"


CHAMPS = {
    "Polygones": [("ID", ogr.OFTInteger, None, None), ("CLASSE", ogr.OFTString, 80, None),
                  ("COULEUR", ogr.OFTString, 7, None), ("R", ogr.OFTInteger, None, None),
                  ("G", ogr.OFTInteger, None, None), ("B", ogr.OFTInteger, None, None),
                  ("ORIGINE", ogr.OFTString, 10, None), ("SURF_HA", ogr.OFTReal, 16, 4),
                  ("PERIM_M", ogr.OFTReal, 16, 2)],
    "Lignes": [("ID", ogr.OFTInteger, None, None), ("CLASSE", ogr.OFTString, 80, None),
               ("COULEUR", ogr.OFTString, 7, None), ("R", ogr.OFTInteger, None, None),
               ("G", ogr.OFTInteger, None, None), ("B", ogr.OFTInteger, None, None),
               ("LONG_M", ogr.OFTReal, 16, 2)],
    "Points": [("ID", ogr.OFTInteger, None, None), ("CLASSE", ogr.OFTString, 80, None),
               ("COULEUR", ogr.OFTString, 7, None), ("R", ogr.OFTInteger, None, None),
               ("G", ogr.OFTInteger, None, None), ("B", ogr.OFTInteger, None, None),
               ("NOM", ogr.OFTString, 50, None), ("X", ogr.OFTReal, 18, 6),
               ("Y", ogr.OFTReal, 18, 6)],
}
GEOM = {"Polygones": ogr.wkbPolygon, "Lignes": ogr.wkbLineString, "Points": ogr.wkbPoint}


class _Ecrivain(object):
    """Ouvre à la demande les fichiers de forme (un par type, ou un par
    couleur et par type) et y ajoute les entités."""

    def __init__(self, dossier, prefixe, srs, par_classe):
        self.dossier, self.prefixe, self.srs, self.par_classe = dossier, prefixe, srs, par_classe
        self.ouverts = {}
        self.compte = {}
        self.fichiers = []

    def _couche(self, genre, classe):
        cle = (genre, classe if self.par_classe else None)
        if cle not in self.ouverts:
            nom = self.prefixe + (_nom_fichier(classe) + "_" + genre if self.par_classe else genre)
            chemin = os.path.join(self.dossier, nom + ".shp")
            drv = ogr.GetDriverByName("ESRI Shapefile")
            if os.path.exists(chemin):
                drv.DeleteDataSource(chemin)
            ds = drv.CreateDataSource(chemin)
            lyr = ds.CreateLayer(str(nom), self.srs, GEOM[genre], options=["ENCODING=UTF-8"])
            for n, t, w, p in CHAMPS[genre]:
                fd = ogr.FieldDefn(n, t)
                if w:
                    fd.SetWidth(w)
                if p is not None:
                    fd.SetPrecision(p)
                lyr.CreateField(fd)
            self.ouverts[cle] = (ds, lyr)
            self.compte[cle] = 0
            self.fichiers.append(chemin)
        return cle, self.ouverts[cle][1]

    def ajouter(self, genre, classe, geom, valeurs):
        cle, lyr = self._couche(genre, classe)
        self.compte[cle] += 1
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("ID", self.compte[cle])
        for k, v in valeurs.items():
            f.SetField(k, v)
        f.SetGeometry(geom)
        lyr.CreateFeature(f)

    def fermer(self):
        for ds, lyr in self.ouverts.values():
            ds.FlushCache()
        self.ouverts = {}
        for ch in self.fichiers:
            with io.open(os.path.splitext(ch)[0] + ".cpg", "w", encoding="ascii") as f:
                f.write("UTF-8")


def _anneau_ogr(pts, t):
    a = np.asarray(pts, dtype=float)
    xs, ys = t.appliquer(a[:, 0], a[:, 1])
    r = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in zip(xs, ys):
        r.AddPoint_2D(float(x), float(y))
    r.CloseRings()
    return r


# -----------------------------------------------------------------------------
# Extraction automatique
# -----------------------------------------------------------------------------
def extraire(chemin_image, transformation, scr_points, dossier, classes=None,
             masques=None, params=None, scr_sortie=None, prefixe="", par_classe=False,
             journal=print, progression=None, garder=("Polygones", "Lignes", "Points"),
             nom_csv="Palette_couleurs.csv"):
    """Chaîne complète : image -> couleurs -> taches -> points / lignes /
    polygones -> fichiers de forme. Renvoie (liste des fichiers, classes).

    classes : liste de core.Classe (noms et types imposés) ; None ou vide =
              couleurs détectées automatiquement ;
    params  : dictionnaire de réglages (voir core.PARAMETRES_AUTO) ;
    scr_sortie : None = UTM automatique (zone du centre de la carte)."""
    p = core.parametres_auto(**(params or {}))

    def avance(v, m=None):
        if m:
            journal(m)
        if progression:
            progression(v)

    if not os.path.isdir(dossier):
        os.makedirs(dossier)
    avance(3, "Lecture de l'image...")
    rgb = lire_image_rvb(chemin_image)
    h, w = rgb.shape[:2]
    if not classes:
        avance(8, "Détection automatique des couleurs de la carte...")
        classes = core.detecter_palette(rgb, masques, p["tolerance_palette"],
                                        p["pixels_min_couleur"], p["ignorer_fond"])
    journal("%d couleurs :" % len(classes))
    for c in classes:
        journal("   %-28s RVB %-16s %s" % (c.nom, "(%d,%d,%d)" % c.rgb, c.type))
    avance(15, "Classement des pixels par couleur...")
    lab = core.classifier(rgb, classes, masques)
    del rgb
    avance(30, "Analyse de la forme des taches (points, lignes, polygones)...")
    comps = composantes(lab)
    journal("   %d taches de couleur" % len(comps))
    res = core.analyser_composantes(comps, classes, p, forme_lab=lab, masques=masques)
    journal("   %d traits de contour ou de cadre écartés" % res["contours"])
    if "Polygones" in garder:
        avance(55, "Regroupement des pointillés et semis en zones...")
        motifs = core.masque_motifs(res["petits"], (h, w), p, tamis=tamiser_gdal)
        for code, m in motifs.items():
            res["polygones"] += core.polygones_motifs(composantes(m), p)
    else:
        res["polygones"] = []
    if "Lignes" not in garder:
        res["lignes"] = []
    if "Points" not in garder:
        res["points"] = []
    del lab

    srs_in = srs_depuis(scr_points)
    if not scr_sortie:
        scr_sortie = systeme_sortie_auto(transformation, srs_in, w, h)
    srs_out = srs_depuis(scr_sortie)
    journal("Système de sortie : %s" % (srs_out.GetName() or scr_sortie))
    ct = None if srs_in.IsSame(srs_out) else osr.CoordinateTransformation(srs_in, srs_out)
    ct_aire = None
    if srs_out.IsGeographic():
        ct_aire = osr.CoordinateTransformation(
            srs_out, srs_depuis(systeme_sortie_auto(transformation, srs_in, w, h)))

    noms = core.noms_classes(classes)
    couleur = {}
    for c in classes:
        couleur.setdefault(noms.index(c.nom) + 1, c.rgb)
    ecr = _Ecrivain(dossier, prefixe, srs_out, par_classe)
    bilan = dict((n, {"poly": 0, "ha": 0.0, "lig": 0, "km": 0.0, "pt": 0}) for n in noms)

    def attr(code):
        r = couleur[code]
        return {"CLASSE": noms[code - 1], "COULEUR": core.couleur_hex(r),
                "R": int(r[0]), "G": int(r[1]), "B": int(r[2])}

    avance(70, "Écriture des polygones (%d)..." % len(res["polygones"]))
    for code, anneaux, origine in res["polygones"]:
        g = ogr.Geometry(ogr.wkbPolygon)
        for an in anneaux:
            r = ogr.Geometry(ogr.wkbLinearRing)
            for x, y in an:
                r.AddPoint_2D(float(x), float(y))
            r.CloseRings()
            g.AddGeometry(r)
        if p["simplification"] > 0:
            g = g.SimplifyPreserveTopology(p["simplification"])
            if g is None or g.IsEmpty():
                continue
        g2 = ogr.Geometry(ogr.wkbPolygon)
        for i in range(g.GetGeometryCount()):
            rr = g.GetGeometryRef(i)
            g2.AddGeometry(_anneau_ogr([rr.GetPoint_2D(k) for k in range(rr.GetPointCount())],
                                       transformation))
        if ct is not None:
            g2.Transform(ct)
        if not g2.IsValid():
            g2 = g2.Buffer(0)
        ga = g2.Clone()
        if ct_aire is not None:
            ga.Transform(ct_aire)
        v = attr(code)
        v.update({"ORIGINE": origine, "SURF_HA": round(ga.GetArea() / 1e4, 4),
                  "PERIM_M": round(ga.Boundary().Length(), 2)})
        ecr.ajouter("Polygones", v["CLASSE"], g2, v)
        bilan[v["CLASSE"]]["poly"] += 1
        bilan[v["CLASSE"]]["ha"] += v["SURF_HA"]

    avance(85, "Écriture des lignes (%d) et des points (%d)..."
           % (len(res["lignes"]), len(res["points"])))
    for code, ligne in res["lignes"]:
        a = np.asarray(ligne, dtype=float)
        xs, ys = transformation.appliquer(a[:, 0], a[:, 1])
        g = ogr.Geometry(ogr.wkbLineString)
        for x, y in zip(xs, ys):
            g.AddPoint_2D(float(x), float(y))
        if ct is not None:
            g.Transform(ct)
        ga = g.Clone()
        if ct_aire is not None:
            ga.Transform(ct_aire)
        v = attr(code)
        v["LONG_M"] = round(ga.Length(), 2)
        ecr.ajouter("Lignes", v["CLASSE"], g, v)
        bilan[v["CLASSE"]]["lig"] += 1
        bilan[v["CLASSE"]]["km"] += v["LONG_M"] / 1000.0
    for code, (c, l) in res["points"]:
        x, y = _point_vers(*(transformation.appliquer_point(c, l) + (ct,)))
        g = ogr.Geometry(ogr.wkbPoint)
        g.AddPoint_2D(x, y)
        v = attr(code)
        v.update({"NOM": "", "X": x, "Y": y})
        ecr.ajouter("Points", v["CLASSE"], g, v)
        bilan[v["CLASSE"]]["pt"] += 1
    ecr.fermer()

    chemin_csv = os.path.join(dossier, prefixe + nom_csv)
    with io.open(chemin_csv, "w", encoding="utf-8-sig") as f:
        f.write("classe;couleur;R;G;B;type;nb_polygones;surface_ha;pourcentage_surface;"
                "nb_lignes;longueur_km;nb_points\n")
        tot = sum(b["ha"] for b in bilan.values()) or 1.0
        for c in classes:
            if c.nom not in bilan:
                continue
            b = bilan.pop(c.nom)
            f.write("%s;%s;%d;%d;%d;%s;%d;%.4f;%.2f;%d;%.3f;%d\n" % (
                c.nom, core.couleur_hex(c.rgb), c.rgb[0], c.rgb[1], c.rgb[2], c.type,
                b["poly"], b["ha"], 100.0 * b["ha"] / tot, b["lig"], b["km"], b["pt"]))
    fichiers = ecr.fichiers + [chemin_csv]
    journal("Résultat : %d polygones, %d lignes, %d points"
            % (len(res["polygones"]), len(res["lignes"]), len(res["points"])))
    avance(100, "Terminé : %d fichiers dans %s" % (len(fichiers), dossier))
    return fichiers, classes


def apercu(chemin_image, classes, masques, params=None):
    """Image de contrôle : chaque pixel prend la couleur de sa classe
    (blanc = non reconnu ou ignoré). Utilisée par la case « Aperçu »."""
    rgb = lire_image_rvb(chemin_image)
    if not classes:
        p = core.parametres_auto(**(params or {}))
        classes = core.detecter_palette(rgb, masques, p["tolerance_palette"],
                                        p["pixels_min_couleur"], p["ignorer_fond"])
    lab = core.classifier(rgb, classes, masques)
    noms = core.noms_classes(classes)
    pal = np.full((len(noms) + 1, 3), 255, dtype=np.uint8)
    for c in classes:
        if c.type != "Ignorer":
            pal[noms.index(c.nom) + 1] = c.rgb
    return pal[lab]


# -----------------------------------------------------------------------------
# Carte déjà géoréférencée
# -----------------------------------------------------------------------------
def georef_existant(chemin):
    """Si l'image est déjà calée (GeoTIFF, fichier .tfw/.pgw/.jgw/.wld,
    .aux.xml, points GCP), renvoie (points [(col, lig, X, Y)], scr) ; sinon
    None."""
    try:
        ds = gdal.Open(chemin)
    except Exception:
        return None
    if ds is None:
        return None
    w, h = ds.RasterXSize, ds.RasterYSize
    gt = ds.GetGeoTransform(can_return_null=True)
    wkt = ds.GetProjection() or ""
    if ds.GetGCPCount() >= 3:
        pts = [(g.GCPPixel, g.GCPLine, g.GCPX, g.GCPY) for g in ds.GetGCPs()]
        return pts, ds.GetGCPProjection() or wkt or "EPSG:4326"
    if gt is None or tuple(gt) == (0.0, 1.0, 0.0, 0.0, 0.0, 1.0):
        return None
    pts = []
    for c, l in ((0, 0), (w, 0), (w, h), (0, h), (w / 2.0, h / 2.0)):
        pts.append((c, l, gt[0] + c * gt[1] + l * gt[2], gt[3] + c * gt[4] + l * gt[5]))
    if not wkt:
        wkt = "EPSG:4326" if core.coordonnees_geographiques(pts) else ""
    return pts, wkt


def ecrire_png(chemin, tableau):
    """Image en niveaux de gris (pour Tesseract)."""
    h, w = tableau.shape[:2]
    mem = gdal.GetDriverByName("MEM").Create("", w, h, 1, gdal.GDT_Byte)
    mem.GetRasterBand(1).WriteArray(tableau.astype(np.uint8))
    gdal.GetDriverByName("PNG").CreateCopy(chemin, mem)


# -----------------------------------------------------------------------------
# Vectorisation par zones d'entraînement
# -----------------------------------------------------------------------------
def code_fond(classes):
    """Code de la couleur claire dominante (fond)."""
    best = None
    for i, c in enumerate(classes):
        lum = sum(c.rgb) / 3.0
        if lum > 225 and (max(c.rgb) - min(c.rgb)) < 40:
            if best is None or lum > best[1]:
                best = (i + 1, lum)
    return best[0] if best else None


def classer_unites(rgb, unites, zones, masques, reglages, progression=None, journal=print):
    """Classification de toute la carte d'après les zones d'entraînement.
    unites : [nom] (l'unité n° i + 1 a le nom unites[i]) ;
    zones  : [(n° d'unité, anneau en pixels)]. Renvoie (tableau des unités,
    couleur moyenne de chaque unité)."""
    p = core.parametres_auto(**(reglages or {}))
    palette = core.detecter_palette(rgb, masques, p["tolerance_palette"],
                                    p["pixels_min_couleur"], False)
    lab = core.classifier(rgb, palette, None)
    journal("   %d couleurs sur la carte" % len(palette))
    cl, sig = auto.classer_par_zones(lab, len(palette), zones,
                                     rayon=int(reglages.get("rayon_zone", 10)),
                                     tolerance=float(reglages.get("tolerance_zone", 2.5)),
                                     masques=masques, code_fond=code_fond(palette),
                                     progression=progression)
    cl = auto.filtre_mode(cl, 3, 2)
    rayon = int(reglages.get("rayon_zone", 10))
    cl = auto.ouvrir_unites(cl, max(3, rayon // 2))
    aire_min = int(reglages.get("aire_min_zone", 1500))
    cl = tamiser_gdal(cl, aire_min)
    if reglages.get("limites_exactes", True):
        journal("   Recalage des limites sur les pixels de la carte...")
        cl = auto.affiner_limites(cl, lab, sig, code_fond(palette), bande=rayon + 4)
    del lab
    cl = auto.combler_trous(cl, int(reglages.get("trou_min_zone", 6000)))
    cl = tamiser_gdal(cl, max(50, aire_min // 10))
    if masques:
        for m in masques:
            c0, l0, c1, l1 = [int(round(float(v))) for v in m[:4]]
            cl[max(l0, 0):max(l1, 0), max(c0, 0):max(c1, 0)] = 0
    # couleur d'affichage : couleur moyenne des pixels des zones
    couleurs = {}
    h, w = cl.shape
    for u in range(1, len(unites) + 1):
        m = np.zeros((h, w), dtype=bool)
        for uu, an in zones:
            if uu == u:
                m |= auto.rasteriser_polygone(an, h, w)
        if m.any():
            px = rgb[m]
            clair = (px.min(axis=1) > 225)
            if (~clair).sum() > 0.03 * len(px):
                px = px[~clair]            # couleur du motif plutôt que du fond
            # couleur la plus fréquente (et non la moyenne, qui mélange hachures et fond)
            q = (px // 16).astype(np.int32)
            cle = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
            k = np.bincount(cle).argmax()
            sel = cle == k
            couleurs[u] = tuple(int(v) for v in px[sel].mean(axis=0))
        else:
            couleurs[u] = (200, 200, 200)
    return cl, couleurs


def vectoriser(chemin_image, transformation, scr_points, dossier, unites=None, zones=None,
               masques=None, reglages=None, scr_sortie=None, prefixe="",
               points=True, lignes=True, journal=print, progression=None,
               masques_points_lignes=None):
    """Tâche 2 : vectorisation.
    - avec des zones d'entraînement : Polygones.shp = une entité par tache
      d'unité (champ CLASSE = nom de l'unité), et Bilan_unites.csv ;
    - sans zone : polygones automatiques (couleurs et formes) ;
    - points et lignes : toujours automatiques (cases à cocher).
    Renvoie la liste des fichiers écrits."""
    reglages = dict(reglages or {})
    p = core.parametres_auto(**dict((k, v) for k, v in reglages.items()
                                    if k in core.PARAMETRES_AUTO))

    def avance(v, m=None):
        if m:
            journal(m)
        if progression:
            progression(v)

    if not os.path.isdir(dossier):
        os.makedirs(dossier)
    fichiers = []
    if not zones:
        journal("Aucune zone d'entraînement : polygones automatiques (couleurs et formes).")
        garder = ["Polygones"] + (["Lignes"] if lignes else []) + (["Points"] if points else [])
        f, _ = extraire(chemin_image, transformation, scr_points, dossier,
                        masques=masques_points_lignes or masques,
                        params=p, scr_sortie=scr_sortie, prefixe=prefixe, journal=journal,
                        progression=progression, garder=garder)
        return f
    avance(2, "Lecture de l'image...")
    rgb = lire_image_rvb(chemin_image)
    h, w = rgb.shape[:2]
    avance(5, "Classification d'après les zones d'entraînement (%d zones, %d unités)..."
           % (len(zones), len(set(u for u, _ in zones))))
    cl, couleurs = classer_unites(rgb, unites, zones, masques, reglages,
                                  progression=lambda v: avance(5 + v * 0.45), journal=journal)
    del rgb
    avance(52, "Polygonisation des unités et lissage des limites communes...")
    comps = composantes(cl)
    comps = auto.lisser_topologique(comps, cl, float(reglages.get("lissage", 0.5)))
    del cl
    srs_in = srs_depuis(scr_points)
    if not scr_sortie:
        scr_sortie = systeme_sortie_auto(transformation, srs_in, w, h)
    srs_out = srs_depuis(scr_sortie)
    journal("Système de sortie : %s" % (srs_out.GetName() or scr_sortie))
    ct = None if srs_in.IsSame(srs_out) else osr.CoordinateTransformation(srs_in, srs_out)
    ct_aire = None
    if srs_out.IsGeographic():
        ct_aire = osr.CoordinateTransformation(
            srs_out, srs_depuis(systeme_sortie_auto(transformation, srs_in, w, h)))
    ecr = _Ecrivain(dossier, prefixe, srs_out, False)
    bilan = dict((u, [0, 0.0]) for u in range(1, len(unites) + 1))
    for code, anneaux in comps:
        if code <= 0 or code > len(unites) or not anneaux:
            continue
        g2 = ogr.Geometry(ogr.wkbPolygon)
        for an in anneaux:
            if len(an) >= 3:
                g2.AddGeometry(_anneau_ogr(an, transformation))
        if g2.GetGeometryCount() == 0:
            continue
        if ct is not None:
            g2.Transform(ct)
        if not g2.IsValid():
            g2 = g2.Buffer(0)
        ga = g2.Clone()
        if ct_aire is not None:
            ga.Transform(ct_aire)
        rgb_u = couleurs.get(code, (200, 200, 200))
        ha = ga.GetArea() / 1e4
        ecr.ajouter("Polygones", unites[code - 1], g2, {
            "CLASSE": unites[code - 1], "COULEUR": core.couleur_hex(rgb_u),
            "R": rgb_u[0], "G": rgb_u[1], "B": rgb_u[2], "ORIGINE": "zone",
            "SURF_HA": round(ha, 4), "PERIM_M": round(ga.Boundary().Length(), 2)})
        bilan[code][0] += 1
        bilan[code][1] += ha
    ecr.fermer()
    fichiers += ecr.fichiers
    tot = sum(b[1] for b in bilan.values()) or 1.0
    csv = os.path.join(dossier, prefixe + "Bilan_unites.csv")
    with io.open(csv, "w", encoding="utf-8-sig") as f:
        f.write("unite;couleur;nb_polygones;surface_ha;pourcentage\n")
        for u in range(1, len(unites) + 1):
            b = bilan[u]
            f.write("%s;%s;%d;%.4f;%.2f\n" % (unites[u - 1], core.couleur_hex(couleurs.get(u, (200, 200, 200))),
                                               b[0], b[1], 100.0 * b[1] / tot))
            journal("   %-30s %3d polygones  %10.2f ha  %6.2f %%" % (unites[u - 1], b[0], b[1],
                                                                     100.0 * b[1] / tot))
    fichiers.append(csv)
    if points or lignes:
        garder = (["Lignes"] if lignes else []) + (["Points"] if points else [])
        avance(60, "Extraction automatique des %s..." % " et des ".join(
            g.lower() for g in garder))
        f, _ = extraire(chemin_image, transformation, scr_points, dossier,
                        masques=masques_points_lignes or masques,
                        params=p, scr_sortie=scr_sortie, prefixe=prefixe, journal=journal,
                        progression=lambda v: avance(60 + v * 0.4), garder=garder,
                        nom_csv="Palette_points_lignes.csv")
        fichiers += f
    avance(100, "Terminé : %d fichiers dans %s" % (len(fichiers), dossier))
    return fichiers


def apercu_unites(chemin_image, unites, zones, masques, reglages):
    """Image de contrôle de la classification par zones."""
    rgb = lire_image_rvb(chemin_image)
    cl, couleurs = classer_unites(rgb, unites, zones, masques, reglages or {},
                                  journal=lambda t: None)
    pal = np.full((len(unites) + 1, 3), 255, dtype=np.uint8)
    for u, c in couleurs.items():
        pal[u] = c
    out = (rgb.astype(np.uint16) // 3 + 170).astype(np.uint8)   # fond pâli
    sel = cl > 0
    out[sel] = pal[cl[sel]]
    return out
