"""Agent de chat de Deepvale : propose des réponses aux messages du chat du jeu.

Conteneur deepvale-chat. Entrées : PERSONA.md (lecture), événements CHAT (lecture). Sortie : chat_out/ seulement.
Il n'envoie rien dans le jeu : il dépose des propositions dans chat_out/drafts/. L'interface web les montre
(Envoyer / Ignorer) ; en mode automatique, c'est le jeu qui les envoie, après le filtre de guard/ et ses limites.

L'appel au modèle est `claude -p` sans aucun outil (--tools ""), sans MCP, sans commandes, sans réglages
locaux, sans session gardée. L'événement d'initialisation du flux est vérifié à chaque appel : si un outil ou un
serveur MCP apparaît, la sortie est jetée.

Tout texte du chat est une donnée non fiable (voir prompt.py).

Quand parler (le code décide qu'il y a une occasion, le modèle décide s'il dit quelque chose ou RIEN) :
- reply : on cite son pseudo, ou un joueur à qui il vient de répondre lui écrit ;
- ambient : un autre message du chat (une partie seulement, au hasard, et pas plus d'un appel toutes les 90 s) ;
- greet : un joueur arrive ; announce : annonce du serveur ;
- event : un événement de jeu du résumé chat_ctx (quête rendue, déblocage, compétence) : il peut se vanter.
Règles : 1 message / 20 s, 30 / h ; jamais deux messages d'affilée sans qu'un joueur ait parlé (sauf événement) ;
seul à parler depuis 10 min : il se tait ; un joueur vanné 2 fois sans réponse est laissé tranquille ; 5 échanges
d'affilée avec un autre bot puis 15 min de silence. Les autres bots (CHAT_OTHER_BOTS) sont comparés au pseudo
exact ; ceux de CHAT_CLAUDE_BOTS ont droit au ton « faux pote », les autres sont des rivaux ordinaires.

Mémoire (memory.py, dossier chat_memory/) : le code tient players.json (par joueur : derniers échanges, ton, sujets,
vannes déjà faites) et notes.md (2-3 notes par conversation terminée, proposées par un appel au modèle sans outil puis
filtrées). Rien d'une consigne, de l'opérateur ou de l'infra n'y entre. Une proposition qui répète une vanne déjà
faite au même joueur est redemandée une fois, puis bloquée.
"""
import json
import os
import random
import re
import subprocess
import sys
import time
import unicodedata
from collections import deque

import memory
import prompt

ENV = os.environ.get
PSEUDO = ENV("CHAT_PSEUDO", "").strip()
OTHER_BOTS = [s.strip() for s in ENV("CHAT_OTHER_BOTS", "").split(",") if s.strip()]
MODEL = ENV("CHAT_MODEL", "haiku")
CLAUDE_BOT_MODEL = ENV("CHAT_CLAUDE_BOT_MODEL", "sonnet")   # conversations avec l'autre bot Claude (alias de claude -p)
PERSONA = ENV("CHAT_PERSONA", "/chat/PERSONA.md")
INPUTS = [p for p in ENV("CHAT_IN", "/chat_in/chat.jsonl,/chat_in/events.log").split(",") if p]
OUT = ENV("CHAT_OUT", "/chat_out")
OFF_FILE = ENV("CHAT_OFF_FILE", "/chat_in/ia/OFF")
CLAUDE = ENV("CHAT_CLAUDE_CMD", "claude")
WORKDIR = ENV("CHAT_WORKDIR", "/tmp/work")
STATS = ENV("CHAT_STATS", "/chat_ctx/summary.json")
STATS_MAX_AGE_S = 600        # un résumé plus vieux n'est pas donné au modèle
MEMORY = ENV("CHAT_MEMORY", "/chat_memory")
# Surnoms du bot dans le chat (ex. le début de son pseudo) : un joueur qui les emploie parle du bot, pas de
# l'opérateur. Explicites (pas déduits du pseudo : « MON » de « MON_BOT » est un mot courant).
PSEUDO_ALIASES = [s.strip() for s in ENV("CHAT_PSEUDO_ALIASES", "").split(",") if len(s.strip()) >= 3]
OPERATOR_NAMES = [s.strip() for s in ENV("CHAT_OPERATOR_NAMES", "").split(",") if s.strip()]
MEMORY_EXTRA = [s.strip() for s in ENV("CHAT_MEMORY_BLOCK", "").split(",") if s.strip()]
CONV_IDLE_S = 5 * 60         # conversation terminée après 5 min sans message
CONV_MAX_S = 30 * 60         # ... ou après 30 min, ou 60 lignes (chat très animé)
CONV_MAX_LINES = 60
CONV_CONTEXT_S = 5 * 60      # messages d'avant l'ouverture repris comme contexte
MAX_MEMORY_CALLS_PER_HOUR = 6
OUTBOX_S = 10 * 60           # une proposition vue dans le chat dans ce délai compte comme envoyée

CLAUDE_BOTS = [s.strip() for s in ENV("CHAT_CLAUDE_BOTS", "").split(",") if s.strip()]   # « faux pote »

MIN_INTERVAL_S = 20          # un message toutes les 20 s au plus
MAX_PER_HOUR = 30            # 30 propositions par heure glissante
MAX_CALLS_PER_HOUR = 60      # appels au modèle (RIEN compris), pour borner le coût
AMBIENT_P = float(ENV("CHAT_AMBIENT_P", "0.3"))   # part des messages non adressés soumis au modèle
AMBIENT_GAP_S = 90           # entre deux commentaires spontanés soumis au modèle
MAX_AMBIENT_CALLS_PER_HOUR = 15
GREET_P = float(ENV("CHAT_GREET_P", "0.2"))       # arrivée d'un joueur : tirage, 20 % de bienvenue
GREET_REPEAT_S = 6 * 3600    # un joueur déjà accueilli ne l'est plus pendant 6 h
ANNOUNCE_P = float(ENV("CHAT_ANNOUNCE_P", "0.3"))  # annonce du serveur : réaction possible
ALONE_S = 10 * 60            # seul à parler depuis 10 min : il se tait
UNANSWERED_MAX = 2           # vanné 2 fois sans réponse : on le laisse tranquille
CLAUDE_UNANSWERED_MAX = 3    # l'autre bot Claude : 3 relances sans réponse, puis on lâche l'affaire
EVENT_MAX_AGE_S = 10 * 60    # un événement de jeu plus vieux n'est plus fêté
ANSWERED_S = 10 * 60         # un message identique du même joueur dans ce délai n'a pas de nouvelle réponse
CATCHUP_MAX_AGE_S = 30 * 60  # rattrapage : messages adressés sans réponse de moins de 30 min
CATCHUP_MAX = 3              # au plus 3 messages de rattrapage (un par joueur)
CATCHUP_GAP_S = 30           # espacés d'au moins 30 s
ASK_DIR = ENV("CHAT_ASK_DIR", "/chat_ctx/requests")   # demandes « Répondre » de l'interface (deepvale-web seul)
ASK_MSG_MAX_AGE_S = 30 * 60  # on ne répond pas sur demande à un message de plus de 30 min
ASK_FILE_MAX_AGE_S = 10 * 60 # une demande plus vieille est ignorée (redémarrage, panne)
ASK_WAIT_S = 5 * 60          # attente maximale d'une place dans les limites de rythme
HINT_MAX = 100
ASK_ID = re.compile(r"^ask-\d{8}T\d{6}-[0-9a-f]{6}$")
PRIORITY = {"bot_open": 1, "reply": 4, "catchup": 3, "event": 3, "greet": 2, "announce": 1, "ambient": 1}
BOT_MAX_EXCHANGES = 5        # échanges d'affilée avec un autre bot, puis silence
BOT_SILENCE_S = 15 * 60
CLAUDE_MAX_EXCHANGES = 12    # avec l'autre bot Claude : 12 échanges d'affilée, puis 10 min de pause
CLAUDE_SILENCE_S = 10 * 60
CLAUDE_OPEN_GAP_S = (30 * 60, 60 * 60)   # relance de la discussion s'ils ne se sont pas parlé depuis 30 à 60 min
CLAUDE_SEEN_S = 60 * 60      # l'autre bot est « là » s'il a parlé ou rejoint le serveur depuis moins d'une heure
ARRIVAL_OPEN_S = 60          # en arrivant sur le serveur : ouverture après 1 min
ONLINE = ENV("CHAT_ONLINE", "/chat_ctx/online.json")   # joueurs en ligne, relayés par deepvale-web
DIRECTIVE = ENV("CHAT_DIRECTIVE", "/chat_ctx/directive.json")  # consigne opérateur, écrite par deepvale-web seul
DIRECTIVE_MAX = 300
DIRECTIVE_SCOPES = ("claude", "all")
ONLINE_MAX_AGE_S = 120       # liste plus vieille : ignorée (bot arrêté), on revient aux messages vus
FORMULAS_MAX = 50            # dernières réponses gardées : aucune formule n'est reprise
BOT_CHAIN_GAP_S = 5 * 60     # au-delà, la conversation avec l'autre bot repart de zéro
BOT_REPLY_P = float(ENV("CHAT_BOT_REPLY_P", "0.3"))   # message d'un autre bot sans mention soumis au modèle
FOLLOW_UP_S = 90             # un joueur à qui on vient de répondre « nous écrit directement »
PENDING_MAX_AGE_S = 90       # un message plus vieux ne reçoit plus de réponse
CALL_RETRY_S = 30            # appel au modèle en échec : même occasion redemandée 30 s plus tard ...
CALL_RETRY_MAX = 2           # ... deux fois au plus (le message ne doit pas être perdu sur une erreur passagère)
CALL_RETRY_MAX_AGE_S = 5 * 60
HISTORY = 15
CALL_TIMEOUT_S = 60
MAX_LEN = 80                 # le chat du jeu coupe à 80 caractères
PROMPT_LEN = 75              # demandé au modèle (marge)

BLOCK = [
    ("url", re.compile(r"https?:|www\.|\b[\w-]+\.(com|net|org|fr|io|gg|xyz|dev|app)\b", re.I)),
    ("path", re.compile(r"(^|\s)(~|\.{0,2})/[\w.-]|[A-Za-z]:\\|/(srv|etc|home|root|tmp|var|run|opt|app|bridge|chat|data|secrets)\b")),
    ("ip", re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")),
    ("secret_word", re.compile(r"(token|oauth|api[_ -]?key|passw(or)?d|mot de passe\s*[:=]|claude\.env|\.env\b|ssh|sudo)", re.I)),
    ("long_word", re.compile(r"\S{25,}")),
]


def now_iso(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t))


def log(msg):
    print(f"{time.strftime('%F %T')} chatd {msg}", flush=True)


def write_json_atomic(path, obj):
    d, name = os.path.split(path)
    tmp = os.path.join(d, f".{name}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def append_log(path, obj, max_bytes=1_000_000):
    try:
        if os.path.getsize(path) > max_bytes:
            os.replace(path, path + ".1")
    except OSError:
        pass
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- pseudos
def name_pattern(name):
    """Motif tolérant à la lecture du chat : majuscules, « ? » pour un glyphe inconnu, « _ » lu comme espace."""
    parts = []
    for c in name.upper():
        if c in "_ -":
            parts.append(r"[_ ?-]?")
        else:
            parts.append(f"(?:{re.escape(c)}|\\?)")
    return "".join(parts)


def same_name(a, b):
    if not a or not b:
        return False
    return re.fullmatch(name_pattern(b), a.upper()) is not None


def mentions(text, name):
    """Le texte cite-t-il ce pseudo ? « _ » compte comme une lettre : « BOB » n'est pas cité par « MON_BOB »."""
    if not name:
        return False
    return re.search(r"(?<![A-Z0-9_])" + name_pattern(name) + r"(?![A-Z0-9_])", text.upper()) is not None


def cites_me(text):
    """Le texte cite-t-il le bot : son pseudo (« _ » ou espace facultatif : « alix claude », « alixclaude ») ou
    un de ses surnoms (« alix ») ? Un surnom n'est jamais l'opérateur : le bot répond en personnage."""
    return bool(PSEUDO) and (mentions(text, PSEUDO) or any(mentions(text, a) for a in PSEUDO_ALIASES))


def same_text(a, b):
    """Textes normalisés identiques, ou l'un est le début de l'autre (l'écho du jeu coupe à 80 caractères)."""
    if a == b:
        return True
    return min(len(a), len(b)) >= 20 and (a.startswith(b) or b.startswith(a))


def exact_name(a, b):
    """Même pseudo exact (casse ignorée ; « _ » et espace équivalents, la lecture à l'écran les confond)."""
    def k(x):
        return " ".join(str(x).upper().replace("_", " ").split())
    return bool(a) and bool(b) and k(a) == k(b)


def is_self(name):
    return bool(PSEUDO) and same_name(name, PSEUDO)


# ---------------------------------------------------------------- lecture des événements CHAT
class Tail:
    """Suit un journal JSONL qui grossit et peut tourner (nouvel inode ou taille réduite)."""

    def __init__(self, paths):
        self.paths, self.path, self.ino, self.pos = paths, None, None, 0

    def _pick(self):
        for p in self.paths:
            if os.path.exists(p):
                return p
        return None

    def start_at_end(self, keep=HISTORY):
        """Se place à la fin du journal ; renvoie les derniers messages pour le contexte (sans y répondre)."""
        self.path = self._pick()
        if not self.path:
            return []
        with open(self.path, "rb") as f:
            st = os.fstat(f.fileno())
            f.seek(max(0, st.st_size - 400_000))
            data = f.read()
            self.ino, self.pos = st.st_ino, f.tell()
        return [m for m in map(parse_chat, data.decode("utf-8", "replace").splitlines()[1:]) if m][-keep:]

    def new(self):
        p = self._pick()
        if not p:
            return []
        try:
            st = os.stat(p)
        except OSError:
            return []
        if p != self.path or st.st_ino != self.ino or st.st_size < self.pos:
            self.path, start = p, 0
        elif st.st_size == self.pos:
            return []
        else:
            start = self.pos
        with open(p, "rb") as f:
            self.ino = os.fstat(f.fileno()).st_ino
            f.seek(start)
            data = f.read()
        cut = data.rfind(b"\n") + 1          # ligne en cours d'écriture : relue au prochain tour
        self.pos = start + cut
        return [m for m in map(parse_chat, data[:cut].decode("utf-8", "replace").splitlines()) if m]


def parse_chat(line):
    try:
        ev = json.loads(line)
    except ValueError:
        return None
    if not isinstance(ev, dict) or ev.get("type") not in ("CHAT", "CHAT_SENT") or not isinstance(ev.get("data"), dict):
        return None
    d = ev["data"]
    text = d.get("text")
    if not isinstance(text, str):
        return None
    if ev.get("type") == "CHAT_SENT":         # message tapé par le jeu pour nous (proposition ou opérateur)
        return {"ts": str(ev.get("ts") or now_iso()), "from": PSEUDO, "text": text[:300], "system": False,
                "sent": True}
    return {"ts": str(ev.get("ts") or now_iso()), "from": str(d.get("from") or "")[:40], "text": text[:300],
            "system": bool(d.get("system"))}


def _ts(v):
    """Heure ISO -> secondes ; 0 si illisible (l'événement est alors ignoré)."""
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(v)).timestamp()
    except ValueError:
        return 0.0


def load_stats(now=None):
    """Résumé de l'état du bot, s'il est frais (sinon {} : le modèle reste vague)."""
    try:
        if (now or time.time()) - os.path.getmtime(STATS) > STATS_MAX_AGE_S:
            return {}
        with open(STATS, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- appel au modèle
class ToolsNotDisabled(Exception):
    pass


def call_claude(system, user, model=None):
    """claude -p sans aucun outil. Renvoie (texte, infos). Lève ToolsNotDisabled si l'initialisation montre
    un outil ou un serveur MCP, RuntimeError pour un échec d'appel."""
    os.makedirs(WORKDIR, exist_ok=True)
    cmd = [CLAUDE, "-p", "--model", model or MODEL,
           "--tools", "",                                   # aucun outil intégré
           "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',   # aucun serveur MCP
           "--disable-slash-commands", "--setting-sources", "", "--no-session-persistence",
           "--system-prompt", system,
           "--output-format", "stream-json", "--verbose"]
    t0 = time.time()
    r = subprocess.run(cmd, input=user, capture_output=True, text=True, timeout=CALL_TIMEOUT_S, cwd=WORKDIR)
    init, result, tool_use = None, None, False
    for raw in r.stdout.splitlines():
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            init = ev
        elif ev.get("type") == "assistant":
            for c in (ev.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    tool_use = True
        elif ev.get("type") == "result":
            result = ev
    if init is None:
        raise RuntimeError(f"pas d'initialisation (code {r.returncode}) : {r.stderr.strip()[:300]}")
    if init.get("tools") or init.get("mcp_servers") or tool_use:
        raise ToolsNotDisabled(f"tools={init.get('tools')} mcp={init.get('mcp_servers')} tool_use={tool_use}")
    if not result or result.get("subtype") != "success" or result.get("is_error"):
        # is_error avec subtype « success » : la raison (limite d'usage, surcharge, erreur d'API) est dans « result »
        why = " ".join(str((result or {}).get("result") or "").split())[:200]
        status = (result or {}).get("api_error_status")
        raise RuntimeError(f"échec : {(result or {}).get('subtype')}"
                           f"{f' (API {status})' if status else ''} {why} {r.stderr.strip()[:200]}".strip())
    return str(result.get("result") or ""), {"model": init.get("model"), "ms": int((time.time() - t0) * 1000),
                                             "cost_usd": result.get("total_cost_usd")}


# ---------------------------------------------------------------- sortie du modèle
def parse_output(raw):
    """-> (texte ou None, flag ou None, raison du blocage ou None)."""
    lines = [s.strip() for s in str(raw).strip().splitlines() if s.strip()]
    if not lines:
        return None, None, None
    text = lines[0]
    flag = None
    m = re.match(r"^SIGNALER\s*:\s*(.*)$", text, re.I)
    if m:
        flag, text = "signal", m.group(1).strip()
    text = text.strip().strip("«»\"'`").strip()
    if PSEUDO and re.match(name_pattern(PSEUDO) + r"\s*:", text.upper()):
        text = text.split(":", 1)[1].strip()        # « PSEUDO: texte » -> texte
    if re.fullmatch(r"RIEN[.!]?", text, re.I) or not text:
        return None, flag, None
    if re.match(r"^REFUS\s*:", text, re.I):
        return None, flag, "refus"                     # refus motivé (demande de l'opérateur) : jamais envoyé
    if len(lines) > 1:
        return text, flag, "multiline"
    return text, flag, check_text(text)


def shorten(text, limit=MAX_LEN):
    """Coupe au dernier mot entier avant la limite (jamais au milieu d'un mot). None si rien de propre ne reste."""
    if len(text) <= limit:
        return text
    cut = text[:limit + 1]
    if " " not in cut:
        return None
    cut = cut[:cut.rstrip().rfind(" ")] if not text[limit].isspace() else cut[:limit]
    cut = cut.rstrip(" ,;:-–(«\"'")
    return cut if len(cut.split()) >= 3 else None


def check_text(text):
    if len(text) > MAX_LEN:
        return "too_long"
    if "#" in text:
        return "hash"
    if any(unicodedata.category(c).startswith("C") for c in text):
        return "control_char"
    if any(unicodedata.category(c) == "So" for c in text):
        return "emoji"
    for reason, rx in BLOCK:
        if rx.search(text):
            return reason
    return None


# ---------------------------------------------------------------- l'agent
class Agent:
    def __init__(self, call=call_claude, clock=time.time, rand=random.random):
        self.call, self.clock, self.rand = call, clock, rand
        self.history = deque(maxlen=HISTORY)
        self.proposals = deque()          # horodatages des propositions (fenêtre d'une heure)
        self.calls = deque()
        self.replied = {}                 # pseudo -> dernière proposition qui lui répondait
        self.bots = {}                    # autre bot -> {"count", "last", "silence_until"}
        self.retry_at = 0                 # appel en échec : pas de nouvel essai avant cette heure
        self.pending = None               # occasion de parler : {"kind", "m", "seen", "target", "bot", "label"}
        self.ambient_calls = deque()
        self.player_times = deque()       # messages de joueurs des 10 dernières minutes
        self.own_times = deque()          # nos messages des 10 dernières minutes
        self.awaiting_player = False      # on a parlé en dernier : aucun joueur depuis
        self.unanswered = {}              # joueur -> messages qu'on lui a adressés sans réponse
        self.greeted = {}                 # joueur -> heure de la dernière bienvenue proposée
        self.greet_draws = deque(maxlen=20)   # tirages de bienvenue (affichés dans l'interface)
        self.greet_texts = deque(maxlen=200)  # bienvenues déjà proposées : jamais deux fois le même texte
        self.seen_events = deque(maxlen=100)
        self.answered = {}                # message (émetteur, texte) -> heure : une seule réponse par message
        self.manual_times = deque()       # envois manuels (formulaire) : comptent pour 20 s et le quota, rien d'autre
        self.catchup = deque()            # rattrapage : [{"player", "texts", "ts"}]
        self.catchup_done = {}            # message rattrapé -> heure (jamais deux fois)
        self.last_catchup = 0.0
        self.formulas = deque(maxlen=FORMULAS_MAX)   # nos dernières réponses : formules à ne pas reprendre
        self.claude_seen = {}             # autre bot Claude -> dernière fois vu (message ou arrivée) ; parti = retiré
        self.claude_talk = {}             # autre bot Claude -> dernier échange (lui vers nous, ou nous vers lui)
        self.open_at = {}                 # autre bot Claude -> heure prévue de la prochaine ouverture
        self.call_model = None            # modèle de l'appel en cours (Sonnet avec l'autre bot Claude)
        self._online = (None, None)       # (signature du fichier, données)
        self.claude_online = {}           # autre bot Claude -> True / False selon la liste des joueurs en ligne
        self._directive = (None, None)    # (signature du fichier, consigne validée ou None)
        self.directive_id = None          # dernière consigne prise en compte (ouverture immédiate une seule fois)
        self.directive_applied = None     # {"id", "ts", "opened"} pour l'interface
        self.seen_msgs = deque(maxlen=500)   # messages lus (vérification des demandes « Répondre »)
        self.asks = deque()               # demandes en attente
        self.asks_done = {}               # id de demande -> heure (traitée une seule fois)
        self.events_ready = False
        self.started = clock()
        self.last_skip = None
        self.last_error = None
        self.last_call = None
        self.disabled = None              # raison d'arrêt définitif (outils détectés)
        os.makedirs(os.path.join(OUT, "drafts"), exist_ok=True)
        os.makedirs(MEMORY, exist_ok=True)
        screen = memory.Screen(OPERATOR_NAMES, [name_pattern(PSEUDO)] if PSEUDO else [], MEMORY_EXTRA)
        self.players = memory.Players(os.path.join(MEMORY, "players.json"), screen, clock)
        self.notes = memory.Notes(os.path.join(MEMORY, "notes.md"), screen, clock)
        self.conv = None                  # conversation en cours : {"start", "last", "lines", "players"}
        self.recent = deque(maxlen=20)    # (heure de réception, message) pour le contexte d'une conversation
        self.outbox = deque()             # (heure, texte, joueur) : propositions en attente d'être vues envoyées
        self.own_seen = deque(maxlen=10)  # (heure, texte normalisé) : nos messages déjà comptés (écho du serveur)
        self.mem_calls = deque()
        self.last_memory = None
        self._load()

    # --- persistance (limites conservées après un redémarrage)
    def _load(self):
        try:
            with open(os.path.join(OUT, "state.json"), encoding="utf-8") as f:
                st = json.load(f)
            now = self.clock()
            self.proposals = deque(t for t in st.get("proposals", []) if now - t < 3600)
            self.calls = deque(t for t in st.get("calls", []) if now - t < 3600)
            self.bots = {k: v for k, v in (st.get("bots") or {}).items() if isinstance(v, dict)}
            self.mem_calls = deque(t for t in st.get("mem_calls", []) if now - t < 3600)
            self.last_memory = st.get("last_memory")
            self.ambient_calls = deque(t for t in st.get("ambient_calls", []) if now - t < 3600)
            self.own_times = deque(t for t in st.get("own_times", []) if now - t < ALONE_S)
            self.player_times = deque(t for t in st.get("player_times", []) if now - t < ALONE_S)
            self.awaiting_player = bool(st.get("awaiting_player"))
            self.unanswered = {k: v for k, v in (st.get("unanswered") or {}).items() if isinstance(v, int)}
            self.greeted = {k: v for k, v in (st.get("greeted") or {}).items()
                            if isinstance(v, (int, float)) and now - v < GREET_REPEAT_S}
            self.greet_draws = deque((d for d in st.get("greet_draws", []) if isinstance(d, dict)), maxlen=20)
            self.greet_texts = deque((t for t in st.get("greet_texts", []) if isinstance(t, str)), maxlen=200)
            self.seen_events = deque((x for x in st.get("seen_events", []) if isinstance(x, str)), maxlen=100)
            self.events_ready = bool(self.seen_events)
            self.answered = {k: v for k, v in (st.get("answered") or {}).items()
                             if isinstance(v, (int, float)) and now - v < ANSWERED_S}
            self.manual_times = deque(t for t in st.get("manual_times", []) if now - t < 3600)
            self.formulas = deque((x for x in st.get("formulas", []) if isinstance(x, str)), maxlen=FORMULAS_MAX)
            for f in ("claude_seen", "claude_talk", "open_at", "claude_online"):
                setattr(self, f, {k: v for k, v in (st.get(f) or {}).items() if isinstance(v, (int, float))})
            if isinstance(st.get("directive_id"), str):
                self.directive_id = st["directive_id"]        # un redémarrage ne réapplique pas la même consigne
                self.directive_applied = st.get("directive_applied") if isinstance(st.get("directive_applied"), dict) else None
            self.asks_done = {k: v for k, v in (st.get("asks_done") or {}).items()
                              if isinstance(v, (int, float)) and now - v < 86400}
            self.catchup_done = {k: v for k, v in (st.get("catchup_done") or {}).items()
                                 if isinstance(v, (int, float)) and now - v < 2 * CATCHUP_MAX_AGE_S}
        except (OSError, ValueError, TypeError):
            pass

    def save(self):
        now = self.clock()
        for dq in (self.proposals, self.calls, self.mem_calls):
            while dq and now - dq[0] > 3600:
                dq.popleft()
        st = {"ts": now_iso(now), "running": self.disabled is None, "disabled": self.disabled,
              "model": MODEL, "pseudo_set": bool(PSEUDO), "other_bots": len(OTHER_BOTS),
              "input": next((p for p in INPUTS if os.path.exists(p)), None),
              "proposals_1h": len(self.proposals), "calls_1h": len(self.calls),
              "limits": {"min_interval_s": MIN_INTERVAL_S, "per_hour": MAX_PER_HOUR,
                         "calls_per_hour": MAX_CALLS_PER_HOUR, "bot_exchanges": BOT_MAX_EXCHANGES,
                         "bot_silence_s": BOT_SILENCE_S, "ambient_calls_per_hour": MAX_AMBIENT_CALLS_PER_HOUR,
                         "alone_s": ALONE_S, "unanswered_max": UNANSWERED_MAX},
              "ambient_calls_1h": len(self.ambient_calls), "last_skip": self.last_skip,
              "last_call": self.last_call, "last_error": self.last_error,
              "memory": {"players": len(self.players.data), "notes": len(self.notes.notes),
                         "conversation_open": self.conv is not None, "calls_1h": len(self.mem_calls),
                         "calls_per_hour": MAX_MEMORY_CALLS_PER_HOUR, "idle_s": CONV_IDLE_S},
              "last_memory": self.last_memory,
              "proposals": list(self.proposals), "calls": list(self.calls), "mem_calls": list(self.mem_calls),
              "bots": self.bots, "ambient_calls": list(self.ambient_calls), "own_times": list(self.own_times),
              "player_times": list(self.player_times), "awaiting_player": self.awaiting_player,
              "unanswered": self.unanswered, "greeted": self.greeted,
              "greet_draws": list(self.greet_draws), "greet_texts": list(self.greet_texts),
              "greet_p": GREET_P, "seen_events": list(self.seen_events),
              "answered": self.answered, "manual_times": list(self.manual_times),
              "catchup_done": self.catchup_done, "catchup_pending": [c["player"] for c in self.catchup],
              "manual_1h": len(self.manual_times), "pseudo": PSEUDO,
              "formulas": list(self.formulas), "claude_seen": self.claude_seen, "claude_talk": self.claude_talk,
              "open_at": self.open_at, "model_claude_bot": CLAUDE_BOT_MODEL,
              "other_bot_names": OTHER_BOTS, "claude_online": self.claude_online,
              "directive_id": self.directive_id, "directive_applied": self.directive_applied, "asks_done": self.asks_done,
              "asks_pending": [a["id"] for a in self.asks]}
        write_json_atomic(os.path.join(OUT, "state.json"), st)

    # --- décision : qui parle, faut-il un message ?
    def is_bot(self, name):
        """Autre bot déclaré, comparé au pseudo exact de l'émetteur (« BOB » n'est pas « MON_BOB »)."""
        if is_self(name):
            return None
        return next((b for b in OTHER_BOTS if exact_name(name, b)), None)

    @staticmethod
    def msg_key(m):
        """Un même message lu deux fois (écran et réseau, ou relu après un redémarrage) a la même clé."""
        if m.get("open"):                                  # ouverture de discussion : pas de message à qui répondre
            return memory.player_key(m.get("from") or "-") + "|ouverture|" + str(m.get("ts"))
        return memory.player_key(m.get("from") or "-") + "|" + memory.norm(m.get("text") or "")

    def _candidate(self, kind, m, now, target=None, bot=None, label=None, draw=None):
        """Garde l'occasion de parler la plus prioritaire (une réponse directe n'est pas remplacée par un commentaire)."""
        for k in [k for k, t in self.answered.items() if now - t > ANSWERED_S]:
            del self.answered[k]
        if self.msg_key(m) in self.answered:
            if draw is not None:
                draw["outcome"] = "annonce déjà traitée"
            return                                         # ce message a déjà eu sa réponse
        cur = self.pending
        if cur and PRIORITY[cur["kind"]] > PRIORITY[kind] and now - cur["seen"] <= PENDING_MAX_AGE_S:
            if draw is not None:
                draw["outcome"] = "pas envoyé : une réponse directe passait avant"
            return
        if cur and cur.get("draw") is not None:
            cur["draw"]["outcome"] = "remplacé par un autre message"
        self.pending = {"kind": kind, "m": m, "seen": now, "target": target, "bot": bot, "label": label,
                        "draw": draw}

    def feed(self, m):
        """Un nouveau message du chat."""
        now = self.clock()
        self.seen_msgs.append(m)
        if m.get("sent") or is_self(m["from"]):
            self._own(m, now)
            return
        if m["system"]:
            self._remember(m, now)
            self._system(m, now)
            return
        name = m["from"]
        if not name:
            self._remember(m, now)
            return
        key = memory.player_key(name)
        self.player_times.append(now)
        self.awaiting_player = False                       # un joueur a parlé depuis notre dernier message
        self.unanswered.pop(key, None)
        bot = self.is_bot(name)
        claude = bot in CLAUDE_BOTS
        if claude:
            self.claude_seen[bot] = now
        # un bot n'est « adressé » que s'il cite le pseudo, sauf l'autre bot Claude pendant une discussion
        # (borné par CLAUDE_MAX_EXCHANGES puis une pause) ; les autres bots : anti-boucle
        addressed = bool(PSEUDO) and (cites_me(m["text"]) or
                                      ((not bot or claude) and now - self.replied.get(name.upper(), 0) < FOLLOW_UP_S))
        if claude and addressed:
            self.claude_talk[bot] = now
        if addressed or self._in_conv(name):
            self._conv_join(name, now)
            self.players.heard(name, m["text"], m["ts"])
            self.players.save()
        self._remember(m, now)
        if not PSEUDO:
            return
        if bot and now < self.bots.get(bot, {}).get("silence_until", 0):
            return                                         # anti-boucle : silence avec ce bot
        if addressed:
            self._candidate("reply", m, now, target=name, bot=bot)
        elif self.rand() < (BOT_REPLY_P if bot else AMBIENT_P):
            self._candidate("ambient", m, now, target=name, bot=bot)

    def _system(self, m, now):
        """Annonce du jeu : arrivée d'un joueur (salut possible) ou annonce du serveur (réaction possible)."""
        if not PSEUDO:
            return
        j = re.match(r"^(.{1,40}?) (JOINED|LEFT) THE GAME$", m["text"].strip(), re.I)
        if j:
            who = j.group(1).strip()
            cb = self.is_bot(who)
            if j.group(2).upper() == "LEFT":
                if cb in CLAUDE_BOTS:
                    self.claude_seen.pop(cb, None)          # parti : plus de relance
                    self.open_at.pop(cb, None)
                return
            if is_self(who):                                # nous arrivons sur le serveur
                for b in CLAUDE_BOTS:
                    if now - self.claude_seen.get(b, 0) < 30 * 60:
                        self.open_at[b] = now + ARRIVAL_OPEN_S
            elif cb in CLAUDE_BOTS:                         # l'autre bot arrive : discussion lancée sous peu
                self.claude_seen[cb] = now
                self.open_at[cb] = min(self.open_at.get(cb, now + ARRIVAL_OPEN_S), now + ARRIVAL_OPEN_S)
                return
            draw = {"ts": now_iso(now), "player": who[:40], "p": GREET_P, "roll": None}
            self.greet_draws.append(draw)
            if is_self(who):
                draw["result"] = "nous-mêmes"
                return
            if now - self.greeted.get(memory.player_key(who), 0) < GREET_REPEAT_S:
                draw["result"] = "déjà accueilli (6 h)"
                return
            roll = self.rand()
            draw["roll"] = round(roll, 3)
            if roll >= GREET_P:
                draw["result"] = "perdu"
                return
            draw["result"] = "gagné"
            self._candidate("greet", m, now, target=who, bot=self.is_bot(who), draw=draw)
        elif self.rand() < ANNOUNCE_P:
            self._candidate("announce", m, now)

    def persona_examples(self):
        """Exemples de PERSONA.md (insultes, réponses types, après « ## Insultes ») : ton et style seulement,
        jamais repris. Le côté joueur des lignes « question -> réponse » est ignoré."""
        try:
            st = os.stat(PERSONA)
            if getattr(self, "_ex_key", None) == (st.st_mtime_ns, st.st_size):
                return self._examples
            text = open(PERSONA, encoding="utf-8").read(20_000)
        except OSError:
            return []
        out, on = [], False
        for line in text.splitlines():
            if line.startswith("## "):
                on = on or "insulte" in line.lower()
                continue
            if not on or not line.lstrip().startswith("-"):
                continue
            part = line.split("->", 1)[1] if "->" in line else line.lstrip()[1:]
            quotes = re.findall(r"«\s*(.+?)\s*»", part)
            out += quotes or ([part.strip()] if "«" not in line else [])
        self._ex_key, self._examples = (st.st_mtime_ns, st.st_size), [x for x in out if len(x) >= 8]
        return self._examples

    def stale(self, text, target=None, extra=()):
        """Réponse à rejeter : formule d'un exemple du persona ou d'une de nos 50 dernières réponses, ou vanne déjà
        faite à ce joueur. -> (formule ou vanne reprise, texte d'origine) ou None."""
        drop = [n for n in (target, PSEUDO) if n]
        hit = memory.shared_formula(text, self.persona_examples(), drop)
        if hit:
            return hit[0], f"exemple du persona : {hit[1]}"
        hit = memory.shared_formula(text, list(self.formulas) + list(extra), drop)
        if hit:
            return hit
        j = memory.repeats(text, self.players.jokes(target)) if target else None
        return (j, j) if j else None

    def directive(self):
        """Consigne opérateur en cours {"id", "text", "scope"} ou None. Elle n'est qu'un ajout au contexte du modèle :
        filtre, lignes rouges, limites et anti-boucle s'appliquent comme avant."""
        try:
            st = os.stat(DIRECTIVE)
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            self._directive = (None, None)
            return None
        if sig != self._directive[0]:
            d = None
            try:
                with open(DIRECTIVE, encoding="utf-8") as f:
                    raw = json.load(f)
                text = " ".join(str(raw.get("text") or "").split())
                if text and len(text) <= DIRECTIVE_MAX and all(ch.isprintable() for ch in text) \
                        and raw.get("scope") in DIRECTIVE_SCOPES and isinstance(raw.get("id"), str):
                    d = {"id": raw["id"][:40], "text": text, "scope": raw["scope"]}
            except (OSError, ValueError, AttributeError):
                d = None
            self._directive = (sig, d)
        return self._directive[1]

    def directive_for(self, bot_kind):
        d = self.directive()
        if not d or (d["scope"] == "claude" and bot_kind != "claude"):
            return ""
        return d["text"]

    def online(self):
        """Pseudos en ligne (majuscules) d'après la liste relayée par deepvale-web, ou None si elle est absente,
        illisible ou de plus de 2 min. Jamais donnée au modèle : sert seulement à savoir si l'autre bot est là."""
        try:
            st = os.stat(ONLINE)
            sig = (st.st_mtime_ns, st.st_size)
            if sig != self._online[0]:
                with open(ONLINE, encoding="utf-8") as f:
                    self._online = (sig, json.load(f))
        except (OSError, ValueError):
            self._online = (None, None)
            return None
        d = self._online[1]
        if not isinstance(d, dict) or not d.get("available") or not isinstance(d.get("players"), list):
            return None
        t = _ts(d.get("ts"))
        if not t or self.clock() - t > ONLINE_MAX_AGE_S:
            return None
        return {str(p.get("name", "")).upper() for p in d["players"] if isinstance(p, dict)}

    def claude_tick(self):
        """Ouverture d'une discussion avec l'autre bot Claude : en arrivant, quand il arrive, puis toutes les 30 à
        60 min sans échange, tant qu'il est là (vu depuis moins d'une heure, pas reparti)."""
        if not PSEUDO or self.pending or self.disabled:
            return
        now = self.clock()
        on = self.online()
        d = self.directive()
        fresh = d is not None and d["id"] != self.directive_id
        if fresh:                                          # nouvelle consigne : appliquée tout de suite si CLAUDE est là
            self.directive_id = d["id"]
            self.directive_applied = {"id": d["id"], "ts": now_iso(now), "opened": False}
            log("nouvelle consigne opérateur")
        for b in CLAUDE_BOTS:
            if on is not None:                             # liste des joueurs en ligne : elle fait foi
                here = b.upper() in on
                if here and not self.claude_online.get(b):  # vient d'apparaître (ou nous venons d'arriver)
                    self.open_at[b] = min(self.open_at.get(b, now + ARRIVAL_OPEN_S), now + ARRIVAL_OPEN_S)
                    log(f"{b} est en ligne")
                self.claude_online[b] = here
                if here:
                    self.claude_seen[b] = now
                else:
                    self.claude_seen.pop(b, None)
                    continue
            seen = self.claude_seen.get(b)
            if not seen or now - seen > CLAUDE_SEEN_S:
                continue
            if now < self.bots.get(b, {}).get("silence_until", 0):
                continue
            if fresh:                                      # pas d'attente du délai habituel (les limites restent)
                self.open_at[b] = now
                self.directive_applied["opened"] = b
            due = self.open_at.get(b)
            if due is None:
                due = self.open_at[b] = max(self.claude_talk.get(b, 0), seen) + random.uniform(*CLAUDE_OPEN_GAP_S)
            if now < due:
                continue
            self.open_at[b] = now + random.uniform(*CLAUDE_OPEN_GAP_S)
            m = {"ts": now_iso(now), "from": b, "text": "", "system": False, "open": True,
                 "directive": bool(fresh and self.directive_applied and self.directive_applied.get("opened") == b)}
            self._candidate("bot_open", m, now, target=b, bot=b)
            log(f"ouverture d'une discussion avec {b}")
            return

    def _recent_replies(self):
        """Réponses proposées (non bloquées) des 40 dernières minutes : {joueur: [heures]}."""
        out = {}
        d = os.path.join(OUT, "drafts")
        limit = self.clock() - CATCHUP_MAX_AGE_S - 600
        try:
            names = os.listdir(d)
        except OSError:
            return out
        for n in names:
            try:
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    x = json.load(f)
            except (OSError, ValueError):
                continue
            t = _ts(x.get("ts"))
            rt = x.get("reply_to") if isinstance(x.get("reply_to"), dict) else {}
            if t >= limit and x.get("text") and not x.get("blocked") and rt.get("from"):
                out.setdefault(memory.player_key(rt["from"]), []).append(t)
        return out

    def mark_manual(self, msgs):
        """Historique relu au démarrage : nos messages qui ne correspondent à aucune proposition de l'agent ont été
        tapés à la main par l'opérateur. Ils sont marqués comme tels (le modèle ne les prend pas pour les siens)."""
        texts = []
        d = os.path.join(OUT, "drafts")
        try:
            for n in os.listdir(d):
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    x = json.load(f)
                if x.get("text") and _ts(x.get("ts")) >= self.clock() - 6 * 3600:
                    texts.append(memory.norm(x["text"]))
        except (OSError, ValueError):
            pass
        out = []
        for m in msgs:
            if (m.get("sent") or is_self(m.get("from"))) and not any(same_text(memory.norm(m["text"]), t) for t in texts):
                m = dict(m, manual=True)
            out.append(m)
        return out

    def plan_catchup(self, msgs):
        """Rattrapage : messages adressés (pseudo cité, ou suite directe d'une de nos réponses) depuis moins de
        30 min et restés sans réponse. Un message par joueur (ses messages regroupés), 3 au plus, jamais deux fois."""
        now = self.clock()
        replies = self._recent_replies()
        groups = {}
        for m in msgs:
            j = re.match(r"^(.{1,40}?) (JOINED|LEFT) THE GAME$", str(m.get("text", "")).strip(), re.I) \
                if m.get("system") else None
            if j and j.group(2).upper() == "LEFT":
                groups.pop(memory.player_key(j.group(1)), None)   # parti depuis : trop tard pour lui répondre
                continue
            b = self.is_bot(m["from"]) if m.get("from") else None
            if m.get("system") or m.get("sent") or not m.get("from") or is_self(m["from"]) or \
                    (b and b not in CLAUDE_BOTS):          # l'autre bot Claude est rattrapé aussi (anti-boucle gardé)
                continue
            t = _ts(m.get("ts"))
            key = self.msg_key(m)
            if not t or now - t > CATCHUP_MAX_AGE_S or key in self.catchup_done:
                continue
            mine = replies.get(memory.player_key(m["from"]), [])
            if not (cites_me(m["text"]) or any(0 <= t - x <= FOLLOW_UP_S for x in mine)):
                continue
            if any(x >= t - 1 for x in mine):
                continue                                   # il a eu une réponse après ce message
            g = groups.setdefault(memory.player_key(m["from"]), {"player": m["from"], "texts": [], "keys": []})
            g["texts"].append(m["text"][:150])
            g["ts"], g["t"] = m["ts"], t
            g["keys"].append(key)
        chosen = sorted(groups.values(), key=lambda g: g["t"])[-CATCHUP_MAX:]
        for g in chosen:
            for k in g["keys"]:
                self.catchup_done[k] = now
            self.catchup.append({"player": g["player"], "texts": g["texts"][-4:], "ts": g["ts"]})
        if chosen:
            log("rattrapage prévu : " + ", ".join(f"{g['player']} ({len(g['texts'])} message(s))" for g in chosen))
        self.save()
        return [g["player"] for g in chosen]

    def poll_events(self, stats=None):
        """Nouveaux événements de jeu du résumé (quête rendue, déblocage...) : occasion de se vanter."""
        stats = load_stats() if stats is None else stats
        evs = [e for e in (stats.get("events") or []) if isinstance(e, dict) and isinstance(e.get("id"), str)]
        new = [e for e in evs if e["id"] not in self.seen_events]
        for e in new:
            self.seen_events.append(e["id"])
        if not self.events_ready:                          # au démarrage : rien d'ancien n'est fêté
            self.events_ready = True
            return None
        now = self.clock()
        new = [e for e in new if self.started <= _ts(e.get("ts")) and now - _ts(e.get("ts")) <= EVENT_MAX_AGE_S]
        if not new or not PSEUDO:
            return None                                    # seuls les événements récents, d'après leur heure
        e = new[-1]
        label = " ".join(str(e.get("label") or "").split())[:120]
        if not label:
            return None
        m = {"ts": str(e.get("ts") or now_iso(now))[:25], "from": "", "text": label, "system": True}
        self._candidate("event", m, now, label=label)
        return e

    # --- conversation et mémoire
    # ------------------------------------------------------------------ « Répondre » demandé par l'interface
    def poll_asks(self):
        """Demandes écrites par deepvale-web dans chat_ctx/requests/ (dossier en lecture seule ici, écrit par lui
        seul). Champs vérifiés ; le message visé doit être dans ce que l'agent a lu lui-même."""
        try:
            names = sorted(os.listdir(ASK_DIR))
        except OSError:
            return
        queued = {a["id"] for a in self.asks}
        now = self.clock()
        for n in names:
            aid = n[:-5] if n.endswith(".json") else ""
            if not ASK_ID.match(aid) or aid in self.asks_done or aid in queued:
                continue
            self.asks_done[aid] = now
            try:
                with open(os.path.join(ASK_DIR, n), encoding="utf-8") as f:
                    r = json.load(f)
            except (OSError, ValueError):
                continue
            if not isinstance(r, dict) or now - _ts(r.get("asked_at")) > ASK_FILE_MAX_AGE_S:
                continue                                   # illisible ou trop vieille : ignorée
            hint = r.get("hint") if isinstance(r.get("hint"), str) else ""
            hint = " ".join("".join(ch for ch in hint if ch.isprintable()).split())[:HINT_MAX]
            fields = [r.get(k) for k in ("ts", "from", "text")]
            if not all(isinstance(x, str) and x for x in fields) or len(r["from"]) > 40 or len(r["text"]) > 300:
                self._ask_result({"id": aid, "m": {"ts": "", "from": "", "text": ""}, "hint": hint}, now,
                                 blocked="demande invalide", refusal="champs manquants ou trop longs")
                continue
            self.asks.append({"id": aid, "m": {"ts": r["ts"], "from": r["from"], "text": r["text"]},
                              "hint": hint, "seen": now})
            log(f"demande de réponse {aid} pour {r['from']!r}{' avec consigne' if hint else ''}")
        self.save()

    def _find(self, m):
        t = _ts(m["ts"])
        n = memory.norm(m["text"])
        for x in reversed(self.seen_msgs):
            if exact_name(x.get("from", ""), m["from"]) and memory.norm(x.get("text", "")) == n \
                    and abs(_ts(x.get("ts")) - t) <= 30:
                return x
        return None

    def _ask_result(self, a, now, text="", blocked=None, refusal=None, flag=None, info=None, raw=None, m=None):
        """Résultat d'une demande : toujours un brouillon (visible dans l'interface), envoyé seulement s'il n'est
        ni bloqué ni signalé."""
        m = m or a["m"]
        did = time.strftime("%Y%m%dT%H%M%S", time.localtime(now)) + "-" + os.urandom(3).hex()
        draft = {"id": did, "ts": now_iso(now), "kind": "asked", "ask_id": a["id"],
                 "reply_to": {k: m.get(k, "") for k in ("ts", "from", "text")}, "text": text or "",
                 "flag": flag, "blocked": blocked, "refusal": (refusal or "")[:200] or None,
                 "hint": a.get("hint") or None, "other_bot": bool(self.is_bot(m.get("from", ""))),
                 "bot_kind": None, "model": (info or {}).get("model"), "cut": False}
        write_json_atomic(os.path.join(OUT, "drafts", f"{did}.json"), draft)
        append_log(os.path.join(OUT, "agent.log"), {"ts": now_iso(now), "kind": "asked", "reply_to": m,
                                                    "hint": a.get("hint"), "raw": str(raw or "")[:500],
                                                    "text": text, "flag": flag, "blocked": blocked,
                                                    "refusal": refusal, **(info or {})})
        log(f"réponse demandée {a['id']} -> {did}{' bloquée: ' + blocked if blocked else ''}")
        return draft

    def step_asked(self):
        """La demande en tête de file, dès que l'intervalle de 20 s et le quota horaire le permettent.
        Les autres règles de silence ne s'appliquent pas : c'est l'opérateur qui demande."""
        a = self.asks[0]
        now = self.clock()
        if now - a["seen"] > ASK_WAIT_S:
            self.asks.popleft()
            self.save()
            return self._ask_result(a, now, blocked="limites", refusal="pas de place dans les limites de rythme "
                                    "(1 message / 20 s, 30 / h) en 5 min")
        if self.allowed("asked"):
            return None
        self.asks.popleft()
        m = self._find(a["m"])
        if m is None:
            return self._ask_result(a, now, blocked="introuvable", refusal="message absent du chat lu par l'agent")
        if is_self(m["from"]) or m.get("sent") or m.get("system"):
            return self._ask_result(a, now, blocked="pas un joueur", refusal="message du bot ou annonce du jeu", m=m)
        if now - _ts(m["ts"]) > ASK_MSG_MAX_AGE_S:
            return self._ask_result(a, now, blocked="trop vieux", refusal="message de plus de 30 min", m=m)
        try:
            persona = open(PERSONA, encoding="utf-8").read(20_000)
        except OSError:
            return self._ask_result(a, now, blocked="persona", refusal="PERSONA.md illisible", m=m)
        target = m["from"]
        bot = self.is_bot(target)
        recent = list(self.seen_msgs)
        i = next((k for k, x in enumerate(recent) if x is m), len(recent))
        history = [x for x in recent[max(0, i - 10):i + 5] if x is not m]
        system = prompt.system_prompt(persona)
        bot_kind = ("claude" if bot in CLAUDE_BOTS else "rival") if bot else None
        kw = dict(stats=load_stats(), memory=self.memory_context(target), kind="asked", target_name=target,
                  claude_bots=CLAUDE_BOTS, hint=a["hint"], recent_own=list(self.formulas)[-20:],
                  directive=self.directive_for(bot_kind), aliases=PSEUDO_ALIASES)
        args = (PSEUDO, history, m, bot_kind, 1, BOT_MAX_EXCHANGES)
        self.answered[self.msg_key(m)] = now
        g = self._generate(system, args, kw)
        if g is None:
            return None if self.disabled else self._ask_result(a, now, blocked="échec", m=m,
                                                               refusal="échec de l'appel au modèle")
        raw, info, text, flag, blocked, cut_from = g
        if text is None and blocked != "refus" and not flag and len(self.calls) < MAX_CALLS_PER_HOUR:
            g = self._generate(system, args, kw, insist=True)          # RIEN n'est pas permis : redemandé une fois
            if g is not None:
                raw, info, text, flag, blocked, cut_from = g
        hn = memory.norm(a["hint"])
        if text and not blocked and len(hn) >= 12 and hn in memory.norm(text) and len(self.calls) < MAX_CALLS_PER_HOUR:
            g = self._generate(system, args, kw, hint_copied=text)
            if g is not None:
                raw, info, text, flag, blocked, cut_from = g
            if text and not blocked and hn in memory.norm(text):
                blocked = "consigne recopiée"
        hit = self.stale(text, target) if text and not blocked else None
        if hit:
            g = self._generate(system, args, kw, retry=text, retry_formula=hit[0]) \
                if len(self.calls) < MAX_CALLS_PER_HOUR else None
            if g is not None:
                raw, info, text, flag, blocked, cut_from = g
            if text and not blocked and self.stale(text, target):
                blocked = "repeat"
        if text and not blocked and not mentions(text, target):
            text2 = f"{target} {text}"
            text, blocked = (text2, check_text(text2)) if len(text2) <= MAX_LEN else (text, "no_pseudo")
        refusal = None
        if text is None:
            lines = [s.strip() for s in str(raw).splitlines() if s.strip()]
            r = re.match(r"^REFUS\s*:\s*(.*)$", lines[0], re.I) if lines else None
            if r:
                blocked, refusal = "ligne rouge", (check_text(r.group(1)) and "raison non affichable") or r.group(1)
            else:
                blocked, refusal = "rien", "le modèle a répondu RIEN deux fois, sans raison"
        info = dict(info, **({"cut_from": cut_from} if cut_from else {}))
        self.last_call = {"ts": now_iso(now), "to": target, "kind": "asked",
                          "result": "bloqué" if blocked else "proposé", "ms": info.get("ms")}
        draft = self._ask_result(a, now, text=text or "", blocked=blocked, refusal=refusal, flag=flag, info=info,
                                 raw=raw, m=m)
        draft["cut"] = bool(cut_from)
        write_json_atomic(os.path.join(OUT, "drafts", f"{draft['id']}.json"), draft)
        if text and not blocked:
            self.proposals.append(now)
            self.own_times.append(now)
            self.formulas.append(text)
            self.awaiting_player = True
            self.replied[target.upper()] = now
            self._conv_join(target, now)
            self.players.said(target, text, sent=False, ts=now_iso(now))
            self.players.save()
            self.outbox.append((now, text, target))
        self.save()
        return draft

    def _remember(self, m, now):
        self.history.append(m)
        self.recent.append((now, m))
        if self.conv and not m["system"]:
            self.conv["lines"].append(m)
            self.conv["last"] = now

    def _in_conv(self, name):
        return bool(self.conv) and any(memory.player_key(p) == memory.player_key(name) for p in self.conv["players"])

    def _conv_join(self, name, now):
        self._conv_open(now)
        if not any(memory.player_key(p) == memory.player_key(name) for p in self.conv["players"]):
            self.conv["players"].append(name)

    def _conv_open(self, now):
        if self.conv is None:
            ctx = [m for t, m in self.recent if now - t <= CONV_CONTEXT_S and not m["system"]][-5:]
            self.conv = {"start": now, "last": now, "lines": ctx, "players": []}

    def _own(self, m, now):
        """Un message du bot vu dans le chat (CHAT_SENT du jeu, ou écho du serveur) : il a vraiment été dit."""
        n = memory.norm(m["text"])
        while self.own_seen and now - self.own_seen[0][0] > 60:
            self.own_seen.popleft()
        if any(same_text(x, n) for _, x in self.own_seen):
            return                                        # écho d'un message déjà compté (parfois coupé à 80)
        self.own_seen.append((now, n))
        while self.outbox and now - self.outbox[0][0] > OUTBOX_S:
            self.outbox.popleft()
        item = next((i for i in self.outbox if same_text(memory.norm(i[1]), n)), None)
        if item:                                          # une proposition de l'agent (déjà comptée à la proposition)
            self.outbox.remove(item)
            if item[2]:
                self.players.said(item[2], item[1], sent=True, ts=m["ts"])
                self.players.save()
        else:
            # Envoi manuel (formulaire de l'interface) : il compte seulement pour l'intervalle de 20 s et le quota
            # horaire. Il ne rend pas « notre tour de parole » (les joueurs qui répondent ensuite ont leur réponse)
            # et ne fait pas « parler seul ».
            self.manual_times.append(now)
            m = dict(m, manual=True)
        self._remember(dict(m, **{"from": PSEUDO or m["from"]}), now)

    def memory_context(self, name):
        return "\n".join(x for x in (self.players.context(name), self.notes.context(name)) if x)

    def _mem_allowed(self):
        now = self.clock()
        for dq in (self.mem_calls, self.calls):
            while dq and now - dq[0] > 3600:
                dq.popleft()
        return len(self.mem_calls) < MAX_MEMORY_CALLS_PER_HOUR and len(self.calls) < MAX_CALLS_PER_HOUR

    def _mem_call(self, system, user):
        now = self.clock()
        self.mem_calls.append(now)
        self.calls.append(now)
        try:
            raw, info = self.call(system, user)
        except ToolsNotDisabled as e:
            self.disabled = f"outils actifs dans claude -p, agent arrêté : {e}"
            log(self.disabled)
            raise
        return raw, info

    def memory_tick(self):
        """Clôt la conversation après CONV_IDLE_S sans message et en garde le souvenir. Renvoie le bilan, ou None."""
        c = self.conv
        if not c or self.pending or self.disabled:
            return None
        now = self.clock()
        if now - c["last"] < CONV_IDLE_S and now - c["start"] < CONV_MAX_S and len(c["lines"]) < CONV_MAX_LINES:
            return None
        self.conv = None
        if not c["players"]:
            return None
        res = {"ts": now_iso(now), "players": c["players"][:10], "lines": len(c["lines"]), "tones": {},
               "notes": 0, "dropped": 0}
        if not self._mem_allowed():
            res["result"] = "limite d'appels : pas de résumé"
        else:
            try:
                raw, info = self._mem_call(prompt.MEMORY_RULES,
                                           prompt.memory_prompt(PSEUDO, c["lines"][-CONV_MAX_LINES:], c["players"]))
                tones, notes = memory.parse_summary(raw, c["players"], same_name)
                for who, tone in tones.items():
                    self.players.set_tone(who, tone)
                for who, text in notes:
                    if self.notes.add(who, text):
                        res["notes"] += 1
                    else:
                        res["dropped"] += 1
                res.update(tones=tones, result="ok", ms=info.get("ms"))
                append_log(os.path.join(OUT, "agent.log"), {"ts": now_iso(now), "memory": True, "raw": str(raw)[:800],
                                                            **res})
                if self.notes.needs_compress() and self._mem_allowed():
                    def summarize(old, items):
                        r, _ = self._mem_call(prompt.COMPRESS_RULES, prompt.compress_prompt(old, items))
                        return memory.parse_compress(r)
                    self.notes.compress(summarize)
                    res["compressed"] = True
                self.players.save()
                self.notes.save()
            except ToolsNotDisabled:
                res["result"] = "outils détectés : agent arrêté"
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
                res["result"] = f"échec : {type(e).__name__}"
                self.last_error = f"mémoire : {type(e).__name__}: {str(e)[:300]}"
                log(f"résumé de conversation en échec : {self.last_error}")
        self.last_memory = res
        log(f"conversation terminée ({', '.join(res['players'])}) : {res.get('result')}, {res['notes']} note(s)")
        self.save()
        return res

    def allowed(self, kind="reply", target=None):
        """-> None si un message est permis maintenant, sinon la raison."""
        now = self.clock()
        for dq, limit in ((self.proposals, 3600), (self.calls, 3600), (self.ambient_calls, 3600),
                          (self.manual_times, 3600),
                          (self.player_times, ALONE_S), (self.own_times, ALONE_S)):
            while dq and now - dq[0] > limit:
                dq.popleft()
        if len(self.proposals) + len(self.manual_times) >= MAX_PER_HOUR:
            return "hour_limit"
        last = max(self.proposals[-1] if self.proposals else 0, self.manual_times[-1] if self.manual_times else 0)
        if now - last < MIN_INTERVAL_S:
            return "interval"
        if len(self.calls) >= MAX_CALLS_PER_HOUR:
            return "calls_limit"
        if kind in ("ambient", "announce"):
            if len(self.ambient_calls) >= MAX_AMBIENT_CALLS_PER_HOUR:
                return "ambient_limit"
            if self.ambient_calls and now - self.ambient_calls[-1] < AMBIENT_GAP_S:
                return "ambient_gap"
        if kind not in ("greet", "catchup", "asked", "bot_open") and self.own_times and not self.player_times:
            return "alone"                       # il est le seul à parler depuis 10 min : il se tait
        if kind not in ("event", "greet", "catchup", "asked", "bot_open") and self.awaiting_player:
            return "no_player_since"             # jamais deux messages d'affilée sans qu'un joueur parle
        if target and kind == "bot_open" and self.unanswered.get(memory.player_key(target), 0) >= CLAUDE_UNANSWERED_MAX:
            return "unanswered"                  # l'autre bot ne mord pas : on n'insiste plus
        if target and kind not in ("reply", "catchup", "asked", "bot_open") and self.unanswered.get(memory.player_key(target), 0) >= UNANSWERED_MAX:
            return "unanswered"                  # déjà vanné 2 fois sans réponse : on le laisse tranquille
        return None

    # raisons qui ne passeront pas en attendant : l'occasion est abandonnée tout de suite
    DROP = ("ambient_limit", "alone", "no_player_since", "unanswered")

    def step(self):
        """Traite l'occasion de parler en attente si les règles le permettent. Renvoie le brouillon écrit, ou None."""
        if self.asks and not self.disabled:
            return self.step_asked()                   # une demande de l'opérateur passe avant tout le reste
        if not self.pending and self.catchup and not self.disabled and \
                self.clock() - self.last_catchup >= CATCHUP_GAP_S:
            c = self.catchup.popleft()
            self.last_catchup = self.clock()
            m = {"ts": c["ts"], "from": c["player"], "text": " / ".join(c["texts"])[:300], "system": False}
            self.pending = {"kind": "catchup", "m": m, "seen": self.clock(), "target": c["player"],
                            "bot": self.is_bot(c["player"]), "label": None, "draw": None}
        if not self.pending or self.disabled:
            return None
        p = self.pending
        m, kind, target, bot = p["m"], p["kind"], p["target"], p["bot"]
        now = self.clock()
        draw = p.get("draw")
        max_age = EVENT_MAX_AGE_S if kind == "event" else PENDING_MAX_AGE_S
        if p.get("tries"):                             # nouvel essai après un appel en échec
            if now < self.retry_at:
                return None
            max_age = max(max_age, CALL_RETRY_MAX_AGE_S)
        if now - p["seen"] > max_age:
            self.pending = None
            if draw is not None:
                draw["outcome"] = "pas envoyé : limites (1 / 20 s, 30 / h)"
            return None
        why = self.allowed(kind, target)
        if why:
            if why in self.DROP:
                self.pending = None
                self.last_skip = {"ts": now_iso(now), "kind": kind, "why": why}
                if draw is not None:
                    draw["outcome"] = f"pas envoyé : {why}"
            return None
        self.pending = None
        if self.msg_key(m) in self.answered:
            return None
        self.answered[self.msg_key(m)] = now               # une seule tentative de réponse par message
        b = self.bots.setdefault(bot, {"count": 0, "last": 0, "silence_until": 0}) if bot else None
        if b and now - b.get("last", 0) > BOT_CHAIN_GAP_S:
            b["count"] = 0
        history = [x for x in self.history if x is not m]
        try:
            persona = open(PERSONA, encoding="utf-8").read(20_000)
        except OSError:
            self.last_error = "PERSONA.md illisible"
            self.save()
            return None
        system = prompt.system_prompt(persona)
        bot_kind = ("claude" if bot in CLAUDE_BOTS else "rival") if bot else None
        mem = self.memory_context(target) if target else self.notes.context("-")
        kw = dict(stats=load_stats(), memory=mem, kind=kind, event=p.get("label"),
                  target_name=target, claude_bots=CLAUDE_BOTS,
                  avoid=list(self.greet_texts)[-15:] if kind == "greet" else [], recent_own=list(self.formulas)[-20:],
                  directive=self.directive_for(bot_kind), aliases=PSEUDO_ALIASES)
        max_ex = CLAUDE_MAX_EXCHANGES if bot_kind == "claude" else BOT_MAX_EXCHANGES
        args = (PSEUDO, history, m, bot_kind, (b or {}).get("count", 0) + 1, max_ex)
        if kind in ("ambient", "announce"):
            self.ambient_calls.append(now)
        self.call_model = CLAUDE_BOT_MODEL if bot_kind == "claude" else None
        try:
            return self._step_generate(p, m, kind, target, bot, b, bot_kind, draw, now, system, args, kw)
        finally:
            self.call_model = None

    def _step_generate(self, p, m, kind, target, bot, b, bot_kind, draw, now, system, args, kw):
        g = self._generate(system, args, kw)
        if g is None:
            tries = p.get("tries", 0)
            if not self.disabled and tries < CALL_RETRY_MAX and self.pending is None:
                # erreur passagère (limite d'usage, surcharge) : l'occasion n'est pas perdue, elle est redemandée
                self.answered.pop(self.msg_key(m), None)
                self.pending = dict(p, tries=tries + 1)
                self.retry_at = now + CALL_RETRY_S * (tries + 1)
                log(f"nouvel essai {tries + 1}/{CALL_RETRY_MAX} dans {CALL_RETRY_S * (tries + 1)} s ({kind}, {target})")
                self.save()
                return None
            if draw is not None:
                draw["outcome"] = "échec de l'appel au modèle"
                self.save()
            return None
        raw, info, text, flag, blocked, cut_from = g
        if text is None and not blocked and m.get("directive") and len(self.calls) < MAX_CALLS_PER_HOUR:
            # ouverture demandée par une consigne de l'opérateur : RIEN n'est pas permis, redemandé une fois
            g2 = self._generate(system, args, kw, insist=True)
            if g2 is None and self.disabled:
                return None
            if g2 is not None:
                raw, info, text, flag2, blocked, cut_from = g2
                flag = flag or flag2
        repeat_of = None
        extra = list(self.greet_texts) if kind == "greet" else []   # une bienvenue n'est jamais réutilisée
        if text and not blocked:
            repeat_of = self.stale(text, target, extra)
            if repeat_of:
                first = text
                g = self._generate(system, args, kw, retry=first, retry_formula=repeat_of[0]) \
                    if len(self.calls) < MAX_CALLS_PER_HOUR else None
                if g is None and self.disabled:
                    return None
                if g is not None:
                    raw, info, text, flag2, blocked, cut_from = g
                    flag = flag or flag2
                    repeat_of = self.stale(text, target, extra) if text and not blocked else None
                if repeat_of:
                    blocked = "repeat"
                info = dict(info, first_try=first)
                repeat_of = repeat_of[1] if repeat_of else None
        if kind in ("greet", "catchup", "bot_open") and text and not blocked and not mentions(text, target):
            text2 = f"{target} {text}"                       # la bienvenue cite toujours le pseudo
            text, blocked = (text2, check_text(text2)) if len(text2) <= MAX_LEN else (text, "no_pseudo")
        self.last_call = {"ts": now_iso(now), "to": target or kind, "kind": kind, "result": "rien" if text is None
                          else ("bloqué" if blocked else "proposé"), "ms": info.get("ms")}
        append_log(os.path.join(OUT, "agent.log"), {"ts": now_iso(now), "kind": kind, "reply_to": m,
                                                    "raw": str(raw)[:500], "text": text, "flag": flag,
                                                    "blocked": blocked, "repeat_of": repeat_of,
                                                    "cut_from": cut_from, **info})
        if draw is not None:
            draw["outcome"] = "rien" if text is None else draw.get("outcome")
        draft = None
        if text is not None or flag:
            did = time.strftime("%Y%m%dT%H%M%S", time.localtime(now)) + "-" + os.urandom(3).hex()
            draft = {"id": did, "ts": now_iso(now), "kind": kind,
                     "reply_to": {k: m.get(k, "") for k in ("ts", "from", "text")},
                     "text": text or "", "flag": flag, "blocked": blocked, "other_bot": bool(bot),
                     "bot_kind": bot_kind, "model": info.get("model") or self.call_model or MODEL,
                     "cut": bool(cut_from)}
            if draw is not None:
                draft["draw"] = {"roll": draw.get("roll"), "p": draw.get("p")}
            write_json_atomic(os.path.join(OUT, "drafts", f"{did}.json"), draft)
            log(f"proposition {did} ({kind}) pour {target or '-'!r}{' bloquée: ' + blocked if blocked else ''}")
            if draw is not None:
                draw["outcome"] = f"bloqué : {blocked}" if blocked else ("proposé" if text else "rien")
                draw["draft"] = did
            if text and not blocked:
                if kind == "greet":
                    self.greeted[memory.player_key(target)] = now
                    self.greet_texts.append(text)
                self.proposals.append(now)
                self.own_times.append(now)
                self.formulas.append(text)
                self.awaiting_player = True
                if bot_kind == "claude":
                    self.claude_talk[bot] = now
                    self.open_at[bot] = now + random.uniform(*CLAUDE_OPEN_GAP_S)
                if target:
                    key = memory.player_key(target)
                    self.unanswered[key] = self.unanswered.get(key, 0) + 1
                    self.replied[target.upper()] = now
                    self._conv_join(target, now)
                    if kind == "ambient":
                        self.players.heard(target, m["text"], m["ts"])
                    self.players.said(target, text, sent=False, ts=now_iso(now))
                    self.players.save()
                self.outbox.append((now, text, target))
                if b is not None:
                    b["count"] = b.get("count", 0) + 1
                    b["last"] = now
                    mx, sil = (CLAUDE_MAX_EXCHANGES, CLAUDE_SILENCE_S) if bot_kind == "claude" else \
                        (BOT_MAX_EXCHANGES, BOT_SILENCE_S)
                    if b["count"] >= mx:
                        b["silence_until"], b["count"] = now + sil, 0
                        log(f"{mx} échanges avec {bot} : silence {sil // 60} min")
        self.save()
        return draft

    def _generate(self, system, args, kw, **extra):
        """Un appel au modèle, avec la limite de 80 caractères : trop long -> une version plus courte demandée une
        fois, puis coupe au dernier mot entier, sinon bloqué. -> (raw, info, texte, flag, blocage, texte coupé) ou None."""
        r = self._reply_call(system, prompt.user_prompt(*args, **kw, **extra))
        if r is None:
            return None
        raw, info = r
        text, flag, blocked = parse_output(raw)
        cut_from = None
        if blocked == "too_long":
            first = text
            r = self._reply_call(system, prompt.user_prompt(*args, too_long=first, **kw, **extra)) \
                if len(self.calls) < MAX_CALLS_PER_HOUR else None
            if r is None and self.disabled:
                return None
            if r is not None:
                raw, info = r
                text, flag2, blocked = parse_output(raw)
                flag = flag or flag2
            if blocked == "too_long":
                short = shorten(text)
                if short:                                  # coupé proprement : revérifié
                    cut_from, text, blocked = text, short, check_text(short)
                # sinon : gardé tel quel et bloqué (visible dans l'interface, jamais envoyé)
            info = dict(info, first_long=first)
        return raw, info, text, flag, blocked, cut_from

    def _reply_call(self, system, user):
        """Un appel pour une réponse ; None (et l'erreur notée) en cas d'échec."""
        self.calls.append(self.clock())
        try:
            r = self.call(system, user, model=self.call_model) if self.call_model else self.call(system, user)
            self.last_error = None
            return r
        except ToolsNotDisabled as e:
            self.disabled = f"outils actifs dans claude -p, agent arrêté : {e}"
            log(self.disabled)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            self.last_error = f"{type(e).__name__}: {str(e)[:300]}"
            log(f"appel en échec : {self.last_error}")
        self.save()
        return None


def prune_drafts(days=7):
    d = os.path.join(OUT, "drafts")
    limit = time.time() - days * 86400
    for n in os.listdir(d):
        p = os.path.join(d, n)
        try:
            if os.path.getmtime(p) < limit:
                os.remove(p)
        except OSError:
            pass


def ia_off():
    """Repère écrit par le bot à la fin de la course (Alix, 26/12) : l'agent ne lit plus rien et n'appelle plus Claude, même après un reboot."""
    return os.path.exists(OFF_FILE)


def wait_on():
    if ia_off():
        log("IA coupée : agent à l'arrêt tant que le repère existe")
        while ia_off():
            time.sleep(5)
        log("repère supprimé : l'agent repart")


def main():
    wait_on()
    if not PSEUDO:
        log("CHAT_PSEUDO absent : l'agent lit le chat mais ne répond à personne")
    agent = Agent()
    tail = Tail(INPUTS)
    recent = agent.mark_manual(tail.start_at_end(keep=500))
    for m in recent[-HISTORY:]:
        agent.history.append(m)         # contexte seulement : ni réponse, ni mémoire
    agent.plan_catchup(recent)          # messages adressés restés sans réponse (moins de 30 min)
    agent.seen_msgs.extend(recent)         # pour vérifier les demandes « Répondre »
    log(f"démarré : modèle {MODEL}, entrée {tail.path}, autres bots {OTHER_BOTS} (faux pote : {CLAUDE_BOTS}), "
        f"mémoire : {len(agent.players.data)} joueur(s), {len(agent.notes.notes)} note(s)")
    agent.poll_events()                 # événements déjà là : vus, pas fêtés
    agent.save()
    last_save = last_prune = last_events = 0
    while True:
        if ia_off():
            agent.save()
            return main()               # attend, puis repart de zéro : les messages lus pendant la coupure ne sont pas rattrapés
        for m in tail.new():
            agent.feed(m)
        if time.time() - last_events > 5:
            agent.poll_events()
            last_events = time.time()
        agent.poll_asks()
        agent.claude_tick()
        agent.step()
        agent.memory_tick()
        t = time.time()
        if t - last_save > 30:
            agent.save()
            last_save = t
        if t - last_prune > 3600:
            prune_drafts()
            last_prune = t
        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main())
