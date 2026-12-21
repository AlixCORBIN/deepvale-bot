"""Tests du watcher (sans lancer Claude)."""
import json
import os
import time

import watcher as w


def make(tmp_path, monkeypatch):
    b = tmp_path / "bridge"
    (b / "inbox").mkdir(parents=True)
    for k, v in {"BRIDGE": b, "EVENTS": b / "events.log", "STATUS": b / "status.json",
                 "STATE": b / "brain_state.json", "RUNS": b / "brain_runs", "INBOX": b / "inbox",
                 "HEARTBEAT": b / "control" / "session_heartbeat"}.items():      # le vrai mettrait le watcher en observation
        monkeypatch.setattr(w, k, str(v))
    (b / "events.log").write_text("")
    return w.Watcher(), b


def test_classes():
    assert w.classify({"type": "OPERATOR_MESSAGE"}) == "critique"
    assert w.classify({"type": "STUCK", "data": {"recovered": False}}) == "critique"
    assert w.classify({"type": "STUCK", "data": {"recovered": True}}) == "ordinaire"
    assert w.classify({"type": "NEW_ITEM"}) == "prioritaire"
    assert w.classify({"type": "CHAT"}) is None
    assert w.classify({"type": "SOLD"}) is None
    assert w.classify({"type": "PAUSED", "data": {"reason": "brain_test"}}) == "ordinaire"
    assert w.classify({"type": "PAUSED", "data": {}}) is None


def test_quotas(tmp_path, monkeypatch):
    x, _ = make(tmp_path, monkeypatch)
    t = time.time()
    x.history = [(t - 60, "ordinaire")] * w.PER_HOUR
    assert x.allowed("ordinaire")[0] is False
    ok, _, as_ = x.allowed("prioritaire")
    assert ok and as_ == "prioritaire"              # quota supplémentaire des nouveautés
    x.history += [(t - 30, "prioritaire")] * w.PRIO_PER_HOUR
    assert x.allowed("prioritaire")[0] is False
    assert x.allowed("critique")[0] is True
    x.history += [(t - 10, "critique")] * w.CRIT_PER_HOUR
    assert x.allowed("critique")[0] is False


def test_debounce_et_lot(tmp_path, monkeypatch):
    x, b = make(tmp_path, monkeypatch)
    runs = []
    monkeypatch.setattr(x, "run", lambda cls, batch, observe=False: runs.append((cls, [e["type"] for _, _, e in batch])) or True)
    with open(b / "events.log", "a") as f:
        for t in ("SOLD", "NEW_ITEM", "STUCK", "CHAT"):
            f.write(json.dumps({"ts": "x", "type": t, "data": {}}) + "\n")
    x.last_run_t = time.time()                       # pas de réveil périodique
    x.step()
    assert runs == []                                # fenêtre de 10 s
    x.first_pending -= 11
    x.last_run_t -= 200
    x.step()
    assert runs == [("prioritaire", ["NEW_ITEM", "STUCK"])]


def test_message_alix(tmp_path, monkeypatch):
    x, b = make(tmp_path, monkeypatch)
    (b / "inbox" / "20261216T120000-abc.json").write_text(json.dumps({"id": "abc", "text": "Bonjour"}))
    ctxs = []
    monkeypatch.setattr(x, "run", lambda cls, batch, observe=False: ctxs.append(x.context(cls, batch)) or True)
    x.last_run_t = time.time() - 200
    x.step()
    x.first_pending -= 11
    x.step()
    assert "MESSAGE D'ALIX" in ctxs[0] and "Bonjour" in ctxs[0]
    assert (b / "inbox" / "done" / "20261216T120000-abc.json").exists()
    assert sum('"OPERATOR_MESSAGE"' in l for l in (b / "events.log").read_text().splitlines()) == 1


def test_brain_off(tmp_path, monkeypatch):
    x, b = make(tmp_path, monkeypatch)
    (b / "BRAIN_OFF").write_text("")
    runs = []
    monkeypatch.setattr(x, "run", lambda *a: runs.append(a) or True)
    x.add({"type": "LOGIN_REQUIRED", "data": {}})
    x.first_pending -= 11
    x.last_run_t = time.time() - 200
    x.step()
    assert runs == []


def test_session_active_bloque_le_pilotage(tmp_path, monkeypatch):
    x, b = make(tmp_path, monkeypatch)
    (b / "control").mkdir()
    hb = b / "control" / "session_heartbeat"
    monkeypatch.setattr(w, "HEARTBEAT", str(hb))
    hb.write_text("x")
    runs = []
    monkeypatch.setattr(x, "run", lambda cls, batch, observe=False: runs.append((cls, observe,
                        [e["type"] for _, _, e in batch])) or True)
    x.last_run_t = time.time() - 200
    x.add({"type": "STUCK", "data": {"recovered": True}})
    x.add({"type": "NEW_ITEM", "data": {}})
    x.first_pending -= 11
    x.step()
    assert runs == []                                    # la session pilote : rien ne part
    x.add({"type": "LOGIN_REQUIRED", "data": {}})
    x.step()
    assert runs == [("critique", True, ["LOGIN_REQUIRED"])]   # critique en observation seulement
    assert len(x.pending) == 2
    old = time.time() - 31 * 60
    os.utime(hb, (old, old))                             # battement arrêté depuis 31 min : relève
    x.last_run_t = time.time() - 200
    x.first_pending = time.time() - 11
    x.step()
    assert runs[-1][1] is False and sorted(runs[-1][2]) == ["NEW_ITEM", "STUCK"]


def test_ordre_alix_pilotage_meme_session_active(tmp_path, monkeypatch):
    x, b = make(tmp_path, monkeypatch)
    (b / "control").mkdir()
    hb = b / "control" / "session_heartbeat"
    monkeypatch.setattr(w, "HEARTBEAT", str(hb))
    hb.write_text("x")
    seen = []
    def fake_run(cls, batch, observe=False):
        seen.append((observe, os.path.exists(b / "control" / "operator_override"),
                     json.loads((b / "control" / "operator_override").read_text())["order"]))
        return True
    monkeypatch.setattr(x, "run", fake_run)
    x.last_run_t = time.time() - 200
    x.add({"type": "OPERATOR_MESSAGE", "data": {"id": "a1", "text": "va voir le leaderboard"}})
    x.first_pending -= 11
    x.step()
    assert seen == [(False, True, "va voir le leaderboard")]          # pilotage, verrou posé pendant le réveil
    assert not (b / "control" / "operator_override").exists()         # retiré après


def test_ordre_alix_hors_quota(tmp_path, monkeypatch):
    x, b = make(tmp_path, monkeypatch)
    runs = []
    monkeypatch.setattr(x, "run", lambda cls, batch, observe=False: runs.append(cls) or True)
    now = time.time()
    x.history = [(now - 600 + i, "critique") for i in range(w.CRIT_PER_HOUR)]   # plafond critique atteint
    x.last_run_t = now - 200
    x.add({"type": "OPERATOR_MESSAGE", "data": {"id": "a2", "text": "ordre"}})
    x.first_pending -= 11
    x.step()
    assert runs == ["critique"]


def test_stalled_reveille_le_brain_meme_en_session(tmp_path, monkeypatch):
    x, b = make(tmp_path, monkeypatch)
    monkeypatch.setattr(w, "session_active", lambda: True)
    runs = []
    monkeypatch.setattr(x, "run", lambda cls, batch, observe=False: runs.append((cls, observe)) or True)
    with open(b / "events.log", "a") as f:
        f.write(json.dumps({"ts": "x", "type": "STALLED", "data": {"what": "income"}}) + "\n")
    x.last_run_t = time.time() - 200
    x.step()
    x.first_pending -= 11
    x.step()
    assert runs == [("critique", True)]
