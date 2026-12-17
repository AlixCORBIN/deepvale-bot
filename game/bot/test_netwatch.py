"""Lecture des trames websocket reçues (sans réseau : charges utiles synthétiques au format observé par Alix)."""
import json

import netwatch


def test_messages():
    assert netwatch.messages('{"t":"st"}') == [{"t": "st"}]
    assert netwatch.messages('[{"t":"a"},{"t":"b"},3]') == [{"t": "a"}, {"t": "b"}]
    assert netwatch.messages("pas du json") == []
    assert netwatch.messages("42") == []


def test_chat_joueur_et_systeme():
    ev = netwatch.chat_event({"t": "chat", "id": 7, "name": "PlayerOne", "color": "#3ee0e0", "text": "salut"})
    assert ev["from"] == "PlayerOne" and ev["text"] == "salut" and ev["src"] == "ws"
    ev = netwatch.chat_event({"t": "chat", "id": 8, "name": "", "text": "X joined the game", "sys": True})
    assert ev["from"] == "" and ev["system"] is True
    assert netwatch.chat_event({"t": "st"}) is None
    assert netwatch.chat_event({"t": "chat", "name": "A", "text": ""}) is None


def test_dedup_par_id_et_compteurs(tmp_path):
    got = []
    n = netwatch.NetWatch(0, got.append, lambda m: None, sample_dir=str(tmp_path))
    frame = json.dumps({"t": "chat", "id": 1, "name": "A", "text": "x"})
    n.handle_payload(frame)
    n.handle_payload(frame)
    n.handle_payload(json.dumps([{"t": "st", "x": 1}, {"t": "mat+", "k": "wood", "n": 2}]))
    assert len(got) == 1 and n.counts == {"chat": 2, "st": 1, "mat+": 1}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["mat+.jsonl", "st.jsonl"]   # pas d'échantillon de chat


def test_masquage_des_champs_sensibles():
    r = netwatch.redact({"t": "hello", "cid": "c1", "token": "abc", "user": {"Password": "x", "name": "n"}, "sessionId": 3})
    assert r["token"] == r["sessionId"] == r["cid"] == "<masqué>"
    assert r["user"]["Password"] == "<masqué>" and r["user"]["name"] == "n"
