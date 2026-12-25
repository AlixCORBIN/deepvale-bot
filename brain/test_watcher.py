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
    x.last_run_t = time.time()
    x.step()
    assert runs == []                                # fenêtre de 10 s
    x.first_pending -= 11
    x.last_run_t -= 200
    x.step()
    assert runs == [("relais", ["NEW_ITEM", "STUCK", "RELAIS"])]      # sans session : un seul réveil pour tout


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
    old = time.time() - 59 * 60
    os.utime(hb, (old, old))                             # 59 min : la session garde la main
    x.last_run_t = time.time() - 200
    x.first_pending = time.time() - 11
    x.step()
    assert len(runs) == 1
    old = time.time() - 61 * 60
    os.utime(hb, (old, old))                             # muette depuis 61 min : relais, avec les événements en attente
    x.step()
    assert runs[-1] == ("relais", False, ["STUCK", "NEW_ITEM", "RELAIS"])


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


def relais(tmp_path, monkeypatch, result=True):
    """Watcher en relais (aucun battement de cœur) ; `result` : ce que renvoie chaque réveil."""
    x, b = make(tmp_path, monkeypatch)
    runs = []
    monkeypatch.setattr(x, "run", lambda cls, batch, observe=False: runs.append((cls, [e["type"] for _, _, e in batch])) or result)
    return x, b, runs


def tick(x):
    x.last_run_t -= 200
    if x.first_pending:
        x.first_pending -= 11
    x.step()


def test_relais_regulier_et_annonce(tmp_path, monkeypatch):
    x, b, runs = relais(tmp_path, monkeypatch)
    tick(x), tick(x)
    assert runs == [("relais", ["RELAIS"])] and x.relay
    assert len(list((b / "outbox").iterdir())) == 1          # Alix prévenue une seule fois
    x.add({"type": "STUCK", "data": {"recovered": True}})
    tick(x), tick(x)
    assert len(runs) == 1                                    # un événement ordinaire attend le réveil suivant
    x.last_end_t -= w.RELAY_S
    tick(x), tick(x)
    assert runs[1] == ("relais", ["STUCK", "RELAIS"])
    x.add({"type": "LOGIN_REQUIRED", "data": {}})
    tick(x)
    assert runs[2][0] == "critique"                          # un critique n'attend pas
    (b / "control").mkdir()
    (b / "control" / "session_heartbeat").write_text("x")
    x.last_end_t -= w.RELAY_S
    tick(x), tick(x)
    assert len(runs) == 3 and not x.relay                    # la session est revenue : le brain rend la main


def test_quota_epuise_reessaie_sans_rien_perdre(tmp_path, monkeypatch):
    x, b, runs = relais(tmp_path, monkeypatch, result=False)
    x.limit = 0                                              # quota épuisé, heure de retour inconnue
    x.add({"type": "NEW_ITEM", "data": {}})
    tick(x), tick(x)
    assert len(runs) == 1 and x.backoff_s == w.LIMIT_RETRY_S
    for n in range(2, 100):                                  # une journée d'essais : ni plafond, ni délai qui double
        x.next_try = 0
        tick(x)
        assert len(runs) == n and x.backoff_s == w.LIMIT_RETRY_S
    assert x.history == [] and x.fails == 0
    assert {"NEW_ITEM", "RELAIS"} == set(runs[-1][1])        # les événements sont toujours là
    x.limit = time.time() + 120                              # retour du quota dans 2 min : essai juste après
    x.next_try = 0
    tick(x)
    assert 170 < x.backoff_s < 190
    x.limit = None
    monkeypatch.setattr(x, "run", lambda cls, batch, observe=False: True)
    x.next_try = 0
    tick(x)
    assert x.pending == [] and x.backoff_s == 0


def test_echec_hors_quota(tmp_path, monkeypatch):
    x, b, runs = relais(tmp_path, monkeypatch, result=False)
    x.add({"type": "NEW_ITEM", "data": {}})
    tick(x), tick(x)
    for _ in range(4):
        x.next_try = 0
        tick(x)
    assert len(runs) == 5 and x.backoff_s == 1800            # 30 min au plus en relais
    assert len(list((b / "outbox").iterdir())) >= 1 and x.fails == 5
    assert "NEW_ITEM" in runs[-1][1]


def test_detection_du_quota(tmp_path):
    def lim(*evs):
        p = tmp_path / "r.jsonl"
        p.write_text("\n".join(json.dumps(e) for e in evs))
        return w.usage_limit(str(p))
    ok = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "overageStatus": "rejected", "resetsAt": 5}}
    assert lim(ok, {"type": "result", "is_error": False, "result": "the usage limit is fine"}) is None
    assert lim({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 5}}) == 5
    assert lim(ok, {"type": "result", "is_error": True, "result": "You've hit your limit · resets 3pm"}) == 0
    assert lim({"type": "result", "is_error": True, "api_error_status": 429, "result": ""}) == 0
    assert lim({"type": "result", "is_error": True, "result": "API Error: 500"}) is None


def test_commande_du_relais(tmp_path, monkeypatch):
    x, b = make(tmp_path, monkeypatch)
    seen = {}

    def fake(cmd, **kw):
        seen.update(cmd=cmd, timeout=kw["timeout"])
        raise w.subprocess.TimeoutExpired(cmd, 1)
    monkeypatch.setattr(w.subprocess, "run", fake)
    monkeypatch.setattr(w, "RELAY_MODEL", "modele-relais")
    batch = [(0, "relais", {"type": "RELAIS", "data": {}})]
    x.relay = True
    assert x.run("relais", batch) is True                    # coupé par la durée : le réveil suivant reprend
    assert seen["timeout"] == w.RELAY_TIMEOUT_S and "modele-relais" in seen["cmd"] and "tu pilotes SEUL" in seen["cmd"][2]
    op = [(0, "critique", {"type": "OPERATOR_MESSAGE", "data": {"id": "a", "text": "t"}})]
    assert x.run("critique", op) is False                    # un message d'Alix coupé en route sera relu
    x.relay = False
    x.run("ordinaire", batch)
    assert seen["timeout"] == w.RUN_TIMEOUT_S and "modele-relais" not in seen["cmd"]


def test_send_cmd_refuse_si_la_session_est_revenue(tmp_path):
    import subprocess
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "send_cmd.sh"), encoding="utf-8").read()
    b = tmp_path / "bridge"
    (b / "control").mkdir(parents=True)
    (b / "cmd.txt").write_text("")
    sh = tmp_path / "send_cmd.sh"
    sh.write_text(src.replace("/workspace/bridge", str(b)))
    go = lambda: subprocess.run(["sh", str(sh), "resume"], capture_output=True).returncode
    assert go() == 0
    hb = b / "control" / "session_heartbeat"
    hb.write_text("x")
    assert go() == 3                                         # session vivante : rien n'est envoyé
    (b / "control" / "operator_override").write_text("{}")
    assert go() == 0                                         # ordre d'Alix : il passe
    (b / "control" / "operator_override").unlink()
    old = time.time() - 3700
    os.utime(hb, (old, old))
    assert go() == 0
    assert (b / "cmd.txt").read_text() == "resume\n" * 3


def off(tmp_path, monkeypatch, name="BRAIN_OFF"):
    x, b = make(tmp_path, monkeypatch)
    (b / "control").mkdir(exist_ok=True)
    (b / "control" / name).write_text("")
    (b / "inbox" / "done").mkdir(exist_ok=True)
    monkeypatch.setattr(x, "run", lambda *a: (_ for _ in ()).throw(AssertionError("réveil alors que l'IA est coupée")))
    said = []
    monkeypatch.setattr(w, "notify", said.append)
    return x, b, said


def test_ia_coupee_ni_reveil_ni_relais(tmp_path, monkeypatch):
    x, b, said = off(tmp_path, monkeypatch)                  # session muette : c'était le cas du relais
    (b / "control" / "GOAL_REACHED").write_text("{}")        # le repère ne change rien, dans un sens ni dans l'autre
    with open(b / "events.log", "a") as f:
        for t in ("NEED_HUMAN", "GOAL_HIT", "GOAL_REACHED", "GOAL_RESUME", "RELAUNCH_LIMIT", "ADMIN_ALERT"):
            f.write(json.dumps({"type": t, "data": {}}) + "\n")
    for _ in range(3):
        x.step()
    assert not x.pending and not x.history


def test_ia_coupee_reprends_le_minage(tmp_path, monkeypatch):
    x, b, said = off(tmp_path, monkeypatch)
    stop = b / "control" / "admin_stop"
    stop.write_text("{}")
    (b / "inbox" / "1.json").write_text(json.dumps({"id": "1", "text": "salut, ça donne quoi ?"}))
    x.step()
    assert stop.exists() and "IA est coupée" in said[-1] and (b / "inbox" / "done" / "1.json").exists()
    (b / "inbox" / "2.json").write_text(json.dumps({"id": "2", "text": "Reprends le minage."}))
    x.step()
    assert not stop.exists() and "Coupure levée" in said[-1]


def test_ia_coupee_reprends_apres_cinq_relances(tmp_path, monkeypatch):
    x, b, said = off(tmp_path, monkeypatch)
    given = b / "control" / "relances_epuisees"
    given.write_text("{}")
    (b / "control" / "GOAL_REACHED").write_text("{}")
    (b / "inbox" / "1.json").write_text(json.dumps({"id": "1", "text": "reprends le minage"}))
    x.step()
    assert not given.exists() and "Coupure levée" in said[-1]
    assert (b / "control" / "GOAL_REACHED").exists() and (b / "control" / "BRAIN_OFF").exists()      # rien d'autre n'est touché
