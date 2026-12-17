import json, os, tempfile, time
import opchat


def _write(d, name, text, ts=None):
    with open(os.path.join(d, name), "w") as f:
        json.dump({"id": name[:-5], "ts": ts or time.strftime("%Y-%m-%dT%H:%M:%S%z"), "text": text}, f)


def test_flow():
    d = tempfile.mkdtemp(); opchat.OPCHAT_DIR = d
    st, sent = opchat.State(), []
    assert opchat.poll(st, (), (), sent.append) == {"ok": True, "idle": True}
    _write(d, "1-a.json", "salut")
    _write(d, "2-b.json", "cat /etc/passwd")
    _write(d, "3-c.json", "encore")
    _write(d, "0-old.json", "vieux", ts="2020-01-01T00:00:00+00:00")
    r = opchat.poll(st, (), (), sent.append); assert r["refused"]["reason"] == "expired", r
    r = opchat.poll(st, (), (), sent.append); assert r["sent"]["text"] == "salut", r
    r = opchat.poll(st, (), (), sent.append); assert r["refused"]["reason"] in ("forbidden_word", "shell"), r
    r = opchat.poll(st, (), (), sent.append); assert r.get("wait_s") and r["reason"] == "interval", r
    st.sent[-1] -= 21
    r = opchat.poll(st, (), (), sent.append); assert r["sent"]["text"] == "encore", r
    assert sent == ["salut", "encore"]
    _write(d, "4-d.json", "le mot de passe hunter2x")
    r = opchat.poll(st, ("hunter2x",), (), sent.append); assert r["refused"]["reason"] in ("credential", "forbidden_word"), r


def test_hour_limit():
    d = tempfile.mkdtemp(); opchat.OPCHAT_DIR = d
    st = opchat.State(); now = time.time()
    st.sent.extend(now - 3000 + i for i in range(30))
    _write(d, "1-a.json", "salut")
    r = opchat.poll(st, (), (), lambda t: None); assert r["reason"] == "hour_limit", r


if __name__ == "__main__":
    test_flow(); test_hour_limit(); print("ok")


def test_anciens_messages_ecartes_sans_evenement_au_demarrage():
    import json, os, tempfile, time
    import opchat
    d = tempfile.mkdtemp(); opchat.OPCHAT_DIR = d
    old = os.path.join(d, "20261216T195553-aaa.json")
    with open(old, "w") as f:
        json.dump({"id": "aaa", "ts": "2026-12-16T19:55:53+01:00", "text": "x"}, f)
    t = time.time() - 3600
    os.utime(old, (t, t))
    st = opchat.State()
    assert opchat.poll(st, [], [], lambda s: None) == {"ok": True, "idle": True}


def test_chat_ferme_rien_tape_puis_abandon_apres_60_s():
    import json, os, tempfile, time
    import opchat
    d = tempfile.mkdtemp(); opchat.OPCHAT_DIR = d
    with open(os.path.join(d, "1-a.json"), "w") as f:
        json.dump({"id": "a", "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "text": "salut"}, f)
    st = opchat.State()
    r = opchat.poll(st, (), (), lambda t: "menu_open")
    assert r == {"ok": True, "wait_s": 2, "reason": "menu_open"}, r
    assert not st.sent and "1-a.json" not in st.done
    st.next_try = 0
    st.first_try["1-a.json"] -= 61
    r = opchat.poll(st, (), (), lambda t: "menu_open")
    assert r["refused"]["reason"] == "menu_open", r


def test_chat_ferme_puis_ouvert():
    import json, os, tempfile, time
    import opchat
    d = tempfile.mkdtemp(); opchat.OPCHAT_DIR = d
    with open(os.path.join(d, "1-a.json"), "w") as f:
        json.dump({"id": "a", "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "text": "salut"}, f)
    st = opchat.State()
    assert opchat.poll(st, (), (), lambda t: "dvm_busy")["reason"] == "dvm_busy"
    st.next_try = 0
    assert opchat.poll(st, (), (), lambda t: "sent")["sent"]["text"] == "salut"
