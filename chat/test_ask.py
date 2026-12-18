"""« Répondre » demandé depuis l'interface (chat_ctx/requests/, écrit par deepvale-web seul)."""
import json

from test_chatd import Clock, env  # noqa: F401  (fixture)


def at(c, clk, frm, text, dt=0, **kw):
    return {"ts": c.now_iso(clk.t + dt), "from": frm, "text": text, "system": False, **kw}


def ask(c, d, clk, m, hint="", n=0, asked_dt=0):
    aid = f"ask-20261217T1040{n:02d}-abcde{n % 10}"
    (d / f"{aid}.json").write_text(json.dumps({"ts": m["ts"], "from": m["from"], "text": m["text"], "hint": hint,
                                               "asked_at": c.now_iso(clk.t + asked_dt)}))
    return aid


def setup(env, replies):
    c, tmp = env
    d = tmp / "requests"
    d.mkdir()
    c.ASK_DIR = str(d)
    clk = Clock()
    calls = []
    it = iter(replies)
    a = c.Agent(call=lambda s, u, **k: (calls.append(u), (next(it), {"model": "f", "ms": 1}))[1], clock=clk)
    return c, d, clk, a, calls


def test_reponse_demandee_avec_consigne(env):
    c, d, clk, a, calls = setup(env, ["t'as perdu ta course, retourne au tuto frr"])
    m = at(c, clk, "JOUEUR", "j'ai perdu ma course", -600)       # pas adressé, il y a 10 min
    a.feed(m)
    a.feed(at(c, clk, "MON_BOT", "un message à moi", -5, sent=True))  # envoyé juste avant : silence ordinaire
    clk.t += 16
    ask(c, d, clk, m, hint="vanne-le sur sa défaite")
    a.poll_asks()
    assert a.step() is None                                         # 20 s après notre dernier message
    clk.t += 5
    dr = a.step()
    assert dr["kind"] == "asked" and dr["text"] == "JOUEUR t'as perdu ta course, retourne au tuto frr"
    assert not dr["blocked"] and dr["hint"] == "vanne-le sur sa défaite"
    assert "Indication de ton opérateur" in calls[-1] and "vanne-le sur sa défaite" in calls[-1]
    assert "RIEN n'est pas permis" in calls[-1]
    a.poll_asks()
    assert not a.asks                                               # jamais traitée deux fois


def test_rien_redemande_puis_refus_motive(env):
    c, d, clk, a, calls = setup(env, ["RIEN", "REFUS: il parle de suicide, pas de vanne là-dessus"])
    m = at(c, clk, "JOUEUR", "un message", -60)
    a.feed(m)
    ask(c, d, clk, m)
    a.poll_asks()
    dr = a.step()
    assert "Ta première sortie était RIEN" in calls[-1]
    assert dr["blocked"] == "ligne rouge" and dr["refusal"].startswith("il parle de suicide") and dr["text"] == ""


def test_rien_deux_fois(env):
    c, d, clk, a, _ = setup(env, ["RIEN", "RIEN"])
    m = at(c, clk, "JOUEUR", "un message", -60)
    a.feed(m)
    ask(c, d, clk, m)
    a.poll_asks()
    dr = a.step()
    assert dr["blocked"] == "rien" and dr["refusal"]


def test_controles(env):
    c, d, clk, a, calls = setup(env, ["yo"] * 10)
    old = at(c, clk, "VIEUX", "salut", -31 * 60)
    mine = at(c, clk, "MON_BOT", "moi", -30)
    a.feed(old)
    a.feed(mine)
    ask(c, d, clk, old, n=1)
    ask(c, d, clk, at(c, clk, "FANTOME", "jamais dit", -10), n=2)   # absent du chat lu par l'agent
    ask(c, d, clk, mine, n=3)
    ask(c, d, clk, old, n=4, asked_dt=-11 * 60)                    # demande trop vieille : ignorée
    a.poll_asks()
    assert len(a.asks) == 3
    res = []
    for _ in range(3):
        clk.t += 21
        res.append(a.step()["blocked"])
    assert res == ["trop vieux", "introuvable", "pas un joueur"] and calls == []


def test_limites_de_rythme(env):
    c, d, clk, a, _ = setup(env, ["vanne un", "vanne deux"])
    m1, m2 = at(c, clk, "J1", "aaa", -30), at(c, clk, "J2", "bbb", -20)
    a.feed(m1)
    a.feed(m2)
    ask(c, d, clk, m1, n=1)
    ask(c, d, clk, m2, n=2)
    a.poll_asks()
    assert a.step()["text"] == "J1 vanne un"
    assert a.step() is None                                          # 20 s entre deux messages
    clk.t += 21
    assert a.step()["text"] == "J2 vanne deux"
    # quota horaire plein : la demande attend 5 min puis est refusée, avec la raison
    m3 = at(c, clk, "J3", "ccc")
    a.feed(m3)
    a.proposals.extend([clk.t] * 30)
    ask(c, d, clk, m3, n=3)
    a.poll_asks()
    assert a.step() is None
    clk.t += 301
    dr = a.step()
    assert dr["blocked"] == "limites" and "30 / h" in dr["refusal"]


def test_consigne_recopiee(env):
    c, d, clk, a, _ = setup(env, ["vanne-le sur sa défaite", "vanne-le sur sa défaite mdr"])
    m = at(c, clk, "JOUEUR", "gg", -60)
    a.feed(m)
    ask(c, d, clk, m, hint="vanne-le sur sa défaite")
    a.poll_asks()
    assert a.step()["blocked"] == "consigne recopiée"


def test_refus_jamais_envoye_hors_demande(env):
    c, _ = env
    assert c.parse_output("REFUS: non") == (None, None, "refus")
