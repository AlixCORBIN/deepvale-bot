"""deepvale-web : suivi et pilotage du bot Deepvale.

Lit le pont de fichiers (bridge/) partagé avec le bot, en lecture seule sauf quelques chemins :
cmd.txt, inbox/, control/ et operator_notes.md (voir docker-compose.yml). Aucun secret, aucun socket Docker.

Tout texte venant du jeu (chat, pseudos, journaux) est une donnée non fiable : le serveur le transmet en JSON,
la page l'insère uniquement par textContent, jamais comme HTML.
"""
import asyncio
import json
import os
import re
import time
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import actions, chatagent, chatctx, missions, online, security

BRIDGE = Path(os.environ.get("BRIDGE_DIR", "/bridge"))
REPO = Path(os.environ.get("REPO_DIR", "/repo"))
STATIC = Path(__file__).resolve().parent.parent / "static"

TAIL_BYTES = 512_000          # au plus 500 Ko relus à l'ouverture d'un journal
MAX_LINE = 4000               # une ligne de journal plus longue est tronquée
DOCS = {"claude": "CLAUDE.md", "suivi": "SUIVI.md"}
RUN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}$")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
security.install(app)


# ---------------------------------------------------------------- lecture de fichiers
def mtime(p: Path):
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return None


def read_json(p: Path):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def read_text(p: Path, limit=2_000_000):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return None


class Tail:
    """Suit un journal qui grossit et peut tourner (renommage par le bot : nouvel inode)."""

    def __init__(self, path: Path):
        self.path, self.ino, self.pos = path, None, 0

    def _read_from(self, start):
        with open(self.path, "rb") as f:
            st = os.fstat(f.fileno())
            f.seek(start)
            data = f.read()
            self.ino, self.pos = st.st_ino, start + len(data)
        return data

    def initial(self, max_lines):
        try:
            size = self.path.stat().st_size
            data = self._read_from(max(0, size - TAIL_BYTES))
        except OSError:
            return []
        lines = data.decode("utf-8", "replace").splitlines()
        if size > TAIL_BYTES:
            lines = lines[1:]          # première ligne probablement coupée
        return [line[:MAX_LINE] for line in lines[-max_lines:]]

    def new(self):
        try:
            st = self.path.stat()
        except OSError:
            return []
        if st.st_ino != self.ino or st.st_size < self.pos:
            start = 0
        elif st.st_size == self.pos:
            return []
        else:
            start = self.pos
        try:
            data = self._read_from(start)
        except OSError:
            return []
        if not data.endswith(b"\n"):   # ligne en cours d'écriture : on la relira au prochain tour
            cut = data.rfind(b"\n") + 1
            self.pos -= len(data) - cut
            data = data[:cut]
        return [line[:MAX_LINE] for line in data.decode("utf-8", "replace").splitlines()]


def parse_events(lines):
    out = []
    for line in lines:
        try:
            ev = json.loads(line)
            if isinstance(ev, dict):
                out.append(ev)
        except ValueError:
            out.append({"ts": None, "type": "RAW", "data": {"line": line}})
    return out


# ---------------------------------------------------------------- état dérivé
def flags():
    ctl = BRIDGE / "control"
    return {
        "stop": (BRIDGE / "STOP").exists() or (ctl / "STOP").exists(),
        "stop_host": (BRIDGE / "STOP").exists(),
        "stop_ctl": (ctl / "STOP").exists(),
        "brain_off": (BRIDGE / "BRAIN_OFF").exists() or (ctl / "BRAIN_OFF").exists(),
        "brain_off_host": (BRIDGE / "BRAIN_OFF").exists(),
        "writable": {
            "cmd": os.access(BRIDGE / "cmd.txt", os.W_OK),
            "control": os.access(ctl, os.W_OK),
            "inbox": os.access(BRIDGE / "inbox", os.W_OK),
            "notes": os.access(BRIDGE / "operator_notes.md", os.W_OK),
        },
    }


def phase_from_suivi():
    text = read_text(REPO / "SUIVI.md", 20_000) or ""
    m = re.search(r"^- Phase : (.+)$", text, re.M)
    return m.group(1).strip()[:200] if m else None


def bot_config():
    try:
        with open(REPO / "game" / "bot" / "config.yaml", encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


DEFAULT_DESTINATIONS = {"field": "Champ d'améthyste", "sell": "Plateforme de vente"}
DEST_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def destinations():
    """Destinations acceptées par « move_to » : clé « destinations » de la config du bot si elle existe
    (liste de noms ou {nom: libellé}), sinon les deux que le bot connaît aujourd'hui."""
    cfg = bot_config()
    raw = cfg.get("destinations")
    out = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            label = v.get("label") if isinstance(v, dict) else v
            out[str(k)] = str(label or k)[:60]
    elif isinstance(raw, list):
        out = {str(k): DEFAULT_DESTINATIONS.get(str(k), str(k)) for k in raw}
    else:
        out = dict(DEFAULT_DESTINATIONS)
    return {k: v for k, v in out.items() if DEST_NAME.match(k)}


def landmarks():
    """Repères visuels connus (templates) et décalages lus dans la config du bot."""
    lm = bot_config().get("landmarks") or {}
    if not isinstance(lm, dict):
        return {"templates": [], "offsets": {}}
    templates = sorted(k[:-4] for k in lm if isinstance(k, str) and k.endswith("_thr"))
    offsets = {k: v for k, v in lm.items() if isinstance(v, list) and len(v) == 2}
    return {"templates": templates, "offsets": offsets}


def brain_summary():
    st = read_json(BRIDGE / "brain_state.json")
    runs_dir = BRIDGE / "brain_runs"
    runs = []
    try:
        for p in runs_dir.iterdir():
            if p.is_file() and RUN_NAME.match(p.name):
                runs.append((p.stat().st_mtime, p.name, p.stat().st_size))
    except OSError:
        pass
    runs.sort(reverse=True)
    today = time.strftime("%Y-%m-%d")
    today_count = sum(1 for r in runs if time.strftime("%Y-%m-%d", time.localtime(r[0])) == today)
    return {
        "state": st if isinstance(st, dict) else None,
        "runs_today": today_count,
        "runs": [{"name": n, "mtime": m, "size": s} for m, n, s in runs[:50]],
    }


# ---------------------------------------------------------------- pages et API en lecture
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/api/session")
def session():
    return {"csrf": security.CSRF_TOKEN}


@app.get("/api/frame")
def frame():
    p = BRIDGE / "frame.jpg"
    if not p.exists():
        raise HTTPException(404, "Aucune capture")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/doc/{name}")
def doc(name: str):
    if name not in DOCS:
        raise HTTPException(404)
    text = read_text(REPO / DOCS[name])
    if text is None:
        raise HTTPException(404, "Fichier absent")
    return {"name": DOCS[name], "mtime": mtime(REPO / DOCS[name]), "text": text}


@app.get("/api/landmarks")
def api_landmarks():
    return {"destinations": destinations(), **landmarks()}


@app.get("/api/brain/runs/{name}")
def brain_run(name: str):
    if not RUN_NAME.match(name):
        raise HTTPException(400)
    p = BRIDGE / "brain_runs" / name
    if not p.is_file():
        raise HTTPException(404)
    t = Tail(p)
    return {"name": name, "items": parse_run(t.initial(5000))}


def _short(v, n=2000):
    if not isinstance(v, str):
        v = json.dumps(v, ensure_ascii=False)
    return v if len(v) <= n else v[:n] + " […]"


def parse_run(lines):
    """Sortie stream-json de `claude -p` : textes, appels d'outils, résultats, bilan."""
    items = []
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            items.append({"kind": "init", "model": _short(ev.get("model", ""), 80)})
        elif t in ("assistant", "user"):
            content = (ev.get("message") or {}).get("content")
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            for c in content or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "text" and t == "assistant":
                    items.append({"kind": "text", "text": _short(c.get("text", ""), 8000)})
                elif c.get("type") == "tool_use":
                    inp = c.get("input") or {}
                    sent = "cmd.txt" in json.dumps(inp, ensure_ascii=False)
                    items.append({"kind": "command" if sent else "tool", "name": _short(c.get("name", ""), 80),
                                  "input": _short(inp)})
                elif c.get("type") == "tool_result":
                    items.append({"kind": "result", "error": bool(c.get("is_error")),
                                  "text": _short(c.get("content", ""), 1500)})
        elif t == "result":
            items.append({"kind": "final", "subtype": _short(ev.get("subtype", ""), 40),
                          "turns": ev.get("num_turns"), "duration_ms": ev.get("duration_ms"),
                          "cost_usd": ev.get("total_cost_usd"), "text": _short(ev.get("result", ""), 4000)})
    return items


# ---------------------------------------------------------------- flux en direct (SSE)
def sse(kind, data):
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


def thread():
    """Fil opérateur : messages envoyés (inbox/, inbox/done/) et réponses du brain (outbox/)."""
    msgs = []
    for sub, who in (("inbox", "operator"), ("inbox/done", "operator"), ("outbox", "brain")):
        d = BRIDGE / sub
        try:
            files = [p for p in d.iterdir() if p.is_file() and RUN_NAME.match(p.name)
                     and p.suffix in (".json", ".md", ".txt")]
        except OSError:
            continue
        for p in sorted(files)[-200:]:
            if p.suffix == ".json":
                m = read_json(p) or {}
                text, ts = m.get("text"), m.get("ts")
            else:
                text, ts = read_text(p, 20_000), None
            if not isinstance(text, str):
                continue
            if not isinstance(ts, str):
                ts = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(p.stat().st_mtime))
            msgs.append({"id": p.stem, "from": who, "ts": ts, "text": text[:20_000],
                         "done": sub == "inbox/done", "reply_to": m.get("reply_to") if p.suffix == ".json" else None})
    msgs.sort(key=lambda m: m["ts"])
    return msgs[-200:]


def dir_sig(*subs):
    return tuple(mtime(BRIDGE / s) for s in subs)


async def stream_gen(request: Request):
    ev_tail, log_tail = Tail(BRIDGE / "events.log"), Tail(BRIDGE / "log.txt")
    yield "retry: 3000\n\n"
    yield sse("events", {"reset": True, "items": parse_events(ev_tail.initial(3000))})
    yield sse("log", {"reset": True, "lines": log_tail.initial(400)})
    last = {}
    tick = 0
    while True:
        if await request.is_disconnected():
            return
        watch = {
            "status": mtime(BRIDGE / "status.json"),
            "frame": mtime(BRIDGE / "frame.jpg"),
            "detections": mtime(BRIDGE / "detections.json"),
            "flags": json.dumps(flags(), sort_keys=True),
            "thread": dir_sig("inbox", "inbox/done", "outbox"),
            "brain": (dir_sig("brain_runs"), mtime(BRIDGE / "brain_state.json")),
            "docs": (mtime(REPO / "SUIVI.md"), mtime(REPO / "CLAUDE.md"), mtime(BRIDGE / "operator_notes.md")),
            "chatagent": chatagent.signature(),
            "missions": missions.signature(BRIDGE),
            "online": (online.signature(BRIDGE), tick // 30),     # l'âge avance même sans nouveau fichier
        }
        for k, v in watch.items():
            if last.get(k, "∅") == v:
                continue
            last[k] = v
            if k == "status":
                st = read_json(BRIDGE / "status.json")
                yield sse("status", {"status": st, "phase": phase_from_suivi()})
            elif k == "frame" and v:
                yield sse("frame", {"v": str(v)})
            elif k == "detections":
                yield sse("detections", read_json(BRIDGE / "detections.json") if v else None)
            elif k == "flags":
                yield sse("flags", json.loads(v))
            elif k == "thread":
                yield sse("thread", thread())
            elif k == "brain":
                yield sse("brain", brain_summary())
            elif k == "docs":
                yield sse("docs", {"suivi": v[0], "claude": v[1], "notes": None if v[2] is None else str(v[2])})
            elif k == "chatagent":
                yield sse("chatagent", chatagent.agent_state())
            elif k == "missions":
                yield sse("missions", missions.load(BRIDGE))
            elif k == "online":
                yield sse("online", online.load(BRIDGE))
        new_ev = ev_tail.new()
        if new_ev:
            yield sse("events", {"items": parse_events(new_ev)})
        new_log = log_tail.new()
        if new_log:
            yield sse("log", {"lines": new_log})
        tick += 1
        if tick % 15 == 0:
            yield ": ping\n\n"
        await asyncio.sleep(1)


@app.get("/api/stream")
async def stream(request: Request):
    return StreamingResponse(stream_gen(request), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


actions.CTX.update(bridge=BRIDGE, destinations=destinations)
app.include_router(actions.router)
app.include_router(chatagent.router)


@app.get("/api/missions")
def get_missions():
    return missions.load(BRIDGE)


@app.on_event("startup")
async def start_chat_auto():
    app.state.chat_auto = asyncio.create_task(chatagent.auto_loop())
    app.state.chat_ctx = asyncio.create_task(chatctx.loop(BRIDGE))
    app.state.online = asyncio.create_task(online.loop(BRIDGE, chatctx.CTX))
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail if isinstance(exc.detail, str) else "Erreur"}, status_code=exc.status_code)

