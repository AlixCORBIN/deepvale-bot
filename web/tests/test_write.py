"""Tests des écritures : liste blanche, validation, CSRF."""
from test_read import client  # noqa: F401  (fixture)


def H(c, **extra):
    tok = c.get("/api/session").json()["csrf"]
    return {"X-CSRF-Token": tok, "Content-Type": "application/json", **extra}


def test_csrf_obligatoire(client):
    assert client.post("/api/cmd", json={"op": "pause"}).status_code == 403
    r = client.post("/api/cmd", json={"op": "pause"}, headers={"X-CSRF-Token": "faux"})
    assert r.status_code == 403
    assert (client.bridge / "cmd.txt").read_text() == ""


def test_origine_et_type(client):
    assert client.post("/api/cmd", json={"op": "pause"}, headers=H(client, Origin="https://evil.example")).status_code == 403
    h = H(client)
    h["Content-Type"] = "text/plain"
    assert client.post("/api/cmd", content='{"op":"pause"}', headers=h).status_code == 403
    assert client.post("/api/cmd", json={"op": "pause"}, headers=H(client, **{"Sec-Fetch-Site": "cross-site"})).status_code == 403


def test_liste_blanche(client):
    h = H(client)
    for body in ({"op": "click", "arg": "1 2"}, {"op": "hold", "arg": "w 5000"}, {"op": "pause", "arg": "x"},
                 {"op": "move_to", "arg": "secret"}, {"op": "move_to", "arg": "field\nreload"},
                 {"op": "chat", "arg": "salut # reload"}, {"op": "chat", "arg": "a\x07b"}, {"op": "chat", "arg": "a\u202eb"},
                 {"op": "chat", "arg": "x" * 121}, {"op": "chat", "arg": "   "}, {"op": "state", "arg": "MINE"}):
        assert client.post("/api/cmd", json=body, headers=h).status_code == 422, body
    assert (client.bridge / "cmd.txt").read_text() == ""
    for body in ({"op": "pause"}, {"op": "resume"}, {"op": "reload"}, {"op": "move_to", "arg": "sell"},
                 {"op": "chat", "arg": "  bonjour   tout le monde "}):
        assert client.post("/api/cmd", json=body, headers=h).status_code == 200, body
    assert (client.bridge / "cmd.txt").read_text().splitlines() == [
        "pause", "resume", "reload", "move_to sell", "chat bonjour tout le monde"]


def test_stop_et_brain(client):
    h = H(client)
    assert client.post("/api/stop", json={"on": True}, headers=h).json()["stop"] is True
    assert (client.bridge / "control" / "STOP").exists()
    assert (client.bridge / "cmd.txt").read_text() == "pause\n"
    assert client.post("/api/stop", json={"on": False}, headers=h).json()["stop"] is False
    assert not (client.bridge / "control" / "STOP").exists()
    client.post("/api/brain", json={"on": True}, headers=h)
    assert (client.bridge / "control" / "BRAIN_OFF").exists()
    assert client.m.flags()["brain_off"] is True
