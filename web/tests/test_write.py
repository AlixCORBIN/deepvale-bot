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


def test_liste_blanche(client, tmp_path, monkeypatch):
    import json
    from app import actions
    monkeypatch.setattr(actions, "OPCHAT_DIR", str(tmp_path))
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
    assert (client.bridge / "cmd.txt").read_text().splitlines() == ["pause", "resume", "reload", "move_to sell"]
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1 and not list(tmp_path.glob(".*"))
    assert json.loads(files[0].read_text())["text"] == "bonjour tout le monde"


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


def test_message_inbox(client):
    h = H(client)
    assert client.post("/api/messages", json={"text": "  "}, headers=h).status_code == 422
    assert client.post("/api/messages", json={"text": "a\x1bb"}, headers=h).status_code == 422
    j = client.post("/api/messages", json={"text": "Va vendre\npuis attends"}, headers=h).json()
    files = list((client.bridge / "inbox").iterdir())
    assert [f.name for f in files] == [j["id"] + ".json"]
    import json
    m = json.loads(files[0].read_text())
    assert m["text"] == "Va vendre\npuis attends" and m["type"] == "OPERATOR_MESSAGE"
    (client.bridge / "outbox").mkdir()
    (client.bridge / "outbox" / "r1.json").write_text(json.dumps({"ts": "2099-01-01T00:00:00+0100", "text": "<b>ok</b>",
                                                                  "reply_to": j["id"]}))
    th = client.m.thread()
    assert [x["from"] for x in th] == ["operator", "brain"] and th[1]["text"] == "<b>ok</b>"


def test_notes(client):
    h = H(client)
    g = client.get("/api/notes").json()
    assert g["text"] == "# Notes\n"
    p = client.bridge / "operator_notes.md"
    ino = p.stat().st_ino
    r = client.put("/api/notes", json={"text": "# Notes\nDon autorisé : non", "base_mtime": g["mtime"]}, headers=h)
    assert r.status_code == 200
    assert p.read_text() == "# Notes\nDon autorisé : non\n" and p.stat().st_ino == ino
    r = client.put("/api/notes", json={"text": "x", "base_mtime": g["mtime"]}, headers=h)
    assert r.status_code == 409


def test_notes_mtime_en_texte(client):
    """Bug du 2026-12-17 : la date en nanosecondes (19 chiffres) arrondie par JavaScript -> 409 à chaque fois."""
    import os
    h = H(client)
    p = client.bridge / "operator_notes.md"
    os.utime(p, ns=(1797420499725157630, 1797420499725157630))   # valeur réelle, non représentable en double
    g = client.get("/api/notes").json()
    assert g["mtime"] == "1797420499725157630" and isinstance(g["mtime"], str)
    assert int(float(g["mtime"])) != int(g["mtime"])                # ce que faisait le navigateur
    texte = "# Notes\nswordtrooper est le compte d'Alix. Dons : non.\nAccents é à ç, tiret — et « guillemets ».\n"
    r = client.put("/api/notes", json={"text": texte, "base_mtime": g["mtime"]}, headers=h)
    assert r.status_code == 200 and isinstance(r.json()["mtime"], str)
    assert p.read_text() == texte
    # deuxième enregistrement avec la date renvoyée : pas de conflit
    r = client.put("/api/notes", json={"text": texte + "suite\n", "base_mtime": r.json()["mtime"]}, headers=h)
    assert r.status_code == 200
    # vrai conflit : message lisible (detail) affiché par l'interface
    r = client.put("/api/notes", json={"text": "x", "base_mtime": g["mtime"]}, headers=h)
    assert r.status_code == 409 and "ont changé" in r.json()["error"]


def test_notes_lecture_seule_explique(client, monkeypatch):
    import os
    monkeypatch.setattr(os, "access", lambda p, m: False)
    j = client.get("/api/notes").json()
    assert j["writable"] is False and j["readonly_reason"]
