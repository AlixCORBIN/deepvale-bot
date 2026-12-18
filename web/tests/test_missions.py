"""Onglet Missions : lecture validée de progress.json (formats 1 et 2), temps restant, résumé de l'agent de chat."""
import json

from test_read import client  # noqa: F401  (fixture)

V1 = {"ts": "2026-12-17T14:33:09", "quest": {"name": "THE BIG ORDER", "giver": "FLINT", "done": 2200, "goal": 4400},
      "skills": ["SLASH"], "last_skill": "SLASH",
      "quests_all": [{"npc": "FLINT", "title": "THE BIG ORDER", "p": [1100, 1100, 0, 0], "goals": [1100] * 4},
                     {"npc": "BRAM", "title": "PRISM GRIND", "p": [8, 0], "goals": [1500, 1]},
                     {"npc": "GORO", "title": "BAMBOO SAP", "p": [30, 8000, 3], "goals": [30, 8000, 3]}]}

V2 = {"ts": "2026-12-17T15:13:33+0100", "version": 2,
      "quest": {"name": "BAMBOO SAP", "giver": "GORO", "done": 30, "goal": 30},
      "quests": [{"name": "BAMBOO SAP", "giver": "GORO", "reward": 8000, "state": "terminée à rendre",
                  "goals": [{"type": "MAT", "done": 30, "goal": 30, "text": "30/30", "field": None, "color": None,
                             "material": "RESIN"}]},
                 {"name": "THE BIG ORDER", "giver": "FLINT", "reward": 6900, "state": "en cours",
                  "goals": [{"type": "MINE", "done": 1100, "goal": 1100, "field": "QUARTZ RING"},
                            {"type": "MINE", "done": 300, "goal": 1100, "field": "PRISM PLATEAU"}]},
                 {"name": "PRISM GRIND", "giver": "BRAM", "reward": None, "state": "en cours",
                  "goals": [{"type": "USE", "done": 0, "goal": 1, "material": "TONICCRYSTAL"}]}],
      "quests_done": ["FIRST SWING", "PRISM PICKER"],
      "quests_done_detail": [{"name": "FIRST SWING", "giver": "FLINT", "reward": 70},
                             {"name": "PRISM PICKER", "giver": "FLINT", "reward": 1300, "ts": "2026-12-17T02:14:00"}],
      "next_quests": [{"name": "FEATHER LEAF BERRY", "giver": "FLINT"}],
      "npcs_waiting": [{"giver": "GOLEM", "quest": "NUMBER ONE", "reward": 120000}],
      "doing": {"mode": "DVM", "field": "PRISM PLATEAU", "phase": "FARM", "quest": "THE BIG ORDER",
                "quest_field": "PRISM PLATEAU", "left": 800, "bags_left": 3, "minutes_left": 30, "eta_source": "mesuré"},
      "skills": ["SLASH", "SHOCK"], "skill_slots": ["SLASH", None, "SHOCK", None], "last_skill": "SHOCK",
      "shop_next": [{"item": "GLOVES", "price": 5000, "missing_items": {"feather": 3, "<x>": 2}, "missing_coins": 0,
                     "coins_needed_30pct": 1200}]}


def write(client, pr):
    (client.bridge / "progress.json").write_text(json.dumps(pr))


def test_en_attente(client):
    assert client.get("/api/missions").json() == {"available": False}


def test_format_1(client):
    write(client, V1)
    m = client.get("/api/missions").json()
    assert m["format"] == 1 and m["active"]["title"] == "THE BIG ORDER"
    assert [g["done"] for g in m["active"]["goals"]] == [1100, 1100, 0, 0]
    assert [q["title"] for q in m["ready"]] == ["BAMBOO SAP"]                # tous les objectifs atteints
    assert m["ready"][0]["state"] == "ready" and [q["title"] for q in m["others"]] == ["PRISM GRIND"]
    assert m["next"]["npcs"] == [{"npc": "GORO", "why": "RENDRE BAMBOO SAP", "reward": None}]
    assert m["skills"] == [{"key": 1, "name": "SLASH"}]


def test_format_2(client):
    write(client, V2)
    m = client.get("/api/missions").json()
    a = m["active"]
    assert m["format"] == 2 and a["title"] == "THE BIG ORDER"            # la quête visée par le bot
    assert [g["label"] for g in a["goals"]] == ["Miner · Quartz Ring", "Miner · Prism Plateau"]
    assert a["reward"] == {"coins": 6900, "mats": {}}
    assert a["eta_s"] == 1800 and a["eta_src"] == "mesuré" and a["eta_scope"] == "PRISM PLATEAU"
    assert [q["title"] for q in m["ready"]] == ["BAMBOO SAP"] and m["ready"][0]["goals"][0]["label"] == "Ramasser : résine"
    assert m["others"][0]["goals"][0]["label"] == "Utiliser : tonique de cristal"
    assert [d["title"] for d in m["done"]] == ["PRISM PICKER", "FIRST SWING"]       # la plus récente d'abord
    assert m["done"][0]["reward"]["coins"] == 1300 and m["done"][0]["at_hms"] == "02:14:00"
    n = m["next"]
    assert n["quests"] == [{"title": "FEATHER LEAF BERRY", "npc": "FLINT", "reward": None}]
    assert n["npcs"][0]["why"] == "RENDRE BAMBOO SAP" and n["npcs"][1]["why"] == "PROPOSE NUMBER ONE"
    assert n["buys"] == [{"item": "GLOVES", "cost": {"coins": 5000, "mats": {}},
                          "missing": {"coins": None, "mats": {"plumes": 3}}, "rule30": 1200}]
    assert m["skills"] == [{"key": 1, "name": "SLASH"}, {"key": 3, "name": "SHOCK"}]
    assert m["doing"] == {"mode": "DVM", "field": "PRISM PLATEAU", "phase": "FARM"} and m["stale"] is True


def test_temps_restant_estime():
    from app import missions
    missions._samples.clear()
    pr = json.loads(json.dumps(V1))
    missions.normalize(pr, now=1000)
    pr["quests_all"][0]["p"] = [1100, 1100, 600, 0]                          # +600 en 10 min
    m = missions.normalize(pr, now=1600)
    assert m["active"]["eta_src"] == "estimé" and m["active"]["eta_s"] == 1600   # 1600 restants à 1/s


def test_donnees_hostiles(client):
    write(client, {"ts": "x", "quest": "nope", "skills": "SLASH", "quests_all": {"a": 1}})
    m = client.get("/api/missions").json()
    assert m["available"] and m["active"] is None and m["skills"] == [] and m["ts"] is None
    write(client, {"quests_all": [{"title": "<img src=x>", "p": [1], "goals": [-5]}, 3, None]})
    assert client.get("/api/missions").json()["active"] is None


def test_resume_agent_chat(client):
    from app import chatctx
    write(client, V2)
    s = chatctx.build(client.bridge)
    assert s["quest"] == {"name": "THE BIG ORDER", "giver": "FLINT", "done": 1400, "goal": 2200}
    assert s["skills"] == ["SLASH", "SHOCK"] and s["last_quest_done"] == "PRISM PICKER" and s["quests_done"] == 2


def test_joueurs_en_ligne(client, tmp_path):
    import time
    from app import online
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    (client.bridge / "players_online.json").write_text(json.dumps({
        "ts": ts, "server": "SERVER 2",
        "players": [{"name": "MON_BOT", "me": True}, {"name": "AUTRE_BOT"}, "JOUEUR", {"name": "<img src=x>"},
                    {"name": "x" * 30}, "JOUEUR"]}))
    o = online.load(client.bridge)
    assert o["server"] == "SERVER 2" and o["stale"] is False and o["count"] == 3
    assert o["players"] == [{"name": "MON_BOT", "me": True}, {"name": "AUTRE_BOT", "me": False},
                            {"name": "JOUEUR", "me": False}]
    ctx = tmp_path / "ctx"
    ctx.mkdir()
    online.relay(client.bridge, ctx)
    assert json.loads((ctx / "online.json").read_text())["players"] == o["players"]
    (client.bridge / "players_online.json").unlink()
    assert online.load(client.bridge) == {"available": False}
    assert online.normalize({"ts": "2020-01-01T00:00:00", "players": []})["stale"] is True


def test_joueurs_en_ligne_format_du_jeu():
    import time
    from app import online
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    o = online.normalize({"ts": ts, "room": 2, "you": 20, "live": True,
                          "players": [{"id": 20, "name": "MON_BOT"}, {"id": 7, "name": "AUTRE_BOT", "color": "#fff"}]})
    assert o["server"] == "SERVER 2" and o["players"] == [{"name": "MON_BOT", "me": True}, {"name": "AUTRE_BOT", "me": False}]
    assert online.normalize({"ts": ts, "room": 2, "players": [], "live": False})["stale"] is True
