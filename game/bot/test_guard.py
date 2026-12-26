"""Coupure admin puis levée, avec le vrai code du bot (guard_tick) et sans jeu."""
import json
import os
import sys
import time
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


class Horloge:
    """time.time du bot, avancée par ses propres sleep : une heure de jeu passe en un instant."""
    def __init__(self, t):
        self.t = t

    def __getattr__(self, n):
        return getattr(time, n)

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


def bot_ecran(tmp_path, monkeypatch, ecrans, resume=True):
    """Le vrai tick() du bot, sans DVM actif, devant une suite d'écrans (noir, menu, jeu) ; le dernier reste affiché."""
    evs, d, clk = [], str(tmp_path), Horloge(2_000_000_000.0)
    monkeypatch.setattr(bot, "event", lambda k, **kw: evs.append(k))
    monkeypatch.setattr(bot, "log", lambda *a: None)
    monkeypatch.setattr(bot, "inp", Muet())
    monkeypatch.setattr(bot, "time", clk)
    monkeypatch.setattr(bot, "stop_requested", lambda: False)
    monkeypatch.setitem(bot.CFG, "frozen_frames", 5)
    monkeypatch.setattr(bot.vision, "frame_signature", lambda img: img)
    b = bot.Bot.__new__(bot.Bot)
    b.PAUSE_FLAG, b.clk, b.evs, b.vus = os.path.join(d, "pf"), clk, evs, []
    b.state, b.state_t0, b.unknown_t, b.unknown_last, b.sigs = "DVM", clk.t - 6 * 3600, 0, 0, []       # l'état du bot date de 6 h
    b.paused, b.problem, b.location, b.was_in_game, b._status_t, b.fails, b.quest = False, None, None, False, 0, 0, None
    b.race = types.SimpleNamespace(s={"phase": "course"}, tick=lambda: None)
    b.goal = types.SimpleNamespace(sample=lambda: None, daily=lambda: None, running=lambda: False, watch=lambda: False)
    b.read_commands = b.write_status = b.opchat_tick = b.chat_tick = lambda *a: None
    b.guard_tick = lambda: False
    b.novelty, b.net, b.bag_pct, b.cycle_t0, b.read_money, b.check_render = Muet(), None, 0, None, lambda img: None, lambda: None
    monkeypatch.setattr(bot.vision, "bag_fill", lambda img: (0, 0.0))
    b.grab = lambda: (b.vus.append(1), clk.sleep(1), ecrans[min(len(b.vus), len(ecrans)) - 1])[2]
    b.in_game = lambda img: img == "jeu"
    b.handle_menus = lambda img: img == "menu" and (clk.sleep(3), True)[1]
    dv = b.dvm = types.SimpleNamespace(active=False, resume={"field": "x"} if resume else None, watchdog=lambda p: None, banned=lambda: ["Amethyst Isle"])

    def try_resume():
        if not b.vus or ecrans[min(len(b.vus), len(ecrans)) - 1] != "jeu":
            return False
        dv.active, dv.resume = True, None
        return True
    dv.try_resume = try_resume
    b.dvm_tick = lambda: clk.sleep(1)
    return b


def test_navigateur_relance_apres_six_heures_sans_pause(tmp_path, monkeypatch):
    """26/12, 14:02 : l'écran noir du navigateur qui se relance mettait en pause aussitôt, et la pause empêchait le clic sur PLAY."""
    b = bot_ecran(tmp_path, monkeypatch, ["noir"] * 12 + ["menu"] * 3 + ["jeu"])
    for _ in range(25):
        b.tick()
    assert b.dvm.active and not b.paused and "UNKNOWN_SCREEN" not in b.evs and not os.path.exists(b.PAUSE_FLAG)


def test_pause_d_ecran_inconnu_levee_des_que_le_menu_revient(tmp_path, monkeypatch):
    b = bot_ecran(tmp_path, monkeypatch, ["noir"] * 60 + ["menu"] * 3 + ["jeu"])
    for _ in range(45):
        b.tick()
    assert b.paused and b.evs.count("UNKNOWN_SCREEN") == 1        # un écran vraiment inconnu plus de 30 s : la pause existe toujours
    for _ in range(40):
        b.tick()
    assert b.dvm.active and not b.paused and "SCREEN_BACK" in b.evs and not os.path.exists(b.PAUSE_FLAG)


def test_rechargement_ne_garde_que_les_pauses_voulues(tmp_path, monkeypatch):
    for why, tient in (("écran inconnu", False), ("écran figé", False), ("commande pause", True), ("LOGIN_REQUIRED", True), ("STOP", True)):
        b = bot_ecran(tmp_path, monkeypatch, ["noir"])
        b.pause(why)                                              # l'ancien processus se met en pause…
        b2 = bot_ecran(tmp_path, monkeypatch, ["noir"])
        b2.restore_pause()                                        # … et le nouveau démarre
        assert b2.paused is tient and os.path.exists(b2.PAUSE_FLAG) is tient and b2.problem == (why if tient else None), why
        b2.unpause()


def test_pause_voulue_jamais_levee_par_un_ecran(tmp_path, monkeypatch):
    b = bot_ecran(tmp_path, monkeypatch, ["menu", "jeu"])
    b.pause("commande pause")
    for _ in range(10):
        b.tick()
    assert b.paused and not b.dvm.active and "SCREEN_BACK" not in b.evs


def test_image_fixe_hors_du_jeu_n_est_pas_un_ecran_fige(tmp_path, monkeypatch):
    b = bot_ecran(tmp_path, monkeypatch, ["noir"], resume=False)
    for _ in range(12):
        b.tick()
    assert not b.paused
    b = bot_ecran(tmp_path, monkeypatch, ["jeu"], resume=False)
    for _ in range(12):
        b.tick()
    assert b.paused and b.problem == "écran figé"
