"""Tests de lecture : à lancer dans un conteneur jetable (voir web/README.md)."""
import json
import os

import pytest


@pytest.fixture()
def client(tmp_path, monkeypatch):
    bridge, repo = tmp_path / "bridge", tmp_path / "repo"
    (bridge / "control").mkdir(parents=True)
    (bridge / "inbox").mkdir()
    (repo / "game" / "bot").mkdir(parents=True)
    (bridge / "cmd.txt").write_text("")
    (bridge / "operator_notes.md").write_text("# Notes\n")
    (bridge / "status.json").write_text(json.dumps({"ts": "2026-12-16T12:00:00+0100", "state": "MINE"}))
    (bridge / "events.log").write_text(
        json.dumps({"ts": "2026-12-16T12:00:00+0100", "type": "CHAT",
                    "data": {"from": "<img src=x onerror=alert(1)>", "text": "<script>"}}) + "\n")
    (repo / "SUIVI.md").write_text("# Suivi\n- Phase : 5 (boucle)\n")
    (repo / "CLAUDE.md").write_text("# Mémoire\n")
    (repo / "game" / "bot" / "config.yaml").write_text("landmarks:\n  stones_thr: 0.75\n  stones_west: [-60, -5]\n")
    monkeypatch.setenv("BRIDGE_DIR", str(bridge))
    monkeypatch.setenv("REPO_DIR", str(repo))
    monkeypatch.setenv("WEB_ALLOWED_HOSTS", "testserver")
    import importlib
    import app.security
    import app.actions
    import app.main
    importlib.reload(app.security)
    importlib.reload(app.actions)
    m = importlib.reload(app.main)
    from fastapi.testclient import TestClient
    c = TestClient(m.app)
    c.bridge, c.repo, c.m = bridge, repo, m
    return c


def test_index_et_entetes(client):
    r = client.get("/")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe" not in csp


def test_hote_refuse(client):
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 421


def test_docs_liste_fermee(client):
    assert client.get("/api/doc/claude").json()["text"].startswith("# Mémoire")
    assert client.get("/api/doc/..%2F..%2Fetc%2Fpasswd").status_code == 404
    assert client.get("/api/doc/env").status_code == 404


def test_runs_nom_valide(client):
    assert client.get("/api/brain/runs/..%2Fstatus.json").status_code in (400, 404)
    runs = client.bridge / "brain_runs"
    runs.mkdir()
    (runs / "r1.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Je regarde"},
                                                      {"type": "tool_use", "name": "Bash",
                                                       "input": {"command": "echo pause >> /bridge/cmd.txt"}}]}},
        {"type": "result", "subtype": "success", "num_turns": 2, "result": "fini"}]) + "\n")
    items = client.get("/api/brain/runs/r1.jsonl").json()["items"]
    assert [i["kind"] for i in items] == ["text", "command", "final"]


def test_landmarks(client):
    j = client.get("/api/landmarks").json()
    assert set(j["destinations"]) == {"field", "sell"}
    assert j["templates"] == ["stones"]


def test_tail_rotation(client, tmp_path):
    p = tmp_path / "x.log"
    p.write_text("a\nb\n")
    t = client.m.Tail(p)
    assert t.initial(10) == ["a", "b"]
    with open(p, "a") as f:
        f.write("c\nd")              # « d » pas encore terminé
    assert t.new() == ["c"]
    with open(p, "a") as f:
        f.write("\n")
    assert t.new() == ["d"]
    os.rename(p, tmp_path / "x.log.1")
    p.write_text("e\n")
    assert t.new() == ["e"]
