"""Lecture du chat : pseudos de couleur vive (bug du 2026-12-17 : pseudo cyan saturé jamais lu).

Lignes synthétiques dessinées avec la police du jeu (templates/chat_font.json, pixels doublés, 1 px de police entre
lettres, 5 pour une espace) sur de vrais décors (captures locales, $DEEPVALE_FIXTURES). Sans police ni capture :
tests ignorés.
"""
import json
import os

import cv2
import numpy as np
import pytest

import chatparse
import vision

FIX = os.environ.get("DEEPVALE_FIXTURES", "/data/screenshots/fixtures")
FONT = os.path.join(os.path.dirname(__file__), "templates", "chat_font.json")
BACKGROUNDS = ["chat_bg_village.jpg", "t4.jpg"]      # village de nuit ; champ d'améthyste (violet saturé)


def hsv_bgr(h, s, v):
    return tuple(int(x) for x in cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)[0, 0])


CYAN = hsv_bgr(91, 122, 227)          # mesuré sur le personnage du compte de test d'Alix
WHITE = (235, 235, 235)


def glyphs():
    with open(FONT) as f:
        d = json.load(f)
    out = {}
    for k, ch in d.items():
        w, bits = k.split(":")
        out.setdefault(ch, (int(w), np.array([b == "1" for b in bits]).reshape(7, int(w))))
    return out


def draw(img, top, parts):
    """parts : [(texte, couleur BGR)]. Renvoie l'image modifiée. Comme dans le jeu, chaque ligne a un fond sombre
    semi-transparent (vu sur les découpes réelles de glyphs_chat)."""
    g = glyphs()
    n = sum((4 if ch == " " else g[ch][0] + 1) for text, _ in parts for ch in text)
    x0, x1 = vision.CHAT_X0 - 4, vision.CHAT_X0 + 2 * n + 6
    img[top - 4:top + 16, x0:x1] = (img[top - 4:top + 16, x0:x1] * 0.45).astype(np.uint8)
    col = 0
    for text, color in parts:
        for ch in text:
            if ch == " ":
                col += 4                      # + 1 de l'espacement normal = 5
                continue
            w, m = g[ch]
            for r in range(7):
                for c in range(w):
                    if m[r, c]:
                        y, x = top + 2 * r, vision.CHAT_X0 + 2 * (col + c)
                        img[y:y + 2, x:x + 2] = color
            col += w + 1
    return img


def background(name):
    p = os.path.join(FIX, name)
    img = cv2.imread(p) if os.path.exists(p) else None
    if img is None or not os.path.exists(FONT):
        pytest.skip("pas de police ou de capture de décor")
    return img


@pytest.mark.parametrize("bg", BACKGROUNDS)
@pytest.mark.parametrize("hsv", [(91, 122, 227), (91, 255, 255), (150, 200, 230), (0, 200, 230), (115, 180, 240)])
def test_pseudo_couleur_vive(bg, hsv):
    img = draw(background(bg), vision.CHAT_LAST_TOP, [("CYANPLAYER:", hsv_bgr(*hsv)), (" SALUT CLAUDE", WHITE)])
    txt, unk, _ = vision.chat_line(img, vision.CHAT_LAST_TOP)
    assert txt == "CYANPLAYER: SALUT CLAUDE", (txt, unk)


@pytest.mark.parametrize("bg", BACKGROUNDS)
def test_ligne_cyan_ne_bloque_pas_les_anciennes(bg):
    img = background(bg)
    draw(img, vision.CHAT_LAST_TOP, [("CYANPLAYER:", CYAN), (" TU FAIS QUOI", WHITE)])
    draw(img, vision.CHAT_LAST_TOP - vision.CHAT_PITCH, [("OTHERPLAYER JOINED THE GAME", WHITE)])
    lines = chatparse.classify(vision.chat_lines(img))
    assert [(x["from"], x["text"]) for x in lines if x["kind"] != "skip"][:2] == \
        [("CYANPLAYER", "TU FAIS QUOI"), ("", "OTHERPLAYER JOINED THE GAME")]


def test_pseudo_illisible_emis_avec_pseudo_inconnu():
    # Pseudo vert (teintes du décor exclues) : la ligne n'a pas de « PSEUDO: », elle n'est plus perdue.
    lines = chatparse.classify([("SALUT CLAUDE", 0, []), ("PLAYERTHREE: OK", 0, [])])
    assert lines[0]["kind"] == "unmatched" and lines[0]["from"] == "?" and lines[0]["text"] == "SALUT CLAUDE"
    assert lines[1]["kind"] == "msg" and lines[1]["from"] == "PLAYERTHREE"


def test_ligne_illisible_sautee_sans_bloquer():
    lines = chatparse.classify([("?#?.?", 4, []), ("PLAYERTHREE: OK", 0, [])])
    assert lines[0]["kind"] == "skip" and lines[1]["kind"] == "msg"


def test_debris_court_ignore():
    assert chatparse.classify([("A.", 0, [])])[0]["kind"] == "skip"


def test_nouveaute_ignore_ligne_de_chat_coloree():
    import novelty
    img = background("chat_bg_village.jpg")
    draw(img, vision.CHAT_LAST_TOP, [("CYANPLAYER:", CYAN), (" TU FAIS QUOI CE SOIR", WHITE)])
    evs = []
    n = novelty.Novelty(lambda k, **d: evs.append(k), lambda m: None, 0)
    n._new = lambda kind, *a, **k: evs.append(kind)
    n._dialog = n._slots = n._hud = lambda *a, **k: None
    n._markers = lambda *a, **k: None
    n.tick(img)
    assert "ANNOUNCE" not in evs
