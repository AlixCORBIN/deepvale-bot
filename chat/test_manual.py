"""Envoi manuel (formulaire de l'interface) et rattrapage des messages restés sans réponse."""
from test_chatd import Clock, env, fake, msg  # noqa: F401  (fixture)


def sent(c, clk, text):
    return {"ts": c.now_iso(clk.t), "from": "MON_BOT", "text": text, "system": False, "sent": True}


def at(c, clk, frm, text, dt=0):
    return {"ts": c.now_iso(clk.t + dt), "from": frm, "text": text, "system": False}


def test_envoi_manuel_puis_message_d_un_joueur(env):
    c, _ = env
    clk = Clock()
    calls = []
    a = c.Agent(call=fake("t'es qui toi", calls=calls), clock=clk)
    a.feed(sent(c, clk, "ravier ton pseudo est nul"))                  # tapé à la main par l'opérateur
    a.feed(msg("MON_BOT", "RAVIER TON PSEUDO EST NUL"))               # écho du jeu : compté une seule fois
    assert len(a.manual_times) == 1 and not a.awaiting_player and not a.own_times
    clk.t += 5
    a.feed(msg("RAVIER", "MON_BOT CALME TOI"))
    assert a.step() is None                                           # seule contrainte : 20 s après l'envoi
    clk.t += 16
    d = a.step()
    assert d and d["kind"] == "reply" and d["reply_to"]["from"] == "RAVIER"
    assert "tapé à la main par ton opérateur" in calls[-1][1]
    # un commentaire spontané reste possible après un envoi manuel (pas de « seul à parler »)
    c.AMBIENT_P = 1
    a2 = c.Agent(call=fake("ok"), clock=clk)
    clk.t += 600
    a2.feed(sent(c, clk, "un autre message manuel"))
    clk.t += 25
    a2.feed(msg("PASSANT", "quelqu'un a vu Goro"))
    assert a2.allowed("ambient", "PASSANT") is None
    # le quota horaire compte les envois manuels
    a3 = c.Agent(call=fake("ok"), clock=clk)
    a3.proposals.clear()
    a3.manual_times.clear()
    for i in range(30):
        a3.feed(sent(c, clk, f"message manuel numéro {i} assez long pour être unique"))
        clk.t += 1
    clk.t += 30
    assert a3.allowed("reply", "X") == "hour_limit"


def test_rattrapage(env):
    c, _ = env
    clk = Clock()
    calls = []
    a = c.Agent(call=fake("yo", calls=calls), clock=clk)
    # C a eu sa réponse : pas de rattrapage pour lui
    a.feed(at(c, clk, "C", "MON_BOT T'ES LA"))
    assert a.step()
    clk.t += 120
    msgs = [
        at(c, clk, "VIEUX", "MON_BOT ALLO", -31 * 60),                # plus de 30 min : ignoré
        at(c, clk, "C", "MON_BOT T'ES LA", -120),
        at(c, clk, "A", "MON_BOT CALME TOI", -60),
        at(c, clk, "A", "MON_BOT FAIS PAS LE MALIN", -50),
        at(c, clk, "PASSANT", "il fait beau", -45),                   # pas adressé
        at(c, clk, "D", "MON_BOT 1", -40), at(c, clk, "E", "MON_BOT 2", -30), at(c, clk, "F", "MON_BOT 3", -20),
        at(c, clk, "RIVAL_BOT", "MON_BOT YO", -10),                   # un bot rival : pas de rattrapage
    ]
    c.OTHER_BOTS = c.OTHER_BOTS + ["RIVAL_BOT"]
    left = msgs + [{"ts": c.now_iso(clk.t - 5), "from": "", "text": "F LEFT THE GAME", "system": True}]
    assert a.plan_catchup(left) == ["A", "D", "E"]                     # F est parti : pas de rattrapage
    a.catchup.clear()
    a.catchup_done.clear()
    planned = a.plan_catchup(msgs)
    assert planned == ["D", "E", "F"]                                 # 3 au plus, les plus récents
    a.catchup.clear()
    a.catchup_done.clear()
    assert a.plan_catchup(msgs[:5]) == ["A"]
    assert a.catchup[0]["texts"] == ["MON_BOT CALME TOI", "MON_BOT FAIS PAS LE MALIN"]   # regroupés
    assert a.plan_catchup(msgs[:5]) == []                             # jamais deux fois
    seen = []
    a.call = lambda s_, u, **k: (seen.append(u), ("calme toi-même, je mine", {"model": "f", "ms": 1}))[1]
    clk.t += 30
    d = a.step()
    assert d["kind"] == "catchup" and d["text"].startswith("A ")      # pseudo cité (ajouté s'il manque)
    assert "restés sans réponse" in seen[-1] and "FAIS PAS LE MALIN" in seen[-1]


def test_rattrapage_espace_de_30_s(env):
    c, _ = env
    clk = Clock()
    a = c.Agent(call=fake("yo"), clock=clk)
    msgs = [at(c, clk, p, f"MON_BOT salut {p}", -60 + i) for i, p in enumerate(["J1", "J2", "J3"])]
    assert a.plan_catchup(msgs) == ["J1", "J2", "J3"]
    times = []
    for _ in range(200):
        d = a.step()
        if d:
            times.append(clk.t)
        clk.t += 1
    assert len(times) == 3 and all(b - a_ >= 30 for a_, b in zip(times, times[1:]))


def test_envoi_manuel_reconnu_au_demarrage(env):
    c, _ = env
    clk = Clock()
    a = c.Agent(call=fake("une vraie proposition"), clock=clk)
    a.feed(msg("J", "MON_BOT yo"))
    a.step()
    msgs = [sent(c, clk, "une vraie proposition"), msg("MON_BOT", "UNE VRAIE PROPOSITION"),
            sent(c, clk, "tapé à la main"), msg("MON_BOT", "TAPE A LA MAIN"), msg("J", "salut")]
    marked = c.Agent(call=fake(), clock=clk).mark_manual(msgs)
    assert [bool(m.get("manual")) for m in marked] == [False, False, True, True, False]
    import prompt
    assert "tapé à la main par ton opérateur" in prompt.line(marked[2])


MENACE = "MON_BOT CALME TOI OU SINON JE VAIS TE DESACTIVER SUR LE PC DE TON OPERATEUR JE SUIS A"


def test_menace_adressee_appelle_une_vanne(env):
    """Message réel de 10:21:17 (pseudo et nom de l'opérateur remplacés) : il cite le bot, il doit recevoir une
    réponse. Le prompt demande une vanne pour la menace et une blague sans information sur l'opérateur et son PC."""
    c, _ = env
    import prompt
    clk = Clock()
    seen = []
    a = c.Agent(call=lambda s_, u, **k: (seen.append((s_, u)), ("mon PC c'est un grille-pain, essaie de le trouver",
                                                          {"model": "f", "ms": 1}))[1], clock=clk)
    a.feed(sent(c, clk, "ton pseudo est nul"))           # envoi manuel juste avant, comme ce matin
    clk.t += 38
    a.feed(msg("JOUEUR", MENACE))
    d = a.step()
    assert d and d["kind"] == "reply" and d["text"] == "mon PC c'est un grille-pain, essaie de le trouver"
    sysp, user = seen[-1]
    assert "reçoivent une vanne, jamais le silence" in sysp and "tu en rigoles au lieu de te taire" in sysp
    assert "une provocation ou une menace reçoit une vanne" in user and "DESACTIVER" in user
    assert "tapé à la main par ton opérateur" in user
