"""Tests du superviseur DVM : liste blanche des commandes, arguments, garde-fous, SHOP_CHECK (sans navigateur)."""
import json
import os
import tempfile
import time

import pytest

import dvm


def test_build_rejects_free_text_and_unknown_options():
    for op, args in [("dvm_eval", ["1"]), ("dvm_set", ["coins", "999999"]), ("dvm_set", ["keep", "100"]),
                     ("dvm_set", ["sellAt", "2"]), ("dvm_set", ["want", "berry;alert(1)"]),
                     ("dvm_craft", ["pouch", "1000"]), ("dvm_craft", ["po uch", "1"]),
                     ("dvm_fortool", ["a", "b", "c", "d", "e", "f"]), ("dvm_optimize", ["x'); evil('"]),
                     ("dvm_stop", ["now"]), ("dvm_set", ["field", "Nowhere"])]:
        with pytest.raises(ValueError):
            dvm.build(op, args)


def test_build_encodes_values_as_json():
    assert dvm.build("dvm_set", ["field", "quartz", "ring"]) == '(window.DVM["field"] = "Quartz Ring", \'ok\')'
    assert dvm.build("dvm_set", ["autoBuy", "off"]) == '(window.DVM["autoBuy"] = false, \'ok\')'
    assert dvm.build("dvm_set", ["keep", "2500"]).startswith('(window.DVM["keep"] = 2500')
    assert '["hammer", "stonePick"]' in dvm.build("dvm_fortool", ["hammer", "stonePick"])
    assert '{["bucket"]: 1}' in dvm.build("dvm_craft", ["bucket", "1"])


def test_no_punch_and_no_cheat_in_whitelist():
    for bad in ("punch", "toggleNoCd", "setSellLv", "admDo", "chatSend"):
        with pytest.raises(ValueError):
            dvm.build("dvm_" + bad.lower(), [])
        with pytest.raises(ValueError):
            dvm.build("dvm_set", [bad, "1"])


class FakeCDP:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def eval(self, expr, timeout=20, wait=False):
        self.calls.append(expr)
        return self.replies.pop(0) if self.replies else "ok"


def make(replies, targets=None):
    d = tempfile.mkdtemp()
    evs = []
    sup = dvm.Supervisor(d, lambda k, **kw: evs.append((k, kw)), lambda m: None, cdp=FakeCDP(replies))
    return sup, evs, d


def status(**kw):
    base = {"on": True, "phase": "farm", "field": "Quartz Ring", "coins": 10000, "bag": 10, "bagCap": 300,
            "mats": {"wood": 20}, "trips": 1, "sold": 100, "log": [], "quests": []}
    base.update(kw)
    return json.dumps(base)


def test_fail_when_no_gain_for_5_min(monkeypatch):
    sup, evs, _ = make([status(), "[]", status(), "[]"])
    sup.active = True
    sup.t_replan = time.time()
    sup.poll()
    sup.t_status = 0
    sup.t_progress -= dvm.NO_GAIN_S + 1
    sup.poll()
    assert any(k == "DVM_FAIL" and "aucun gain" in kw["why"] for k, kw in evs)
    assert not sup.active


def test_tab_crash_when_mine_disappears():
    sup, evs, _ = make(["NOMINE", "NOMINE"])
    sup.active = True
    sup.poll()
    sup.t_status = 0
    sup.no_mine_since -= dvm.NO_MINE_GRACE_S + 1
    sup.boot_t -= 301
    sup.poll()
    assert any(k == "TAB_CRASH" for k, _ in evs)
    assert sup.resume and not sup.active


def test_shop_check_respects_reserve_and_share(monkeypatch, tmp_path):
    targets = [{"id": "boots", "name": "BOOTS", "coins": 450, "items": {"wood": 5}, "status": "à acheter"},
               {"id": "bucket", "name": "BUCKET", "coins": 7000, "items": {}, "status": "à acheter"},
               {"id": "pouch", "name": "POUCH", "coins": 10, "items": {}, "status": "acheté"}]
    p = tmp_path / "shop_targets.json"
    p.write_text(json.dumps(targets))
    monkeypatch.setattr(dvm, "HERE", str(tmp_path))
    sup, evs, _ = make([])
    sup.shop_check({"coins": 10000, "mats": {"wood": 20}})
    ids = [kw["id"] for k, kw in evs if k == "SHOP_CHECK"]
    assert ids == ["boots"]                      # BUCKET : 70 % de l'argent ; POUCH : déjà acheté
    sup.shop_check({"coins": 10000, "mats": {"wood": 20}})
    assert len([1 for k, _ in evs if k == "SHOP_CHECK"]) == 1   # une fois par heure


def test_progress_from_quests():
    sup, _, _ = make([])
    sup.status = {"quests": [{"npc": "FLINT", "title": "ODD ONES OUT", "p": [50, 27],
                              "goals": [{"t": "mine", "n": 50}, {"t": "mine", "n": 100}]}]}
    pr = sup.progress()
    assert pr["quest"] == {"name": "ODD ONES OUT", "giver": "FLINT", "done": 77, "goal": 150}


def test_quete_prete_puis_remise_apres_vente(monkeypatch):
    sup, evs, _ = make([])
    sup.active = True
    calls = []
    monkeypatch.setattr(sup, "turn_in", lambda ids: calls.append(ids))
    sup.cdp.replies = ['["bram"]']
    sup.quest_check({"trips": 3, "bag": 200, "bagCap": 300, "phase": "farm"})
    assert [k for k, _ in evs] == ["QUEST_READY"] and not calls
    sup.cdp.replies = ['["bram"]']
    sup.quest_check({"trips": 3, "bag": 250, "bagCap": 300, "phase": "farm"})
    assert not calls                                  # pas encore vendu
    sup.cdp.replies = ['["bram"]']
    sup.quest_check({"trips": 4, "bag": 10, "bagCap": 300, "phase": "farm"})
    assert calls == [["bram"]]


def test_quete_id_invalide_ignoree():
    sup, evs, _ = make(['["x; evil()"]'])
    sup.active = True
    sup.quest_check({"trips": 0})
    assert evs == []


def test_replan_change_de_champ_si_objectif_atteint():
    sup, evs, _ = make(['{"field": "Emerald Terrace", "quest": "FULL SPECTRUM", "goal": {}, "p": 0}', "ok"])
    sup.active, sup.field = True, "Quartz Ring"
    sup.replan(1000.0)
    assert sup.field == "Emerald Terrace" and [k for k, _ in evs] == ["QUEST_FIELD"]
    assert 'window.DVM["field"] = "Emerald Terrace"' in sup.cdp.calls[-1]


def test_replan_respecte_un_choix_manuel():
    sup, evs, _ = make(['{"field": "Emerald Terrace"}'])
    sup.field, sup.manual_field_until = "Amethyst Isle", 2000.0
    sup.replan(1000.0)
    assert sup.field == "Amethyst Isle" and evs == []


def test_trajet_bloque_nouvel_essai_depuis_la_maison(monkeypatch):
    sup, evs, _ = make([])
    sup.active, sup.field = True, "Emerald Terrace"
    monkeypatch.setattr(dvm.time, "sleep", lambda s: None)
    started = []
    monkeypatch.setattr(sup, "start", lambda f: started.append(f))
    sup.fail("DVM s'est arrêté seul : bloqué en chemin : arrêt")
    assert started == ["Emerald Terrace"] and [k for k, _ in evs] == ["DVM_RETRY"]
    assert any("tp(28.1, 9.1)" in c for c in sup.cdp.calls)
    sup.fail("DVM s'est arrêté seul : bloqué en chemin : arrêt")       # deuxième fois en 10 min : repli
    assert [k for k, _ in evs][-1] == "DVM_FIELD_BLOCKED" and started[-1] == "Quartz Ring"
    assert "Emerald Terrace" in sup.bad_fields


def _buy_sup(replies):
    sup, evs, _ = make(replies)
    sup.ensure = lambda: None
    sup.go_home = lambda: None
    sup.save_learned = lambda: None
    return sup, evs


def test_buy_refuse_sans_bouger():
    sup, evs = _buy_sup(["plus de 30 % de l'argent (20000 / 38000)"])
    r = sup.command("dvm_buy", ["basket"])
    assert r.startswith("refusé") and evs[-1][0] == "BUY_FAIL" and "30 %" in evs[-1][1]["why"]
    assert not any("buyGo" in e for e in sup.cdp.calls)


def test_buy_ok():
    sup, evs = _buy_sup([None, json.dumps({"ok": True, "name": "BUCKET", "cost": 7000,
                                            "before": {"bagCap": 350}, "after": {"bagCap": 850}})])
    assert sup.command("dvm_buy", ["bucket"]) == "ok"
    k, d = evs[-1]
    assert k == "BUY_OK" and d["after"]["bagCap"] == 850


def test_buy_echec_et_id_invalide():
    sup, evs = _buy_sup([None, json.dumps({"ok": False, "why": "porte fermée ou pas entré"})])
    assert sup.command("dvm_buy", ["basket"]).startswith("échec") and evs[-1][0] == "BUY_FAIL"
    with pytest.raises(ValueError):
        sup.command("dvm_buy", ["x'); alert(1)//"])


def test_buy_refus_relance_dvm_arrete():
    sup, evs = _buy_sup(["réserve de 2000 pièces", False])
    sup.active, sup.field = True, "Quartz Ring"
    started = []
    sup.start = lambda f: started.append(f)
    sup.command("dvm_buy", ["basket"])
    assert started == ["Quartz Ring"]


# ---- v2 (ac-10) : cristaux retirés par le serveur, mode argent, défi, nouveaux réglages ----

def _perte(sup, champ, n=300, **kw):
    sup.go_home = lambda: None
    sup.active = True
    sup.server_loss({"rec": {"white": n}, "bag": {}}, "farm", champ, **kw)


def _messages(d):
    p = os.path.join(d, "outbox")
    return [json.load(open(os.path.join(p, f)))["text"] for f in sorted(os.listdir(p))] if os.path.isdir(p) else []


def test_retrait_autre_champ_interdit_lui_seul_et_continue(monkeypatch):
    sup, evs, d = make([])
    starts = []
    monkeypatch.setattr(sup, "start", lambda f: starts.append(f))
    _perte(sup, "Bamboo Grove")
    assert sup.banned() == {"Bamboo Grove"} and starts == ["Quartz Ring"]
    assert len(_messages(d)) == 1 and "Bamboo Grove" in _messages(d)[0]
    _perte(sup, "Bamboo Grove")                    # retrait différé sur le même champ : pas de deuxième message
    assert len(_messages(d)) == 1
    _perte(sup, "Emerald Terrace")                 # deuxième champ en 24 h : interdit aussi, toujours pas d'arrêt
    assert sup.banned() == {"Bamboo Grove", "Emerald Terrace"} and len(starts) == 3
    assert not any(k == "DVM_FAIL" for k, _ in evs)


def test_retrait_tolere_journalise_et_continue(monkeypatch):
    sup, evs, d = make([])
    starts = []
    monkeypatch.setattr(sup, "start", lambda f: starts.append(f))
    sup.status = {"field": "Quartz Cavern", "boost": [{"id": "totem", "f": "cavern", "n": 3, "left": 90}], "buffs": {"CRYSTAL TONIC": 60}}
    sup.watch["mined"] = [[time.time() - 600, 10_000]]
    for champ in ("Quartz Cavern", "Prism Plateau", "Pyrite Steps"):
        _perte(sup, champ, 100)
    assert not starts and sup.active and not sup.banned() and not _messages(d)
    rec = [json.loads(x) for x in open(os.path.join(d, "losses.jsonl"))]
    assert [r["field"] for r in rec] == ["Quartz Cavern", "Prism Plateau", "Pyrite Steps"]
    assert rec[0]["n"] == 100 and rec[0]["ts"] and rec[0]["boosts"]["buffs"] and rec[0]["boosts"]["field"][0]["n"] == 3


def test_pertes_au_dela_de_5_pour_cent_laissent_le_champ_une_heure(monkeypatch):
    sup, _, d = make([])
    starts = []
    monkeypatch.setattr(sup, "start", lambda f: starts.append(f))
    now = time.time()
    sup.watch["mined"] = [[now - 4000, 1_000_000], [now - 600, 10_000]]      # au-delà d'1 h : ne compte pas
    _perte(sup, "Prism Plateau", 400, now=now)
    assert not starts
    _perte(sup, "Prism Plateau", 200, now=now + 5)
    assert starts == ["Quartz Ring"] and len(_messages(d)) == 1 and "1 h" in _messages(d)[0]
    assert not sup.field_ok("Prism Plateau", now + 3000) and sup.field_ok("Prism Plateau", now + 3700)
    assert not sup.banned()


def test_fin_de_mise_a_l_ecart_rend_le_champ_a_la_page():
    sup, _, _ = make([])
    now = time.time()
    sup.bad_fields["Prism Plateau"] = now + 100
    sup.sync_banned(now=now)
    assert '["prism"]' in sup.cdp.calls[-1]
    n = len(sup.cdp.calls)
    sup.sync_banned(now=now + 50)
    assert len(sup.cdp.calls) == n
    sup.sync_banned(now=now + 200)
    assert "new Set([])" in sup.cdp.calls[-1]


def test_cristaux_mines_comptes_aux_hausses_du_sac():
    sup, _, _ = make([])
    for t, bag in ((1000, 50), (1010, 150), (1020, 0), (1030, 80), (1100, 90)):
        sup.count_mined({"bag": bag}, t)
    assert [n for _, n in sup.watch["mined"]] == [180, 10]


def test_retrait_relance_ratee_garde_une_reprise(monkeypatch):
    sup, _, _ = make([])
    def boum(f):
        raise RuntimeError("page absente")
    monkeypatch.setattr(sup, "start", boum)
    _perte(sup, "Bamboo Grove")
    assert sup.resume["field"] == "Quartz Ring"


def test_champ_deja_retire_refuse_au_depart():
    # champ touché : interdit même si banFields est vidé ; Cavern et Prism, eux, sont rendus (accord du dev)
    sup, _, d = make([])
    json.dump({"Quartz Cavern": 1.0, "Bamboo Grove": 2.0}, open(os.path.join(d, "rejected_fields.json"), "w"))
    sup.go_home = sup.ensure = lambda: None
    sent = []
    sup.cdp.eval = lambda js, **k: (sent.append(js), "object" if js == "typeof window.__mine" else 0)[1]
    sup.start("Bamboo Grove")
    assert sup.field == "Quartz Ring"
    assert any('banned = new Set(["bamboo"])' in c for c in sent)


def test_retrait_deja_traite_pas_impute_au_champ_suivant(monkeypatch):
    n = []
    drop = [{"quand": "19:00:00", "perdu": 300, "phase": "farm"}]
    sup, _, _ = make([status(drops=drop), "[]"])
    monkeypatch.setattr(sup, "server_loss", lambda *a: n.append(a))
    sup.active, sup.t_reject, sup.t_replan = True, time.time(), time.time()
    sup.poll()
    assert not n


def test_meme_perte_signalee_une_seule_fois(monkeypatch):
    drop = [{"quand": "19:00:00", "perdu": 300, "phase": "farm"}]
    sup, evs, _ = make([status(drops=drop), "ok", status(drops=drop)])
    n = []
    monkeypatch.setattr(sup, "server_loss", lambda *a: n.append(a))
    sup.active, sup.t_replan = True, time.time()
    sup.poll()
    sup.t_status = 0
    sup.poll()
    assert len(n) == 1 and n[0][2] == "Quartz Ring"


def test_dvm_money_garde_le_mode():
    sup, evs, d = make(['{"champ": "Quartz Ring"}'])
    sup.command("dvm_money", ["on"])
    assert sup.money and json.load(open(os.path.join(d, "dvm_active.json")))["money"] is True
    assert "DVM.money(true)" in sup.cdp.calls[-1]
    with pytest.raises(ValueError):
        sup.command("dvm_money", ["maybe"])


def test_defi_refuse_sans_accord():
    sup, evs, d = make([])
    assert sup.command("dvm_challenge", ["3"]) == "refusé"
    assert not any("challenge(3)" in c for c in sup.cdp.calls)
    sup.command("dvm_challenge", ["off"])
    assert "challenge(0)" in sup.cdp.calls[-1]


def test_nouveaux_reglages_bornes():
    assert dvm.build("dvm_set", ["aimLoss", "0.05"]) == '(window.DVM["aimLoss"] = 0.05, \'ok\')'
    assert "CONSUMABLES" in dvm.build("dvm_set", ["boosts", "tonicSwift", "elixir"])
    for bad in (["aimLoss", "0.9"], ["potionHorizon", "5"], ["boosts", "x'y"], ["chalStock", "9"]):
        with pytest.raises(ValueError):
            dvm.build("dvm_set", bad)
    assert dvm.build("dvm_money_preview", []).startswith("JSON.stringify(window.DVM.moneySetup(false))")


def test_quete_contre_mode_argent():
    plan = ('{"field": "Emerald Terrace", "quest": "THE BIG ORDER", "goal": {"t": "mine"}, "p": 0, "reward": 6000, "left": 750,'
            ' "rest": [{"t": "mine", "field": "Emerald Terrace", "left": 750}]}')
    # la quête rapporte plus : mode argent suspendu, champ de la quête
    sup, evs, _ = make([plan, '{"money": 25000, "quest": 40000}', "{}", "ok"])
    sup.money, sup.field = True, "Quartz Ring"
    sup.replan(1000.0)
    assert sup.money_hold and sup.field == "Emerald Terrace" and evs[-1][0] == "QUEST_FIELD"
    # le mode argent rapporte plus : rien ne change
    sup2, evs2, _ = make([plan, '{"money": 25000, "quest": 20000}'])
    sup2.money, sup2.field = True, "Quartz Ring"
    sup2.replan(1000.0)
    assert sup2.money_hold is None and sup2.field == "Quartz Ring" and evs2 == []


def test_quete_impossible_ne_suspend_pas_le_mode_argent():
    plan = ('{"field": "Prism Plateau", "quest": "THE BIG ORDER", "goal": {"t": "mine"}, "p": 0, "reward": 6000, "left": 1100,'
            ' "rest": [{"t": "mine", "field": "Emerald Terrace", "left": 750}, {"t": "mine", "field": "Prism Plateau", "left": 1100}]}')
    sup, evs, _ = make([plan])
    sup.money, sup.field = True, "Quartz Cavern"
    sup.bad_fields = {"Emerald Terrace": 5000.0}
    sup.replan(1000.0)
    assert sup.money_hold is None and sup.field == "Quartz Cavern"
    assert not any("questValueAll" in c for c in sup.cdp.calls)


# ---- objectif ROOT GATE puis SACRED GATE (gate_check) ----

def _gate_sup(replies):
    sup, evs, _ = make(replies)
    sup.active = True
    bought = []
    sup.buy = lambda k: (bought.append(k), "ok")[1]
    return sup, evs, bought


def test_porte_achetee_quand_le_budget_le_permet():
    sup, evs, bought = _gate_sup([None])
    sup.gate_check(json.loads(status(bag=5)), time.time() + 400)
    assert bought == ["plug"] and evs[-1][0] == "GATE_BUY"


def test_porte_ouverte_passe_a_la_suivante_et_refus_attend():
    sup, evs, bought = _gate_sup(["déjà ouvert", "plus de 30 % de l'argent (600000 / 900000)"])
    sup.gate_check(json.loads(status(bag=5)), time.time() + 400)
    assert bought == [] and not evs
    assert any('"mount"' in c for c in sup.cdp.calls)


def test_porte_pas_pendant_un_trajet_plein_ni_trop_souvent():
    sup, evs, bought = _gate_sup([None, None])
    t = time.time() + 400
    sup.gate_check(json.loads(status(bag=290)), t)          # sac plein : on attend la vente
    sup.gate_check(json.loads(status(phase="vente", bag=5)), t)
    assert not sup.cdp.calls
    sup.gate_check(json.loads(status(bag=5)), t)
    sup.gate_check(json.loads(status(bag=5)), t + 10)        # moins de 5 min après : rien
    assert bought == ["plug"]


# ---- liste noire de champs (banFields, Alix 18/12) ----

def test_banfields_validation_et_js():
    assert dvm.parse_value("banFields", ["pyrite", "obsidian", "obsidian"]) == ["obsidian", "pyrite"]
    for bad in (["Obsidian Shelf"], ["x');alert(1)//"], ["chal"]):
        with pytest.raises(ValueError):
            dvm.parse_value("banFields", bad)
    js = dvm.build("dvm_set", ["banFields", "obsidian", "charred"])
    assert 'new Set(["charred", "obsidian"])' in js


def test_banfields_exclut_quete_et_depart():
    sup, evs, _ = make([])
    sup.settings["banFields"] = ["obsidian", "charred", "pyrite"]
    assert sup.banned() == {"Obsidian Shelf", "Charred Grove", "Pyrite Steps"}
    assert not sup.field_ok("Obsidian Shelf") and sup.field_ok("Quartz Cavern")
    sup.money = True
    sup.cdp.replies = [json.dumps({"field": "Pyrite Steps", "quest": "Q", "goal": {"t": "mine"},
                                   "rest": [{"field": "Pyrite Steps", "left": 100}]})]
    sup.replan(time.time() + 10_000)
    assert not any(k == "QUEST_FIELD" for k, _ in evs) and sup.money_hold is None


def test_dvm_upgrade_niveau_vise():
    assert dvm.build("dvm_upgrade", ["16"]) == "(window.DVM.upTo = 16, 'ok')"
    for bad in (["0"], ["61"], ["16;x"], ["16", "17"]):
        with pytest.raises(ValueError):
            dvm.build("dvm_upgrade", bad)


def test_ancien_retrait_pas_resignale_au_demarrage():
    sup, evs, _ = make(["object", 1])
    sup.ensure = lambda: None
    sup.start.__func__  # présent
    try:
        sup.start("Quartz Ring")
    except Exception:
        pass
    assert sup.drops_seen == 1


def test_quete_qui_debloque_passe_avant_le_mode_argent(monkeypatch):
    sup, evs, d = make([])
    sup.money = True
    plan = {"field": "Emerald Terrace", "quest": "THE OLD RECIPE", "goal": {"t": "mine", "field": "emerald", "n": 11000},
            "reward": 17000, "rest": [{"t": "mine", "field": "Emerald Terrace", "left": 11000},
                                      {"t": "use", "field": None, "mat": "tonicSwift", "left": 1}],
            "unlocks": {"skill": "heal"}}
    sup.cdp.replies = [json.dumps(plan)]
    sup.replan(time.time() + 10_000)
    k = [e for e in evs if e[0] == "QUEST_FIELD"]
    assert k and "débloque skill heal" in k[-1][1]["why"] and sup.money_hold
    assert any(e[0] == "QUEST_GOAL" and e[1]["mat"] == "tonicSwift" for e in evs)
    assert os.path.exists(os.path.join(d, "quest_status.json"))


def test_quete_couleur_sans_champ_faisable():
    sup, evs, d = make([])
    sup.money = True
    plan = {"field": "Quartz Ring", "quest": "TIMBER RUN", "goal": {"t": "mat", "mat": "wood", "n": 60}, "reward": 20000,
            "rest": [{"t": "mat", "field": None, "left": 60, "mat": "wood"}, {"t": "mine", "field": None, "left": 8600}],
            "unlocks": {"suite": "SILK THREAD"}}
    sup.cdp.replies = [json.dumps(plan)]
    sup.replan(time.time() + 10_000)
    assert any(e[0] == "QUEST_FIELD" for e in evs) and sup.money_hold


def test_plantage_onglet_puis_relance_auto():
    sup, evs, d = make([])
    sup.active, sup.field, sup.money = True, "Quartz Cavern", True
    sup.tab_crash("window.__mine absent (ERR)")
    assert not sup.active and sup.resume["field"] == "Quartz Cavern"
    assert any(e[0] == "TAB_CRASH" for e in evs)
    calls = []
    sup.go_home = lambda: None
    sup.start = lambda f: (calls.append(f), setattr(sup, "active", True))
    sup.cdp.replies = [False]
    assert not sup.try_resume(time.time() + 100)          # pas encore en jeu
    sup.cdp.replies = [True]
    assert sup.try_resume(time.time() + 200) and calls == ["Quartz Cavern"] and sup.resume is None
    assert any(e[0] == "DVM_RESUMED" for e in evs)


def test_routine_depenses_achete_le_rentable_et_fabrique_le_manquant():
    sup, evs, d = make([])
    sup.active = True
    opts = {"base_s": 40, "coins": 1000000, "coinsAll": 2000000, "options": [
        {"kind": "bag", "id": "pack", "name": "HIKER'S PACK", "cost": 90000, "gain_h": 40000, "payback_h": 2.25,
         "missing": [{"k": "pouch", "have": 0, "n": 1, "craft": True}], "why": "matériaux manquants : pouch 0/1"},
        {"kind": "gear", "id": "hikeJacket", "name": "HIKING JACKET", "cost": 45000, "gain_h": 9000, "payback_h": 5,
         "missing": [], "why": None},
        {"kind": "gear", "id": "lavaBoots", "name": "VOLCANIC BOOTS", "cost": 400000, "gain_h": 10000, "payback_h": 40,
         "missing": [], "why": None},
        {"kind": "bag", "id": "barrel", "name": "FORGE BARREL", "cost": 250000, "gain_h": 69000, "payback_h": 3.6,
         "missing": [{"k": "crate", "have": 0, "n": 2, "craft": True}], "why": "boutique non gérée (keep)"}]}
    sup.cdp.replies = [json.dumps(opts), "{}"]
    bought = []
    sup.buy = lambda i: (bought.append(i), "ok")[1]
    sup.t_spend = 0
    sup.spend_routine(time.time())
    assert bought == ["hikeJacket"]
    assert [e[1]["id"] for e in evs if e[0] == "SPEND_CRAFT"] == ["pack"]
    assert "VOLCANIC BOOTS" in open(os.path.join(d, "DEPENSES.md"), encoding="utf-8").read()
    n = len(evs)
    sup.t_spend = 0
    sup.spend_routine(time.time() + 60)          # moins d'une heure : rien
    assert len(evs) == n


def test_aucun_gain_deux_fois_ecarte_le_champ_2h():
    sup, evs, d = make([])
    sup.active, sup.field = True, "Obsidian Shelf"
    starts = []
    sup.cdp_field = lambda: "Obsidian Shelf"
    sup.go_home = lambda: None
    sup.start = lambda f: (starts.append(f), setattr(sup, "active", True))
    sup.fail("aucun gain depuis 5 min")
    assert starts == ["Obsidian Shelf"] and any(e[0] == "DVM_RETRY" for e in evs)
    sup.fail("aucun gain depuis 5 min")
    assert starts[-1] == dvm.FALLBACK_FIELD and sup.bad_fields.get("Obsidian Shelf", 0) > time.time() + 7000
    assert any(e[0] == "DVM_FIELD_BLOCKED" for e in evs)


def test_quete_en_cours_change_de_champ():
    sup, evs, d = make([])
    sup.money, sup.field = True, "Quartz Ring"
    sup.money_hold = {"quest": "LANTERN ORDER", "field": "Quartz Ring"}
    plan = {"field": "Prism Plateau", "quest": "LANTERN ORDER", "goal": {"t": "mat", "mat": "silk", "n": 80}, "reward": 33000,
            "rest": [{"t": "mat", "field": None, "left": 75, "mat": "silk"}], "unlocks": {"suite": "HIGHLAND MIX"}}
    sup.cdp.replies = [json.dumps(plan)]
    sup.replan(time.time() + 10_000)
    assert sup.field == "Prism Plateau" and any(e[0] == "QUEST_FIELD" for e in evs)


def test_champ_de_quete_ecarte_rend_la_main_au_mode_argent():
    sup, evs, d = make([])
    sup.money, sup.field = True, "Quartz Ring"
    sup.money_hold = {"quest": "THE OLD RECIPE", "field": "Emerald Terrace"}
    sup.bad_fields["Emerald Terrace"] = time.time() + 20_000
    sup.cdp.replies = [json.dumps({"field": "Emerald Terrace", "quest": "THE OLD RECIPE", "rest": []}), "{}"]
    sup.replan(time.time() + 10_000)
    assert sup.money_hold is None and any(e[0] == "DVM_MONEY" for e in evs)


def test_routine_multiplicateurs_selon_esperance():
    g = {"eggs": False}
    d = dvm.Supervisor.spend_special
    assert d({"kind": "tirage", "payback_h": 40, "why": None}, g, False).startswith("pas rentable")
    # rentable en pièces, mais pas en temps de table : jamais rallumé tout seul (24/12)
    assert d({"kind": "tirage", "payback_h": 2, "why": None}, g, False).startswith("par lots seulement") and g == {"eggs": False}
    assert d({"kind": "oeuf", "name": "ŒUF DU NID (couvaison 24 h)", "payback_h": 27, "why": None}, g, False).startswith("autorisé") and g["eggs"]
    assert d({"kind": "forge", "payback_h": 5}, g, False).startswith("objectif")


def test_quete_sans_champ_fabrique_puis_boit(monkeypatch):
    # 21/12 : VALLEY AND PEAK et DEEP SILK figées deux jours, il ne restait qu'un tonicKeen et un fertilizer à boire
    sup, evs, d = make([])
    sup.money = False
    plan = {"field": None, "quest": "VALLEY AND PEAK",
            "rest": [{"t": "use", "mat": "tonicKeen", "left": 1, "have": 0, "quest": "VALLEY AND PEAK"},
                     {"t": "use", "mat": "fertilizer", "left": 1, "have": 0, "quest": "DEEP SILK"}]}
    sent = []
    sup.cdp.replies = [json.dumps(plan), "ok", 0, None, "ok", 0, None]
    orig = sup.cdp.eval
    sup.cdp.eval = lambda js, **k: (sent.append(js), orig(js, **k))[1]
    sup.replan(time.time() + 10_000)
    g = [e[1]["mat"] for e in evs if e[0] == "QUEST_GOAL"]
    assert g == ["tonicKeen", "fertilizer"]
    assert sum("dvm_craft" in js or "craftOrder" in js or "tonicKeen" in js for js in sent) >= 2


# ---- alerte STALLED, compte rendu, achat visé (22/12) ----

def _veille(sup, minutes, gain_par_min, pred_s, quests=None, t0=1_800_000_000.0, nest=None):
    """Déroule n minutes de surveillance."""
    sup.active = True
    for i in range(minutes + 1):
        sup.status = {"coinsPerS": pred_s, "questState": quests or {}, "nest": nest}
        sup.cdp.replies = [1_000_000 + i * gain_par_min]
        sup.watchdog(False, t0 + 60 * i)


def test_stalled_gain_sous_60_pour_cent_pendant_1h():
    sup, evs, d = make([])
    _veille(sup, 61, 5000, 200)                    # 300.000/h contre 720.000 prévues
    st = [kw for k, kw in evs if k == "STALLED"]
    assert len(st) == 1 and st[0]["what"] == "income" and st[0]["real_h"] == 300000
    assert len(os.listdir(os.path.join(d, "outbox"))) == 1
    ok, evs2, _ = make([])
    _veille(ok, 61, 9000, 200)                     # 540.000/h : 75 %, rien
    assert evs2 == []


def test_historique_du_gain_une_ligne_par_minute():
    sup, _, d = make([])
    _veille(sup, 5, 5000, 200)
    p = os.path.join(d, "gain_hist.jsonl")
    rows = [json.loads(x) for x in open(p, encoding="utf-8")]
    assert [r["ca"] for r in rows] == [1_000_000 + 5000 * i for i in range(1, 6)] and rows[0]["pred"] == 720000 and rows[0]["tot"] == 0
    open(p, "w", encoding="utf-8").write((json.dumps(rows[0]) + " " * 400 + "\n") * 12_000)      # trop gros : on garde la fin
    _veille(sup, 0, 5000, 200, t0=1_800_001_000.0)
    lines = open(p, encoding="utf-8").readlines()
    assert len(lines) == 9001 and json.loads(lines[-1])["t"] == 1_800_001_000


def test_dessin_leger_seulement_quand_le_chat_vient_du_reseau():
    sup, _, _ = make([])
    sup.cdp.eval = lambda expr, **k: sup.cdp.calls.append(expr) or "leger"
    sup.allow_light(True, 1000.0)
    assert sup.cdp.calls == [] and not sup.light(1000.0)      # DVM ne joue pas : pleine finesse
    sup.active = True
    sup.allow_light(False, 1000.0)
    assert sup.cdp.calls == []                                 # chat lu à l'écran : pleine finesse
    sup.allow_light(True, 1000.0)
    sup.allow_light(True, 1003.0)
    assert len(sup.cdp.calls) == 1 and "vueOk" in sup.cdp.calls[0] and sup.light(1010.0) and not sup.light(1026.0)
    sup.cdp.eval = lambda expr, **k: "plein"
    sup.allow_light(True, 1006.0)
    assert not sup.light(1007.0)                               # réglage éteint : l'image fait foi


def test_jeu_au_ralenti_alerte_apres_1h():
    def joue(vitesse, page_neuve=None):
        sup, evs, _ = make([])
        for i in range(62):
            t = 60.0 * i
            gt = 500 + t * vitesse if i != page_neuve else 3
            sup.cdp.eval = lambda expr, r=(1_000_000 + 9000 * i, f"{gt} {1000 + t} 14.2"), **k: r[1] if expr == dvm.CLOCK_JS else r[0]
            sup.watchdog(False, 1_800_000_000.0 + t)
        return sup, [kw for k, kw in evs if k == "STALLED" and kw["what"] == "clock"]
    sup, st = joue(.5)
    assert len(st) == 1 and st[0]["speed"] == .5 and sup.watch["clk"][-1][1] == .5
    assert joue(.75)[1] == [] and joue(.75, page_neuve=30)[1] == []
    row = json.loads(open(os.path.join(sup.bridge, "gain_hist.jsonl"), encoding="utf-8").readlines()[-1])
    assert row["clk"] == .5 and row["fps"] == 14
    sup.cdp.eval = lambda *a, **k: ""                       # page pas prête : aucune mesure, aucune erreur
    assert sup._clock() is None


def test_stalled_pas_avant_1h_ni_en_pause():
    sup, evs, _ = make([])
    _veille(sup, 50, 0, 200)
    assert evs == []
    sup.watchdog(True, 1_800_000_000.0 + 60 * 51)
    assert sup.watch["samples"] == []


def test_stalled_quete_figee_mais_pas_celle_qui_attend():
    q = {"bram": {"title": "VALLEY AND PEAK", "st": 1, "p": [5, 1], "goals": [{"t": "mine", "n": 5}, {"t": "use", "n": 2, "mat": "tonicKeen"}]},
         "goro": {"title": "WHITE BAMBOO", "st": 1, "p": [0], "goals": [{"t": "mine", "n": 32000}]},
         "golem": {"title": "NUMBER ONE", "st": 1, "p": [0], "goals": [{"t": "hatch", "n": 1}]}}
    sup, evs, _ = make([])
    _veille(sup, 62, 12000, 200, q, nest={"t0": 1, "dur": 86400})
    assert [kw["quest"] for k, kw in evs if k == "STALLED"] == ["VALLEY AND PEAK"]
    sup.money_hold = {"quest": "WHITE BAMBOO", "field": "Bamboo Grove"}
    _veille(sup, 62, 12000, 200, q, t0=1_800_010_000.0, nest={"t0": 1, "dur": 86400})
    assert "WHITE BAMBOO" in [kw["quest"] for k, kw in evs if k == "STALLED"]


def test_achat_vise_achete_des_que_possible(monkeypatch):
    sup, evs, d = make([])
    sup.command("dvm_goal", ["scepter"])
    assert sup.goal == "scepter" and json.load(open(os.path.join(d, "dvm_active.json")))["goal"] == "scepter"
    got = []
    monkeypatch.setattr(sup, "buy", lambda i: (got.append(i), "ok")[1])
    sup.cdp.replies = ["matériaux manquants : relic 0/1"]
    sup.goal_check({"phase": "farm"}, 1000.0)
    assert not got
    sup.cdp.replies = [None]
    sup.goal_check({"phase": "farm"}, 2000.0)
    assert got == ["scepter"] and sup.goal is None


def test_deux_fabrications_de_quete_ne_s_ecrasent_pas(monkeypatch):
    # 21/12 : dvm_craft remplaçait la commande, le fertilizer effaçait le tonicKeen
    sup, evs, _ = make([])
    sup.cdp.replies = ["ok", 0, "ok", "ok", 0, "ok"]
    sup.quest_side_goals({"quest": "X", "rest": [{"t": "use", "mat": "tonicKeen", "left": 1}, {"t": "use", "mat": "fertilizer", "left": 1}]}, 5000.0)
    assert len([c for c in sup.cdp.calls if "addCraft" in c]) == 2 and not any("DVM.craft =" in c for c in sup.cdp.calls)


def test_compte_rendu_a_20h_une_fois():
    sup, evs, d = make([])
    t = time.mktime((2026, 12, 22, 20, 1, 0, 0, 0, -1))
    _veille(sup, 3, 12000, 200, t0=t)
    assert [k for k, _ in evs].count("DAILY_REPORT") == 1
    txt = json.load(open(os.path.join(d, "outbox", os.listdir(os.path.join(d, "outbox"))[0])))["text"]
    assert len(txt.split("\n")) == 10


def test_nouvelle_macro_reinjectee_apres_reload(monkeypatch):
    sup, evs, _ = make([status(version="ac-1")])
    n = []
    monkeypatch.setattr(sup, "start", n.append)
    sup.active, sup.field = True, "Quartz Ring"
    sup.poll()
    assert n == ["Quartz Ring"]


def test_boosts_avant_le_ramassage():
    # 22/12 : un champ où les objets tombent sans arrêt ne laissait jamais boire les potions ni poser les totems
    p = next((x for x in ("/opt/guard/dvm/dvm.js", os.path.join(os.path.dirname(__file__), "../../guard/dvm/dvm.js")) if os.path.exists(x)), None)
    if not p:
        pytest.skip("macro absente (jamais publiée)")
    js = open(p, encoding="utf-8").read()
    farm = js[js.index("async function farm()"):js.index("function boostTick()")]
    assert farm.index("boostTick();") < farm.index("chasePetals()") < farm.index("await grab(it)")


def test_stalled_achat_en_attente_des_quetes_n_alerte_pas():
    for attente, n in ((True, 0), (False, 1)):
        sup, evs, _ = make([])
        sup.goal = "scepter"
        t0 = 1_800_000_000.0
        sup.active = True
        for i in range(63):
            sup.status = {"coinsPerS": 200, "questState": {}, "goalWait": attente, "goalRaw": {"whiteCore": 1}, "orbHP": 5, "crafted": 1}
            sup.cdp.replies = [1_000_000 + i * 12000]
            sup.watchdog(False, t0 + 60 * i)
        assert len([1 for k, kw in evs if k == "STALLED" and kw["what"] == "goal"]) == n


def test_retrait_impute_selon_la_couleur():
    # 22/12 : du blanc retiré au Quartz Cavern passait pour l'Obsidian Shelf (violet et vert), quitté 2 min plus tôt
    sup, _, _ = make([])
    sup.last_tol = (time.time() - 20, "Obsidian Shelf")
    assert sup.loss_field("Quartz Ring", {"rec": {"white": 250}, "bag": {}}) == "Quartz Ring"
    assert sup.loss_field("Quartz Ring", {"rec": {"purple": 30}, "bag": {"purple": 29}}) == "Obsidian Shelf"
    sup.last_tol = (time.time() - 97, "Obsidian Shelf")
    assert sup.loss_field("Quartz Ring", {"rec": {"purple": 30}}) == "Quartz Ring"


def test_compte_rendu_part_meme_en_pause():
    sup, evs, d = make([1_000_000])
    sup.watchdog(True, time.mktime((2026, 12, 22, 20, 1, 0, 0, 0, -1)))
    assert [k for k, _ in evs] == ["DAILY_REPORT"] and json.load(open(os.path.join(d, "stall_state.json")))["report"] == "2026-12-22"


# ---- règle du 22/12, points 4 et 5 : admin, reprise automatique ----

def _admins(d):
    json.dump({"admins": ["Patron"], "devs": ["Codeur"]}, open(os.path.join(d, "admins.json"), "w"))


def _joueurs(d, *noms):
    json.dump({"you": "alix_claude", "players": [{"name": n} for n in noms]}, open(os.path.join(d, "players_online.json"), "w"))


def test_message_admin_banal_ne_coupe_pas_et_est_transmis():
    # 23/12 12:27 : cette phrase, adressée à un autre joueur, avait coupé le minage 5 h
    sup, evs, d = make([])
    _admins(d)
    _joueurs(d, "Patron", "Claude", "Theo")
    phrases = ["T'AS VU YA CLAUDE QUI JOUE", "SALUT CLAUDE", "SALUT ALIX_CLAUDE", "TON BOT EST FORT", "ARRETE PAS TON BOT", "THEO ARRETE DE FARM ICI",
               "LE SERVEUR S'ARRETE DANS 5 MIN", "IL FARM NON STOP", "TU ES A LA COMBIEN DE FLINT", "J'ARRETE LE JEU"]
    for t in phrases:
        assert sup.admin_message({"from": "PATRON", "text": t}) is None, t
    m = _messages(d)
    assert len(m) == len(phrases) and any("« T'AS VU YA CLAUDE QUI JOUE »" in x and "continue" in x for x in m)
    assert sup.admin_message({"from": "PATRON", "text": "SALUT CLAUDE"}) is None and len(_messages(d)) == len(phrases)   # même ligne lue deux fois


def test_demande_ou_accusation_d_un_admin_coupe():
    sup, _, d = make([])
    _admins(d)
    _joueurs(d, "Patron", "Claude", "Theo")
    for who in ("PATRON", "Codeur"):
        for t in ("arrête ton bot", "stop le farm ici", "tu triches", "ARR?TE TON BOT", "RALENTIS TON BOT", "SORS DE CE CHAMP", "TU GENES TOUT LE MONDE",
                  "JE VAIS TE BAN", "STOP YOUR BOT", "ALIX_CLAUDE ARRETE"):
            r = sup.admin_message({"from": who, "text": t})
            assert r and not r["doubt"] and f"« {t} »" in r["why"], (who, t)
    assert not _messages(d)                                  # le message part avec la coupure


def test_les_memes_phrases_d_un_joueur_ne_coupent_pas():
    sup, _, d = make([])
    _admins(d)
    for t in ("arrête ton bot", "stop le farm ici", "tu triches", "TU VAS TE FAIRE BAN", "PATRON : ARRETE TON BOT"):
        assert sup.admin_message({"from": "JOUEUR", "text": t}) is None
    assert not _messages(d)


def test_vrai_doute_coupe_et_demande():
    sup, evs, d = make([])
    _admins(d)
    _joueurs(d, "Patron", "Claude")
    for t in ("ARRETE", "CLAUDE ARRETE DE FARM", "TON BOT EST BIZARRE", "T'AS ARRETE TON BOT ?"):
        r = sup.admin_message({"from": "PATRON", "text": t})
        assert r and r["doubt"], t
    sup.active = True
    sup.admin_stop(r["why"], doubt=True)
    m = _messages(d)
    assert sup.admin_stopped() and len(m) == 1 and "DOUTE" in m[0] and "« T'AS ARRETE TON BOT ? »" in m[0] and "Est-ce que ça nous vise ?" in m[0]
    assert sup.admin_message({"from": "PATRON", "text": "TU TRICHES"}) is None and "déjà coupé" in _messages(d)[-1]      # pendant une coupure : transmis


def test_message_du_serveur():
    sup, _, d = make([])
    sysm = lambda t: sup.admin_message({"from": "", "text": t, "system": True})
    assert not sysm("WARNING: SUSPICIOUS ACTIVITY")["doubt"] and sysm("YOU WERE KICKED") and sysm("YOUR ACCOUNT HAS BEEN BANNED")
    assert sysm("BOTS ARE NOT ALLOWED")["doubt"]
    for t in ("ADMIN JOINED THE GAME", "THEO WAS KICKED", "WELCOME TO SERVER 1! PRESS T TO CHAT", "CONNECTION LOST, RECONNECTING..."):
        assert sysm(t) is None, t


def test_reprise_apres_accord_rend_la_main_a_dvm():
    sup, _, d = make([])
    sup.field = "Obsidian Shelf"
    sup.admin_stop("x")
    sup.ask_resume("reprendre")
    assert sup.resume is None                                # la coupure tient
    os.remove(sup.admin_path())
    sup.ask_resume("reprendre")
    assert sup.resume["field"] == "Obsidian Shelf" and sup.t_resume_try == 0


def test_etat_du_minage_pour_la_surveillance():
    sup, _, d = make([])
    lire = lambda: json.load(open(os.path.join(d, "status", "mine_state.json")))
    vals = iter([100, 100, 250, -1])
    sup.cdp.eval = lambda js, **k: next(vals)
    t = 5_000_000.0
    sup.mine_state(now=t)
    assert lire() == {"ts": t, "mined": 0.0, "n": 100, "cut": None, "goal": None, "hit": None, "since": None, "billions": None}
    sup.mine_state(now=t + 5)                                # trop tôt : rien
    sup.mine_state(now=t + 30)
    assert lire()["mined"] == 0.0
    sup.mine_state(now=t + 60)
    assert lire()["mined"] == t + 60
    sup.admin_stop("x")
    sup.mine_state(now=t + 90)                               # page illisible : l'heure du dernier cristal reste
    assert lire() == {"ts": t + 90, "mined": t + 60, "n": 250, "cut": "admin", "goal": None, "hit": None, "since": None, "billions": None}
    sup2 = dvm.Supervisor(d, lambda k, **kw: None, lambda m: None, cdp=FakeCDP([]))
    sup2.cdp.eval = lambda js, **k: 250
    sup2.mine_state(cut="stop", now=t + 120)                 # après un redémarrage : rien n'est oublié
    assert lire() == {"ts": t + 120, "mined": t + 60, "n": 250, "cut": "stop", "goal": None, "hit": None, "since": None, "billions": None}


def test_expulsion_vue_une_seule_fois():
    sup, _, _ = make(["", "YOU WERE KICKED", "YOU WERE KICKED", "THIS SERVER IS FULL"])
    assert [bool(sup.gone_check(force=True)) for _ in range(4)] == [False, True, False, False]


def test_coupure_admin_bloque_toute_relance():
    sup, evs, d = make([])
    sup.active, sup.field = True, "Quartz Ring"
    sup.admin_stop("message de l'admin")
    assert not sup.active and sup.admin_stopped() and len(_messages(d)) == 1
    with pytest.raises(RuntimeError):
        sup.start("Quartz Ring")
    sup.resume = {"field": "Quartz Ring", "since": 0, "why": "x"}
    assert not sup.try_resume()
    assert not sup.idle_check(now=time.time() + 5000)
    sup.admin_stop("encore")
    assert len(_messages(d)) == 1
    t = time.time()
    sup.resume_refused(now=t)                            # « reprendre » dans l'interface : expliqué une fois, la coupure tient
    sup.resume_refused(now=t + 20)
    assert len(_messages(d)) == 2 and sup.admin_stopped() and [k for k, _ in evs].count("RESUME_REFUSED") == 1


def test_inactivite_de_10_min_demande_une_relance():
    sup, _, _ = make([])
    t = time.time() + 100
    keys = iter(["1,1,1,0", "1,1,2,0", "1,1,2,0", "1,1,2,0", "1,9,9,0"])
    sup.cdp.eval = lambda js, **k: next(keys)
    sup.active = True
    assert not sup.idle_check(now=t)
    assert not sup.idle_check(now=t + 60)               # le sac monte
    assert not sup.idle_check(now=t + 600)              # 9 min sans rien
    assert sup.idle_check(now=t + 700)
    sup.active = False                                  # DVM arrêté : la boucle vision ne compte pas comme une reprise
    assert sup.idle_check(now=t + 760)
    assert not sup.idle_check(stopped=True, now=t + 800)     # STOP : le compteur repart de zéro
    assert sup.t_act == t + 800


def test_relance_puis_navigateur_au_deuxieme_echec(monkeypatch):
    sup, evs, d = make([])
    starts, kills = [], []
    monkeypatch.setattr(sup, "start", lambda f: starts.append(f))
    monkeypatch.setattr(dvm, "kill_browser", lambda: kills.append(1))
    sup.go_home = lambda: None
    sup.cdp.eval = lambda js, **k: True
    json.dump({"Bamboo Grove": 1.0}, open(os.path.join(d, "rejected_fields.json"), "w"))
    sup.field = "Bamboo Grove"
    sup.relaunch("DVM arrêté")
    assert starts == ["Quartz Ring"] and not kills and sup.resume is None      # jamais dans un champ interdit
    sup.relaunch("DVM arrêté")
    assert kills == [1] and len(starts) == 1 and sup.resume["field"] == "Quartz Ring"
    assert [k for k, _ in evs].count("AUTO_RESUME") == 2 and len(_messages(d)) == 1


def _stuck(monkeypatch):
    """Bot en jeu où rien ne bouge plus ; relance sans effet."""
    sup, evs, d = make([])
    sup.cdp.eval = lambda js, **k: "1,1,1,0"
    kills = []
    monkeypatch.setattr(dvm, "kill_browser", lambda: kills.append(1))
    monkeypatch.setattr(sup, "start", lambda f: None)
    monkeypatch.setattr(sup, "go_home", lambda: None)
    sup.active, sup.act_key, sup.t_act = True, "1,1,1,0", 1000.0
    return sup, evs, d, kills


def _run(sup, t, end, step=10):
    n = 0
    while t < end:
        t += step
        if not sup.given_up() and sup.idle_check(now=t):
            sup.relaunch("rien miné", now=t)
            n += 1
    return n


def test_cinq_relances_sans_effet_puis_plus_rien(monkeypatch):
    sup, evs, d, kills = _stuck(monkeypatch)
    t = []
    ev0 = sup.relaunch
    monkeypatch.setattr(sup, "relaunch", lambda why, now=None: (t.append(now), ev0(why, now=now)))
    _run(sup, 1000, 1000 + 86400)
    kinds = [k for k, _ in evs]
    assert kinds.count("AUTO_RESUME") == 5 and kinds.count("RELAUNCH_LIMIT") == 1 and len(t) == 6
    assert [round((b - a) / 60) for a, b in zip([1000] + t, t)] == [10, 10, 20, 40, 60, 20]
    assert sup.given_up() and not sup.active and sup.resume is None
    sup.ask_resume("x")
    assert sup.resume is None                                # rien ne repart sans accord
    sup.t_mine = 0
    sup.mine_state(now=1e5)
    assert json.load(open(os.path.join(d, "status", "mine_state.json")))["cut"] == "relances"
    assert _messages(d)[-1].startswith("J'ARRÊTE D'ESSAYER")
    sup.allow_relaunch()
    sup.ask_resume("relances rendues par Alix")
    assert not sup.given_up() and sup.resume and sup.idle_n == 0


def test_relances_ratees_comptees_meme_apres_un_redemarrage(monkeypatch):
    sup, evs, d, _ = _stuck(monkeypatch)
    _run(sup, 1000, 1000 + 3 * 600 + 600 + 60)
    n = sup.idle_n
    assert n >= 2
    sup2 = dvm.Supervisor(d, lambda k, **kw: None, lambda m: None, cdp=FakeCDP([]))
    assert sup2.idle_n == n
    keys = iter(["1,1,1,5,0", "1,1,0,0,0", "2,1,0,0,0"])     # page neuve (compteurs de DVM à zéro), puis le minage revient
    sup2.cdp.eval = lambda js, **k: next(keys)
    sup2.active = True
    sup2.idle_check(now=time.time())
    sup2.idle_check(now=time.time() + 40)
    assert sup2.idle_n == n
    sup2.idle_check(now=time.time() + 80)
    assert sup2.idle_n == 0 and dvm.Supervisor(d, lambda k, **kw: None, lambda m: None, cdp=FakeCDP([])).idle_n == 0


def test_coupure_du_jeu_ne_compte_pas_comme_relance(monkeypatch):
    sup, evs, d, kills = _stuck(monkeypatch)
    sup.server_up = lambda: False
    assert _run(sup, 1000, 1000 + 2 * 86400) == 0 and sup.idle_n == 0 and not sup.given_up()       # deux jours de panne
    sup.server_up = lambda: True
    assert _run(sup, 1000 + 2 * 86400, 1000 + 2 * 86400 + 130) == 1 and kills == [1]                # de retour : page neuve dans les 2 min
    kinds = [k for k, _ in evs]
    assert kinds.count("GAME_DOWN") == 1 and kinds.count("GAME_BACK") == 1 and sup.resume["field"]


def test_tick_verifie_stop_puis_admin_avant_de_jouer():
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.py"), encoding="utf-8").read()
    tick = src[src.index("    def tick(self):"):]
    assert tick.index("stop_requested()") < tick.index("self.guard_tick()") < tick.index("self.dvm_tick()") < tick.index("self.handle_menus(img)")


def test_remise_compare_la_quete_suivante_tout_de_suite(monkeypatch):
    # 22/12 : BLACK GLASS (ne débloque rien) attendait jusqu'à 10 min après la remise de FOOL'S GOLD
    sup, _, _ = make([])
    monkeypatch.setattr(sup, "start", lambda f: None)
    sup.go_home = lambda: None
    sup.cdp.eval = lambda js, **k: True if "phase ===" in js else "{}"
    sup.t_replan = time.time()
    sup.turn_in([])
    assert sup.t_replan == 0


def test_objectifs_a_fabriquer_hors_du_calcul_de_rentabilite():
    # 22/12 : BLACK GLASS (3 objectifs à fabriquer ou boire) n'était jamais comparée au mode argent
    sup, evs, _ = make([])
    sup.money = True
    plan = {"field": "Obsidian Shelf", "quest": "BLACK GLASS", "reward": 850000, "unlocks": {},
            "rest": [{"t": "craft", "field": None, "mat": "edge", "left": 3}, {"t": "mine", "field": "Obsidian Shelf", "left": 960000}]}
    sent = []
    def ev(js, **k):
        sent.append(js)
        return json.dumps(plan) if "questPlan" in js else json.dumps({"money": 100, "quest": 200}) if "questValueAll" in js else "[]" if "questAll" in js else "0"
    sup.cdp.eval = ev
    sup.replan(time.time() + 10_000)
    call = next(c for c in sent if "questValueAll" in c)
    assert "Obsidian Shelf" in call and "null" not in call
    assert sup.money_hold == {"quest": "BLACK GLASS", "field": "Obsidian Shelf"}


def test_couleur_impossible_ici_vient_du_champ_d_avant():
    # 22/12 08:15 : violet et vert du Charred Grove (quitté 72 s plus tôt) imputés au Sacred Circle, qui ne donne que du blanc
    sup, _, _ = make([])
    now = time.time()
    sup.watch["recent"] = {"Charred Grove": now - 72, "Emerald Terrace": now - 200, "The Sacred Circle": now}
    sup.last_tol = (now - 72, "Charred Grove")
    assert sup.loss_field("The Sacred Circle", {"rec": {"purple": 303, "green": 1199}}, now) == "Charred Grove"
    assert sup.loss_field("The Sacred Circle", {"rec": {"white": 303}}, now) == "The Sacred Circle"
    # dans l'autre sens : un champ toléré n'excuse pas un champ qui ne l'est pas
    sup.watch["recent"] = {"Amethyst Isle": now - 90}
    assert sup.loss_field("Quartz Cavern", {"rec": {"purple": 50}}, now) == "Amethyst Isle"


def test_onglet_fige_relance_le_navigateur(monkeypatch):
    # 22/12 08:16 : boucle sans fin dans la page, toutes les lectures expiraient, personne ne relançait le navigateur
    sup, evs, _ = make([])
    kills = []
    monkeypatch.setattr(dvm, "kill_browser", lambda: kills.append(1) or 1)
    def fige(js, **k):
        raise TimeoutError("Connection timed out")
    sup.cdp.eval = fige
    sup.active, sup.field, sup.boot_t = True, "Charred Grove", time.time() - 500
    sup.poll()
    assert not kills
    sup.t_status, sup.no_mine_since = 0, time.time() - dvm.NO_MINE_GRACE_S - 1
    sup.poll()
    assert kills == [1] and sup.resume["field"] == "Charred Grove" and not sup.active


def test_baisse_du_sac_vue_par_la_page_ignoree_si_le_reseau_est_lu(monkeypatch):
    # 22/12 08:30 : achat du convoyeur à la fin de la vente pris pour un retrait, sans aucune trame adj
    drop = [{"quand": "8:30:05 AM", "perdu": 1395, "phase": "convoyeur"}]
    for live, n in ((True, 0), (False, 1)):
        got = []
        sup, _, _ = make([status(drops=drop), "[]"])
        monkeypatch.setattr(sup, "server_loss", lambda *a: got.append(a))
        sup.net_live, sup.active, sup.t_replan = (lambda v=live: v), True, time.time()
        sup.poll()
        assert len(got) == n


def test_quete_dans_un_champ_trop_pauvre_laisse_le_mode_argent():
    # 22/12 08:49 : 300 bois à l'Emerald Terrace, 3 fois moins de pièces/h que le meilleur champ
    for slow, held in ((True, False), (False, True)):
        sup, _, _ = make([])
        sup.money = True
        plan = {"field": "Emerald Terrace", "quest": "THE GRAND WORKSHOP", "reward": 550000, "unlocks": {"skill": "vow"}, "slow": slow,
                "rest": [{"t": "mat", "field": None, "mat": "wood", "left": 283}, {"t": "mine", "field": "Emerald Terrace", "left": 10}]}
        sup.cdp.eval = lambda js, **k: json.dumps(plan) if "questPlan" in js else "[]"
        sup.replan(time.time() + 10_000)
        assert bool(sup.money_hold) is held


def test_les_tests_ne_coupent_jamais_le_vrai_navigateur(monkeypatch):
    # 22/12 10:47 : mémoire du conteneur au-dessus du seuil pendant les tests, navigateur du jeu arrêté
    tues = []
    monkeypatch.setattr(dvm.os, "kill", lambda *a: tues.append(a))
    monkeypatch.setattr(dvm.os, "listdir", lambda p: ["4242"])
    assert dvm.kill_browser() == 0 and not tues
    assert not os.path.exists(os.path.join(dvm.CGROUP, "memory.current"))


def test_remise_puis_quete_dans_un_champ_pauvre_pas_de_detour(monkeypatch):
    for slow, champ in ((True, "Obsidian Shelf"), (False, "Hot Spring Rocks")):
        sup, _, _ = make([])
        sup.money, sup.field = True, "Obsidian Shelf"
        plan = {"field": "Hot Spring Rocks", "quest": "THE GRAND WORKSHOP", "slow": slow, "unlocks": {"skill": "vow"}}
        sup.cdp.eval = lambda js, **k: (json.dumps(plan) if "questPlan" in js else True if "idle" in js else
                                        json.dumps({"ok": True, "reward": 1}) if "questTurnIn" in js else "ok")
        parti = []
        monkeypatch.setattr(sup, "go_home", lambda: None)
        monkeypatch.setattr(sup, "start", parti.append)
        sup.turn_in(["bram"])
        assert parti == [champ] and bool(sup.money_hold) is (not slow)


def test_unban_seulement_sur_message_d_alix():
    sup, evs, d = make([])
    ban = os.path.join(d, "rejected_fields.json")
    json.dump({"Amethyst Isle": 1.0, "The Sacred Circle": 2.0}, open(ban, "w"))
    assert sup.command("dvm_unban", ["amethyst"]) == "refusé"                       # le brain seul
    os.makedirs(os.path.join(d, "control"), exist_ok=True)
    o = os.path.join(d, "control", "operator_override")
    json.dump({"order": "continue comme ça"}, open(o, "w"))
    assert sup.command("dvm_unban", ["amethyst"]) == "refusé"                       # un message d'Alix qui parle d'autre chose
    json.dump({"order": "Amethyst Isle autorisée"}, open(o, "w"))
    assert sup.command("dvm_unban", ["sacred"]) == "refusé"
    assert sup.command("dvm_unban", ["amethyst"]) == "ok"
    assert list(json.load(open(ban))) == ["The Sacred Circle"] and "Amethyst Isle" not in sup.banned()
    assert [k for k, _ in evs].count("FIELD_UNBANNED") == 1
    json.dump({"Amethyst Isle": 1.0}, open(ban, "w"))
    os.utime(o, (time.time() - 7200,) * 2)                                          # vieux message
    assert sup.command("dvm_unban", ["amethyst"]) == "refusé"


def test_interrupteurs_du_chantier():
    """dvm_set optCd|optFull|optFlameSell|optCad et hot : commandes fixes, valeurs contrôlées."""
    assert dvm.build("dvm_set", ["optCd", "on"]) == '(window.DVM["optCd"] = true, \'ok\')'
    assert dvm.build("dvm_set", ["optSec", "off"]) == '(window.DVM["optSec"] = false, \'ok\')'
    assert dvm.build("dvm_set", ["optVente", "on"]) == '(window.DVM["optVente"] = true, \'ok\')'
    assert dvm.build("dvm_set", ["optPlein", "2"]) == '(window.DVM["optPlein"] = 2, \'ok\')'
    assert dvm.build("dvm_set", ["planS", "300"]) == '(window.DVM["planS"] = 300, \'ok\')'
    assert dvm.build("dvm_set", ["flameMax", "50"]) == '(window.DVM["flameMax"] = 50, \'ok\')'
    assert dvm.build("dvm_set", ["optMarche", "on"]) == '(window.DVM["optMarche"] = true, \'ok\')'
    assert dvm.build("dvm_set", ["optChamp", "on"]) == '(window.DVM["optChamp"] = true, \'ok\')'
    assert dvm.build("dvm_set", ["hot", "spectral", "shock", "meteor", "flame"]) == '(window.DVM["hot"] = ["spectral", "shock", "meteor", "flame"], \'ok\')'
    for bad in (["optCd", "7"], ["hot", "x;alert(1)"], ["optInconnu", "on"]):
        with pytest.raises(ValueError):
            dvm.build("dvm_set", bad)


def test_lot_de_charms():
    """dvm_lot : borné, et jamais mémorisé (sinon un rechargement relancerait tout le lot)."""
    assert dvm.build("dvm_lot", ["1000"]) == "(window.DVM.lot = 1000, 'ok')"
    for bad in ([], ["30001"], ["-5"], ["1e4"], ["10", "20"]):
        with pytest.raises(ValueError):
            dvm.build("dvm_lot", bad)
    assert "lot" not in dvm.SET_SPEC


def test_aller_chercher_une_matiere():
    assert dvm.build("dvm_fetch", ["pyrite", "80"]).count("window.DVM.fetch = {k: \"pyrite\", n: 80}") == 1
    for bad in (["pyrite"], ["pyrite", "0"], ["pyrite", "9999"], ["x;y", "5"]):
        with pytest.raises(ValueError):
            dvm.build("dvm_fetch", bad)


def test_lot_et_depenses_gardes_au_rechargement(tmp_path):
    """Un rechargement garde les dépenses de l'heure (limite 15 %/h) et ce qui reste du lot ; un vieux lot est oublié."""
    class Page:
        def __init__(self): self.seen = None
        def eval(self, js, **k):
            if "learnedExport" in js:
                return json.dumps({"field": "Quartz Ring", "tool": 1, "bagCap": 10, "m": {}, "lot": 640, "upTo": 42, "spent": [{"t": 1, "c": 5000, "k": "charm"}]})
            if "learnedImport" in js:
                self.seen = json.loads(js[js.index("(") + 1:js.rindex(")")])
            return 1
    sup = dvm.Supervisor.__new__(dvm.Supervisor)
    sup.cdp, sup.log, sup._learned_path = Page(), lambda *a: None, lambda: str(tmp_path / "l.json")
    sup.save_learned()
    sup.load_learned("Quartz Ring")
    assert sup.cdp.seen["upTo"] == 42 and sup.cdp.seen["lot"] == 640 and sup.cdp.seen["spent"][0]["c"] == 5000
    d = json.load(open(tmp_path / "l.json")); d["lot"]["t"] -= 7 * 3600; json.dump(d, open(tmp_path / "l.json", "w"))
    sup.load_learned("Quartz Ring")
    assert "lot" not in sup.cdp.seen and sup.cdp.seen["upTo"] == 42


def test_lot_de_charms_pas_une_alerte():
    """80 min à la table pour un lot voulu : ni gain faible, ni quête figée ; sans lot, l'alerte part toujours."""
    q = {"golem": {"title": "THREE IS A CROWD", "st": 1, "p": [80], "goals": [{"t": "use", "mat": "tonicSwift", "n": 333}]}}
    for lot, n in ((4000, 0), (0, 2)):
        sup, evs, _ = make([])
        sup.active = True
        for i in range(81):
            sup.status = {"coinsPerS": 200, "questState": q, "phase": "base", "lot": lot}
            sup.cdp.replies = [1_000_000]
            sup.watchdog(False, 1_800_000_000.0 + 60 * i)
        assert len([1 for k, _ in evs if k == "STALLED"]) == n


def test_seances_de_tirage_entrecoupees_de_tours_pas_une_alerte():
    # 23/12 20:40 : 10 min à la table, un tour isolé, et ainsi de suite : 1,5 M/h contre 2,9 « prévus », fausse alerte
    sup, evs, _ = make([])
    sup.active, total = True, 1_000_000
    for i in range(121):
        jeu = i % 12 >= 10
        total += 100_000 if jeu else 0
        sup.status = {"coinsPerS": 9000, "phase": "farm" if jeu else "base", "lot": 9000, "sellLv": 43 if i < 50 else 44}
        sup.cdp.replies = [total]
        sup.watchdog(False, 1_800_000_000.0 + 60 * i)
    assert not [1 for k, _ in evs if k == "STALLED"]
    assert sup.watch["day"]["buys"] == ["convoyeur 44"]


def test_lot_de_charms_enregistre_chaque_minute_et_a_la_fin(monkeypatch):
    # 23/12 17:37 : rechargement juste après un lot, compteur vieux de 10 min relu (469 au lieu de 22.500)
    n = []
    sup, _, _ = make([])
    monkeypatch.setattr(sup, "save_learned", lambda: (n.append(1), setattr(sup, "t_learned", time.time())))
    for f in ("shop_check", "quest_check"):
        monkeypatch.setattr(sup, f, lambda *a: None)
    sup.active, sup.t_replan = True, time.time()
    def passe(lot, age):
        sup.cdp.eval = lambda js, **k: status(lot=lot) if "status" in js else "[]"
        sup.t_status, sup.t_learned = 0, time.time() - age
        sup.poll()
        return len(n)
    assert passe(0, 100) == 0
    assert passe(2500, 5) == 1                               # le lot commence
    assert passe(2400, 30) == 1 and passe(2300, 70) == 2     # puis chaque minute
    assert passe(0, 5) == 3                                  # et dès qu'il est fini
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.py"), encoding="utf-8").read()
    r = src[src.index('elif op == "reload"'):]
    assert r.index("save_learned()") < r.index("sys.exit(0)")


def test_macro_changee_sur_le_disque_ne_boucle_pas(tmp_path, monkeypatch):
    # 23/12 21:06 : navigateur relancé entre la modification de la macro et le rechargement du bot -> réinjection sans fin
    p = tmp_path / "dvm.js"
    p.write_text("D.version = 'ac-999';   // essai")
    monkeypatch.setattr(dvm, "JS_PATH", str(p))
    sup, _, _ = make([])
    page = {"v": ""}
    def ev(js, **k):
        if "D.version = 'ac-999'" in js:
            page["v"] = "ac-999"
            return "ok"
        return page["v"] if js.startswith("window.DVM && window.DVM.version") else True
    sup.cdp.eval = ev
    monkeypatch.setattr(dvm.time, "sleep", lambda s: None)
    assert sup.want == dvm.JS_VERSION
    sup.ensure()
    assert sup.want == "ac-999"
    page["n"] = 0
    monkeypatch.setattr(sup, "inject", lambda: page.update(n=page["n"] + 1))
    sup.ensure()
    assert page["n"] == 0


def test_vente_sans_chemin_n_ecarte_pas_le_champ(monkeypatch):
    # 23/12 22:06 : deux ventes ratées de suite, Obsidian Shelf écarté 30 min à tort
    monkeypatch.setattr(dvm.time, "sleep", lambda s: None)
    sup, evs, _ = make([])
    sup.active, sup.field, starts = True, "Obsidian Shelf", []
    sup.cdp.eval = lambda js, **k: "Obsidian Shelf"
    monkeypatch.setattr(sup, "start", starts.append)
    monkeypatch.setattr(sup, "go_home", lambda: None)
    monkeypatch.setattr(sup, "stop", lambda **k: evs.append(("STOP", k)))
    for _ in range(4):
        sup.fail("DVM s'est arrêté seul : pas de chemin vers la station de vente | vente ratée : arrêt")
    assert starts == ["Obsidian Shelf"] * 4 and not sup.bad_fields and not [1 for k, _ in evs if k == "STOP"]
    sup.fail("DVM s'est arrêté seul : pas de chemin vers la station de vente")       # cinquième en 10 min : vrai problème
    assert [1 for k, _ in evs if k == "DVM_FAIL"] and not sup.bad_fields


def test_reinjection_page_figee_second_essai(monkeypatch):
    # 24/12 20:09 : 26 s de gel après l'injection, délai dépassé, retour à la boucle vision alors que tout allait bien
    monkeypatch.setattr(dvm.time, "sleep", lambda s: None)
    sup, evs, _ = make([])
    vus = []

    def start(field, rate=[1]):
        vus.append(field)
        if rate and rate.pop():
            raise TimeoutError("Connection timed out")
        sup.active = True
    monkeypatch.setattr(sup, "start", start)
    sup.start_patient("Obsidian Shelf")
    assert vus == ["Obsidian Shelf"] * 2 and sup.active and not evs

    def refuse(field):
        vus.append(field)
        raise RuntimeError("window.__mine absent")
    monkeypatch.setattr(sup, "start", refuse)
    with pytest.raises(RuntimeError):          # une vraie erreur remonte tout de suite, sans second essai
        sup.start_patient("Obsidian Shelf")
    assert len(vus) == 3


def test_messages_dans_l_ordre_au_changement_de_seconde(monkeypatch):
    # 24/12 : même milliseconde en fin de seconde, le second message était classé avant le premier
    sup, _, d = make([])
    monkeypatch.setattr(dvm.time, "time", lambda: 1798146599.999)
    for k in range(3):
        sup.notify(f"m{k}")
    assert _messages(d) == ["m0", "m1", "m2"]
