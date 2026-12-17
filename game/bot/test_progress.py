import json
import progress

RAW = {"chains": [
    {"id": "pell", "npc": "FLINT", "st": 1, "i": 11, "p": [1100, 340, 0],
     "q": {"title": "THE BIG ORDER", "reward": 6000, "goals": [
         {"t": "mine", "n": 1100, "field": "Quartz Ring"}, {"t": "mine", "n": 1100, "field": "Amethyst Isle"},
         {"t": "mine", "n": 900, "field": "Emerald Terrace"}]},
     "done": [["FIRST SWING", 100], ["WHITE OUT", 4000]], "next": ["NEXT ONE", 2500]},
    {"id": "bram", "npc": "BRAM", "st": 2, "i": 3, "p": [630, 630],
     "q": {"title": "TWIN RUN", "reward": 1600, "goals": [{"t": "mine", "n": 630, "field": "Quartz Ring"},
                                                         {"t": "mine", "n": 630, "field": "Amethyst Isle"}]},
     "done": [], "next": None},
    {"id": "golem", "npc": "GOLEM", "st": 0, "i": 0, "p": [0],
     "q": {"title": "NUMBER ONE", "reward": 120000, "goals": [{"t": "hatch", "n": 1}]}, "done": [], "next": None}],
    "skills": ["slash", "shock", None, None], "coins": 50000, "mats": {"wood": 30, "clay": 2, "plank": 2},
    "bagCap": 350,
    "dvm": {"on": True, "phase": "farm", "field": "Amethyst Isle", "cps": 10.0, "trip": 30.0,
            "plan": json.dumps({"field": "Amethyst Isle", "quest": "THE BIG ORDER",
                                "goal": {"t": "mine", "field": "amethyst", "n": 1100}, "p": 340})}}


def test_format_v2():
    d = progress.build(RAW, {"WHITE OUT": {"ts": "2026-12-17T10:14:35", "reward": 4000}})
    assert d["version"] == 2
    assert d["quests"][0]["name"] == "TWIN RUN" and d["quests"][0]["state"] == "terminée à rendre"
    big = d["quests"][1]
    assert big["goals"][1]["text"] == "340/1100" and big["goals"][1]["field"] == "AMETHYST ISLE"
    assert d["quest"] == {"name": "TWIN RUN", "giver": "BRAM", "done": 1260, "goal": 1260}
    assert d["quests_done"] == ["FIRST SWING", "WHITE OUT"]
    assert d["quests_done_detail"][1]["ts"] == "2026-12-17T10:14:35"
    assert d["next_quests"] == [{"name": "NEXT ONE", "giver": "FLINT", "reward": 2500}]
    assert d["npcs_waiting"][0]["giver"] == "GOLEM"
    assert d["doing"]["bags_left"] == 3 and d["doing"]["left"] == 760
    assert d["doing"]["minutes_left"] == round((760 / 10 + 3 * 30) / 60, 1)
    assert d["skills"] == ["SLASH", "SHOCK"] and d["skill_slots"] == ["SLASH", "SHOCK", None, None]
    assert d["last_skill"] == "SHOCK"


def test_nom_filtre():
    assert progress.name("<b>evil</b>; rm -rf /") == "BEVILB RM -RF"
    assert progress.name(None) is None and progress.name("x" * 99) == "X" * 40


def test_nouvelle_competence():
    d = progress.build(RAW, None, ["SLASH"], "SLASH")
    assert d["last_skill"] == "SHOCK"


def test_eta_mesuree():
    w = progress.ProgressWriter.__new__(progress.ProgressWriter)
    d = {"quest": "Q", "quest_field": "F", "quest_field_farmed": True, "left": 1000, "minutes_left": 1.0}
    w.measured_eta(d, 0)
    assert d["eta_source"] == "modèle DVM"
    d = {"quest": "Q", "quest_field": "F", "quest_field_farmed": True, "left": 700, "minutes_left": 1.0}
    w.measured_eta(d, 300)                       # 300 cristaux en 5 min -> 1 par s
    assert d["eta_source"] == "mesuré" and d["minutes_left"] == round(700 / 60, 1) and d["rate_per_h"] == 3600


def test_champ_vise_pas_farme():
    raw = json.loads(json.dumps(RAW)); raw["dvm"]["field"] = "Quartz Ring"
    d = progress.build(raw)
    assert d["doing"]["quest_field_farmed"] is False and "minutes_left" not in d["doing"]
