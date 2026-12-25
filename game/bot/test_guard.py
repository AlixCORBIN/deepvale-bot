"""Coupure admin puis levée, avec le vrai code du bot (guard_tick) et sans jeu."""
import json
import os
import sys
import types

sys.path.insert(0, "/opt/guard")
for _m in ("mss", "chatgate"):      # absents du conteneur du brain (capture d'écran, filtre du chat) : ce test ne s'en sert pas
    try:
        __import__(_m)
    except ImportError:
        sys.modules[_m] = types.ModuleType(_m)

import bot  # noqa: E402
import dvm  # noqa: E402


class Muet:
    def __getattr__(self, n):
        return lambda *a, **k: None


class Page:
    def eval(self, js, **k):
        return True if "NET.live" in js else 5 if "crits" in js else "object" if js.startswith("typeof") else "0"


def test_coupure_puis_levee_relance_dvm(tmp_path, monkeypatch):
    evs, d = [], str(tmp_path)
    monkeypatch.setattr(bot, "event", lambda k, **kw: evs.append(k))
    monkeypatch.setattr(bot, "log", lambda *a: None)
    monkeypatch.setattr(bot, "inp", Muet())
    monkeypatch.setattr(dvm.time, "sleep", lambda s: None)
    json.dump({"admins": ["Patron"], "devs": []}, open(os.path.join(d, "admins.json"), "w"))
    cls = next(c for c in vars(bot).values() if isinstance(c, type) and hasattr(c, "guard_tick"))
    b, s = cls.__new__(cls), dvm.Supervisor(d, lambda k, **kw: evs.append(k), lambda m: None, cdp=Page())
    b.dvm, b.PAUSE_FLAG, b.state = s, os.path.join(d, "pf"), "DVM"
    b.paused, b.admin_cut, b.gave_up, b.problem, b.admin_why, b.quest, b.fails = False, False, False, None, None, None, 0
    b.pause = lambda *a, **k: setattr(b, "paused", True)
    b.set_state = lambda x: setattr(b, "state", x)
    s.active, s.field = True, "Obsidian Shelf"
    s.go_home = s.ensure = s.save_learned = lambda *a, **k: None

    b.on_chat({"from": "PATRON", "text": "T'AS VU YA CLAUDE QUI JOUE"})
    assert not b.guard_tick() and s.active and not b.paused
    b.on_chat({"from": "PATRON", "text": "ARRETE TON BOT"})
    b.guard_tick()
    assert s.admin_stopped() and b.paused and not s.active
    b.guard_tick()
    assert b.paused and s.resume is None                     # rien ne repart tant que le fichier est là
    os.remove(s.admin_path())
    b.guard_tick()
    assert not b.paused and s.resume["field"] == "Obsidian Shelf"
    assert s.try_resume() and s.active and s.resume is None
    assert [e for e in evs if e.startswith("ADMIN") or e == "DVM_RESUMED"] == ["ADMIN_SAID", "ADMIN_ALERT", "ADMIN_LIFTED", "DVM_RESUMED"]
