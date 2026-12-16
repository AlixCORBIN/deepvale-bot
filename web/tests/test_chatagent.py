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
