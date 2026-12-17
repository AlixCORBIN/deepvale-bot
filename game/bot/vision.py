"""Vision du bot (pixels seulement). Chaque détecteur renvoie une valeur et une confiance ;
sous le seuil, le résultat est « inconnu » (None), jamais « vrai ».

Coordonnées pour 1280x720. Templates : game/bot/templates/ (non publiés, voir README).
"""
import os
import re
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_DIR = os.path.join(HERE, "templates")
GUARD_TPL_DIR = "/opt/guard/templates"
CHAR = (640, 335)             # position écran du personnage (caméra centrée)

BAG_BAR = (36, 143, 18, 30)   # x1, x2, y1, y2 de la jauge du sac
_tpl = {}
# Décalage centre(variante) -> centre(template principal), mesuré sur une capture où les deux matchent.
VARIANT_OFFSET = {"stones_2": (-5, 0)}


def tpl(name):
    if name not in _tpl:
        for d in (TPL_DIR, GUARD_TPL_DIR):
            p = os.path.join(d, name + ".png")
            if os.path.exists(p):
                _tpl[name] = cv2.imread(p)
                break
        else:
            _tpl[name] = None
    return _tpl[name]


def match(img, name, region=None):
    """Meilleur score et centre (x, y) écran du template. (0.0, None) si template absent."""
    t = tpl(name)
    if t is None:
        return 0.0, None
    x0, y0 = 0, 0
    if region:
        x0, y0, x1, y1 = region
        img = img[y0:y1, x0:x1]
    if img.shape[0] < t.shape[0] or img.shape[1] < t.shape[1]:
        return 0.0, None
    res = cv2.matchTemplate(img, t, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    return float(score), (x0 + loc[0] + t.shape[1] // 2, y0 + loc[1] + t.shape[0] // 2)


def bag_fill(img):
    """(pourcentage 0-100, confiance). Pixels de jauge = saturés et clairs (vert, jaune ou rouge)."""
    x1, x2, y1, y2 = BAG_BAR
    band = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    filled_cols = ((band[:, :, 1] > 90) & (band[:, :, 2] > 120)).mean(axis=0) > 0.5
    # Le remplissage est contigu depuis la gauche : la confiance baisse si ce n'est pas le cas.
    n = int(filled_cols.sum())
    if n >= filled_cols.size - 4:          # les dernières colonnes sont le cadre : jauge pleine
        return 100, 0.95
    contiguous = n == 0 or bool(filled_cols[:n].all())
    pct = round(100 * n / filled_cols.size)
    # Le cadre de la jauge doit être là (fond bleu nuit sur la partie vide, ou jauge pleine).
    empty = band[:, n:, :] if n < filled_cols.size else None
    frame_ok = empty is None or (np.median(empty[:, :, 2]) < 110)
    conf = 0.95 if (contiguous and frame_ok) else 0.3
    return pct, conf


def sell_prompt(img):
    """'sell' (bouton SELL ORE), 'empty' (BAG EMPTY) ou None, avec confiance."""
    region = (480, 560, 800, 620)
    s1, _ = match(img, "prompt_sell_ore", region)
    s2, _ = match(img, "prompt_bag_empty", region)
    if max(s1, s2) < 0.8:
        return None, max(s1, s2)
    return ("sell" if s1 >= s2 else "empty"), max(s1, s2)


def bag_full_banner(img):
    s, _ = match(img, "banner_bag_full", (0, 540, 420, 700))
    return s >= 0.8, s


def find(img, name, thr=0.75, region=None, offsets=None):
    """Position écran du repère si trouvé (score >= thr), sinon None ; et le score.
    Variantes : name, name_2, name_3... (ex. repère partiellement masqué par le personnage).
    Chaque variante a son propre centre ; VARIANT_OFFSET le ramène au centre de la variante principale."""
    best = (0.0, None)
    for i in range(1, 5):
        n = name if i == 1 else f"{name}_{i}"
        if tpl(n) is None:
            if i > 1:
                break
            continue
        s, c = match(img, n, region)
        if c is not None and n in VARIANT_OFFSET:
            c = (c[0] + VARIANT_OFFSET[n][0], c[1] + VARIANT_OFFSET[n][1])
        if s > best[0]:
            best = (s, c)
    s, c = best
    return (c if s >= thr else None), s


def crystal_targets(img, color="amethyst", radius=110, max_n=8):
    """Points de cristaux autour du personnage, triés par distance (pour viser au clic gauche)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    masks = {
        "amethyst": lambda: cv2.inRange(hsv, (125, 90, 90), (160, 255, 255)),
        "quartz": lambda: cv2.inRange(hsv, (0, 0, 180), (180, 40, 255)),        # blanc (2026-12-16)
        "emerald": lambda: cv2.inRange(hsv, (65, 100, 140), (95, 255, 255)),    # vert bleuté ; herbe H 50-65
        # Émeraudes éparses du Quartz Ring (2026-12-17) : plus sombres (V 117-171). Seulement avec dense_only(quartz),
        # sinon l'herbe et les arbres passent.
        "emerald_dim": lambda: cv2.inRange(hsv, (66, 170, 90), (85, 255, 255)),
    }
    if color == "any":
        mask = masks["amethyst"]() | masks["quartz"]() | masks["emerald"]()
    elif color in masks:
        mask = masks[color]()
    else:
        return []
    cx, cy = CHAR
    yy, xx = np.ogrid[:img.shape[0], :img.shape[1]]
    near = (xx - cx) ** 2 + ((yy - cy) * 1.8) ** 2 <= radius ** 2   # ellipse isométrique
    mask = mask & near.astype(np.uint8) * 255
    mask[cy - 40:cy + 25, cx - 18:cx + 18] = 0                      # le personnage lui-même
    n, _, stats, cents = cv2.connectedComponentsWithStats(mask)
    pts = [(int(cents[i][0]), int(cents[i][1]), int(stats[i, cv2.CC_STAT_AREA])) for i in range(1, n)
           if stats[i, cv2.CC_STAT_AREA] >= 25]
    pts.sort(key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
    return [(x, y) for x, y, _ in pts[:max_n]]


def purple_ratio(img, region=(550, 285, 730, 385)):
    """Part de pixels améthyste autour du personnage (indice « je suis dans le champ »)."""
    x1, y1, x2, y2 = region
    hsv = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    return float((cv2.inRange(hsv, (125, 90, 90), (160, 255, 255)) > 0).mean())


def frame_signature(img):
    """Petite signature pour détecter un écran figé."""
    return cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (32, 18), interpolation=cv2.INTER_AREA)


# ---------------------------------------------------------------- argent (HUD)
MONEY_BOX = (38, 52, 160, 66)       # x1, y1, x2, y2 : chiffres jaune pâle, chasse fixe 12 px
GLYPH_SIZE = (10, 14)               # largeur, hauteur normalisées
UNKNOWN_GLYPHS = "/data/screenshots/glyphs"
_digits = None
_last_unknown = [0.0]


def _money_glyphs(img):
    x1, y1, x2, y2 = MONEY_BOX
    hsv = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    m = ((hsv[:, :, 2] > 140) & (hsv[:, :, 1] > 40) & (hsv[:, :, 0] >= 15) & (hsv[:, :, 0] <= 40)).astype(np.uint8)
    cols = np.where(m.sum(0) >= 2)[0]
    groups = []
    for c in cols:
        if groups and c - groups[-1][-1] <= 2:
            groups[-1].append(c)
        else:
            groups.append([c])
    out = []
    for g in groups:
        w = g[-1] - g[0] + 1
        glyph = m[:, g[0]:g[-1] + 1]
        if w <= 4 and int((glyph.sum(1) > 0).sum()) <= 5:
            continue                    # séparateur des milliers (« 1.000 ») : petit et bas
        if w < 3 or w > 14:
            return None                 # pas des chiffres (panneau ouvert, autre écran)
        out.append((w, cv2.resize(glyph * 255, GLYPH_SIZE, interpolation=cv2.INTER_NEAREST) > 127, glyph * 255))
    return out


def _load_digits():
    global _digits
    if _digits is None:
        _digits = {}
        for d in "0123456789":
            p = os.path.join(TPL_DIR, f"digit_{d}.png")
            if os.path.exists(p):
                g = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
                _digits[d] = (int(g.shape[1]), cv2.resize(g, GLYPH_SIZE, interpolation=cv2.INTER_NEAREST) > 127)
    return _digits


def money(img, save_unknown=True):
    """(argent, confiance). None si illisible ou chiffre encore inconnu (glyphe sauvegardé pour l'apprendre)."""
    glyphs = _money_glyphs(img)
    if not glyphs or len(glyphs) > 9:
        return None, 0.0
    digits = _load_digits()
    s, confs = "", []
    for w, g, raw in glyphs:
        best, score = None, 0.0
        for d, (tw, tg) in digits.items():
            sc = float((g == tg).mean()) - (0.3 if abs(w - tw) > 2 else 0.0)
            if sc > score:
                best, score = d, sc
        if best is None or score < 0.93:
            if save_unknown and time.time() - _last_unknown[0] > 60:
                _last_unknown[0] = time.time()
                try:
                    os.makedirs(UNKNOWN_GLYPHS, exist_ok=True)
                    cv2.imwrite(os.path.join(UNKNOWN_GLYPHS, f"w{w}_{int(time.time())}.png"), raw)
                except OSError:
                    pass
            return None, score
        s += best
        confs.append(score)
    return int(s), min(confs)


def color_mask(img, color):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    ranges = {"amethyst": ((125, 90, 90), (160, 255, 255)), "quartz": ((0, 0, 180), (180, 40, 255)),
              "emerald": ((65, 100, 140), (95, 255, 255)),
              "emerald_dim": ((66, 170, 90), (85, 255, 255))}
    if color == "any":           # champ du Prism Monolith : les trois couleurs mêlées
        m = sum(cv2.inRange(hsv, lo, hi) for lo, hi in ranges.values()).clip(0, 255).astype("uint8")
    else:
        lo, hi = ranges[color]
        m = cv2.inRange(hsv, lo, hi)
    m[:90, :300] = 0          # HUD (sac, argent)
    m[600:, 440:840] = 0      # barre d'objets
    m[:, 1230:] = 0           # icônes de droite
    return m


def field_ratio(img, color, half=(90, 50)):
    """Part de la couleur du champ autour du personnage."""
    cx, cy = CHAR
    w, h = half
    return float((color_mask(img, color)[cy - h:cy + h, cx - w:cx + w] > 0).mean())


def field_direction(img, color, min_density=0.25):
    """Point dense du champ le plus proche (x, y écran) ou None. Densité = moyenne sur 61x61 px."""
    import numpy as _np
    m = (color_mask(img, color) > 0).astype(_np.float32)
    d = cv2.blur(m, (61, 61))
    ys, xs = _np.where(d >= min_density)
    if len(xs) == 0:
        return None
    cx, cy = CHAR
    i = int(_np.argmin((xs - cx) ** 2 + ((ys - cy) * 1.8) ** 2))
    return int(xs[i]), int(ys[i])


def dense_only(img, targets, color, min_density=0.10):
    """Garde les cibles situées dans le champ (densité locale de la couleur), pas les gros cristaux décoratifs isolés."""
    if not targets:
        return targets
    d = cv2.blur((color_mask(img, color) > 0).astype("float32"), (91, 91))
    return [(x, y) for x, y in targets if d[min(y, d.shape[0] - 1), min(x, d.shape[1] - 1)] >= min_density]


def field_centroid(img, color, min_density=0.12):
    """Centre de masse de la zone dense du champ (x, y écran) ou None."""
    import numpy as _np
    d = cv2.blur((color_mask(img, color) > 0).astype(_np.float32), (91, 91))
    ys, xs = _np.where(d >= min_density)
    if len(xs) < 500:
        return None
    return int(xs.mean()), int(ys.mean())


# ------------------------------------------------------------------ chat (lecture seule)
# Police bitmap 5x7 du jeu, pixels doublés, chasse variable : 1 pixel de police entre deux lettres, 5-6 pour un
# espace. Lignes alignées : haut de la dernière ligne à y=592, pas de 20 px vers le haut. Noms en jaune, texte en
# blanc. Table apprise sur des captures (templates/chat_font.json : « largeur:bits » -> caractère).
CHAT_X0 = 16
CHAT_LAST_TOP = 592
CHAT_PITCH = 20
_chat_font = None


def _load_chat_font():
    global _chat_font
    if _chat_font is None:
        import json
        try:
            with open(os.path.join(TPL_DIR, "chat_font.json"), encoding="utf-8") as f:
                raw = json.load(f)
        except OSError:
            raw = {}
        by_w = {}
        for k, c in raw.items():
            w, bits = k.split(":")
            by_w.setdefault(int(w), []).append((np.array([b == "1" for b in bits]), c))
        _chat_font = by_w
    return _chat_font


CHAT_DECOR_HUES = (42, 70)        # herbe et arbres : 68 % des pixels vifs du décor sous le chat (mesuré le 2026-12-17)
UNK = "\x00"                       # glyphe inconnu pendant le décodage (« ? » en sortie)
CHAT_PREFIX = re.compile(r"^[A-Z0-9_?]{2,20}: ")


def _chat_blocks(img, top, ncols=300):
    hsv = cv2.cvtColor(img[top:top + 14, CHAT_X0:CHAT_X0 + 2 * ncols], cv2.COLOR_BGR2HSV).astype(np.float32)
    blk = hsv.reshape(7, 2, ncols, 2, 3).mean((1, 3))
    return blk[..., 0], blk[..., 1], blk[..., 2]


def _chat_grid(img, top, ncols=300, hue=None):
    """Encre du chat : blanc, gris pâle ou jaune ; plus, si hue est donnée, la couleur vive d'un pseudo (±8)."""
    h, s, v = _chat_blocks(img, top, ncols)
    g = ((s < 90) & (v > 150)) | ((h >= 18) & (h <= 42) & (s > 60) & (v > 150))
    if hue is not None:
        dh = np.abs(h - hue)
        g |= (np.minimum(dh, 180 - dh) <= 8) & (s > 60) & (v > 150)
    return g


def _chat_pseudo_hues(img, top, ncols=300, head=110):
    """Teintes vives candidates pour un pseudo coloré (début de ligne), hors teintes du décor."""
    h, s, v = _chat_blocks(img, top, ncols)
    h, s, v = h[:, :head], s[:, :head], v[:, :head]
    m = (s >= 90) & (v > 150) & ~((h >= 18) & (h <= 42)) & ~((h >= CHAT_DECOR_HUES[0]) & (h <= CHAT_DECOR_HUES[1]))
    if m.sum() < 8:
        return []
    hist = np.bincount((h[m] // 6).astype(int), minlength=31)
    out = []
    for b in np.argsort(hist)[::-1][:2]:
        if hist[b] >= 8:
            sel = m & ((h // 6).astype(int) == b)
            out.append(float(np.median(h[sel])))
    return out


def _chat_decode(g, ncols, font):
    col = g.any(0)
    out, unknown, unk_keys, c, last_end = [], 0, [], 0, None
    while c < ncols:
        if not col[c]:
            c += 1
            continue
        s0 = c
        while c < ncols and col[c]:
            c += 1
        if last_end is not None:
            gap = s0 - last_end
            if gap > 12:                 # fin de ligne (le reste est du décor)
                break
            if gap >= 3:
                out.append(" ")
        last_end = c
        bits = g[:, s0:c].reshape(-1)
        best, bd, second = None, 99, 99
        for ref, ch in font.get(c - s0, ()):
            d = int((ref != bits).sum())
            if d < bd:
                best, bd, second = ch, d, bd
            elif d < second:
                second = d
        if best is not None and bd <= 2 and second > bd:
            out.append(best)
        else:
            out.append(UNK)
            unknown += 1
            unk_keys.append(f"{c - s0}:" + "".join("1" if b else "0" for b in bits))
    words = "".join(out).split(" ")
    # Débris du décor juste après le fond sombre de la ligne : mots de fin faits seulement d'inconnus et de points.
    while len(words) > 1 and words[-1] and set(words[-1]) <= set(UNK + ".,'") and UNK in words[-1]:
        unknown -= words.pop().count(UNK)
    return " ".join(words).strip().replace(UNK, "?"), unknown, unk_keys


def chat_line(img, top, ncols=300):
    """Décode une ligne de chat. Renvoie (texte, nb_inconnus, glyphes_inconnus) ; '?' pour un glyphe inconnu.
    Le pseudo est dessiné dans la couleur du joueur : si la lecture de base n'a pas de « PSEUDO: », on essaie
    les teintes vives du début de ligne et on garde la lecture qui donne un pseudo avec le moins d'inconnus."""
    font = _load_chat_font()
    best = _chat_decode(_chat_grid(img, top, ncols), ncols, font)
    if CHAT_PREFIX.match(best[0]):
        return best
    for hue in _chat_pseudo_hues(img, top, ncols):
        cand = _chat_decode(_chat_grid(img, top, ncols, hue), ncols, font)
        if CHAT_PREFIX.match(cand[0]) and cand[1] <= max(1, 0.15 * len(cand[0])) and \
                (not CHAT_PREFIX.match(best[0]) or cand[1] < best[1]):
            best = cand
    return best


def chat_lines(img, max_lines=10):
    """Lignes visibles du chat, de la plus récente (en bas) à la plus ancienne : [(texte, inconnus, clés)]."""
    lines = []
    for k in range(max_lines):
        top = CHAT_LAST_TOP - CHAT_PITCH * k
        txt, unk, keys = chat_line(img, top)
        if not txt:
            break
        lines.append((txt, unk, keys))
    return lines


# ------------------------------------------------------------------ texte à l'écran (police bitmap du jeu)
def _ink(img, dark=False):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0].astype(int), hsv[..., 1].astype(int), hsv[..., 2].astype(int)
    if dark:                                         # texte sombre sur étiquette claire (noms des PNJ)
        return v < 90
    return ((s < 90) & (v > 150)) | ((h >= 18) & (h <= 42) & (s > 60) & (v > 150))


def _runs_mask(a, min_len):
    """Masque des pixels appartenant à une suite horizontale d'au moins min_len pixels vrais."""
    out = np.zeros_like(a)
    for r in range(a.shape[0]):
        row = a[r]
        if row.sum() < min_len:
            continue
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
        for s0, e0 in zip(starts, ends):
            if e0 - s0 >= min_len:
                out[r, s0:e0] = True
    return out


def _strip_lines(ink):
    """Retire les cadres (traits de plus de 30 px de long ou 18 px de haut) : un glyphe fait au plus 12 x 14."""
    lines = _runs_mask(ink, 30) | _runs_mask(ink.T, 18).T
    return ink & ~lines


def _decode_row(ink, top, x0, ncols):
    """Décode une ligne de glyphes 5x7 (pixels doublés) dont le haut est à `top`, à partir de x0."""
    font = _load_chat_font()
    H, W = ink.shape
    ncols = min(ncols, (W - x0) // 2)
    if ncols <= 0 or top + 14 > H:
        return "", 0, 0
    blk = ink[top:top + 14, x0:x0 + 2 * ncols].reshape(7, 2, ncols, 2).mean((1, 3)) > 0.5
    col = blk.any(0)
    out, unknown, known, c, last_end = [], 0, 0, 0, None
    while c < ncols:
        if not col[c]:
            c += 1
            continue
        s0 = c
        while c < ncols and col[c]:
            c += 1
        if last_end is not None:
            gap = s0 - last_end
            if gap > 12:
                out.append("  ")
            elif gap >= 3:
                out.append(" ")
        last_end = c
        bits = blk[:, s0:c].reshape(-1)
        best, bd, second = None, 99, 99
        for ref, ch in font.get(c - s0, ()):
            d = int((ref != bits).sum())
            if d < bd:
                best, bd, second = ch, d, bd
            elif d < second:
                second = d
        if best is not None and bd <= 2 and second > bd:
            out.append(best)
            known += 1
        else:
            out.append("?")
            unknown += 1
    return "".join(out).strip(), unknown, known


def read_text(img, region, dark=False, min_known=2):
    """Lignes de texte (police du jeu) dans region=(x1, y1, x2, y2) : [(y_écran, texte, inconnus)].
    Cherche le haut de chaque ligne et l'alignement de la grille (pixels doublés) qui décode le mieux."""
    x1, y1, x2, y2 = region
    ink = _strip_lines(_ink(img[y1:y2, x1:x2], dark))
    rows = ink.sum(1)
    thr = max(4, int(0.01 * ink.shape[1]))
    lines, y = [], 0
    H = ink.shape[0]
    while y < H - 13:
        if rows[y] < thr:
            y += 1
            continue
        best = None
        for top in (y - 1, y, y + 1):
            if top < 0 or top + 14 > H:
                continue
            for x0 in (0, 1):                      # seule la parité de la grille compte
                txt, unk, known = _decode_row(ink, top, x0, (ink.shape[1] - x0) // 2)
                alnum = sum(c.isalnum() for c in txt)
                other = len(txt.replace(" ", "")) - alnum
                score = alnum - 2 * unk - other
                if best is None or score > best[0]:
                    best = (score, top, txt, unk, alnum, other)
        if best and best[4] >= max(3, min_known) and best[4] >= 0.6 * (best[4] + best[5]):
            lines.append((y1 + best[1], best[2], best[3]))
            y = best[1] + 15
        else:
            y += 2
    return lines


def clean_text(txt):
    """Retire les débris (icônes lues comme « ? », points isolés) en début et fin de ligne, et les groupes
    séparés par un grand blanc qui ne contiennent presque rien."""
    groups = [g.strip() for g in txt.split("  ")]
    groups = [g for g in groups if sum(c.isalnum() for c in g) >= 2]
    out = []
    for g in groups:
        toks = g.split(" ")
        while toks and not any(c.isalnum() for c in toks[0]):
            toks.pop(0)
        while toks and not any(c.isalnum() for c in toks[-1]):
            toks.pop()
        if toks:
            out.append(" ".join(toks))
    return "  ".join(out)


def browser_crash_page(img):
    """Page « Aw, Snap! » de Chromium : écran presque entièrement blanc avec le bouton bleu Reload à droite."""
    small = cv2.resize(img, (128, 72), interpolation=cv2.INTER_AREA)
    white = float((small.min(axis=2) > 235).mean())
    if white < 0.9:
        return False
    btn = img[352:380, 860:935].reshape(-1, 3).mean(0)          # BGR
    return btn[0] > 150 and btn[2] < 90                       # bleu


def talk_prompt(img):
    """Bouton « E · TALK » en bas de l'écran (un PNJ est à portée). Mesuré le 2026-12-17 : lu « ?? TALK » à y~585."""
    return any("TALK" in t for _, t, _ in read_text(img, (560, 572, 720, 612)))
