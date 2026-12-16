"""Tests de la détection de nouveauté (sans captures du jeu)."""
import novelty
import vision


def test_norm_remplace_les_nombres():
    assert novelty.norm("HIDDEN CHESTS: 2/11") == novelty.norm("HIDDEN CHESTS: 3/11")
    assert novelty.norm("REWARD: +1,000 COINS") == "REWARD: +# COINS"


def test_item_re():
    m = novelty.ITEM_RE.search("FOUND 3 WOOD")
    assert m and m.group(2) == "WOOD"
    m = novelty.ITEM_RE.search("THE HIDDEN GROVE / +3 SAND")
    assert m and m.group(2) == "SAND"


def test_clean_text():
    assert vision.clean_text("?? ! FOUND 3 WOOD") == "FOUND 3 WOOD"
    assert vision.clean_text("? REWARD: +1,000 COINS  . . .. ..") == "REWARD: +1,000 COINS"
    assert vision.clean_text(". .. '") == ""


def test_evenements_texte(tmp_path, monkeypatch):
    monkeypatch.setattr(novelty, "STATE_PATH", str(tmp_path / "st.json"))
    monkeypatch.setattr(novelty, "NEW_DIR", str(tmp_path / "new"))
    ev = []
    n = novelty.Novelty(lambda k, **d: ev.append(k), lambda m: None, 0)
    img = __import__("numpy").zeros((720, 1280, 3), "uint8")
    n._text_event(img, "FOUND 2 IRON ORE", "toast")
    assert "NEW_ITEM" in ev
    ev.clear()
    n._text_event(img, "SKILL UNLOCKED: DASH", "banner")
    assert ev == ["UNLOCK"]
    ev.clear()
    n.recent.clear()
    n._text_event(img, "SKILL UNLOCKED: DASH", "banner")
    assert ev == []                       # déjà vu : pas de nouvel événement
