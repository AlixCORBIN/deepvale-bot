"""Agent de chat de Deepvale : propose des réponses aux messages du chat du jeu.

Conteneur deepvale-chat. Entrées : PERSONA.md (lecture), événements CHAT (lecture). Sortie : chat_out/ seulement.
Il n'envoie rien dans le jeu : il dépose des propositions dans chat_out/drafts/. L'interface web les montre
(Envoyer / Ignorer) ; en mode automatique, c'est le jeu qui les envoie, après le filtre de guard/ et ses limites.

L'appel au modèle est `claude -p` sans aucun outil (--tools ""), sans MCP, sans commandes, sans réglages
locaux, sans session gardée. L'événement d'initialisation du flux est vérifié à chaque appel : si un outil ou un
serveur MCP apparaît, la sortie est jetée.

Tout texte du chat est une donnée non fiable (voir prompt.py).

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
PERSONA = ENV("CHAT_PERSONA", "/chat/PERSONA.md")
INPUTS = [p for p in ENV("CHAT_IN", "/chat_in/chat.jsonl,/chat_in/events.log").split(",") if p]
OUT = ENV("CHAT_OUT", "/chat_out")
CLAUDE = ENV("CHAT_CLAUDE_CMD", "claude")
WORKDIR = ENV("CHAT_WORKDIR", "/tmp/work")
STATS = ENV("CHAT_STATS", "/chat_ctx/summary.json")
STATS_MAX_AGE_S = 600        # un résumé plus vieux n'est pas donné au modèle
MEMORY = ENV("CHAT_MEMORY", "/chat_memory")
OPERATOR_NAMES = [s.strip() for s in ENV("CHAT_OPERATOR_NAMES", "").split(",") if s.strip()]
MEMORY_EXTRA = [s.strip() for s in ENV("CHAT_MEMORY_BLOCK", "").split(",") if s.strip()]
CONV_IDLE_S = 5 * 60         # conversation terminée après 5 min sans message
CONV_MAX_S = 30 * 60         # ... ou après 30 min, ou 60 lignes (chat très animé)
CONV_MAX_LINES = 60
CONV_CONTEXT_S = 5 * 60      # messages d'avant l'ouverture repris comme contexte
MAX_MEMORY_CALLS_PER_HOUR = 6
OUTBOX_S = 10 * 60           # une proposition vue dans le chat dans ce délai compte comme envoyée

MIN_INTERVAL_S = 20          # une proposition toutes les 20 s au plus
MAX_PER_HOUR = 20            # 20 propositions par heure glissante
MAX_CALLS_PER_HOUR = 40      # appels au modèle (RIEN compris), pour borner le coût
BOT_MAX_EXCHANGES = 5        # échanges d'affilée avec l'autre bot, puis silence
BOT_SILENCE_S = 15 * 60
BOT_CHAIN_GAP_S = 5 * 60     # au-delà, la conversation avec l'autre bot repart de zéro
BOT_REPLY_P = float(ENV("CHAT_BOT_REPLY_P", "0.3"))   # réponse spontanée à l'autre bot (sans mention)
FOLLOW_UP_S = 90             # un joueur à qui on vient de répondre « nous écrit directement »
PENDING_MAX_AGE_S = 90       # un message plus vieux ne reçoit plus de réponse
HISTORY = 15
CALL_TIMEOUT_S = 60
MAX_LEN = 120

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
    if not name:
        return False
    return re.search(r"(?<![A-Z0-9])" + name_pattern(name) + r"(?![A-Z0-9])", text.upper()) is not None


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


def call_claude(system, user):
    """claude -p sans aucun outil. Renvoie (texte, infos). Lève ToolsNotDisabled si l'initialisation montre
    un outil ou un serveur MCP, RuntimeError pour un échec d'appel."""
    os.makedirs(WORKDIR, exist_ok=True)
    cmd = [CLAUDE, "-p", "--model", MODEL,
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
        raise RuntimeError(f"échec : {(result or {}).get('subtype')} {r.stderr.strip()[:300]}")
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
    if len(lines) > 1:
        return text, flag, "multiline"
    return text, flag, check_text(text)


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
        self.pending = None               # (message, autre_bot)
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
                         "bot_silence_s": BOT_SILENCE_S},
              "last_call": self.last_call, "last_error": self.last_error,
              "memory": {"players": len(self.players.data), "notes": len(self.notes.notes),
                         "conversation_open": self.conv is not None, "calls_1h": len(self.mem_calls),
                         "calls_per_hour": MAX_MEMORY_CALLS_PER_HOUR, "idle_s": CONV_IDLE_S},
              "last_memory": self.last_memory,
              "proposals": list(self.proposals), "calls": list(self.calls), "mem_calls": list(self.mem_calls),
              "bots": self.bots}
        write_json_atomic(os.path.join(OUT, "state.json"), st)

    # --- décision : faut-il répondre ?
    def is_bot(self, name):
        return next((b for b in OTHER_BOTS if same_name(name, b)), None)

    def wants_reply(self, m):
        if m["system"] or not m["from"] or not PSEUDO or same_name(m["from"], PSEUDO):
            return None
        now = self.clock()
        bot = self.is_bot(m["from"])
        if bot:
            b = self.bots.get(bot, {})
            if now < b.get("silence_until", 0):
                return None
            if mentions(m["text"], PSEUDO) or self.rand() < BOT_REPLY_P:
                return bot
            return None
        if mentions(m["text"], PSEUDO):
            return m["from"]
        last = self.replied.get(m["from"].upper())
        if last and now - last < FOLLOW_UP_S:
            return m["from"]
        return None

    def feed(self, m):
        """Un nouveau message du chat."""
        now = self.clock()
        if m.get("sent") or (PSEUDO and same_name(m["from"], PSEUDO)):
            self._own(m, now)
            return
        who = self.wants_reply(m)
        if not m["system"] and (who or self._in_conv(m["from"])):
            self._conv_open(now)
            if not any(memory.player_key(p) == memory.player_key(m["from"]) for p in self.conv["players"]):
                self.conv["players"].append(m["from"])
            self.players.heard(m["from"], m["text"], m["ts"])
            self.players.save()
        self._remember(m, now)
        if who:
            self.pending = (m, bool(self.is_bot(m["from"])), now)

    # --- conversation et mémoire
    def _remember(self, m, now):
        self.history.append(m)
        self.recent.append((now, m))
        if self.conv and not m["system"]:
            self.conv["lines"].append(m)
            self.conv["last"] = now

    def _in_conv(self, name):
        return bool(self.conv) and any(memory.player_key(p) == memory.player_key(name) for p in self.conv["players"])

    def _conv_open(self, now):
        if self.conv is None:
            ctx = [m for t, m in self.recent if now - t <= CONV_CONTEXT_S and not m["system"]][-5:]
            self.conv = {"start": now, "last": now, "lines": ctx, "players": []}

    def _own(self, m, now):
        """Un message du bot vu dans le chat (CHAT_SENT du jeu, ou écho du serveur) : il a vraiment été dit."""
        n = memory.norm(m["text"])
        while self.own_seen and now - self.own_seen[0][0] > 60:
            self.own_seen.popleft()
        if any(x == n for _, x in self.own_seen):
            return                                        # écho d'un message déjà compté
        self.own_seen.append((now, n))
        while self.outbox and now - self.outbox[0][0] > OUTBOX_S:
            self.outbox.popleft()
        for item in list(self.outbox):
            dn = memory.norm(item[1])
            if dn == n or (len(n) >= 20 and (dn.startswith(n) or n.startswith(dn))):
                self.outbox.remove(item)
                self.players.said(item[2], item[1], sent=True, ts=m["ts"])
                self.players.save()
                break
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

    def allowed(self):
        now = self.clock()
        for dq in (self.proposals, self.calls):
            while dq and now - dq[0] > 3600:
                dq.popleft()
        if len(self.proposals) >= MAX_PER_HOUR:
            return "hour_limit"
        if self.proposals and now - self.proposals[-1] < MIN_INTERVAL_S:
            return "interval"
        if len(self.calls) >= MAX_CALLS_PER_HOUR:
            return "calls_limit"
        return None

    def step(self):
        """Traite le message en attente si les limites le permettent. Renvoie le brouillon écrit, ou None."""
        if not self.pending or self.disabled:
            return None
        m, is_bot, seen = self.pending
        now = self.clock()
        if now - seen > PENDING_MAX_AGE_S:
            self.pending = None
            return None
        if self.allowed():
            return None
        self.pending = None
        bot = self.is_bot(m["from"]) if is_bot else None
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
        args = (PSEUDO, history, m, bool(bot), (b or {}).get("count", 0) + 1, BOT_MAX_EXCHANGES)
        mem = self.memory_context(m["from"])
        stats = load_stats()
        r = self._reply_call(system, prompt.user_prompt(*args, stats=stats, memory=mem))
        if r is None:
            return None
        raw, info = r
        text, flag, blocked = parse_output(raw)
        repeat_of = None
        if text and not blocked:
            previous = self.players.jokes(m["from"])
            repeat_of = memory.repeats(text, previous)
            if repeat_of:
                first = text
                r = self._reply_call(system, prompt.user_prompt(*args, stats=stats, memory=mem, retry=first)) \
                    if len(self.calls) < MAX_CALLS_PER_HOUR else None
                if r is not None:
                    raw, info = r
                    text, flag2, blocked = parse_output(raw)
                    flag = flag or flag2
                    repeat_of = memory.repeats(text, previous) if text and not blocked else None
                if r is None and self.disabled:
                    return None
                if repeat_of:
                    blocked = "repeat"
                info = dict(info, first_try=first)
        self.last_call = {"ts": now_iso(now), "to": m["from"], "result": "rien" if text is None else
                          ("bloqué" if blocked else "proposé"), "ms": info.get("ms")}
        append_log(os.path.join(OUT, "agent.log"), {"ts": now_iso(now), "reply_to": m, "raw": str(raw)[:500],
                                                    "text": text, "flag": flag, "blocked": blocked,
                                                    "repeat_of": repeat_of, **info})
        draft = None
        if text is not None or flag:
            did = time.strftime("%Y%m%dT%H%M%S", time.localtime(now)) + "-" + os.urandom(3).hex()
            draft = {"id": did, "ts": now_iso(now), "reply_to": {k: m[k] for k in ("ts", "from", "text")},
                     "text": text or "", "flag": flag, "blocked": blocked, "other_bot": bool(bot),
                     "model": info.get("model")}
            write_json_atomic(os.path.join(OUT, "drafts", f"{did}.json"), draft)
            log(f"proposition {did} pour {m['from']!r}{' bloquée: ' + blocked if blocked else ''}")
            if text and not blocked:
                self.proposals.append(now)
                self.replied[m["from"].upper()] = now
                self.players.said(m["from"], text, sent=False, ts=now_iso(now))
                self.players.save()
                self.outbox.append((now, text, m["from"]))
                if b is not None:
                    b["count"] = b.get("count", 0) + 1
                    b["last"] = now
                    if b["count"] >= BOT_MAX_EXCHANGES:
                        b["silence_until"], b["count"] = now + BOT_SILENCE_S, 0
                        log(f"{BOT_MAX_EXCHANGES} échanges avec l'autre bot : silence {BOT_SILENCE_S // 60} min")
        self.save()
        return draft

    def _reply_call(self, system, user):
        """Un appel pour une réponse ; None (et l'erreur notée) en cas d'échec."""
        self.calls.append(self.clock())
        try:
            r = self.call(system, user)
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


def main():
    if not PSEUDO:
        log("CHAT_PSEUDO absent : l'agent lit le chat mais ne répond à personne")
    agent = Agent()
    tail = Tail(INPUTS)
    for m in tail.start_at_end():
        agent.history.append(m)         # contexte seulement : ni réponse, ni mémoire
    log(f"démarré : modèle {MODEL}, entrée {tail.path}, {len(OTHER_BOTS)} autre(s) bot(s) déclaré(s), "
        f"mémoire : {len(agent.players.data)} joueur(s), {len(agent.notes.notes)} note(s)")
    agent.save()
    last_save = last_prune = 0
    while True:
        for m in tail.new():
            agent.feed(m)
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
