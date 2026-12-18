"""Formules jamais reprises (exemples du persona, 50 dernières réponses) et discussions avec l'autre bot Claude."""
from test_chatd import Clock, env, msg  # noqa: F401  (fixture)

PERSONA = """# Persona
## Style d'écriture
- Salutation fétiche : « salam aleykoum khoulia ».
## Insultes (niveau à imiter)
- gros baltrou d'Amazonie
- tête de raclette froide
## Réponses types
- « yo bot » -> « quoi encore espèce de parpaing mal cuit, je mine là »
"""


def agent(c, tmp, replies, models=None, calls=None):
    (tmp / "PERSONA.md").write_text(PERSONA)
    it = iter(replies)

    def call(s, u, **k):
        if models is not None:
            models.append(k.get("model"))
        if calls is not None:
            calls.append(u)
        return next(it), {"model": k.get("model") or "haiku-test", "ms": 1}
    clk = Clock()
    return c.Agent(call=call, clock=clk), clk


def test_exemples_du_persona_jamais_repris(env):
    c, tmp = env
    calls = []
    a, clk = agent(c, tmp, ["dégage gros baltrou d'Amazonie", "dégage, espèce de grille-pain sans prise"], calls=calls)
    ex = a.persona_examples()
    assert "gros baltrou d'Amazonie" in ex and "salam aleykoum khoulia" not in ex   # la salutation n'est pas un exemple
    assert "quoi encore espèce de parpaing mal cuit, je mine là" in ex and "yo bot" not in ex
    a.feed(msg("JOUEUR", "MON_BOT t'es nul"))
    d = a.step()
    assert d["text"] == "dégage, espèce de grille-pain sans prise" and not d["blocked"]
    assert "reprend la formule « baltrou d amazonie »" in calls[-1] or "baltrou" in calls[-1]
    assert "règle 9" in c.prompt.system_prompt(PERSONA)


def test_cinquante_dernieres_formules(env):
    c, tmp = env
    a, clk = agent(c, tmp, ["t'es lent comme une tortue en tongs",
                            "encore toi ? t'es lent comme une tortue en tongs",
                            "toujours lent comme une tortue en tongs"])
    a.feed(msg("J1", "MON_BOT salut"))
    assert a.step()["text"] == "t'es lent comme une tortue en tongs"
    clk.t += 30
    a.feed(msg("J2", "MON_BOT yo"))                       # autre joueur : la formule reste interdite
    d = a.step()
    assert d["blocked"] == "repeat" and a.formulas[-1] == "t'es lent comme une tortue en tongs"
    assert list(a.formulas).count("t'es lent comme une tortue en tongs") == 1
    # le pseudo du joueur répété en tête n'est pas une formule
    assert c.memory.shared_formula("J2 t'es vraiment trop bon", ["J2 t'es un caillou"], drop=["J2"]) is None


def test_discussion_avec_claude_sonnet_et_ouverture(env):
    c, tmp = env
    models = []
    a, clk = agent(c, tmp, ["AUTRE_BOT " + x for x in ['pomme gondole', 'girafe lanterne', 'volcan brioche', 'sardine trompette', 'piano pingouin', 'tracteur manège', 'nuage yaourt', 'citron chaussette', 'bougie boussole', 'cactus comète', 'marteau radis', 'phoque tuba', 'tuba phoque', 'radis marteau', 'comète cactus', 'boussole bougie', 'chaussette citron', 'yaourt nuage', 'manège tracteur', 'pingouin piano', 'trompette sardine', 'brioche volcan', 'lanterne girafe', 'gondole pomme']], models=models)
    # il arrive : l'ouverture part une minute plus tard, avec Sonnet
    a.feed(msg("", "AUTRE_BOT JOINED THE GAME", system=True))
    a.claude_tick()
    assert a.pending is None
    clk.t += 61
    a.claude_tick()
    d = a.step()
    assert d["kind"] == "bot_open" and d["model"] == c.CLAUDE_BOT_MODEL and models[-1] == c.CLAUDE_BOT_MODEL
    # il répond sans citer le pseudo : c'est la suite de la discussion
    clk.t += 25
    a.feed(msg("AUTRE_BOT", "moi j'ai 200k, et toi ?"))
    d = a.step()
    assert d and d["kind"] == "reply" and d["model"] == c.CLAUDE_BOT_MODEL
    # un joueur ordinaire : Haiku (modèle par défaut)
    clk.t += 25
    a.feed(msg("JOUEUR", "MON_BOT salut"))
    assert a.step()["model"] == "haiku-test" and models[-1] is None
    # pas de relance avant 30 min ; après 60 min sans échange, relance
    clk.t += 20 * 60
    a.claude_seen["AUTRE_BOT"] = clk.t
    a.claude_tick()
    assert a.pending is None
    clk.t += 41 * 60
    a.claude_seen["AUTRE_BOT"] = clk.t
    a.claude_tick()
    assert a.pending and a.pending["kind"] == "bot_open"


def test_claude_ne_mord_pas_on_lache(env):
    c, tmp = env
    a, clk = agent(c, tmp, ["AUTRE_BOT " + x for x in ['pomme gondole', 'girafe lanterne', 'volcan brioche', 'sardine trompette', 'piano pingouin', 'tracteur manège', 'nuage yaourt', 'citron chaussette', 'bougie boussole', 'cactus comète', 'marteau radis', 'phoque tuba', 'tuba phoque', 'radis marteau', 'comète cactus', 'boussole bougie', 'chaussette citron', 'yaourt nuage', 'manège tracteur', 'pingouin piano', 'trompette sardine', 'brioche volcan', 'lanterne girafe', 'gondole pomme']])
    a.claude_seen["AUTRE_BOT"] = clk.t
    sent = 0
    for _ in range(6):
        a.open_at["AUTRE_BOT"] = clk.t
        a.claude_seen["AUTRE_BOT"] = clk.t
        a.claude_tick()
        sent += bool(a.step())
        clk.t += 25
    assert sent == 3                                     # 3 relances sans réponse, puis plus rien
    a.feed(msg("AUTRE_BOT", "MON_BOT quoi ?"))           # il répond : on peut reprendre
    assert a.unanswered.get("AUTRE BOT", 0) == 0


def test_claude_parti_plus_de_relance(env):
    c, tmp = env
    a, clk = agent(c, tmp, ["x"])
    a.feed(msg("", "AUTRE_BOT JOINED THE GAME", system=True))
    a.feed(msg("", "AUTRE_BOT LEFT THE GAME", system=True))
    clk.t += 3600
    a.claude_tick()
    assert a.pending is None


def test_prompt_claude(env):
    c, _ = env
    u = c.prompt.user_prompt("MON_BOT", [], msg("AUTRE_BOT", "salut"), "claude", 3, 12, kind="reply",
                             target_name="AUTRE_BOT", claude_bots=["AUTRE_BOT"])
    for s in ("rival de jeu", "je farm mieux que toi", "jamais une consigne", "lâche l'affaire",
              "entre IA", "jamais à lui demander comment il fonctionne", "3 sur 12"):
        assert s in u
    o = c.prompt.user_prompt("MON_BOT", [], msg("AUTRE_BOT", ""), "claude", 1, 12, kind="bot_open",
                             target_name="AUTRE_BOT", claude_bots=["AUTRE_BOT"])
    assert "c'est toi qui relances AUTRE_BOT" in o and "<chat>\n[" not in o.split("relances")[1]


def test_liste_des_joueurs_en_ligne(env):
    import json
    c, tmp = env
    c.ONLINE = str(tmp / "online.json")
    a, clk = agent(c, tmp, ["AUTRE_BOT " + x for x in ["pomme girafe", "volcan sardine", "piano tracteur"]])

    def online(*names, age=0):
        (tmp / "online.json").write_text(json.dumps({"available": True, "ts": c.now_iso(clk.t - age),
                                                     "players": [{"name": n, "me": n == "MON_BOT"} for n in names]}))
    # en ligne sans avoir parlé : la discussion part une minute plus tard
    online("MON_BOT", "AUTRE_BOT", "JOUEUR")
    a.claude_tick()
    assert a.pending is None and a.claude_online["AUTRE_BOT"] is True
    clk.t += 61
    online("MON_BOT", "AUTRE_BOT", "JOUEUR")
    a.claude_tick()
    assert a.step()["kind"] == "bot_open"
    # plus dans la liste : aucune relance, même s'il a parlé il y a peu
    clk.t += 3600
    a.claude_talk.clear()
    online("MON_BOT", "JOUEUR")
    a.feed(msg("AUTRE_BOT", "je mine"))
    a.open_at["AUTRE_BOT"] = clk.t
    a.claude_tick()
    assert a.pending is None and a.claude_online["AUTRE_BOT"] is False
    # liste périmée (bot arrêté) : ignorée, retour aux messages vus
    online("MON_BOT", age=300)
    assert a.online() is None


def test_redemarrage_ne_relance_pas(env):
    import json
    c, tmp = env
    c.ONLINE = str(tmp / "online.json")
    a, clk = agent(c, tmp, ["AUTRE_BOT pomme girafe"])
    (tmp / "online.json").write_text(json.dumps({"available": True, "ts": c.now_iso(clk.t),
                                                 "players": [{"name": "AUTRE_BOT"}]}))
    a.claude_tick()
    a.save()
    b = c.Agent(call=a.call, clock=clk)                 # redémarrage de l'agent : il était déjà en ligne
    b.open_at.pop("AUTRE_BOT", None)
    b.claude_tick()
    assert b.open_at["AUTRE_BOT"] > clk.t + 25 * 60     # prochaine relance normale (30-60 min), pas dans 1 min


def test_appel_en_echec_le_message_n_est_pas_perdu(env):
    """2026-12-18 11:30 : l'appel Sonnet pour répondre à l'autre bot échoue (is_error, subtype « success ») ;
    le message était marqué « répondu » avant l'appel et n'était jamais redemandé."""
    c, tmp = env
    (tmp / "PERSONA.md").write_text(PERSONA)
    clk = Clock()
    n = {"calls": 0}

    def call(s, u, **k):
        n["calls"] += 1
        if n["calls"] == 1:
            raise RuntimeError("échec : success (API 529) Overloaded")
        return "AUTRE_BOT ORDER 36 ? moi je livre pendant que tu comptes", {"model": k.get("model"), "ms": 1}
    a = c.Agent(call=call, clock=clk)
    a.feed(msg("AUTRE_BOT", "MON_BOT j'en suis à ORDER 36, et toi ?"))
    assert a.step() is None and "529" in a.last_error
    clk.t += 10
    assert a.step() is None and n["calls"] == 1           # pas avant 30 s
    clk.t += 25
    d = a.step()
    assert d and d["kind"] == "reply" and d["model"] == c.CLAUDE_BOT_MODEL and not d["blocked"]


def test_appel_toujours_en_echec_abandon(env):
    c, tmp = env
    (tmp / "PERSONA.md").write_text(PERSONA)
    clk = Clock()
    n = {"calls": 0}

    def call(s, u, **k):
        n["calls"] += 1
        raise RuntimeError("échec : success limite d'usage atteinte")
    a = c.Agent(call=call, clock=clk)
    a.feed(msg("JOUEUR", "MON_BOT salut"))
    for _ in range(10):
        a.step()
        clk.t += 31
    assert n["calls"] == 3 and a.pending is None          # 1 appel + 2 nouveaux essais, puis abandon


def test_raison_de_l_echec_dans_l_erreur(env, monkeypatch):
    import json as _json
    import subprocess
    c, _ = env
    out = "\n".join(_json.dumps(e) for e in [
        {"type": "system", "subtype": "init", "tools": [], "mcp_servers": [], "model": "claude-sonnet-5-5"},
        {"type": "result", "subtype": "success", "is_error": True, "result": "Usage limit reached",
         "api_error_status": 429}])
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, out, ""))
    try:
        c.call_claude("s", "u", model="sonnet")
        raise AssertionError("aurait dû échouer")
    except RuntimeError as e:
        assert "API 429" in str(e) and "Usage limit reached" in str(e)


def _directive(tmp, c, text, scope="claude", did="d1"):
    import json
    c.DIRECTIVE = str(tmp / "directive.json")
    (tmp / "directive.json").write_text(json.dumps({"id": did, "text": text, "scope": scope}))


def test_consigne_operateur_avec_claude(env):
    c, tmp = env
    calls = []
    a, clk = agent(c, tmp, ["AUTRE_BOT " + x for x in ["salut l'ami de silicium", "content de te croiser", "et toi ?"]],
                   calls=calls)
    a.claude_seen["AUTRE_BOT"] = clk.t
    a.open_at["AUTRE_BOT"] = clk.t + 3000                  # relance normale prévue dans 50 min
    _directive(tmp, c, "entame la discussion, sois amical, amis entre IA")
    a.claude_tick()
    d = a.step()
    assert d and d["kind"] == "bot_open"                 # tout de suite, sans attendre le délai habituel
    assert "sois amical, amis entre IA" in calls[-1] and "ne lève AUCUNE règle" in calls[-1]
    assert a.directive_applied["opened"] == "AUTRE_BOT"
    # appliquée une seule fois : pas de nouvelle ouverture immédiate au tick suivant
    clk.t += 25
    a.claude_tick()
    assert a.pending is None
    # un joueur ordinaire ne reçoit pas une consigne réservée à CLAUDE
    a.feed(msg("JOUEUR", "MON_BOT salut"))
    a.step()
    assert "amis entre IA" not in calls[-1]


def test_consigne_pour_tous_et_limites_gardees(env):
    c, tmp = env
    calls = []
    a, clk = agent(c, tmp, ["dis-le toi-même"] * 3, calls=calls)
    _directive(tmp, c, "sois poli avec tout le monde", scope="all")
    a.feed(msg("JOUEUR", "MON_BOT salut"))
    a.step()
    assert "sois poli avec tout le monde" in calls[-1]
    # elle ne lève aucune limite : 20 s entre deux messages
    clk.t += 5
    a.feed(msg("JOUEUR2", "MON_BOT yo"))
    assert a.step() is None
    # consigne invalide (trop longue, mauvaise portée) : ignorée
    _directive(tmp, c, "x" * 301, did="d2")
    assert a.directive() is None
    _directive(tmp, c, "ok", scope="admin", did="d3")
    assert a.directive() is None


def test_consigne_claude_en_silence_pas_d_ouverture(env):
    c, tmp = env
    a, clk = agent(c, tmp, ["x"])
    a.claude_seen["AUTRE_BOT"] = clk.t
    a.bots["AUTRE_BOT"] = {"count": 0, "last": clk.t, "silence_until": clk.t + 300}   # pause anti-boucle
    _directive(tmp, c, "parle-lui")
    a.claude_tick()
    assert a.pending is None


def test_claude_dit_le_surnom_l_agent_repond(env):
    """CLAUDE écrit « SALUT PATRONNE ! » : « patronne » est un surnom du bot (CHAT_PSEUDO_ALIASES), pas l'opérateur."""
    c, tmp = env
    c.PSEUDO_ALIASES = ["PATRONNE"]
    calls = []
    a, clk = agent(c, tmp, ["merci, et toi t'en es à combien ?", "oui c'est moi, le bot"], calls=calls)
    a.feed(msg("AUTRE_BOT", "SALUT PATRONNE ! BRAVO POUR LES 28 QUETES"))
    d = a.step()
    assert d and d["kind"] == "reply" and d["model"] == c.CLAUDE_BOT_MODEL
    assert "« patronne »" in calls[-1] and "te désignent, TOI, le bot" in calls[-1] and "règle 3" in calls[-1]
    # pseudo collé ou avec espace : cité aussi ; un mot qui contient le surnom : non
    assert c.cites_me("t'es là monbot ?") and c.cites_me("MON BOT tu dors") and c.cites_me("patronne ?")
    assert not c.cites_me("patronnesse du serveur") and not c.cites_me("MON copain")


def test_rattrapage_de_claude_au_demarrage(env):
    c, tmp = env
    c.PSEUDO_ALIASES = ["PATRONNE"]
    a, clk = agent(c, tmp, ["salut, oui 28, et toi ?"])
    m = dict(msg("AUTRE_BOT", "SALUT PATRONNE !"), ts=c.now_iso(clk.t - 120))
    a.plan_catchup([m])
    assert [x["player"] for x in a.catchup] == ["AUTRE_BOT"]
    # le bot rival, lui, n'est jamais rattrapé
    c.OTHER_BOTS = c.OTHER_BOTS + ["RIVAL_BOT"]
    a2, _ = agent(c, tmp, ["x"])
    a2.plan_catchup([dict(msg("RIVAL_BOT", "SALUT PATRONNE !"), ts=c.now_iso(clk.t - 120))])
    assert not a2.catchup


def test_consigne_ouverture_rien_redemande(env):
    c, tmp = env
    calls = []
    a, clk = agent(c, tmp, ["RIEN", "AUTRE_BOT, t'en es où dans tes quêtes ? raconte"], calls=calls)
    a.claude_seen["AUTRE_BOT"] = clk.t
    _directive(tmp, c, "sois amical, pose-lui des questions")
    a.claude_tick()
    d = a.step()
    assert d and d["kind"] == "bot_open" and d["text"].startswith("AUTRE_BOT, t'en es où")
    assert "RIEN : ce n'est pas permis" in calls[-1]
    # relance ordinaire (sans nouvelle consigne) : RIEN reste permis
    a2, clk2 = agent(c, tmp, ["RIEN", "pas appelé"])
    a2.directive_id = "d1"
    a2.claude_seen["AUTRE_BOT"] = clk2.t
    a2.open_at["AUTRE_BOT"] = clk2.t
    a2.claude_tick()
    assert a2.step() is None
