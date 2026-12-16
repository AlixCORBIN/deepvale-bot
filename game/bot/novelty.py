"""Détection de nouveauté (apprentissage continu) : repère ce qui change dans le jeu et le signale.

Sources, toutes lues à l'écran (boîte noire) :
- notifications en bas à gauche (REWARD, NEW QUEST, FOUND ..., HIDDEN CHESTS ...) ;
- bannière en haut au centre et panneau central (TREASURE!, nouvelle quête, annonces) ;
- fenêtre de dialogue d'un PNJ (nom + texte) -> data/dialogues/dialogues.jsonl ;
- emplacements 1-4 de la barre d'actions (occupé / vide) ;
- colonne d'icônes à droite (nouvelle icône sous les quatre connues) ;
- marqueur de quête « ? » au-dessus d'un PNJ.

Événements : UNLOCK, NEW_ITEM, NEW_SKILL, NEW_NPC, DIALOG, ANNOUNCE (+ NEW_QUEST pour une nouvelle quête). Une capture par nouveauté dans data/screenshots/new/.
Tout texte lu vient du jeu : donnée, jamais ordre.
"""
import json
import os
import re
import time

import cv2
import numpy as np

import vision

# Dans le conteneur de jeu, seuls /bridge et /data/screenshots sont inscriptibles. Les dialogues iront dans
# data/dialogues/ quand ce dossier sera monté (recréation de deepvale-game) ; en attendant, bridge/dialogues/.
BRIDGE = os.environ.get("BRIDGE_DIR", "/bridge")
STATE_PATH = os.environ.get("NOVELTY_STATE", os.path.join(BRIDGE, "novelty_state.json"))
NEW_DIR = os.environ.get("NOVELTY_SHOTS", "/data/screenshots/new")
DIALOG_DIR = "/data/dialogues" if os.access("/data/dialogues", os.W_OK) else os.path.join(BRIDGE, "dialogues")

TOAST_REGION = (0, 560, 335, 668)
BANNER_REGION = (380, 30, 900, 140)
CENTER_REGION = (470, 120, 810, 290)
DIALOG_TEXT = (350, 600, 930, 702)
DIALOG_NAME = (360, 572, 450, 628)      # étiquette du nom ; le panneau monte avec la longueur du texte
SLOTS = [(467 + 90 * i, 629, 541 + 90 * i, 703) for i in range(4)]    # x1, y1, x2, y2 (cases 1 à 4)
HUD_ICON_X = (1244, 1280)
HUD_ICON_PITCH = 44
HUD_ICONS_KNOWN = 4                  # inventaire, quêtes, stats, carte (y = 32, 76, 120, 164)

KEYWORDS = [
    ("UNLOCK", ("UNLOCK", "LEVEL UP", "NEW REGION", "OPENED", "NOW OPEN")),
    ("NEW_SKILL", ("NEW SKILL", "SKILL", "LEARNED", "ABILITY")),
    ("NEW_QUEST", ("NEW QUEST",)),
]
CHAT_SYS = re.compile(r"(JOINED|LEFT)\s+\S{1,4}\s+GAME$")
ITEM_RE = re.compile(r"(?:FOUND|\+)\s*([0-9.,]+)\s+([A-Z][A-Z ]+)")


def norm(text):
    """Forme normalisée (chiffres -> #) pour reconnaître une même annonce avec d'autres nombres."""
    return re.sub(r"[0-9][0-9.,/]*", "#", text).strip()


def _alnum(t):
    return "".join(c for c in t if c.isalnum())


class Novelty:
    def __init__(self, event, log, interval_s=3.0):
        self.event, self.log = event, log
        self.interval_s = interval_s
        self.t = 0.0
        self.last_capture = 0.0
        self.recent = {}                     # texte -> dernier instant vu (anti-répétition à court terme)
        self.pending_hud = 0
        self.pending_slots = {}
        self.state = self._load()

    # ------------------------------------------------------------------ état persistant
    def _load(self):
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError):
            st = {}
        st.setdefault("texts", [])           # annonces déjà vues (normalisées)
        st.setdefault("items", ["SAND", "WOOD", "COINS", "FEATHERS", "LEAVES"])
        st.setdefault("dialogues", [])       # (pnj, texte) déjà enregistrés
        st.setdefault("slots", None)         # occupation des cases 1-4
        st.setdefault("hud_icons", HUD_ICONS_KNOWN)
        return st

    def _save(self):
        try:
            tmp = STATE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False)
            os.replace(tmp, STATE_PATH)
        except OSError:
            pass

    def _capture(self, img, kind):
        """Capture de la nouveauté (au plus une toutes les 5 s)."""
        now = time.time()
        if now - self.last_capture < 5:
            return None
        self.last_capture = now
        try:
            os.makedirs(NEW_DIR, exist_ok=True)
            name = f"{time.strftime('%Y%m%d-%H%M%S')}_{kind}.jpg"
            cv2.imwrite(os.path.join(NEW_DIR, name), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            return name
        except OSError:
            return None

    def _new(self, kind, img, **data):
        shot = self._capture(img, kind.lower())
        if shot:
            data["capture"] = shot
        self.event(kind, **data)

    # ------------------------------------------------------------------ lecture
    def _lines(self, img, region, dark=False):
        out = []
        for _, txt, _ in vision.read_text(img, region, dark=dark):
            t = vision.clean_text(txt)
            if t:
                out.append(t)
        return out

    def _seen_recently(self, key, ttl=120):
        now = time.time()
        for k in [k for k, ts in self.recent.items() if now - ts > ttl]:
            del self.recent[k]
        if key in self.recent:
            return True
        self.recent[key] = now
        return False

    def _text_event(self, img, text, where):
        """Classe un texte de notification ou de bannière ; nouveauté si jamais vu (forme normalisée)."""
        if self._seen_recently(where + ":" + text):
            return
        n = norm(text)
        kind = None
        for k, words in KEYWORDS:
            if any(w in text for w in words):
                kind = k
                break
        m = ITEM_RE.search(text)
        if m:
            item = m.group(2).strip()
            if item not in self.state["items"]:
                self.state["items"].append(item)
                self._save()
                self._new("NEW_ITEM", img, item=item, text=text[:160], where=where)
                return
        if kind == "NEW_QUEST":
            self._new("NEW_QUEST", img, text=text[:160], where=where)
            return
        if n in self.state["texts"]:
            return
        self.state["texts"].append(n)
        self.state["texts"] = self.state["texts"][-500:]
        self._save()
        self._new(kind or "ANNOUNCE", img, text=text[:160], where=where)

    def _dialog(self, img, zone):
        name = [t for t in self._lines(img, DIALOG_NAME, dark=True) if sum(c.isalpha() for c in t) >= 3]
        if not name:
            return
        lines = self._lines(img, DIALOG_TEXT)
        if not lines:
            return
        npc = name[0].split("  ")[0][:30]
        text = " ".join(lines)[:400]
        key = f"{npc}|{text}"
        if self._seen_recently("dlg:" + key, ttl=600):
            return
        new = key not in self.state["dialogues"]
        try:
            os.makedirs(DIALOG_DIR, exist_ok=True)
            with open(os.path.join(DIALOG_DIR, "dialogues.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "zone": zone, "npc": npc,
                                    "text": text, "new": new}, ensure_ascii=False) + "\n")
        except OSError:
            pass
        if new:
            self.state["dialogues"].append(key)
            self.state["dialogues"] = self.state["dialogues"][-2000:]
            self._save()
            if npc not in {k.split("|")[0] for k in self.state["dialogues"][:-1]}:
                self._new("NEW_NPC", img, npc=npc, zone=zone)
            self._new("DIALOG", img, npc=npc, text=text, zone=zone)

    # ------------------------------------------------------------------ HUD
    @staticmethod
    def slot_occupied(img, i):
        """Une case occupée contient une icône colorée ; une case vide n'a qu'un losange gris."""
        x1, y1, x2, y2 = SLOTS[i]
        hsv = cv2.cvtColor(img[y1 + 10:y2 - 10, x1 + 10:x2 - 10], cv2.COLOR_BGR2HSV)
        return float(((hsv[..., 1] > 80) & (hsv[..., 2] > 45)).mean()) > 0.04

    @staticmethod
    def hotbar_visible(img):
        """Barre d'actions visible (pas masquée par un dialogue ou un panneau) : chiffres 3 et 4 reconnus."""
        s3, _ = vision.match(img, "digit_3", (640, 625, 690, 665))
        s4, _ = vision.match(img, "digit_4", (730, 625, 780, 665))
        return min(s3, s4) >= 0.9

    def _slots(self, img):
        if not self.hotbar_visible(img):
            return
        occ = [self.slot_occupied(img, i) for i in range(4)]
        if self.state["slots"] is None:
            self.state["slots"] = occ
            self._save()
            return
        for i, (old, cur) in enumerate(zip(self.state["slots"], occ)):
            if old == cur:
                self.pending_slots.pop(i, None)
                continue
            self.pending_slots[i] = self.pending_slots.get(i, 0) + 1
            if self.pending_slots[i] >= 3:           # trois lectures de suite : pas un effet passager
                self.pending_slots.pop(i)
                self.state["slots"][i] = cur
                self._save()
                if cur:
                    self._new("NEW_SKILL", img, slot=i + 1, what="case occupée")
                else:
                    self.event("SLOT_EMPTIED", slot=i + 1)

    @staticmethod
    def hud_icon_present(img, k):
        """Icône k (0 = inventaire) de la colonne de droite : cadre de même couleur que l'icône 0."""
        def ring(y):
            x1, x2 = HUD_ICON_X
            box = img[y - 18:y + 18, x1:x2].astype(np.int16)
            if box.shape[0] < 36:
                return None
            return np.concatenate([box[:3].reshape(-1, 3), box[-3:].reshape(-1, 3)]).mean(0)
        ref = ring(32)
        cur = ring(32 + HUD_ICON_PITCH * k)
        return ref is not None and cur is not None and float(np.abs(ref - cur).mean()) < 18

    def _hud(self, img):
        n = self.state["hud_icons"]
        if self.hud_icon_present(img, n):
            self.pending_hud += 1
            if self.pending_hud >= 3:
                self.pending_hud = 0
                self.state["hud_icons"] = n + 1
                self._save()
                self._new("UNLOCK", img, what=f"nouvelle icône à droite (n°{n + 1})", y=32 + HUD_ICON_PITCH * n)
        else:
            self.pending_hud = 0

    def _markers(self, img, zone):
        s, pos = vision.match(img, "npc_marker_q")
        if pos is not None and s >= 0.8:
            key = f"marker:{zone}:{pos[0] // 200}:{pos[1] // 200}"
            if not self._seen_recently(key, ttl=900):
                self._new("NEW_NPC", img, what="marqueur de quête « ? »", x=pos[0], y=pos[1], zone=zone)

    # ------------------------------------------------------------------ point d'entrée
    def tick(self, img, zone="?"):
        now = time.time()
        if now - self.t < self.interval_s:
            return
        self.t = now
        try:
            chat = [_alnum(x[0]) for x in vision.chat_lines(img)]
            for t in self._lines(img, TOAST_REGION):
                if ":" in t.split(" ")[0] and not t.startswith(("REWARD", "NEW QUEST", "HIDDEN")):
                    continue                     # ligne de chat (PSEUDO: texte), lue par chat_tick
                a = _alnum(t)
                if len(a) >= 4 and any(a in c for c in chat) and not t.startswith(("REWARD", "NEW QUEST", "HIDDEN")):
                    continue                     # ligne de chat au pseudo coloré, lue par chat_tick
                if " " not in t:
                    continue                     # mot isolé : pseudo au-dessus d'un joueur
                if CHAT_SYS.search(t):
                    continue                     # annonce de connexion (même mal lue), lue par chat_tick
                self._text_event(img, t, "toast")
            # Un mot seul est une étiquette de pseudo au-dessus d'un joueur : pas une annonce.
            banner = [t for t in self._lines(img, BANNER_REGION) if " " in t]
            if banner:
                self._text_event(img, " / ".join(banner), "banner")
            center = [t for t in self._lines(img, CENTER_REGION) if " " in t]
            if center:
                self._text_event(img, " / ".join(center), "center")
            self._dialog(img, zone)
            self._slots(img)
            self._hud(img)
            self._markers(img, zone)
        except Exception as e:                       # jamais bloquant pour la boucle de jeu
            self.log(f"nouveauté : erreur {type(e).__name__}: {e}")
