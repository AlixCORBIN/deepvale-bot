"""Résumé public pour l'agent de chat : liste fermée de champs, rien d'infra."""
import json
import time

from test_read import client  # noqa: F401  (fixture)


def test_resume(client, tmp_path, monkeypatch):
    from app import chatctx
    ctx = tmp_path / "chat_ctx"
    ctx.mkdir()
    monkeypatch.setattr(chatctx, "CTX", ctx)
    b = client.bridge
    today = time.strftime("%Y-%m-%d")
    (b / "status.json").write_text(json.dumps({
        "ts": f"{today}T01:00:00+0100", "state": "MINE", "paused": False, "money": 10540,
        "location_guess": "champ_amethyste", "cycle_count": 6, "cycle_avg_last10": {"units_per_h": 1053},
        "fps": 33, "cpu_pct": 137, "load_avg": 2.2, "bot_version": "src-x", "net": {"live": True},
        "problem": "/srv/secret", "quest": {"field": "quartz", "n": 9, "done": 2}}))
    (b / "events.log").write_text(json.dumps({"ts": f"{today}T00:10:00+0100", "type": "MONEY",
                                              "data": {"money": 9420, "delta": 20}}) + "\n")
    (b / "progress.json").write_text(json.dumps({
        "quest": {"name": "Prism Picker", "giver": "Flint", "done": 40, "goal": 200},
        "skills": ["SLASH", "rm -rf /", "x" * 80], "last_skill": "SLASH",
        "quests_done": ["FIRST SWING", "THREE COLORS"], "secret": "10.0.0.1"}))
    d = chatctx.write(b)
    assert json.loads((ctx / "summary.json").read_text()) == d
    assert d["money"] == 10540 and d["money_today"] == 1140 and d["activity"] == "mine"
    assert d["place"] == "champ d'améthyste" and d["crystals_per_hour"] == 1053
    assert d["quest"] == {"name": "PRISM PICKER", "giver": "FLINT", "done": 40, "goal": 200}
    assert d["skills"] == ["SLASH"] and d["last_skill"] == "SLASH" and d["last_quest_done"] == "THREE COLORS"
    text = json.dumps(d)
    for bad in ("srv", "fps", "cpu", "load", "version", "net", "10.0.0.1", "rm -rf", "problem", "secret"):
        assert bad not in text, bad


def test_resume_sans_sources(client, tmp_path, monkeypatch):
    from app import chatctx
    (client.bridge / "status.json").unlink()
    d = chatctx.build(client.bridge)
    assert set(d) == {"ts"}


def test_exploits_recents(client, tmp_path, monkeypatch):
    from app import chatctx
    now = time.time()

    def ev(age, t, d):
        ts = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now - age))
        return json.dumps({"ts": ts, "type": t, "data": d})
    lines = [
        ev(4000, "NPC_TALK", {"npc": "flint", "ok": True, "delta": 900}),                 # trop vieux
        ev(600, "QUEST_DONE", {"field": "quartz", "n": 6, "done": 6}),                   # série de sacs : non
        ev(500, "NPC_TALK", {"npc": "bram", "ok": True, "delta": 1600, "snaps": "npc/x.jpg"}),
        ev(450, "NPC_TALK", {"npc": "flint", "ok": True, "delta": None}),                 # pas de récompense lue
        ev(400, "ANNOUNCE", {"text": "QUEST DONE! RETURN TO FLIN", "capture": "a.jpg"}),  # pas encore rendue : non
        ev(350, "NEW_ITEM", {"item": "WOOD", "text": "+3 WOOD"}),                          # matériau courant : non
        ev(340, "NEW_ITEM", {"item": "GOLDEN PICKAXE", "text": "GOLDEN PICKAXE /srv/x"}),
        ev(300, "NEW_SKILL", {"slot": 2, "what": "case occupée"}),
        ev(200, "UNLOCK", {"text": "SKILL UNLOCKED: DASH"}),
        ev(100, "SOLD", {"units": 20}),
    ]
    out = chatctx.recent_events(lines, now)
    assert [e["label"] for e in out] == ["quête rendue à BRAM, +1.600 pièces", "objet rare trouvé : GOLDEN PICKAXE",
                                         "nouvelle compétence débloquée", "déblocage : SKILL UNLOCKED DASH"]
    assert out[0]["id"].endswith("|NPC_TALK")
    text = json.dumps(out)
    for bad in ("jpg", "snaps", "/srv", "WOOD", "sacs"):
        assert bad not in text, bad
