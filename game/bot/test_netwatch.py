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


def test_netstate():
    s = netwatch.NetState()
    s.update({"t": "hello", "you": 20, "room": 1, "players": [{"id": 5, "name": "P", "color": "#fff",
              "st": {"n": [1.234, 2, 3.456], "tool": 3}}], "mats": [{"nid": "a", "id": "feather", "k": "1,2"}]})
    s.update({"t": "mat+", "nid": "b", "id": "sunstone", "k": "3,4", "by": 5})
    s.update({"t": "mat-", "nid": "a", "by": 5})
    s.update({"t": "st", "id": 20, "s": {"n": [10, 0, 20]}})
    snap = s.snapshot()
    assert snap["me"]["pos"] == [10, 0, 20] and snap["self_st"] == 1
    assert snap["players"]["5"]["pos"] == [1.23, 2, 3.46]
    assert snap["ground_mats"] == {"sunstone": 1} and snap["mats_taken_by"] == {"5": 1}


def test_client_chat_lignes_nouvelles_et_decalage():
    import netwatch
    a, b, c, d = ("x", "1", None, 0), ("y", "2", None, 0), ("z", "3", None, 0), ("w", "4", None, 0)
    assert netwatch.new_lines([a, b], [a, b, c]) == [c]
    assert netwatch.new_lines([a, b, c], [b, c, d]) == [d]          # tableau plein : décalage
    assert netwatch.new_lines([a, b], [a, b]) == []


def test_client_chat_et_websocket_dedupliques():
    import netwatch
    out = []
    dd = netwatch.ChatDedup(out.append)
    cc = netwatch.ClientChat(0, dd, lambda m: None)
    cc.step([("swordtrooper", "SALUT", "#8fd3f0", 0)])                # historique : rien
    dd({"from": "swordtrooper", "text": "GRO PK TU REPOND PLUS", "src": "ws"})
    n = cc.step([("swordtrooper", "SALUT", "#8fd3f0", 0), ("swordtrooper", "GRO PK TU REPOND PLUS", "#8fd3f0", 0),
                 ("INori", "HELLO", "#8fd3f0", 0), ("", "TOTO JOINED THE GAME", None, 1)])
    assert n == 2 and [e["text"] for e in out] == ["GRO PK TU REPOND PLUS", "HELLO", "TOTO JOINED THE GAME"]
    assert out[1]["src"] == "client" and out[2]["system"] is True


def test_joueurs_en_ligne_depuis_quand():
    st = netwatch.NetState()
    st.update({"t": "hello", "you": 20, "room": 2, "players": [{"id": 20, "name": "alix_claude"}, {"id": 3, "name": "metox"}]})
    st.update({"t": "join", "id": 7, "name": "AutreBot"})
    st.update({"t": "st", "id": 9, "s": {"n": [1, 2, 3]}})            # état sans pseudo : ignoré
    o = st.online()
    assert o["room"] == 2 and o["you"] == "alix_claude"
    names = {p["name"]: p for p in o["players"]}
    assert set(names) == {"metox", "AutreBot"}
    assert names["AutreBot"]["since_exact"] and not names["metox"]["since_exact"]
    st.update({"t": "leave", "id": 7})
    assert [p["name"] for p in st.online()["players"]] == ["metox"]
    assert "pos" not in json.dumps(o)


def test_joueurs_completes_par_le_client():
    st = netwatch.NetState()
    st.update({"t": "join", "id": 7, "name": "AutreBot"})
    st.sync_client([(7, "AutreBot"), (3, "metox")])
    names = {p["name"]: p for p in st.online()["players"]}
    assert set(names) == {"AutreBot", "metox"} and names["AutreBot"]["since_exact"] and not names["metox"]["since_exact"]
    st.sync_client([(3, "metox")])                       # parti sans trame leave vue
    assert [p["name"] for p in st.online()["players"]] == ["metox"]


def test_trame_adj_gardee():
    st = netwatch.NetState()
    st.update({"t": "adj", "rec": {"purple": 86}, "bag": {"purple": 85, "green": 6}, "coins": 0})
    assert st.adjs and st.adjs[0]["bag"] == {"purple": 85, "green": 6}
