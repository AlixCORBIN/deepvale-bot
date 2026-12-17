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
