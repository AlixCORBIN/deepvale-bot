"""Agent de chat : propositions (Envoyer / Ignorer), mode automatique, aucune double émission."""
import json
import time

import pytest

from test_read import client  # noqa: F401  (fixture)
from test_write import H


def now_iso(dt=0):
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() + dt))


@pytest.fixture()
def chat(client, tmp_path, monkeypatch):
    from app import actions, chatagent
    out, ctl, op = tmp_path / "chat_out", tmp_path / "chat_ctl", tmp_path / "opchat"
    (out / "drafts").mkdir(parents=True)
    (ctl / "decisions").mkdir(parents=True)
    op.mkdir()
    monkeypatch.setattr(chatagent, "OUT", out)
    monkeypatch.setattr(chatagent, "CTL", ctl)
    monkeypatch.setattr(actions, "OPCHAT_DIR", str(op))
    (out / "state.json").write_text(json.dumps({"ts": now_iso(), "running": True, "model": "haiku",
                                                "proposals_1h": 1, "calls_1h": 2, "proposals": [1, 2]}))

    def draft(did, text="salut toi", age=0, **kw):
        d = {"id": did, "ts": now_iso(-age), "reply_to": {"ts": now_iso(-age), "from": "<b>J</b>", "text": "YO BOT"},
             "text": text, "flag": None, "blocked": None, **kw}
        (out / "drafts" / f"{did}.json").write_text(json.dumps(d))
    client.draft, client.out, client.ctl, client.op, client.ca = draft, out, ctl, op, chatagent
    return client


def opchat_texts(c):
    return [json.loads(p.read_text())["text"] for p in sorted(c.op.glob("*.json"))]


def test_etat_et_liste(chat):
    chat.draft("20261216T200000-aaaaaa")
    j = chat.get("/api/chat/agent").json()
    assert j["agent"]["model"] == "haiku" and "proposals" not in j["agent"]
    assert j["auto"] is False and j["writable"] is True
    assert [d["status"] for d in j["drafts"]] == ["pending"]
    assert j["drafts"][0]["reply_to"]["from"] == "<b>J</b>"      # transmis tel quel, échappé par la page


def test_envoyer_une_seule_fois(chat):
    chat.draft("20261216T200000-aaaaaa")
    h = H(chat)
    assert chat.post("/api/chat/draft", json={"id": "20261216T200000-aaaaaa", "action": "send"}).status_code == 403
    r = chat.post("/api/chat/draft", json={"id": "20261216T200000-aaaaaa", "action": "send"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "sent"
    assert opchat_texts(chat) == ["salut toi"]
    r = chat.post("/api/chat/draft", json={"id": "20261216T200000-aaaaaa", "action": "send"}, headers=h)
    assert r.status_code == 409
    assert opchat_texts(chat) == ["salut toi"]
    assert chat.get("/api/chat/agent").json()["drafts"][0]["status"] == "sent"


def test_refus(chat):
    h = H(chat)
    chat.draft("20261216T200001-bbbbbb", age=400)
    chat.draft("20261216T200002-cccccc", blocked="url", text="http://x")
    chat.draft("20261216T200003-dddddd", text="ok # reload")
    for did, code in (("20261216T200001-bbbbbb", 422), ("20261216T200002-cccccc", 422),
                      ("20261216T200003-dddddd", 422), ("../state", 422), ("20261216T200009-ffffff", 404)):
        r = chat.post("/api/chat/draft", json={"id": did, "action": "send"}, headers=h)
        assert r.status_code == code, did
    assert opchat_texts(chat) == []
    assert chat.post("/api/chat/draft", json={"id": "20261216T200001-bbbbbb", "action": "boom"}, headers=h).status_code == 422
    r = chat.post("/api/chat/draft", json={"id": "20261216T200001-bbbbbb", "action": "ignore"}, headers=h)
    assert r.json()["status"] == "ignored"
    st = {d["id"]: d["status"] for d in chat.get("/api/chat/agent").json()["drafts"]}
    assert st == {"20261216T200001-bbbbbb": "ignored", "20261216T200002-cccccc": "blocked",
                  "20261216T200003-dddddd": "pending"}


def test_mode_automatique(chat):
    h = H(chat)
    chat.draft("20261216T195900-000000", text="avant activation", age=30)
    assert chat.post("/api/chat/auto", json={"on": True}, headers=h).json()["auto"] is True
    assert (chat.ctl / "AUTO").exists()
    chat.ca.auto_tick()
    assert opchat_texts(chat) == []                       # créée avant l'activation : jamais envoyée seule
    chat.draft("20261216T200010-111111", text="fraiche")
    chat.draft("20261216T200011-222222", text="je previens mon operateur", flag="signal")
    chat.draft("20261216T200012-333333", text="bloquee", blocked="path")
    assert chat.ca.auto_tick() == ["20261216T200010-111111"]
    assert chat.ca.auto_tick() == []
    assert opchat_texts(chat) == ["fraiche"]
    st = {d["id"]: d["status"] for d in chat.get("/api/chat/agent").json()["drafts"]}
    assert st["20261216T200010-111111"] == "auto_sent" and st["20261216T200011-222222"] == "pending"
    assert chat.post("/api/chat/auto", json={"on": False}, headers=h).json()["auto"] is False
    chat.draft("20261216T200013-444444", text="apres coupure")
    assert chat.ca.auto_tick() == []


def test_memoire_en_lecture_seule(chat, tmp_path, monkeypatch):
    mem = tmp_path / "chat_memory"
    mem.mkdir()
    monkeypatch.setattr(chat.ca, "MEM", mem)
    (mem / "players.json").write_text(json.dumps({"players": {
        "J1": {"name": "J1", "last_seen": "2026-12-17T01:00:00+0100", "messages": 3, "tone": "troll",
               "topics": {"argent": 2, "bot": 1}, "recent": [{"ts": "x", "who": "lui", "text": "<img src=x>"}],
               "jokes": [{"ts": "x", "text": "tête de raclette", "sent": True}]},
        "J2": {"name": "J2", "last_seen": "2026-12-17T02:00:00+0100", "tone": "pas un ton", "messages": "x"},
        "MAUVAIS": "pas un dict"}}))
    (mem / "notes.md").write_text("# Mémoire\n\n## Résumé des anciennes notes\n\n- J1 est le rival du bot\n\n"
                                  "## Notes (date | joueur | note)\n\n- 2026-12-17 01:05 | J1 | J1 appelle le bot pioche\n"
                                  "ligne libre ignorée\n")
    m = chat.get("/api/chat/agent").json()["memory"]
    assert m["available"] and [p["name"] for p in m["players"]] == ["J2", "J1"]
    j2, j1 = m["players"]
    assert j2["tone"] is None and j2["messages"] == 0
    assert j1["topics"][0] == {"name": "argent", "n": 2} and j1["recent"][0]["text"] == "<img src=x>"
    assert m["old"] == ["J1 est le rival du bot"] and m["notes"][0]["who"] == "J1" and len(m["notes"]) == 1
    # aucune route n'écrit la mémoire
    assert not any("memory" in r.path for r in chat.ca.router.routes)


def test_texte_deja_en_file_refuse(chat):
    h = H(chat)
    r = chat.post("/api/cmd", json={"op": "chat", "arg": "moi je pue ? c'est ton écran"}, headers=h)
    assert r.status_code == 200
    r = chat.post("/api/cmd", json={"op": "chat", "arg": "Moi je pue ?  c'est ton écran"}, headers=h)
    assert r.status_code == 409 and "déjà déposé" in r.text
    # la proposition de l'agent au même texte ne part pas non plus en double
    chat.draft("20261216T200000-bbbbbb", text="moi je pue ? c'est ton écran")
    r = chat.post("/api/chat/draft", json={"id": "20261216T200000-bbbbbb", "action": "send"}, headers=h)
    assert r.status_code == 409
    assert opchat_texts(chat) == ["moi je pue ? c'est ton écran"]
    assert chat.post("/api/cmd", json={"op": "chat", "arg": "autre chose"}, headers=h).status_code == 200


def test_tirages_de_bienvenue(chat):
    st = json.loads((chat.out / "state.json").read_text())
    st.update(greet_p=0.2, greet_draws=[{"ts": now_iso(), "player": "<b>BOB</b>", "roll": 0.12, "p": 0.2,
                                         "result": "gagné", "outcome": "proposé"}, "pas un dict"])
    (chat.out / "state.json").write_text(json.dumps(st))
    chat.draft("20261216T200000-cccccc", kind="greet", draw={"roll": 0.12, "p": 0.2})
    j = chat.get("/api/chat/agent").json()
    assert j["greet"]["p"] == 0.2 and j["greet"]["draws"] == [
        {"ts": j["greet"]["draws"][0]["ts"], "player": "<b>BOB</b>", "roll": 0.12, "p": 0.2, "result": "gagné",
         "outcome": "proposé"}]
    d = j["drafts"][0]
    assert d["kind"] == "greet" and d["draw"] == {"roll": 0.12, "p": 0.2}


def _chat_event(client, frm, text, age=60):
    from app import actions
    ts = now_iso(-age)
    p = actions.CTX["bridge"] / "events.log"
    with open(p, "a") as f:
        f.write(json.dumps({"ts": ts, "type": "CHAT", "data": {"from": frm, "text": text}}) + "\n")
    return {"ts": ts, "from": frm, "text": text}


def test_repondre_sur_demande(chat, tmp_path, monkeypatch):
    from app import chatctx
    monkeypatch.setattr(chatctx, "CTX", tmp_path / "ctx")
    (tmp_path / "ctx").mkdir()
    st = json.loads((chat.out / "state.json").read_text())
    st["pseudo"] = "MON_BOT"
    (chat.out / "state.json").write_text(json.dumps(st))
    m = _chat_event(chat, "JOUEUR", "j'ai perdu")
    h = H(chat)
    body = dict(m, hint="vanne-le sur sa défaite")
    assert chat.post("/api/chat/ask", json=body).status_code == 403              # même porte que opchat
    r = chat.post("/api/chat/ask", json=body, headers=h)
    assert r.status_code == 200
    req = json.loads((tmp_path / "ctx" / "requests" / f"{r.json()['id']}.json").read_text())
    assert req["from"] == "JOUEUR" and req["hint"] == "vanne-le sur sa défaite" and req["asked_at"]
    # contrôles
    assert chat.post("/api/chat/ask", json=dict(m, text="inventé"), headers=h).status_code == 404
    assert chat.post("/api/chat/ask", json=dict(m, hint="x" * 101), headers=h).status_code == 422
    old = _chat_event(chat, "JOUEUR", "vieux", age=31 * 60)
    assert chat.post("/api/chat/ask", json=old, headers=h).status_code == 422
    mine = _chat_event(chat, "mon_bot", "moi")
    assert chat.post("/api/chat/ask", json=mine, headers=h).status_code == 422
    # la réponse produite part sans clic, même hors mode automatique ; une réponse bloquée ou signalée reste
    chat.draft("20261217T104000-aaaaaa", text="JOUEUR t'as perdu frr", kind="asked", hint="vanne-le")
    chat.draft("20261217T104001-bbbbbb", text="", kind="asked", blocked="ligne rouge", refusal="raison")
    chat.draft("20261217T104002-cccccc", text="signalé", kind="asked", flag="signal")
    assert chat.ca.ask_tick() == ["20261217T104000-aaaaaa"]
    assert opchat_texts(chat) == ["JOUEUR t'as perdu frr"]
    assert chat.ca.ask_tick() == []
    d = {x["id"]: x for x in chat.get("/api/chat/agent").json()["drafts"]}
    assert d["20261217T104001-bbbbbb"]["refusal"] == "raison" and d["20261217T104000-aaaaaa"]["hint"] == "vanne-le"


def test_modele_affiche(chat):
    chat.draft("20261218T100000-aaaaaa", model="claude-sonnet-5-5", kind="bot_open")
    chat.draft("20261218T100001-bbbbbb", model="<b>x</b>")
    d = {x["id"]: x for x in chat.get("/api/chat/agent").json()["drafts"]}
    assert d["20261218T100000-aaaaaa"]["model"] == "claude-sonnet-5-5" and d["20261218T100000-aaaaaa"]["kind"] == "bot_open"
    assert d["20261218T100001-bbbbbb"]["model"] is None


def test_consigne_operateur(chat, tmp_path, monkeypatch):
    import json as _j
    from app import chatagent, chatctx
    monkeypatch.setattr(chatctx, "CTX", tmp_path / "ctx")
    (tmp_path / "ctx").mkdir()
    h = H(chat)
    assert chat.post("/api/chat/directive", json={"text": "x"}).status_code == 403   # même chemin de confiance
    r = chat.post("/api/chat/directive", json={"text": "  sois  amical, amis entre IA ", "scope": "claude"}, headers=h)
    assert r.status_code == 200
    d = _j.loads((chatagent._ctx_dir() / "directive.json").read_text())
    assert d["text"] == "sois amical, amis entre IA" and d["scope"] == "claude" and d["id"].startswith("dir-")
    v = chat.get("/api/chat/agent").json()["directive"]
    assert v["text"] == "sois amical, amis entre IA"
    assert chat.post("/api/chat/directive", json={"text": "x" * 301}, headers=h).status_code == 422
    assert chat.post("/api/chat/directive", json={"text": "ok", "scope": "admin"}, headers=h).status_code == 422
    assert chat.post("/api/chat/directive", json={"text": "a\u0007b"}, headers=h).status_code == 422
    assert chat.post("/api/chat/directive", json={"text": ""}, headers=h).status_code == 200
    assert not (chatagent._ctx_dir() / "directive.json").exists()
    assert chat.get("/api/chat/agent").json()["directive"] is None
