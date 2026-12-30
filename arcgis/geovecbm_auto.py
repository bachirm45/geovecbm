# -*- coding: utf-8 -*-
"""
===============================================================================
 GeoVecBM - Automatisation (geovecbm_auto.py)
===============================================================================
 Auteur  : BACHIR Mourtala (CNSEE)

 Module commun à l'extension QGIS et à la boîte à outils ArcGIS (numpy seul).

 1. GÉORÉFÉRENCEMENT AUTOMATIQUE
    - recherche du cadre intérieur de la carte (trait épais qui entoure la
      zone cartographiée) et de ses graduations (petits traits extérieurs) ;
    - lecture des étiquettes des graduations (2°13'30"E, 13°21'0"N,
      416000...) par reconnaissance de caractères : Tesseract s'il est
      installé, sinon lecteur intégré qui compare chaque caractère à des
      modèles dessinés avec les polices du poste (Arial, Calibri...) ;
    - contrôle de cohérence : les valeurs d'un même côté doivent former une
      suite régulière (un caractère mal lu est corrigé par la suite) ;
    - points de calage aux croisements des méridiens et des parallèles.
 2. ZONES À EXCLURE AUTOMATIQUEMENT
    - extérieur du cadre et cases encadrées (légende, échelle, nord,
      cartouche, source).
 3. CLASSIFICATION PAR ZONES D'ENTRAÎNEMENT
    - l'utilisateur dessine une ou plusieurs zones par unité (sol, fleuve,
      habitations...) ; chaque pixel reçoit l'unité dont la « signature »
      est la plus proche. La signature est la proportion de chaque couleur
      autour du pixel : elle reconnaît aussi bien un aplat qu'une hachure
      ou un pointillé.
===============================================================================
"""
from __future__ import division

import math
import os
import re
import shutil
import tempfile

import numpy as np
import logging
_LOG = logging.getLogger("geovecbm")

__version__ = "2.0"


# =============================================================================
# Outils généraux
# =============================================================================
def masque_sombre(rgb, seuil=110, saturation=90):
    """Pixels sombres et peu colorés (traits noirs, texte noir)."""
    r = rgb[:, :, 0].astype(np.int16)
    g = rgb[:, :, 1].astype(np.int16)
    b = rgb[:, :, 2].astype(np.int16)
    lum = (r + g + b) // 3
    sat = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
    return (lum < seuil) & (sat < saturation)


def plus_long_parcours(b):
    """Pour chaque ligne d'un tableau booléen : plus longue suite de vrais."""
    h, w = b.shape
    out = np.zeros(h, dtype=np.int64)
    for i in range(h):
        r = b[i]
        if not r.any():
            continue
        d = np.diff(np.concatenate(([0], r.astype(np.int8), [0])))
        s = np.nonzero(d == 1)[0]
        e = np.nonzero(d == -1)[0]
        out[i] = (e - s).max()
    return out


def etiqueter(b):
    """Composantes connexes (8 voisins) d'une petite image booléenne.
    Renvoie (tableau des numéros, nombre)."""
    h, w = b.shape
    lab = np.zeros((h, w), dtype=np.int32)
    n = 0
    ys, xs = np.nonzero(b)
    for y0, x0 in zip(ys, xs):
        if lab[y0, x0]:
            continue
        n += 1
        pile = [(y0, x0)]
        lab[y0, x0] = n
        while pile:
            y, x = pile.pop()
            for dy in (-1, 0, 1):
                yy = y + dy
                if yy < 0 or yy >= h:
                    continue
                for dx in (-1, 0, 1):
                    xx = x + dx
                    if 0 <= xx < w and b[yy, xx] and not lab[yy, xx]:
                        lab[yy, xx] = n
                        pile.append((yy, xx))
    return lab, n


def boites(lab, n):
    """Boîte (l0, c0, l1, c1) et nombre de pixels de chaque composante."""
    out = []
    for k in range(1, n + 1):
        ys, xs = np.nonzero(lab == k)
        if len(ys):
            out.append((k, ys.min(), xs.min(), ys.max() + 1, xs.max() + 1, len(ys)))
    return out


def normaliser(b, w=20, h=28):
    """Réduit une image booléenne à une grille w x h (moyenne par case)."""
    b = b.astype(np.float64)
    H, W = b.shape
    if H == 0 or W == 0:
        return np.zeros((h, w))
    ii = np.zeros((H + 1, W + 1))
    ii[1:, 1:] = b.cumsum(0).cumsum(1)
    ys = np.linspace(0, H, h + 1)
    xs = np.linspace(0, W, w + 1)
    out = np.zeros((h, w))
    for i in range(h):
        y0, y1 = ys[i], ys[i + 1]
        a0, a1 = int(math.floor(y0)), max(int(math.ceil(y1)), int(math.floor(y0)) + 1)
        for j in range(w):
            x0, x1 = xs[j], xs[j + 1]
            c0, c1 = int(math.floor(x0)), max(int(math.ceil(x1)), int(math.floor(x0)) + 1)
            a1c, c1c = min(a1, H), min(c1, W)
            s = ii[a1c, c1c] - ii[a0, c1c] - ii[a1c, c0] + ii[a0, c0]
            out[i, j] = s / max((a1c - a0) * (c1c - c0), 1)
    return out


# =============================================================================
# 1. Cadre et graduations
# =============================================================================
def _groupes(indices, valeurs):
    """Regroupe des indices consécutifs : [(centre, épaisseur, premier, dernier)]."""
    out = []
    cour = []
    for i in indices:
        if cour and i != cour[-1] + 1:
            out.append(cour)
            cour = []
        cour.append(i)
    if cour:
        out.append(cour)
    return [((g[0] + g[-1]) / 2.0, len(g), g[0], g[-1]) for g in out]


def traits_longs(sombre, fraction=0.3):
    """Traits horizontaux et verticaux longs (cadres) : deux listes de
    (centre, épaisseur, premier, dernier)."""
    h, w = sombre.shape
    rh = plus_long_parcours(sombre)
    rv = plus_long_parcours(sombre.T)
    hor = _groupes(list(np.nonzero(rh >= fraction * w)[0]), rh)
    ver = _groupes(list(np.nonzero(rv >= fraction * h)[0]), rv)
    return hor, ver


def graduations_cote(sombre, cadre, cote, lmin=5, lmax=90, largeur_max=14):
    """Petits traits perpendiculaires partant vers l'extérieur d'un côté du
    cadre. cadre = (haut, bas, gauche, droite) : bords extérieurs des traits
    du cadre (ligne du haut, ligne du bas, colonne gauche, colonne droite).
    Renvoie [(position, longueur)] : position = colonne (haut/bas) ou ligne
    (gauche/droite) du centre de la graduation."""
    h, w = sombre.shape
    haut, bas, gauche, droite = cadre
    if cote in ("haut", "bas"):
        debut, fin = int(gauche), int(droite) + 1
        if cote == "haut":
            rangs = [int(haut) - k for k in range(1, lmax + 1) if int(haut) - k >= 0]
        else:
            rangs = [int(bas) + k for k in range(1, lmax + 1) if int(bas) + k < h]
        if not rangs:
            return []
        pile = sombre[rangs, debut:fin]           # (k, colonnes)
    else:
        debut, fin = int(haut), int(bas) + 1
        if cote == "gauche":
            rangs = [int(gauche) - k for k in range(1, lmax + 1) if int(gauche) - k >= 0]
        else:
            rangs = [int(droite) + k for k in range(1, lmax + 1) if int(droite) + k < w]
        if not rangs:
            return []
        pile = sombre[debut:fin, rangs].T
    longueur = np.cumprod(pile, axis=0).sum(axis=0)
    ok = (longueur >= lmin) & (longueur < len(rangs))
    out = []
    for centre, larg, p0, p1 in _groupes(list(np.nonzero(ok)[0]), None):
        if larg > largeur_max:
            continue
        lg = float(np.median(longueur[p0:p1 + 1]))
        out.append((debut + centre, lg))
    return out


def trouver_cadre(sombre):
    """Cadre intérieur : rectangle de traits longs qui porte le plus de
    graduations. Renvoie dict(cadre=(haut, bas, gauche, droite),
    traits=(hor, ver), graduations={côté: [(pos, longueur)]}) ou None."""
    h, w = sombre.shape
    hor, ver = traits_longs(sombre)
    if len(hor) < 2 or len(ver) < 2:
        return None
    meilleur = None
    for i, a in enumerate(hor):
        for b in hor[i + 1:]:
            if b[0] - a[0] < 0.25 * h:
                continue
            for j, g in enumerate(ver):
                for d in ver[j + 1:]:
                    if d[0] - g[0] < 0.25 * w:
                        continue
                    cadre = (a[2], b[3], g[2], d[3])
                    grads = dict((c, graduations_cote(sombre, cadre, c))
                                 for c in ("haut", "bas", "gauche", "droite"))
                    n = sum(len(v) for v in grads.values())
                    # à égalité, le rectangle le plus petit (intérieur)
                    cle = (n, -(b[0] - a[0]) * (d[0] - g[0]))
                    if meilleur is None or cle > meilleur[0]:
                        meilleur = (cle, cadre, grads)
    if meilleur is None:
        return None
    cadre = tuple(int(v) for v in meilleur[1])
    grads = dict((c, [(float(p), float(lg)) for p, lg in v]) for c, v in meilleur[2].items())
    return {"cadre": cadre, "traits": (hor, ver), "graduations": grads}


# =============================================================================
# 2. Lecture des étiquettes (reconnaissance de caractères)
# =============================================================================
CARACTERES = "0123456789NSEWO.-"

POLICES = [
    # Windows
    "arial.ttf", "arialbd.ttf", "calibri.ttf", "calibrib.ttf", "tahoma.ttf",
    "tahomabd.ttf", "verdana.ttf", "verdanab.ttf", "times.ttf", "timesbd.ttf",
    "segoeui.ttf", "segoeuib.ttf", "ARIALN.TTF", "ARIALNB.TTF",
    # Linux / macOS
    "LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf",
    "LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf",
    "DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "Arial.ttf", "Arial Bold.ttf",
]
DOSSIERS_POLICES = [
    os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts"),
    "/usr/share/fonts/truetype/liberation", "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/truetype/msttcorefonts", "/Library/Fonts",
    "/System/Library/Fonts/Supplemental",
]


def fichiers_polices():
    out = []
    for d in DOSSIERS_POLICES:
        for p in POLICES:
            f = os.path.join(d, p)
            if os.path.isfile(f) and f not in out:
                out.append(f)
    return out


def modeles_pil():
    """Modèles de caractères dessinés avec PIL (si disponible)."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return {}
    mod = {}
    for f in fichiers_polices():
        try:
            police = ImageFont.truetype(f, 64)
        except Exception:
            _LOG.debug("GeoVecBM : erreur ignoree", exc_info=True)
            continue
        for ch in CARACTERES:
            im = Image.new("L", (110, 110), 0)
            ImageDraw.Draw(im).text((15, 10), ch, fill=255, font=police)
            a = np.array(im) > 127
            _ajouter_modele(mod, ch, a)
    return mod


def _ajouter_modele(mod, ch, a):
    ys, xs = np.nonzero(a)
    if not len(ys):
        return
    a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    if ch not in ".-":
        lab, n = etiqueter(a)
        if n > 1:          # garder la plus grande partie
            tailles = [(lab == k).sum() for k in range(1, n + 1)]
            a = lab == (int(np.argmax(tailles)) + 1)
            ys, xs = np.nonzero(a)
            a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    mod.setdefault(ch, []).append((normaliser(a), a.shape[1] / float(a.shape[0])))
    if ch == "1":
        # variante sans pied (Arial, Helvetica) d'un « 1 » à empattement
        larg = a.sum(axis=1)
        tige = np.median(larg)
        bas = a.shape[0]
        while bas > a.shape[0] * 0.7 and larg[bas - 1] > 1.6 * tige:
            bas -= 1
        if bas < a.shape[0]:
            b = a[:bas]
            xs = np.nonzero(b.any(axis=0))[0]
            b = b[:, xs.min():xs.max() + 1]
            mod[ch].append((normaliser(b), b.shape[1] / float(b.shape[0])))


def modeles_integres():
    """Modèles livrés avec l'application (modeles_caracteres.npz : 89 polices
    libres, droites, grasses, italiques, étroites, avec ou sans
    empattement). Ils garantissent la lecture même si les polices du poste
    ne sont pas disponibles."""
    f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modeles_caracteres.npz")
    mod = {}
    if not os.path.isfile(f):
        return mod
    try:
        d = np.load(f)
        for ch, m, a in zip(d["chars"], d["tpl"], d["ar"]):
            mod.setdefault("%s" % ch, []).append((m.astype(np.float64), float(a)))
    except Exception:
        return {}
    return mod


def fusion_modeles(*listes):
    out = {}
    for mod in listes:
        for ch, lst in (mod or {}).items():
            out.setdefault(ch, []).extend(lst)
    return out


_CACHE_MAT = {}


def _matrice(modeles):
    """Modèles rangés en matrice (centrés, normés) pour une comparaison
    rapide de chaque caractère à tous les modèles à la fois."""
    cle = id(modeles)
    n = sum(len(v) for v in modeles.values())
    if cle in _CACHE_MAT and _CACHE_MAT[cle][0] == n:
        return _CACHE_MAT[cle][1:]
    chars, vec, ars = [], [], []
    for ch, lst in modeles.items():
        if ch in ".-":
            continue
        for m, a in lst:
            v = np.asarray(m, dtype=np.float64).ravel()
            v = v - v.mean()
            nv = np.sqrt((v * v).sum()) + 1e-9
            chars.append(ch)
            vec.append(v / nv)
            ars.append(max(a, 0.05))
    M = np.array(vec) if vec else np.zeros((0, 560))
    res = (n, chars, M, np.log(np.array(ars)) if ars else np.zeros(0))
    _CACHE_MAT[cle] = res
    return res[1:]


def _a_un_trou(b):
    """Vrai si la forme a un trou (comme ° ou 0)."""
    p = np.pad(~b, 1, mode="constant", constant_values=True)
    lab, n = etiqueter(p)
    return n > 1


def lire_texte(b, modeles):
    """Lit une ligne de texte (image booléenne, texte vrai) avec les modèles.
    Renvoie (texte, confiance moyenne)."""
    lab, n = etiqueter(b)
    comps = [c for c in boites(lab, n) if c[5] >= 4]
    if not comps:
        return "", 0.0
    H = max(c[3] - c[1] for c in comps)
    haut = min(c[1] for c in comps)
    bas = max(c[3] for c in comps)
    comps.sort(key=lambda c: c[2])
    car = []
    for k, l0, c0, l1, c1, npx in comps:
        hh, ww = l1 - l0, c1 - c0
        forme = lab[l0:l1, c0:c1] == k
        if hh < 0.55 * H:
            milieu = (l0 + l1) / 2.0
            if milieu < haut + 0.45 * (bas - haut):          # en haut : ° ou '
                if _a_un_trou(forme) or (ww > 0.9 * hh and forme.mean() < 0.7):
                    car.append(("°", c0, c1, 1.0))
                else:
                    car.append(("'", c0, c1, 1.0))
            elif ww > 1.6 * hh:
                car.append(("-", c0, c1, 1.0))
            else:
                car.append((".", c0, c1, 1.0))
            continue
        v = normaliser(forme).ravel()
        ar = ww / float(hh)
        chars, M, lar = _matrice(modeles)
        best, score = "?", -9.0
        if len(chars):
            vv = v - v.mean()
            vv = vv / (np.sqrt((vv * vv).sum()) + 1e-9)
            sc = M.dot(vv) - 0.5 * np.abs(math.log(max(ar, 0.05)) - lar)
            k = int(np.argmax(sc))
            best, score = chars[k], float(sc[k])
        car.append((best, c0, c1, score))
    # deux apostrophes rapprochées = guillemet double (secondes)
    txt = []
    i = 0
    while i < len(car):
        ch = car[i][0]
        if ch == "'" and i + 1 < len(car) and car[i + 1][0] == "'" and \
                car[i + 1][1] - car[i][2] < 0.5 * H:
            txt.append('"')
            i += 2
            continue
        txt.append(ch)
        i += 1
    scores = [c[3] for c in car]
    return "".join(txt), float(np.mean(scores))


def tesseract_disponible():
    which = getattr(shutil, "which", None)          # absent en Python 2.7
    exe = which("tesseract") if which else None
    if exe:
        return exe
    for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
              r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
        if os.path.isfile(p):
            return p
    return None


def lire_tesseract(b, exe, ecrire_png, executer):
    """Lecture par Tesseract ; ecrire_png(chemin, tableau uint8) et
    executer(liste_arguments) -> octets de sortie sont fournis par
    l'application (QProcess dans QGIS, module subprocess dans ArcGIS)."""
    d = tempfile.mkdtemp(prefix="geovecbm_")
    try:
        img = np.where(np.pad(b, 12), 0, 255).astype(np.uint8)
        f = os.path.join(d, "etiquette.png")
        ecrire_png(f, img)
        cmd = [exe, f, "stdout", "--psm", "7", "-c",
               "tessedit_char_whitelist=0123456789NSEWO.,-°'\" "]
        out = executer(cmd)
        try:
            return out.decode("utf-8").strip()
        except Exception:
            return out.decode("latin-1").strip()
    except Exception:
        return ""
    finally:
        shutil.rmtree(d, ignore_errors=True)


_DMS = re.compile(r"(-?\d{1,3})\s*[°ºo*]\s*(?:(\d{1,2}(?:[.,]\d+)?)\s*['’′]?\s*)?"
                  r"(?:(\d{1,2}(?:[.,]\d+)?)\s*(?:\"|''|”|″)?\s*)?([NSEWO])?", re.I)


def _o_en_zero(t):
    """La lettre O n'est gardée que comme dernière lettre (Ouest) après un
    symbole ; ailleurs (416OOO, 21'O"N) c'est un zéro."""
    c = list(t)
    for i in range(len(c) - 1, -1, -1):
        if c[i] not in "Oo":
            continue
        dernier = i == len(c) - 1
        avant = c[i - 1] if i > 0 else ""
        if dernier and avant and not avant.isdigit() and avant not in "Oo":
            continue
        c[i] = "0"
    return "".join(c)


def valeur_etiquette(texte):
    """Valeur numérique d'une étiquette : degrés décimaux signés (DMS ou
    décimal) ou mètres. None si illisible."""
    if not texte:
        return None
    t = texte.strip().replace("’", "'").replace("″", '"').replace("”", '"')
    t = _o_en_zero(t)                              # O lu à la place de 0
    if re.search("[°º'\"]", t):
        # degrés-minutes-secondes : les nombres dans l'ordre, quels que soient
        # les symboles reconnus entre eux (° ' " parfois confondus)
        nombres = re.findall(r"\d+(?:[.,]\d+)?", t)
        if not nombres:
            return None
        try:
            d = float(nombres[0].replace(",", "."))
            mi = float(nombres[1].replace(",", ".")) if len(nombres) > 1 else 0.0
            se = float(nombres[2].replace(",", ".")) if len(nombres) > 2 else 0.0
        except ValueError:
            return None
        if mi >= 60 or se >= 60 or d > 360:
            return None
        v = d + mi / 60.0 + se / 3600.0
        hem = re.findall("[NSEWO]", t.upper())
        if t.strip().startswith("-") or (hem and hem[-1] in ("S", "W", "O")):
            v = -v
        return v
    chiffres = re.sub(r"[^0-9.,-]", "", t.replace(" ", ""))
    if not chiffres:
        return None
    try:
        v = float(chiffres.replace(",", "."))
    except ValueError:
        return None
    hem = t.strip()[-1:].upper()
    if hem in ("S", "W", "O"):
        v = -v
    return v


def _extraire_texte(sombre, l0, l1, c0, c1, proche):
    """Découpe la zone, retire les traits longs, garde la ligne de texte la
    plus proche du bord indiqué (« bas » ou « haut » de la découpe)."""
    h, w = sombre.shape
    l0, l1, c0, c1 = max(0, int(l0)), min(h, int(l1)), max(0, int(c0)), min(w, int(c1))
    if l1 - l0 < 5 or c1 - c0 < 5:
        return None
    z = sombre[l0:l1, c0:c1].copy()
    zw = z.shape[1]
    z[plus_long_parcours(z) > 0.6 * zw, :] = False
    z[:, plus_long_parcours(z.T) > 0.6 * z.shape[0]] = False
    lab, n = etiqueter(z)
    comps = [c for c in boites(lab, n) if c[5] >= 6]
    if not comps:
        return None
    # composantes qui touchent le bord latéral : coupées, écartées
    comps = [c for c in comps if c[2] > 0 and c[4] < zw] or comps
    hmax = max(c[3] - c[1] for c in comps)
    grands = [c for c in comps if c[3] - c[1] >= 0.6 * hmax]
    ref = max(grands, key=lambda c: c[3]) if proche == "bas" else min(grands, key=lambda c: c[1])
    m0, m1 = ref[1], ref[3]
    ligne = [c for c in comps if c[3] > m0 - 0.2 * hmax and c[1] < m1 + 0.2 * hmax]
    a0 = min(c[1] for c in ligne)
    a1 = max(c[3] for c in ligne)
    b0 = min(c[2] for c in ligne)
    b1 = max(c[4] for c in ligne)
    garde = np.zeros_like(z)
    for c in ligne:
        garde |= lab == c[0]
    return garde[a0:a1, b0:b1]


def lire_etiquettes(sombre, info, lecteur, demi_defaut=300, hauteur=220):
    """Lit l'étiquette de chaque graduation. lecteur(image_booléenne) ->
    texte. Renvoie {côté: [(position, valeur ou None, texte)]}."""
    haut, bas, gauche, droite = info["cadre"]
    out = {}
    vignettes = info.setdefault("vignettes", {})
    for cote, grads in info["graduations"].items():
        pos = sorted(p for p, _ in grads)
        ecarts = np.diff(pos) if len(pos) > 1 else []
        demi = min(demi_defaut, 0.48 * float(np.min(ecarts))) if len(ecarts) else demi_defaut
        res = []
        for p, lg in grads:
            if cote == "haut":
                tip = haut - lg
                t = _extraire_texte(sombre, tip - hauteur, tip - 1, p - demi, p + demi, "bas")
                variantes = [t]
            elif cote == "bas":
                tip = bas + lg
                t = _extraire_texte(sombre, tip + 1, tip + hauteur, p - demi, p + demi, "haut")
                variantes = [t]
            elif cote == "gauche":
                tip = gauche - lg
                z = _zone_verticale(sombre, p - demi, p + demi, tip - hauteur, tip - 1)
                variantes = [_texte_tourne(z, k) for k in (-1, 1)]
            else:
                tip = droite + lg
                z = _zone_verticale(sombre, p - demi, p + demi, tip + 1, tip + hauteur)
                variantes = [_texte_tourne(z, k) for k in (1, -1)]
            meilleur = (None, "", -9, None)
            for t in variantes:
                if t is None or t.size == 0:
                    continue
                txt, conf = lecteur(t)
                v = valeur_etiquette(txt)
                score = conf + (1.0 if v is not None else 0.0)
                if score > meilleur[2]:
                    meilleur = (v, txt, score, t)
            if meilleur[3] is None:
                meilleur = (None, "", -9, next((t for t in variantes if t is not None and t.size), None))
            res.append((p, meilleur[0], meilleur[1]))
            vignettes.setdefault(cote, []).append((p, meilleur[3]))
        out[cote] = res
    return out


def _zone_verticale(sombre, l0, l1, c0, c1):
    h, w = sombre.shape
    l0, l1, c0, c1 = max(0, int(l0)), min(h, int(l1)), max(0, int(c0)), min(w, int(c1))
    if l1 - l0 < 5 or c1 - c0 < 5:
        return None
    return sombre[l0:l1, c0:c1]


def _texte_tourne(z, k):
    """Tourne une zone de texte vertical (k = -1 : horaire) puis isole la
    ligne de texte la plus proche de la graduation."""
    if z is None:
        return None
    r = np.rot90(z, k)
    # après rotation, la graduation est en bas (k=-1, côté gauche) ou en haut
    hh, ww = r.shape
    return _extraire_texte(r, 0, hh, 0, ww, "bas" if k == -1 else "haut") if True else None


def suite_reguliere(pos_vals, tol=0.15):
    """Corrige les valeurs lues d'un côté : elles doivent suivre
    valeur = a + b * position et être espacées d'un pas régulier.
    Renvoie [(position, valeur)] (valeurs complétées) ou []."""
    pv = [(p, v) for p, v in pos_vals if v is not None]
    if len(pv) < 2:
        return []
    best = None
    for i in range(len(pv)):
        for j in range(i + 1, len(pv)):
            (p1, v1), (p2, v2) = pv[i], pv[j]
            if p2 == p1 or v2 == v1:
                continue
            b = (v2 - v1) / (p2 - p1)
            a = v1 - b * p1
            # tolérance : fraction du pas moyen entre graduations
            pas_pix = np.median(np.diff(sorted(p for p, _ in pos_vals))) if len(pos_vals) > 1 else abs(p2 - p1)
            tolv = abs(b) * pas_pix * tol
            inl = [(p, v) for p, v in pv if abs(a + b * p - v) <= tolv]
            if best is None or len(inl) > len(best):
                best = inl
    if not best or len(best) < 2:
        return []
    P = np.array([p for p, _ in best], dtype=float)
    V = np.array([v for _, v in best], dtype=float)
    b, a = np.polyfit(P, V, 1)
    # pas des valeurs : écart entre graduations voisines, arrondi à un pas
    # « rond » (1", 5", 30", 1', 5'... ou 1, 2, 5 x 10^n mètres)
    toutes = sorted(p for p, _ in pos_vals)
    pas = abs(b) * float(np.median(np.diff(toutes))) if len(toutes) > 1 else None
    if pas:
        pas = pas_rond(pas, degres=abs(V).max() <= 360)
    out = []
    for p, _ in sorted(pos_vals):
        v = a + b * p
        if pas:
            v = round(v / pas) * pas
        out.append((p, float(v)))
    return out


def pas_rond(pas, degres=True):
    """Pas de graduation le plus proche parmi les valeurs usuelles."""
    if degres:
        sec = [1, 2, 3, 5, 10, 15, 20, 30, 60, 120, 180, 300, 600, 900, 1200, 1800,
               3600, 7200, 10800, 18000, 36000]
        cand = [s / 3600.0 for s in sec] + [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1,
                                             0.2, 0.25, 0.5]
    else:
        cand = [m * 10 ** e for e in range(0, 7) for m in (1, 2, 2.5, 5)]
    return min(cand, key=lambda c: abs(math.log(c / pas)))


def points_carroyage(info, valeurs):
    """Points de calage aux croisements des méridiens (graduations haut/bas)
    et des parallèles (gauche/droite). valeurs = {côté: [(pos, val)]}.
    Renvoie [(col, lig, X, Y)]."""
    haut, bas, gauche, droite = info["cadre"]
    mer = {}
    for cote, y in (("haut", haut), ("bas", bas)):
        for p, v in valeurs.get(cote, []):
            mer.setdefault(round(v, 7), []).append((p, y))
    par = {}
    for cote, x in (("gauche", gauche), ("droite", droite)):
        for p, v in valeurs.get(cote, []):
            par.setdefault(round(v, 7), []).append((x, p))
    pts = []
    if not mer or not par:
        return pts

    def droite_de(lst, vertical):
        if len(lst) >= 2:
            (x1, y1), (x2, y2) = lst[0], lst[-1]
        else:
            (x1, y1) = lst[0]
            (x2, y2) = (x1, y1 + 1.0) if vertical else (x1 + 1.0, y1)
        return (x1, y1, x2, y2)

    for lon, lm in mer.items():
        a = droite_de(lm, True)
        for lat, lp in par.items():
            b = droite_de(lp, False)
            x1, y1, x2, y2 = a
            x3, y3, x4, y4 = b
            d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
            if abs(d) < 1e-9:
                continue
            px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / d
            py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / d
            # positions mesurées en numéros de pixels : + 0,5 pour passer au
            # repère des coins de pixels (celui de GDAL, d ArcGIS et de la vue)
            pts.append((float(px) + 0.5, float(py) + 0.5, float(lon), float(lat)))
    return pts


def masques_texte_variantes(rgb):
    """Plusieurs façons d'isoler l'écriture des étiquettes : noir franc,
    gris foncé, écriture pâle ou de couleur (bleu, rouge...)."""
    r = rgb[:, :, 0].astype(np.int16)
    g = rgb[:, :, 1].astype(np.int16)
    b = rgb[:, :, 2].astype(np.int16)
    lum = (r + g + b) // 3
    sat = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
    yield "sombre", (lum < 110) & (sat < 90)
    yield "gris", (lum < 150) & (sat < 90)
    yield "noir", lum < 70
    yield "couleur", (lum < 185) | (sat > 80)
    yield "fonce", lum < 120


def _evaluer(info, etiq):
    """Valeurs cohérentes obtenues et qualité de la lecture."""
    valeurs = {}
    score = 0
    for cote, lst in etiq.items():
        v = suite_reguliere([(p, x) for p, x, t in lst])
        valeurs[cote] = v
        if v:
            lus = [x for p, x, t in lst if x is not None]
            ok = sum(1 for (p, x), (p2, x2) in zip(sorted(v), sorted((p, x) for p, x, t in lst))
                     if x2 is not None and abs(x - x2) < 1e-6)
            score += 10 + ok - 0.5 * (len(lus) - ok)
    for a, b in (("haut", "bas"), ("gauche", "droite")):
        if valeurs.get(a) and not valeurs.get(b) and info["graduations"].get(b):
            valeurs[b] = _recopier(valeurs[a], info["graduations"][b])
        elif valeurs.get(b) and not valeurs.get(a) and info["graduations"].get(a):
            valeurs[a] = _recopier(valeurs[b], info["graduations"][a])
    meridiens = bool(valeurs.get("haut") or valeurs.get("bas"))
    paralleles = bool(valeurs.get("gauche") or valeurs.get("droite"))
    return valeurs, score + (100 if meridiens and paralleles else 0)


def georeferencer_auto(rgb, lecteur, journal=None, lecteurs=None):
    """Géoréférencement automatique d'une carte à cadre gradué.
    Plusieurs passes (façons d'isoler l'écriture, lecteurs) sont essayées ;
    la plus cohérente est gardée. Renvoie dict(points=[(col, lig, X, Y)],
    cadre, etiquettes, info (graduations et vignettes des étiquettes pour une
    saisie assistée), message)."""
    def log(t):
        if journal:
            journal(t)
    info = None
    trouve = None
    for nom, m in masques_texte_variantes(rgb):
        info = trouver_cadre(m)
        if info is not None:
            ng = sum(len(v) for v in info["graduations"].values())
            if trouve is None or ng > trouve[0]:
                trouve = (ng, info)
            if ng >= 4 and nom != "couleur":
                break
    info = trouve[1] if trouve else None
    if info is None:
        return {"points": [], "message": "Aucun cadre gradué trouvé sur la carte.", "info": None}
    n = dict((c, len(v)) for c, v in info["graduations"].items())
    log("Cadre trouvé (haut %d, bas %d, gauche %d, droite %d) ; graduations : %s" % (
        info["cadre"] + (", ".join("%s %d" % (c, k) for c, k in n.items()),)))
    lecteurs = list(lecteurs or [lecteur])
    meilleur = None
    for nom, m in masques_texte_variantes(rgb):
        for i, lect in enumerate(lecteurs):
            essai = dict(info)
            essai["vignettes"] = {}
            etiq = lire_etiquettes(m, essai, lect)
            valeurs, score = _evaluer(info, etiq)
            log("   passe « %s » / lecteur %d : score %.0f" % (nom, i + 1, score))
            if meilleur is None or score > meilleur[0]:
                meilleur = (score, etiq, valeurs, essai["vignettes"])
            total = sum(len(v) for v in info["graduations"].values())
            lus = sum(1 for lst in etiq.values() for p, x, t in lst if x is not None)
            if score >= 100 and lus >= total:
                break
        if meilleur[0] >= 100 and sum(1 for lst in meilleur[1].values() for p, x, t in lst
                                      if x is not None) >= sum(len(v) for v in info["graduations"].values()):
            break
    score, etiq, valeurs, vignettes = meilleur
    info["vignettes"] = vignettes
    for cote, lst in etiq.items():
        for p, v, t in lst:
            log("   %-6s position %7.1f : « %s » -> %s" % (cote, p, t, "?" if v is None else "%.6f" % v))
    pts = points_carroyage(info, valeurs)
    if len(pts) < 3:
        return {"points": [], "cadre": info["cadre"], "etiquettes": etiq, "info": info,
                "message": "Étiquettes des graduations illisibles : indiquez la valeur de 2 "
                           "méridiens et de 2 parallèles, ou saisissez les points d'appui."}
    return {"points": pts, "cadre": info["cadre"], "etiquettes": etiq, "valeurs": valeurs,
            "info": info,
            "message": "%d points de calage créés aux croisements du carroyage." % len(pts)}


def points_depuis_saisies(info, saisies):
    """Saisie assistée : saisies = {côté: [(position, valeur)]} tapées par
    l'utilisateur pour au moins 2 méridiens et 2 parallèles ; les autres
    graduations sont déduites de la régularité du carroyage."""
    valeurs = {}
    for cote, lst in saisies.items():
        lst = [(p, v) for p, v in lst if v is not None]
        if len(lst) >= 2:
            toutes = [(p, None) for p, _ in info["graduations"].get(cote, [])]
            connu = dict(lst)
            valeurs[cote] = suite_reguliere([(p, connu.get(p)) for p, _ in toutes])
    for a, b in (("haut", "bas"), ("gauche", "droite")):
        if valeurs.get(a) and not valeurs.get(b) and info["graduations"].get(b):
            valeurs[b] = _recopier(valeurs[a], info["graduations"][b])
        elif valeurs.get(b) and not valeurs.get(a) and info["graduations"].get(a):
            valeurs[a] = _recopier(valeurs[b], info["graduations"][a])
    return points_carroyage(info, valeurs)


def _recopier(src, grads):
    """Valeurs d'un côté reportées sur les graduations du côté opposé (même
    ordre de position)."""
    src = sorted(src)
    dst = sorted(p for p, _ in grads)
    if len(src) != len(dst):
        return []
    return [(p, v) for p, (_, v) in zip(dst, src)]


# =============================================================================
# 3. Zones à exclure : extérieur du cadre et cases encadrées
# =============================================================================
def cases_encadrees(sombre, cadre, lmin=120, marge=6):
    """Rectangles tracés à l'intérieur du cadre (légende, échelle, nord,
    titre, source) : [(c0, l0, c1, l1)]."""
    haut, bas, gauche, droite = [int(v) for v in cadre]
    z = sombre[haut + marge:bas - marge, gauche + marge:droite - marge]
    if z.size == 0:
        return []
    oy, ox = haut + marge, gauche + marge
    # segments horizontaux et verticaux longs
    segh = _segments(z, lmin)
    segv = [(c, a, b) for (c, a, b) in _segments(z.T, 8)]
    out = []
    for (l1, a1, b1) in segh:
        for (l2, a2, b2) in segh:
            if l2 <= l1 + 8:
                continue
            a, b = max(a1, a2), min(b1, b2)
            if b - a < lmin:
                continue
            # côtés verticaux qui relient les deux traits
            cols = [c for (c, va, vb) in segv
                    if va <= l1 + 4 and vb >= l2 - 4 and a - 6 <= c <= b + 6]
            if len(cols) < 2:
                continue
            g, d = min(cols), max(cols)
            if d - g < lmin * 0.5:
                continue
            out.append((ox + g, oy + l1, ox + d, oy + l2))
    # garder les rectangles les plus grands, sans doublons inclus
    out.sort(key=lambda r: -(r[2] - r[0]) * (r[3] - r[1]))
    final = []
    for r in out:
        if any(r[0] >= f[0] - 3 and r[1] >= f[1] - 3 and r[2] <= f[2] + 3 and r[3] <= f[3] + 3
               for f in final):
            continue
        final.append(r)
    # une case qui couvre presque toute la carte n'est pas une case
    surf = (droite - gauche) * (bas - haut)
    return [r for r in final if (r[2] - r[0]) * (r[3] - r[1]) < 0.35 * surf]


def _segments(b, lmin):
    """Segments horizontaux d'au moins lmin pixels : [(ligne, début, fin)],
    les lignes voisines d'un même trait épais étant fusionnées."""
    bruts = []
    for i in range(b.shape[0]):
        r = b[i]
        if r.sum() < lmin:
            continue
        d = np.diff(np.concatenate(([0], r.astype(np.int8), [0])))
        s = np.nonzero(d == 1)[0]
        e = np.nonzero(d == -1)[0]
        for a, f in zip(s, e):
            if f - a >= lmin:
                bruts.append((i, a, f))
    out = []
    for i, a, f in bruts:
        if out and i - out[-1][3] <= 1 and abs(a - out[-1][1]) < 8 and abs(f - out[-1][2]) < 8:
            out[-1][3] = i
            continue
        out.append([i, a, f, i])
    return [((o[0] + o[3]) // 2, o[1], o[2]) for o in out]


def masques_auto(rgb, cadre=None):
    """Masques automatiques : bandes hors du cadre + cases encadrées."""
    sombre = masque_sombre(rgb)
    h, w = sombre.shape
    if cadre is None:
        info = trouver_cadre(sombre)
        if info is None:
            return [], None
        cadre = info["cadre"]
    haut, bas, gauche, droite = [float(v) for v in cadre]
    m = [(0, 0, w, haut + 12), (0, bas - 12, w, h), (0, 0, gauche + 12, h), (droite - 12, 0, w, h)]
    m += [(c0 - 10, l0 - 10, c1 + 10, l1 + 10) for c0, l0, c1, l1 in cases_encadrees(sombre, cadre)]
    m = [tuple(float(v) for v in r) for r in m]
    return m, tuple(int(v) for v in cadre)


# =============================================================================
# 4. Classification par zones d'entraînement
# =============================================================================
def rasteriser_polygone(anneau, h, w):
    """Masque booléen (h, w) de l'intérieur d'un polygone (col, lig)."""
    a = np.asarray(anneau, dtype=float)
    out = np.zeros((h, w), dtype=bool)
    if len(a) < 3:
        return out
    l0 = max(int(np.floor(a[:, 1].min())), 0)
    l1 = min(int(np.ceil(a[:, 1].max())), h - 1)
    x1, y1 = a[:, 0], a[:, 1]
    x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    for l in range(l0, l1 + 1):
        y = l + 0.5
        sel = ((y1 <= y) & (y2 > y)) | ((y2 <= y) & (y1 > y))
        if not sel.any():
            continue
        xs = np.sort(x1[sel] + (y - y1[sel]) * (x2[sel] - x1[sel]) / (y2[sel] - y1[sel]))
        for k in range(0, len(xs) - 1, 2):
            c0 = max(int(np.ceil(xs[k] - 0.5)), 0)
            c1 = min(int(np.floor(xs[k + 1] - 0.5)), w - 1)
            if c1 >= c0:
                out[l, c0:c1 + 1] = True
    return out


def moyenne_glissante(b, r):
    """Proportion de vrais dans une fenêtre carrée de rayon r (float32)."""
    h, w = b.shape
    ii = np.zeros((h + 1, w + 1), dtype=np.int32)
    np.cumsum(np.cumsum(b, axis=0, dtype=np.int32), axis=1, out=ii[1:, 1:])
    ys0 = np.clip(np.arange(h) - r, 0, h)
    ys1 = np.clip(np.arange(h) + r + 1, 0, h)
    xs0 = np.clip(np.arange(w) - r, 0, w)
    xs1 = np.clip(np.arange(w) + r + 1, 0, w)
    s = (ii[ys1][:, xs1] - ii[ys0][:, xs1] - ii[ys1][:, xs0] + ii[ys0][:, xs0]).astype(np.float32)
    aire = ((ys1 - ys0)[:, None] * (xs1 - xs0)[None, :]).astype(np.float32)
    return s / aire


def classer_par_zones(lab, ncodes, zones, rayon=10, tolerance=2.5, masques=None,
                      progression=None, code_fond=None, taille_texte=90):
    """Classification des pixels d'après des zones d'entraînement.

    lab    : tableau des codes de couleur (0 = couleur non reconnue) ;
    ncodes : nombre de codes de couleur ;
    zones  : [(numéro d'unité >= 1, anneau [(col, lig)...])] ;
    rayon  : demi-côté de la fenêtre de voisinage (pixels) ;
    tolerance : écart admis, en multiple de l'écart observé dans les zones ;
    code_fond : code de la couleur du fond (blanc) : un pixel plus proche du
                fond pur que de toute unité n'est pas classé.
    Les couleurs absentes des zones (texte, symboles, étiquettes) sont
    « transparentes » : elles ne comptent pas dans la signature, si bien
    qu'un nom écrit sur une unité ne la coupe pas.
    Renvoie (tableau int16 des unités, 0 = non classé ; signatures)."""
    h, w = lab.shape
    unites = sorted(set(u for u, _ in zones))
    if not unites:
        return np.zeros((h, w), dtype=np.int16), {}
    masques_u = {}
    for u, an in zones:
        m = rasteriser_polygone(an, h, w)
        masques_u[u] = masques_u.get(u, np.zeros((h, w), dtype=bool)) | m
    unites = [u for u in unites if masques_u[u].any()]
    if not unites:
        return np.zeros((h, w), dtype=np.int16), {}

    def prog(v):
        if progression:
            progression(int(v))
    # couleurs présentes dans les zones (pixels eux-mêmes)
    utiles = []
    for k in range(0, ncodes + 1):
        if k == 0:
            continue
        sel = lab == k
        for u in unites:
            if sel[masques_u[u]].mean() >= 0.02:
                utiles.append(k)
                break
    if code_fond is not None and code_fond not in utiles:
        code_fond = None
    # texte et petits symboles : rendus « transparents » (sauf pour une
    # couleur qui forme elle-même un motif de petites taches, comme les
    # points d'un pointillé)
    lab = _retirer_petits(lab, utiles, masques_u, taille_texte)
    # proportions de chaque couleur utile autour de chaque pixel
    fr = []
    total = np.zeros((h, w), dtype=np.float32)
    for i, k in enumerate(utiles):
        f = moyenne_glissante(lab == k, rayon)
        total += f
        fr.append(f.astype(np.float16))
        prog(50.0 * (i + 1) / len(utiles))
    vide = total < 0.25
    total[total < 1e-6] = 1.0
    sig = {}
    ecart = {}
    for u in unites:
        mu, sd = [], []
        for i in range(len(utiles)):
            v = fr[i][masques_u[u]].astype(np.float32) / total[masques_u[u]]
            mu.append(float(v.mean()))
            sd.append(float(v.std()))
        sig[u] = np.array(mu)
        ecart[u] = np.array(sd)
    eps = 0.04
    cibles = dict((u, (sig[u], ecart[u])) for u in unites)
    if code_fond is not None:
        e = np.zeros(len(utiles))
        e[utiles.index(code_fond)] = 1.0
        cibles[0] = (e, np.zeros(len(utiles)))
    # écart normalisé (chaque couleur pèse selon sa variabilité dans la zone :
    # une couleur absente de la zone d'entraînement est très pénalisée)
    dist = dict((u, np.zeros((h, w), dtype=np.float32)) for u in cibles)
    for i in range(len(utiles)):
        f = fr[i].astype(np.float32) / total
        for u, (mu, sd) in cibles.items():
            d = (f - np.float32(mu[i])) / np.float32(sd[i] + eps)
            dist[u] += d * d
        prog(50 + 35.0 * (i + 1) / len(utiles))
    seuil = {0: 3.0}
    for u in unites:
        d = np.sqrt(dist[u][masques_u[u]])
        ref = float(np.percentile(d, 95)) if d.size else 1.0
        seuil[u] = max(tolerance * ref, 3.0)
    ordre = list(cibles.keys())
    pile = np.stack([np.sqrt(dist[u]) / np.float32(seuil[u]) for u in ordre])
    choix = np.argmin(pile, axis=0)
    mini = np.min(pile, axis=0)
    del pile, dist
    out = np.array(ordre, dtype=np.int16)[choix]
    rejete = (mini > 1.0) | vide
    fond = (out == 0) & ~rejete
    out[rejete] = 0
    # ouverture : les parties d'une unité plus minces que la fenêtre (texte,
    # liserés, contours de symboles) sont retirées
    ro = max(2, int(rayon * 0.6))
    for u in unites:
        m = out == u
        garde = moyenne_glissante(moyenne_glissante(m, ro) > 0.999, ro) > 0.0
        enl = m & ~garde
        out[enl] = 0
        rejete |= enl
    prog(88)
    # pixels rejetés (bords entre unités, texte, symboles) : ils prennent
    # l'unité majoritaire du voisinage, sans déborder sur le fond
    r2 = rayon + 3
    meilleur = np.zeros((h, w), dtype=np.float32)
    choix2 = np.zeros((h, w), dtype=np.int16)
    for u in unites:
        f = moyenne_glissante(out == u, r2)
        sel = f > meilleur
        meilleur[sel] = f[sel]
        choix2[sel] = u
    trou = rejete & (meilleur >= 0.25) & ~(moyenne_glissante(fond, 2) > 0.5)
    out[trou] = choix2[trou]
    prog(92)
    # les zones d'entraînement gardent leur unité
    for u in unites:
        out[masques_u[u]] = u
    if masques:
        for m in masques:
            c0, l0, c1, l1 = [int(round(float(v))) for v in m[:4]]
            out[max(l0, 0):max(l1, 0), max(c0, 0):max(c1, 0)] = 0
    prog(95)
    return out, dict((u, dict(zip(utiles, sig[u]))) for u in unites)


def _retirer_petits(lab, utiles, masques_u, taille):
    """Met à 0 (couleur inconnue) les petites taches isolées : lettres,
    chiffres, petits symboles. Nécessite scipy ; sans scipy, rien n'est fait."""
    try:
        from scipy import ndimage
    except Exception:
        return lab
    lab = lab.copy()
    zone = np.zeros(lab.shape, dtype=bool)
    for m in masques_u.values():
        zone |= m
    huit = np.ones((3, 3), dtype=bool)
    for k in utiles:
        m = lab == k
        et, n = ndimage.label(m, structure=huit)
        if n == 0:
            continue
        objs = ndimage.find_objects(et)
        aires = np.bincount(et.ravel())
        petit = np.zeros(n + 1, dtype=bool)
        for i, sl in enumerate(objs):
            if sl is None:
                continue
            hh = sl[0].stop - sl[0].start
            ww = sl[1].stop - sl[1].start
            if max(hh, ww) < taille and aires[i + 1] < taille * taille * 0.4:
                petit[i + 1] = True
        if not petit.any():
            continue
        p = petit[et]
        # couleur de motif : dans les zones, ses pixels sont surtout en petites taches
        dans = m & zone
        if dans.any() and p[dans].mean() > 0.3:
            continue
        lab[p & ~zone] = 0
    return lab


def filtre_mode(cl, rayon=3, passes=2):
    """Filtre majoritaire simple (supprime le texte et les petits symboles
    restés à l'intérieur des unités)."""
    valeurs = [v for v in np.unique(cl)]
    for _ in range(passes):
        meilleur = None
        score = None
        for v in valeurs:
            f = moyenne_glissante(cl == v, rayon)
            if meilleur is None:
                meilleur = np.full(cl.shape, v, dtype=cl.dtype)
                score = f
            else:
                sel = f > score
                meilleur[sel] = v
                score = np.where(sel, f, score)
        cl = meilleur
    return cl


def ouvrir_unites(cl, r):
    """Retire les parties de chaque unité plus minces que 2r+1 pixels."""
    cl = cl.copy()
    for u in np.unique(cl):
        if u == 0:
            continue
        m = cl == u
        garde = moyenne_glissante(moyenne_glissante(m, r) > 0.999, r) > 0.0
        cl[m & ~garde] = 0
    return cl


def masques_texte(lab, fond=None, hmin=10, hmax=70, minimum=3):
    """Rectangles autour des lignes de texte (titre, étiquettes, source...) :
    suites d'au moins 3 petites taches de même hauteur, alignées et
    rapprochées. Nécessite scipy ; sans scipy, renvoie []."""
    try:
        from scipy import ndimage
    except Exception:
        return []
    huit = np.ones((3, 3), dtype=bool)
    boites_ = []
    for k in np.unique(lab):
        if k == 0 or k == fond:
            continue
        et, n = ndimage.label(lab == k, structure=huit)
        for sl in ndimage.find_objects(et):
            if sl is None:
                continue
            hh = sl[0].stop - sl[0].start
            ww = sl[1].stop - sl[1].start
            if hmin <= hh <= hmax and ww <= 2.2 * hh:
                boites_.append((sl[1].start, sl[0].start, sl[1].stop, sl[0].stop))
    if not boites_:
        return []
    b = np.array(boites_, dtype=float)
    ordre = np.argsort(b[:, 0])
    b = b[ordre]
    n = len(b)
    parent = list(range(n))

    def racine(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    hs = b[:, 3] - b[:, 1]
    cy = (b[:, 1] + b[:, 3]) / 2.0
    for i in range(n):
        j = i + 1
        while j < n and b[j, 0] - b[i, 2] < 0.9 * hs[i]:
            if b[j, 0] >= b[i, 0] and abs(hs[j] - hs[i]) < 0.35 * max(hs[i], hs[j]) and \
                    abs(cy[j] - cy[i]) < 0.3 * hs[i] and b[j, 0] - b[i, 2] > -0.3 * hs[i]:
                parent[racine(j)] = racine(i)
            j += 1
    groupes = {}
    for i in range(n):
        groupes.setdefault(racine(i), []).append(i)
    out = []
    for g in groupes.values():
        if len(g) < minimum:
            continue
        bb = b[g]
        m = 0.15 * np.median(hs[g])
        out.append((float(bb[:, 0].min() - m), float(bb[:, 1].min() - m),
                    float(bb[:, 2].max() + m), float(bb[:, 3].max() + m)))
    return out


# =============================================================================
# 5. Limites exactes : affinage au pixel et polygones topologiques
# =============================================================================
def affiner_limites(cl, lab, signatures, code_fond=None, bande=12, iterations=8,
                    progression=None):
    """Recale les limites entre unités sur les pixels de la carte.

    La classification par voisinage donne des limites décalées (jusqu'à la
    taille de la fenêtre). Dans une bande de « bande » pixels de part et
    d'autre de chaque limite, chaque pixel est rendu à l'unité dont il porte
    la couleur (aplat vert -> sol argileux, bleu -> fleuve...). Les pixels de
    couleur étrangère (trait de contour, texte, pixels de transition) sont
    ensuite partagés entre les unités voisines, de proche en proche : la
    limite passe alors au milieu du trait, comme une digitalisation à la
    main. Entre une unité à motif (pointillés, hachures) et le fond, dont les
    couleurs se mêlent, la limite d'origine est gardée."""
    h, w = cl.shape
    unites = [int(u) for u in np.unique(cl) if u > 0 and int(u) in signatures]
    if not unites:
        return cl
    # 1) couleurs d'aplat : une couleur qui fait au moins la moitié d'une seule
    #    unité (et quasi absente des autres) donne cette unité à tous ses pixels,
    #    même dans les parties minces (chenal, bande étroite) ou coupées par un
    #    texte
    cl = cl.copy()
    tous = set()
    for u in unites:
        tous |= set(signatures[u].keys())
    for k in tous:
        if k == code_fond or k <= 0:
            continue
        forts = [u for u in unites if signatures[u].get(k, 0.0) >= 0.5]
        faibles = [u for u in unites if 0.05 <= signatures[u].get(k, 0.0) < 0.5]
        if len(forts) == 1 and not faibles:
            # pixels « pleins » seulement (3 x 3 de la même couleur) : les pixels
            # de transition d'un trait anticrénelé ne comptent pas
            m = moyenne_glissante(lab == k, 1) > 0.999
            cl[m] = forts[0]
    codes_u = [0] + unites
    poids = {}
    for u in unites:
        poids[u] = signatures[u]
    if code_fond is not None:
        poids[0] = {code_fond: 1.0}
    else:
        poids[0] = {}
    presence = {}
    pur = np.zeros((h, w), dtype=bool)
    for u in codes_u:
        f = moyenne_glissante(cl == u, bande)
        presence[u] = f > 0
        pur |= f > 0.9999
    bord = ~pur
    if not bord.any():
        return cl
    nouveau = cl.copy()
    meilleur = np.full((h, w), -1.0, dtype=np.float32)
    second = np.full((h, w), -1.0, dtype=np.float32)
    choix = np.full((h, w), -1, dtype=np.int16)
    for u in codes_u:
        table = np.zeros(int(lab.max()) + 2, dtype=np.float32)
        for k, v in poids[u].items():
            if 0 < k < len(table):
                table[k] = v
        s = np.where(presence[u] & bord, table[lab], -1.0).astype(np.float32)
        plus = s > meilleur
        second = np.where(plus, meilleur, np.maximum(second, s))
        meilleur = np.where(plus, s, meilleur)
        choix = np.where(plus, np.int16(u), choix)
    if progression:
        progression(40)
    partage = (second >= 0.25) & (meilleur >= 0.25)          # couleur commune
    sel = bord & ~partage & (meilleur >= 0.05)
    nouveau[sel] = choix[sel]
    inconnu = bord & ~partage & (meilleur < 0.05)
    nouveau[inconnu] = -1
    # pixels de couleur étrangère : croissance des unités voisines
    for it in range(iterations):
        if not (nouveau == -1).any():
            break
        best = np.zeros((h, w), dtype=np.float32)
        lequel = np.full((h, w), -1, dtype=np.int16)
        reste = nouveau == -1
        for u in codes_u:
            f = moyenne_glissante(nouveau == u, 1)
            plus = reste & (f > best)
            best[plus] = f[plus]
            lequel[plus] = u
        ok = reste & (lequel >= 0)
        nouveau[ok] = lequel[ok]
        if progression:
            progression(40 + 50 * (it + 1) / iterations)
    reste = nouveau == -1
    nouveau[reste] = cl[reste]
    return nouveau.astype(cl.dtype)



def combler_trous(cl, trou_min):
    """Trous non classés (étiquettes, symboles) de moins de trou_min pixels,
    entièrement entourés par une unité : rendus à cette unité. Les trous plus
    grands, ou bordés par plusieurs unités, sont gardés. Nécessite scipy."""
    if trou_min <= 0:
        return cl
    try:
        from scipy import ndimage
    except Exception:
        return cl
    vide = cl == 0
    et, n = ndimage.label(vide)
    if n == 0:
        return cl
    aires = np.bincount(et.ravel())
    out = cl.copy()
    objs = ndimage.find_objects(et)
    h, w = cl.shape
    for i, sl in enumerate(objs):
        k = i + 1
        if sl is None or aires[k] >= trou_min:
            continue
        l0, l1 = max(sl[0].start - 1, 0), min(sl[0].stop + 1, h)
        c0, c1 = max(sl[1].start - 1, 0), min(sl[1].stop + 1, w)
        if sl[0].start == 0 or sl[1].start == 0 or sl[0].stop == h or sl[1].stop == w:
            continue
        m = et[l0:l1, c0:c1] == k
        anneau = ndimage.binary_dilation(m) & ~m
        v = cl[l0:l1, c0:c1][anneau]
        v = v[v > 0]
        if len(v) and (v == v[0]).all() and len(v) == anneau.sum():
            out[l0:l1, c0:c1][m] = v[0]
    return out


def _noeuds(labels):
    """Coins de pixels où se rencontrent au moins trois régions (ou deux en
    damier) : extrémités des arcs de limite. Tableau (h+1, w+1)."""
    p = np.pad(labels.astype(np.int32), 1, mode="constant", constant_values=-1)
    a, b = p[:-1, :-1], p[:-1, 1:]
    c, d = p[1:, :-1], p[1:, 1:]
    n = 1 + (b != a) + ((c != a) & (c != b)) + ((d != a) & (d != b) & (d != c))
    damier = (a == d) & (b == c) & (a != b)
    return (n >= 3) | damier


def _densifier(anneau):
    """Anneau à sommets entiers -> tous les coins de pixels parcourus."""
    out = []
    pts = [(int(round(x)), int(round(y))) for x, y in anneau]
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        dx = (x1 > x0) - (x1 < x0)
        dy = (y1 > y0) - (y1 < y0)
        n = max(abs(x1 - x0), abs(y1 - y0))
        for k in range(n):
            out.append((x0 + dx * k, y0 + dy * k))
    return out


def _lisser_arc(pts, tol, ferme=False):
    """Escalier de pixels -> trait lissé : milieux des côtés de pixels
    (comme un tracé à la main qui passe entre les pixels), puis
    Douglas-Peucker à « tol » pixels. Les extrémités (nœuds) sont fixes."""
    if ferme:
        n = len(pts)
        m = [((pts[i][0] + pts[(i + 1) % n][0]) / 2.0, (pts[i][1] + pts[(i + 1) % n][1]) / 2.0)
             for i in range(n)]
        if tol > 0 and len(m) > 8:
            # fermeture : on coupe au point le plus éloigné du premier
            a = np.asarray(m)
            j = int(np.argmax(((a - a[0]) ** 2).sum(axis=1)))
            g = _dp(m[:j + 1], tol)
            d = _dp(m[j:] + [m[0]], tol)
            m = g[:-1] + d[:-1]
        return m
    m = [pts[0]] + [((pts[i][0] + pts[i + 1][0]) / 2.0, (pts[i][1] + pts[i + 1][1]) / 2.0)
                    for i in range(len(pts) - 1)] + [pts[-1]]
    if tol > 0 and len(m) > 2:
        m = _dp(m, tol)
    return m


def _dp(pts, tol):
    a = np.asarray(pts, dtype=float)
    if len(a) < 3:
        return list(map(tuple, a))
    garde = np.zeros(len(a), dtype=bool)
    garde[0] = garde[-1] = True
    pile = [(0, len(a) - 1)]
    while pile:
        i, j = pile.pop()
        if j <= i + 1:
            continue
        p, q = a[i], a[j]
        d = q - p
        L = np.hypot(d[0], d[1])
        seg = a[i + 1:j]
        if L < 1e-12:
            dist = np.hypot(seg[:, 0] - p[0], seg[:, 1] - p[1])
        else:
            dist = np.abs(d[0] * (seg[:, 1] - p[1]) - d[1] * (seg[:, 0] - p[0])) / L
        k = int(np.argmax(dist))
        if dist[k] > tol:
            garde[i + 1 + k] = True
            pile.append((i, i + 1 + k))
            pile.append((i + 1 + k, j))
    return [tuple(v) for v in a[garde]]


def lisser_topologique(comps, labels, tol=0.5):
    """Lissage des polygones issus de la polygonisation, sans trou ni
    chevauchement entre voisins : chaque limite commune (arc entre deux
    nœuds) est lissée une seule fois et réutilisée telle quelle par les deux
    polygones qu'elle sépare. Les sommets restent à moins de 0,5 pixel + tol
    de la limite des pixels de la carte.
    comps = [(code, [anneaux en coins de pixels])] -> même structure."""
    noeud = _noeuds(labels)
    H, W = noeud.shape
    cache = {}

    def arc_lisse(seq):
        a, b = seq[0], seq[-1]
        avant = (a, seq[1], b) <= (b, seq[-2], a)
        cle = (a, seq[1], b) if avant else (b, seq[-2], a)
        if cle not in cache:
            cache[cle] = _lisser_arc(seq if avant else seq[::-1], tol)
        r = cache[cle]
        return r if avant else r[::-1]

    out = []
    for code, anneaux in comps:
        nouv = []
        for an in anneaux:
            d = _densifier(an)
            if len(d) < 4:
                continue
            idx = [i for i, (x, y) in enumerate(d) if 0 <= y < H and 0 <= x < W and noeud[y, x]]
            if not idx:
                # anneau sans nœud (île) : départ et sens canoniques
                k = min(range(len(d)), key=lambda i: d[i])
                d = d[k:] + d[:k]
                if d[1] > d[-1]:
                    d = [d[0]] + d[1:][::-1]
                    sens = True
                else:
                    sens = False
                cle = ("ile", d[0], d[1])
                if cle not in cache:
                    cache[cle] = _lisser_arc(d, tol, ferme=True)
                r = cache[cle]
                if sens:
                    r = [r[0]] + r[1:][::-1]
                nouv.append(r)
                continue
            d = d[idx[0]:] + d[:idx[0]]
            idx = [i - idx[0] for i in idx]
            r = []
            bornes = idx + [len(d)]
            for s, e in zip(bornes[:-1], bornes[1:]):
                seq = d[s:e + 1] if e < len(d) else d[s:] + [d[0]]
                if len(seq) < 2:
                    continue
                lis = arc_lisse(seq)
                r.extend(lis[:-1])
            if len(r) >= 3:
                nouv.append(r)
        if nouv:
            out.append((code, nouv))
    return out


# =============================================================================
# 6. Messages d'erreur explicites (communs à QGIS et ArcGIS)
# =============================================================================
import errno as _errno


def expliquer_erreur(exc, details=""):
    """(cause probable, [conseils]) pour une exception."""
    txt = "%s %s" % (exc, details)
    bas = txt.lower()
    no = getattr(exc, "errno", None)
    win = getattr(exc, "winerror", None)
    if isinstance(exc, MemoryError) or "memoryerror" in bas or "cannot allocate" in bas \
            or "unable to allocate" in bas:
        return ("La mémoire de l'ordinateur ne suffit pas pour une image aussi grande.",
                ["Fermez les autres logiciels (navigateur, autres projets QGIS) et réessayez.",
                 "Réduisez la résolution de la carte (150 à 300 dpi suffisent) ou découpez-la "
                 "en plusieurs parties.",
                 "Utilisez de préférence QGIS 64 bits."])
    if win == 32 or "being used by another process" in bas or "utilisé par un autre" in bas:
        return ("Un fichier de sortie est ouvert dans un autre logiciel (QGIS, Excel, ArcGIS...).",
                ["Retirez du projet QGIS les couches Polygones, Lignes, Points de ce dossier, "
                 "fermez le fichier CSV dans Excel, puis relancez.",
                 "Ou choisissez un autre dossier de sortie ou un préfixe différent."])
    if no in (_errno.EACCES, _errno.EPERM) or "permission denied" in bas or "accès refusé" in bas:
        return ("Écriture refusée dans le dossier de sortie, ou fichier déjà ouvert.",
                ["Choisissez un dossier où vous avez le droit d'écrire (Documents, Bureau...).",
                 "Fermez les fichiers de résultats ouverts dans QGIS, Excel ou ArcGIS.",
                 "Évitez les dossiers synchronisés en cours de mise à jour (OneDrive...)."])
    if no == _errno.ENOSPC or "no space left" in bas:
        return ("Le disque est plein.",
                ["Libérez de la place ou choisissez un dossier de sortie sur un autre disque."])
    if no == _errno.ENOENT or "no such file" in bas or "introuvable" in bas:
        return ("Un fichier ou un dossier est introuvable.",
                ["Vérifiez que la carte n'a pas été déplacée, renommée ou effacée.",
                 "Si elle est sur une clé USB ou un disque réseau, vérifiez qu'il est branché.",
                 "Rouvrez la carte avec « Ouvrir une carte... »."])
    if isinstance(exc, UnicodeError):
        return ("Le chemin d'un fichier contient des caractères mal gérés.",
                ["Renommez le dossier ou la carte sans accents ni caractères spéciaux "
                 "(é, è, ç, &, #, ').", "Ou copiez la carte dans un dossier simple, "
                 "par exemple C:\\Cartes."])
    if "singular" in bas or "linalg" in bas or "lstsq" in bas:
        return ("Les points de calage ne permettent pas de calculer le calage (points alignés, "
                "en double ou trop proches).",
                ["Répartissez les points sur toute la carte : les 4 coins et le centre.",
                 "Supprimez les points en double.",
                 "Pour une transformation d'ordre 2, il faut au moins 6 points bien répartis."])
    if "srs" in bas or "crs" in bas or "projection" in bas or "epsg" in bas:
        return ("Le système de coordonnées n'a pas pu être interprété.",
                ["Dans l'onglet 1, vérifiez le type de coordonnées (degrés ou UTM) et la zone "
                 "UTM (Niger : 31, 32 ou 33).",
                 "Pour « Autre système », choisissez-le dans la liste de QGIS."])
    if "gdal" in bas or "not recognized as a supported file format" in bas or \
            "unable to open" in bas or "impossible d'ouvrir" in bas:
        return ("L'image n'a pas pu être lue (format non reconnu ou fichier abîmé).",
                ["Ouvrez la carte dans un logiciel d'images et enregistrez-la en PNG ou en "
                 "TIFF, puis rouvrez-la.",
                 "Un PDF doit d'abord être exporté en image (PNG, 300 dpi)."])
    if isinstance(exc, ImportError):
        return ("Une bibliothèque nécessaire manque dans l'installation de QGIS.",
                ["Réinstallez QGIS avec l'installateur officiel (OSGeo4W ou version autonome), "
                 "qui fournit GDAL, numpy et scipy.", "Détail : %s" % exc])
    return ("Erreur inattendue : %s" % (("%s" % exc) or exc.__class__.__name__),
            ["Vérifiez la carte, les points de calage et le dossier de sortie, puis relancez.",
             "Si l'erreur persiste, enregistrez le projet (bouton « Enregistrer le projet... ») "
             "et transmettez-le avec le détail ci-dessous à l'auteur (BACHIR Mourtala, CNSEE)."])


