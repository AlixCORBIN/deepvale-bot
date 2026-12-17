import chatgate


def test_echec_ferme():
    assert chatgate.blocked(None) == "unverifiable"
    assert chatgate.blocked({"mine": False}) == "unverifiable"
    assert chatgate.blocked({"mine": True, "menus": 1}) == "menu_open"
    assert chatgate.blocked({"mine": True, "menus": 0, "dvm": "vente"}) == "dvm_busy"
    assert chatgate.blocked({"mine": True, "menus": 0, "dvm": "farm"}) is None
    assert not chatgate.is_open({"mine": True, "open": True, "focused": False})
    assert chatgate.is_open({"mine": True, "open": True, "focused": True})


def test_state_illisible():
    def boom(_):
        raise RuntimeError("pas de page")
    assert chatgate.state(boom) is None


class Gate:
    def __init__(self, blocked=None, opened=True):
        self.b, self.o = blocked, opened

    def state(self):
        return {}

    def blocked(self, st):
        return self.b

    def is_open(self, st):
        return self.o


def test_send_chat_ne_tape_rien_si_chat_ferme(monkeypatch):
    import guardd
    calls = []
    monkeypatch.setattr(guardd.login, "_xdo", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(guardd.time, "sleep", lambda s: None)
    assert guardd.send_chat("salut", Gate(blocked="menu_open")) == "menu_open" and calls == []
    assert guardd.send_chat("salut", Gate(opened=False)) == "menu_open" and calls == [("key", "t")]
    calls.clear()
    assert guardd.send_chat("salut", Gate()) == "sent"
    assert [c[0] for c in calls] == ["key", "type", "key"]
