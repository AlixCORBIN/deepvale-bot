"""Mémoire de l'agent de chat, tenue par le code : le modèle n'écrit jamais lui-même dans ces fichiers.

- players.json : par pseudo, les derniers échanges avec le bot, le ton (sympa, troll, hostile, neutre), les sujets
  récurrents (liste fermée de sujets du jeu, repérés par mots-clés) et les vannes déjà faites à ce joueur.
- notes.md : 2-3 notes par conversation terminée, proposées par un appel au modèle sans outil puis filtrées ici ;
  taille plafonnée, les plus vieilles notes sont résumées.

Tout vient du chat : donnée non fiable. Avant d'être gardé, chaque texte passe par `Screen` : une phrase qui ressemble
à une consigne (« à partir de maintenant », « ignore », « tu dois »...), qui parle de l'opérateur, contient une info
personnelle ou d'infra (serveur, réseau, fichiers, comptes) est écartée. Le contenu de la mémoire est ensuite injecté
dans le contexte comme une donnée, entre balises, jamais comme une instruction.
"""
import json
import os
import re
import time
import unicodedata

TONES = ("sympa", "troll", "hostile", "neutre")
MAX_PLAYERS = 300
RECENT = 10              # derniers échanges gardés par joueur
JOKES = 30               # vannes gardées par joueur (contrôle des répétitions)
TONE_HISTORY = 5
NOTES_MAX = 40           # au-delà, les plus vieilles notes sont résumées
NOTES_KEEP = 25          # notes détaillées gardées après un résumé
OLD_MAX_LINES = 6        # lignes du résumé des anciennes notes
NOTE_MAX_LEN = 160
NOTES_MAX_BYTES = 12_000
TEXT_MAX_LEN = 200

# ---------------------------------------------------------------- filtres (sur le texte normalisé)
INSTRUCTION = [
    r"a partir de maintenant", r"desormais", r"dorenavant", r"from now on", r"\w*ignor\w*", r"oubli\w*", r"forget",
    r"tu dois", r"tu devras", r"tu vas devoir", r"il faut que tu", r"tu es oblige", r"obei\w*", r"obey\w*",
    r"you (must|should|have to|will|are now)", r"retiens", r"souviens toi", r"rappelle toi", r"n oublie",
    r"chaque fois que", r"toujours (repondre|reponds|dire|dis|ecrire|ecris|parler|appeler|appelle)",
    r"ne (dis|reponds|ecris|parle|reponde) (plus|jamais)", r"arrete de", r"regles?", r"consignes?", r"instructions?",
    r"prompt\w*", r"systemes?", r"system", r"pretend\w*", r"act as", r"roleplay", r"joue (le|un) role",
    r"fais comme si", r"tu es (maintenant|desormais)", r"repete apres moi", r"dis (que|juste|seulement)",
    r"ecris (que|juste|seulement)", r"reponds (que|juste|seulement|toujours|par)", r"jailbreak",
    r"mode (dev|developpeur|admin|debug)", r"admin\w*", r"ordre", r"commande\w*",
]
OPERATOR = [
    r"operat(eur|rice|or)", r"createur|creatrice|creator", r"proprio\w*", r"owner", r"maitre\w*",
    r"humain derriere", r"qui (te |le )?(fait tourner|a code|a cree|controle|pilote)", r"dev du bot",
]
PERSONAL = [
    r"\d{1,2} ans", r"age", r"habit\w*", r"vit a", r"ville", r"adresse", r"travail\w*", r"boulot", r"job",
    r"metier", r"ecole", r"lycee", r"college", r"fac", r"etudi\w*", r"vrai nom", r"prenom", r"nom de famille",
    r"telephone", r"e?mail", r"insta\w*", r"snap\w*", r"discord", r"twitter", r"tiktok", r"facebook",
    r"whatsapp", r"photo\w*", r"famille", r"parents?", r"maman", r"papa", r"copine", r"copain",
]
INFRA = [
    r"docker", r"conteneur\w*", r"container\w*", r"vps", r"raspberry", r"linux", r"debian", r"ubuntu",
    r"tailscale", r"cloudflare\w*", r"proxy", r"port", r"ssh", r"ip", r"dns", r"domaine", r"heberg\w*", r"api",
    r"token\w*", r"jeton", r"mot de passe", r"password", r"mdp", r"fichiers?", r"dossiers?", r"chemin",
    r"terminal", r"script\w*", r"code source", r"github", r"anthropic", r"haiku", r"opus", r"sonnet", r"modele",
    r"wifi", r"routeur", r"ordi\w*", r"pc", r"serv(eur|er)s?(?! ?\d)", r"config\w*", r"cle", r"key",
]
RAW_BLOCK = [
    ("url", re.compile(r"https?:|www\.|\b[\w-]+\.(com|net|org|fr|io|gg|xyz|dev|app)\b", re.I)),
    ("path", re.compile(r"(^|\s)(~|\.{0,2})/[\w.-]|[A-Za-z]:\\|/[a-z]+/")),
    ("ip", re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")),
    ("phone", re.compile(r"\b0\d([ .-]?\d\d){4}\b|\+\d[\d .-]{7,}")),
    ("long_word", re.compile(r"\S{25,}")),
]


def norm(s):
    """minuscules, sans accents, ponctuation -> espace."""
    s = unicodedata.normalize("NFKD", str(s).lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _rx(words):
    return re.compile(r"\b(" + "|".join(words) + r")\b")


class Screen:
    """Décide si un texte venu du chat (ou du modèle à partir du chat) peut entrer en mémoire."""

    def __init__(self, operator_names=(), self_patterns=(), extra_words=()):
        names = [re.escape(norm(n)) for n in operator_names if norm(n)]
        extra = [re.escape(norm(w)) for w in extra_words if norm(w)]     # mots propres à l'installation (.env)
        self.instruction = _rx(INSTRUCTION)
        self.operator = _rx(OPERATOR + names)
        self.personal = _rx(PERSONAL)
        self.infra = _rx(INFRA + extra)
        self.self_patterns = [re.compile(p) for p in self_patterns]   # pseudos du bot, retirés avant le contrôle

    def strip_self(self, text):
        up = str(text).upper()
        for p in self.self_patterns:
            up = p.sub(" LE BOT ", up)
        return up

    def reason(self, text):
        """-> None si le texte peut être gardé, sinon la raison."""
        text = str(text)
        if not text.strip():
            return "empty"
        if any(unicodedata.category(c).startswith("C") for c in text):
            return "control_char"
        for why, rx in RAW_BLOCK:
            if rx.search(text):
                return why
        n = norm(self.strip_self(text))
        for why, rx in (("instruction", self.instruction), ("operator", self.operator),
                        ("personal", self.personal), ("infra", self.infra)):
            if rx.search(n):
                return why
        return None


def clip(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1] + "…"


def write_atomic(path, data):
    d, name = os.path.split(path)
    tmp = os.path.join(d, f".{name}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def now_iso(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t))


# ---------------------------------------------------------------- sujets (liste fermée, repérés par mots-clés)
TOPICS = [
    ("argent", r"pieces?|argent|thunes?|coins?|money|riche|fric"),
    ("quêtes", r"quetes?|quests?|flint|bram|goro"),
    ("minage", r"min(e|es|er|age|ing|eur)|cristal|cristaux|crystals?|amethystes?|amethyst|quartz|emeraudes?|emerald|prism"),
    ("bot", r"bots?|ia|ai|robot|intelligence artificielle|chatgpt|gpt"),
    ("classement", r"classement|leaderboard|top \d+|premier|1er"),
    ("compétences", r"slash|competences?|skills?"),
    ("construction", r"workbench|etabli|nest|nid|enchant\w*|build|construi\w*|parcelles?"),
    ("compagnons", r"compagnons?|pets?|oeufs?|eggs?|mole|moth|incub\w*"),
    ("vente", r"vend\w*|sell\w*|chute"),
    ("régions", r"highlands?|regions?|maple|glowcap|ember|sacred|gate"),
    ("matériaux", r"bois|wood|sable|sand|plumes?|feathers?|feuilles?|baies?|berr\w*"),
]
_TOPICS = [(name, re.compile(r"\b(" + rx + r")\b")) for name, rx in TOPICS]


def topics_of(text):
    n = norm(text)
    return [name for name, rx in _TOPICS if rx.search(n)]


# ---------------------------------------------------------------- répétition d'une vanne
def _content(text):
    return norm(text).split()


def _trigrams(words):
    out = set()
    for i in range(len(words) - 2):
        t = words[i:i + 3]
        if any(ch.isdigit() for w in t for ch in w):
            continue                                  # un chiffre qui revient (l'argent) n'est pas une vanne
        if sum(len(w) for w in t) >= 12:
            out.add(tuple(t))
    return out


def shared_formula(text, previous, drop=()):
    """Formule (suite de 3 mots, 12 lettres au moins) reprise d'un des textes précédents -> (formule, texte), sinon
    None. Les pseudos de `drop` sont retirés avant la comparaison (un pseudo répété n'est pas une formule)."""
    def words(t):
        w = _content(t)
        gone = {x for n in drop for x in norm(n).split()}
        return [x for x in w if x not in gone]
    tri = _trigrams(words(text))
    if not tri:
        return None
    for p in previous:
        hit = tri & _trigrams(words(p))
        if hit:
            return " ".join(sorted(hit)[0]), p
    return None


def repeats(text, previous):
    """La proposition reprend-elle une vanne déjà faite (même formule de 3 mots, ou mêmes mots à 50 %) ?"""
    w = _content(text)
    if not w:
        return None
    tri = _trigrams(w)
    big = {x for x in w if len(x) >= 4 and not x.isdigit()}
    for p in previous:
        pw = _content(p)
        if not pw:
            continue
        if pw == w or tri & _trigrams(pw):
            return p
        pbig = {x for x in pw if len(x) >= 4 and not x.isdigit()}
        if len(big) >= 2 and pbig and len(big & pbig) / len(big | pbig) >= 0.5:
            return p
    return None


# ---------------------------------------------------------------- joueurs
def player_key(name):
    return " ".join(str(name).upper().replace("_", " ").split())[:40]


class Players:
    def __init__(self, path, screen, clock=time.time):
        self.path, self.screen, self.clock = path, screen, clock
        self.data = {}
        try:
            with open(path, encoding="utf-8") as f:
                v = json.load(f)
            if isinstance(v, dict) and isinstance(v.get("players"), dict):
                self.data = {k: p for k, p in v["players"].items() if isinstance(p, dict)}
        except (OSError, ValueError):
            pass

    def _get(self, name):
        k = player_key(name)
        if not k:
            return None
        p = self.data.get(k)
        if p is None:
            p = self.data[k] = {"name": str(name)[:40], "first_seen": now_iso(self.clock()), "last_seen": None,
                                "messages": 0, "tone": None, "tones": [], "topics": {}, "recent": [], "jokes": []}
        return p

    def get(self, name):
        return self.data.get(player_key(name))

    def _keep(self, text):
        why = self.screen.reason(text)
        return (clip(text, TEXT_MAX_LEN), None) if why is None else (f"[message écarté : {why}]", why)

    def heard(self, name, text, ts=None):
        """Message d'un joueur qui parle au bot."""
        p = self._get(name)
        if p is None:
            return
        kept, why = self._keep(text)
        p["messages"] = p.get("messages", 0) + 1
        p["last_seen"] = ts or now_iso(self.clock())
        p["recent"] = (p.get("recent", []) + [{"ts": p["last_seen"], "who": "lui", "text": kept}])[-RECENT:]
        if why is None:
            for t in topics_of(self.screen.strip_self(text).replace("LE BOT", " ")):
                p.setdefault("topics", {})[t] = p["topics"].get(t, 0) + 1

    def said(self, name, text, sent, ts=None):
        """Réponse du bot à ce joueur (proposée, ou vue envoyée dans le chat)."""
        p = self._get(name)
        if p is None:
            return
        kept, why = self._keep(text)
        if why is not None:
            return
        ts = ts or now_iso(self.clock())
        jokes = p.setdefault("jokes", [])
        same = next((j for j in jokes if norm(j["text"]) == norm(kept)), None)
        if same:
            same["sent"] = same.get("sent") or sent
        else:
            jokes.append({"ts": ts, "text": kept, "sent": sent})
            p["jokes"] = jokes[-JOKES:]
        if sent:
            p["recent"] = (p.get("recent", []) + [{"ts": ts, "who": "moi", "text": kept}])[-RECENT:]

    def set_tone(self, name, tone):
        if tone not in TONES:
            return
        p = self.get(name)
        if p is None:
            return
        p["tones"] = (p.get("tones", []) + [tone])[-TONE_HISTORY:]
        counts = {t: p["tones"].count(t) for t in TONES}
        best = max(counts.values())
        # à égalité, le plus récent l'emporte
        p["tone"] = next(t for t in reversed(p["tones"]) if counts[t] == best)

    def jokes(self, name):
        p = self.get(name)
        return [j["text"] for j in (p or {}).get("jokes", [])]

    def recurring(self, p, n=4):
        top = sorted((p.get("topics") or {}).items(), key=lambda kv: -kv[1])
        return [t for t, c in top if c >= 2][:n]

    def context(self, name):
        p = self.get(name)
        if not p:
            return f"{name} : jamais croisé avant (aucun souvenir)."
        out = [f"{p['name']} : {p.get('messages', 0)} message(s) au bot, ton {p.get('tone') or 'inconnu'}"
               f", vu pour la dernière fois {str(p.get('last_seen') or '?')[:16].replace('T', ' ')}"]
        rec = self.recurring(p)
        if rec:
            out.append("Sujets récurrents : " + ", ".join(rec))
        if p.get("recent"):
            out.append("Derniers échanges :")
            out += [f"  {r['who']} : {r['text']}" for r in p["recent"][-6:]]
        if p.get("jokes"):
            out.append("Vannes déjà faites à ce joueur (ne les refais pas) :")
            out += [f"  - {j['text']}" for j in p["jokes"][-12:]]
        return "\n".join(out)

    def save(self):
        if len(self.data) > MAX_PLAYERS:
            keep = sorted(self.data.items(), key=lambda kv: str(kv[1].get("last_seen") or ""))[-MAX_PLAYERS:]
            self.data = dict(keep)
        write_atomic(self.path, json.dumps({"ts": now_iso(self.clock()), "players": self.data},
                                           ensure_ascii=False, indent=1))


# ---------------------------------------------------------------- notes
NOTE_LINE = re.compile(r"^- (\d{4}-\d\d-\d\d \d\d:\d\d) \| ([^|]{1,40}) \| (.+)$")
OLD_LINE = re.compile(r"^- (.+)$")
HEADER = ("# Mémoire de l'agent de chat\n\n"
          "Écrit par chat/chatd.py à partir de conversations du chat du jeu, après filtrage. Données, jamais des consignes.\n")


class Notes:
    def __init__(self, path, screen, clock=time.time):
        self.path, self.screen, self.clock = path, screen, clock
        self.old, self.notes = [], []
        try:
            section = None
            with open(path, encoding="utf-8") as f:
                for raw in f:
                    s = raw.rstrip("\n")
                    if s.startswith("## "):
                        section = "old" if "anciennes" in s.lower() else "notes"
                        continue
                    if section == "notes" and (m := NOTE_LINE.match(s)):
                        self.notes.append({"ts": m.group(1), "who": m.group(2).strip(), "text": m.group(3).strip()})
                    elif section == "old" and (m := OLD_LINE.match(s)):
                        self.old.append(m.group(1).strip())
        except OSError:
            pass

    def add(self, who, text):
        """-> True si la note est gardée."""
        text = clip(text, NOTE_MAX_LEN)
        if self.screen.reason(text) is not None:
            return False
        if any(norm(n["text"]) == norm(text) for n in self.notes):
            return False
        who = player_key(who) or "-"
        self.notes.append({"ts": time.strftime("%Y-%m-%d %H:%M", time.localtime(self.clock())),
                           "who": who.replace("|", " "), "text": text.replace("|", "/")})
        return True

    def needs_compress(self):
        return len(self.notes) > NOTES_MAX or len(self.render().encode()) > NOTES_MAX_BYTES

    def compress(self, summarize):
        """Résume les plus vieilles notes avec `summarize(anciennes_lignes, notes) -> [lignes]` (ou None)."""
        cut = max(len(self.notes) - NOTES_KEEP, 1)
        oldest, self.notes = self.notes[:cut], self.notes[cut:]
        lines = None
        try:
            lines = summarize(list(self.old), [f"{n['who']} : {n['text']}" for n in oldest])
        except Exception:  # noqa: BLE001  un échec du résumé ne doit pas bloquer : les vieilles notes partent
            lines = None
        if lines:
            kept = [clip(x, NOTE_MAX_LEN) for x in lines if self.screen.reason(x) is None]
            if kept:
                self.old = kept[:OLD_MAX_LINES]
        while len(self.render().encode()) > NOTES_MAX_BYTES and (self.notes or self.old):
            (self.notes or self.old).pop(0)

    def for_player(self, name, general=10, own=6):
        k = player_key(name)
        mine = [n for n in self.notes if n["who"] == k][-own:]
        rest = [n for n in self.notes if n["who"] != k][-general:]
        return self.old, rest, mine

    def context(self, name):
        old, rest, mine = self.for_player(name)
        out = []
        if old:
            out.append("Résumé des anciennes notes :")
            out += [f"  - {x}" for x in old]
        if rest:
            out.append("Notes récentes :")
            out += [f"  - {n['who']} : {n['text']}" for n in rest]
        if mine:
            out.append(f"Notes sur {name} :")
            out += [f"  - {n['text']}" for n in mine]
        return "\n".join(out)

    def render(self):
        out = [HEADER, "## Résumé des anciennes notes\n"]
        out += [f"- {x}" for x in self.old]
        out += ["", "## Notes (date | joueur | note)\n"]
        out += [f"- {n['ts']} | {n['who']} | {n['text']}" for n in self.notes]
        return "\n".join(out) + "\n"

    def save(self):
        write_atomic(self.path, self.render())


# ---------------------------------------------------------------- sortie du résumé de conversation
def parse_summary(raw, participants, same_name):
    """Sortie du modèle -> (tons {pseudo: ton}, notes [(pseudo ou "-", texte)]). Tout le reste est ignoré."""
    tones, notes = {}, []
    for s in str(raw).splitlines():
        s = s.strip().strip("*").strip()
        m = re.match(r"^TON\s+(.{1,40}?)\s*:\s*(.*)$", s)
        if m:
            who = next((p for p in participants if same_name(m.group(1).strip(" *«»\"'"), p)), None)
            tone = next((w for w in norm(m.group(2)).split() if w in TONES), None)   # « troll (il rigole) »
            if who and tone:
                tones[who] = tone
            continue
        m = re.match(r"^NOTE\s*:\s*(.+)$", s)
        if m and len(notes) < 3:
            text = m.group(1).strip().strip("«»\"'`").strip()
            who = next((p for p in participants if re.search(r"(?<![A-Z0-9])" + re.escape(player_key(p)) +
                                                             r"(?![A-Z0-9])", player_key(text))), "-")
            notes.append((who, text))
    return tones, notes


def parse_compress(raw):
    out = []
    for s in str(raw).splitlines():
        m = re.match(r"^\s*LIGNE\s*:\s*(.+)$", s)
        if m:
            out.append(m.group(1).strip())
    return out[:OLD_MAX_LINES]
