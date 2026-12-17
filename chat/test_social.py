"""Agent sociable : autres bots au pseudo exact, commentaires spontanés, saluts, exploits, règles de silence."""
import importlib
import json

import pytest

from test_chatd import Clock, msg


@pytest.fixture()
def soc(tmp_path, monkeypatch):
    (tmp_path / "out").mkdir()
    (tmp_path / "PERSONA.md").write_text("# Persona de test\n")
    for k, v in {"CHAT_OUT": tmp_path / "out", "CHAT_PERSONA": tmp_path / "PERSONA.md", "CHAT_IN": tmp_path / "ev.log",
                 "CHAT_MEMORY": tmp_path / "mem", "CHAT_STATS": tmp_path / "absent.json",
                 "CHAT_PSEUDO": "MON_COPAIN", "CHAT_OTHER_BOTS": "COPAIN,RIVAL_BOT", "CHAT_CLAUDE_BOTS": "COPAIN",
                 "CHAT_BOT_REPLY_P": "0", "CHAT_AMBIENT_P": "0", "CHAT_GREET_P": "0", "CHAT_ANNOUNCE_P": "0"}.items():
        monkeypatch.setenv(k, str(v))
    import chatd
    return importlib.reload(chatd)


def model(replies="YO", calls=None):
    seq = list(replies) if isinstance(replies, list) else None

    def call(system, user):
        if calls is not None:
            calls.append(user)
        return (seq.pop(0) if seq else replies), {"model": "fake", "ms": 1}
    return call


def sysmsg(text):
    return {"ts": "2026-12-17T09:00:00+0100", "from": "", "text": text, "system": True}


def test_pseudos_exacts(soc):
    c = soc
    assert c.OTHER_BOTS == ["COPAIN", "RIVAL_BOT"]
    a = c.Agent(call=model(), clock=Clock())
    assert a.is_bot("COPAIN") == "COPAIN" and a.is_bot("copain") == "COPAIN"
    assert a.is_bot("rival_bot") == "RIVAL_BOT" and a.is_bot("RIVAL BOT") == "RIVAL_BOT"
    assert a.is_bot("MON_COPAIN") is None and a.is_bot("COPAIN_FAN") is None and a.is_bot("RIVAL") is None
    assert not c.mentions("MON_COPAIN T'ES LA", "COPAIN")
    assert not c.mentions("COPAIN T'ES LA", "MON_COPAIN")
    assert c.mentions("YO MON_COPAIN", "MON_COPAIN") and c.mentions("COPAIN, T'ES LA", "COPAIN")


def test_jamais_de_reponse_a_soi_meme(soc):
    c = soc
    calls = []
    a = c.Agent(call=model(calls=calls), clock=Clock())
    c.AMBIENT_P = c.BOT_REPLY_P = 1
    a.feed(msg("MON_COPAIN", "MON_COPAIN ET COPAIN SONT DANS UN BATEAU"))
    a.feed(msg("mon_copain", "encore moi"))
    assert a.pending is None and a.step() is None and calls == []


def test_faux_pote_reserve_a_claude(soc):
    c = soc
    calls = []
    clk = Clock()
    a = c.Agent(call=model(["WESH MON REUF", "T'ES QUI TOI", "ENCORE TOI"], calls=calls), clock=clk)
    a.feed(msg("COPAIN", "MON_COPAIN T'AS COMBIEN"))
    d = a.step()
    assert d["other_bot"] and d["bot_kind"] == "claude"
    assert "COPAIN est l'autre bot Claude" in calls[-1] and "s'appelle COPAIN" in calls[-1]
    clk.t += 25
    a.feed(msg("RIVAL_BOT", "MON_COPAIN T'ES NUL"))
    d = a.step()
    assert d["bot_kind"] == "rival" and "pas de ton « faux pote »" in calls[-1]
    # un joueur au pseudo proche n'est pas un bot
    clk.t += 25
    a.feed(msg("COPAIN_FAN", "MON_COPAIN SALUT"))
    d = a.step()
    assert d["bot_kind"] is None and not d["other_bot"]


def test_anti_boucle_pour_chaque_bot(soc):
    c = soc
    clk = Clock()
    n = iter(["wesh", "bonjour", "coucou", "hello", "salut", "yo", "re", "hey", "bonsoir", "ola", "ciao", "hi", "plop", "kikou"])
    a = c.Agent(call=lambda s, u: (next(n), {"model": "f", "ms": 1}), clock=clk)
    for bot in ("COPAIN", "RIVAL_BOT"):
        got = 0
        for i in range(7):
            clk.t += 25
            a.feed(msg(bot, f"MON_COPAIN ECHANGE {i}"))
            got += bool(a.step())
        assert got == 5, bot                                    # 5 échanges puis 15 min de silence
        assert a.bots[bot]["silence_until"] > clk.t


def test_commentaire_spontane_et_rien(soc):
    c = soc
    calls = []
    clk = Clock()
    a = c.Agent(call=model(["RIEN", "pas mal ton slash", "RIEN"], calls=calls), clock=clk)
    c.AMBIENT_P = 1
    a.feed(msg("JOUEUR", "quelqu'un sait où est Goro ?"))
    assert a.step() is None and "ne s'adresse pas à toi" in calls[-1] and "RIEN" in calls[-1]
    clk.t += 30
    a.feed(msg("JOUEUR", "trop bien mon slash"))
    assert a.step() is None and len(calls) == 1            # 90 s entre deux commentaires soumis au modèle
    clk.t += 61
    d = a.step()
    assert d["kind"] == "ambient" and d["text"] == "pas mal ton slash"
    # une réponse directe passe avant un commentaire en attente
    clk.t += 25
    a.feed(msg("JOUEUR2", "bla bla"))
    a.feed(msg("JOUEUR3", "MON_COPAIN t'es là ?"))
    a.feed(msg("JOUEUR2", "bla bla bla"))
    assert a.pending["kind"] == "reply" and a.pending["target"] == "JOUEUR3"


def test_jamais_deux_messages_d_affilee(soc):
    c = soc
    clk = Clock()
    a = c.Agent(call=model(["salut", "salam aleykoum khoulia", "j'ai fini ma quête, gg moi"]), clock=clk)
    c.ANNOUNCE_P = 1
    a.feed(msg("JOUEUR", "MON_COPAIN yo"))
    assert a.step()["kind"] == "reply"
    clk.t += 30
    a.feed(sysmsg("SERVER RESTART SOON"))                  # aucun joueur n'a parlé depuis notre message
    assert a.step() is None and a.last_skip["why"] == "no_player_since" and a.pending is None
    # un événement de jeu est la seule exception
    a.poll_events({"events": []})
    a.poll_events({"events": [{"id": "e1", "ts": c.now_iso(clk.t), "label": "quête rendue à FLINT, +1.300 pièces"}]})
    d = a.step()
    assert d["kind"] == "event" and d["text"] == "salam aleykoum khoulia"
    # après qu'un joueur a parlé, la réaction redevient possible
    clk.t += 30
    a.feed(msg("PASSANT", "bravo"))
    a.feed(sysmsg("SERVER RESTART NOW"))
    assert a.step()["kind"] == "announce"


def test_seul_depuis_10_min(soc):
    c = soc
    clk = Clock()
    calls = []
    a = c.Agent(call=model("gg moi", calls=calls), clock=clk)
    a.poll_events({"events": [{"id": "vieux", "label": "ancien exploit"}]})   # démarrage : rien d'ancien n'est fêté
    assert a.pending is None
    a.poll_events({"events": [{"id": "e1", "ts": c.now_iso(clk.t), "label": "série de 4 sacs terminée"}]})
    assert a.step()["kind"] == "event"
    clk.t += 60
    a.poll_events({"events": [{"id": "e2", "ts": c.now_iso(clk.t), "label": "quête rendue à BRAM, +1.600 pièces"}]})
    assert a.step() is None and a.last_skip["why"] == "alone" and len(calls) == 1
    clk.t += 601                                            # 10 min plus tard, plus personne : il peut reparler
    e3 = {"id": "e3", "ts": c.now_iso(clk.t), "label": "nouvelle compétence débloquée"}
    a.poll_events({"events": [e3]})
    assert a.step()["kind"] == "event"
    assert "nouvelle compétence débloquée" in calls[-1] and "à la cantonade" in calls[-1]
    a.poll_events({"events": [e3]})
    assert a.pending is None                                # un même événement n'est fêté qu'une fois
    # un événement antérieur au démarrage de l'agent, ou de plus de 10 min, n'est jamais fêté
    a.poll_events({"events": [{"id": "avant", "ts": c.now_iso(a.started - 60), "label": "vieux"},
                              {"id": "sansheure", "label": "sans heure"}]})
    assert a.pending is None


def test_vanne_deux_fois_sans_reponse(soc):
    c = soc
    clk = Clock()
    texts = iter(["wesh", "bonjour", "coucou", "hello", "salut", "yo", "re", "hey", "bonsoir", "ola", "ciao", "hi", "plop", "kikou"])
    a = c.Agent(call=lambda s, u: (next(texts), {"model": "f", "ms": 1}), clock=clk)
    c.GREET_P = 1
    sent = 0
    for round_ in range(3):
        a.feed(msg("AUTRE", "il fait beau"))                   # un autre joueur parle entre nos messages
        a.feed(sysmsg("MUET JOINED THE GAME"))
        sent += bool(a.step())
        clk.t += c.GREET_REPEAT_S + 1
    assert sent == 2 and a.last_skip["why"] == "unanswered"
    a.feed(msg("MUET", "MON_COPAIN quoi"))                   # il répond : le compteur repart de zéro
    assert a.unanswered.get("MUET") is None and a.step()["kind"] == "reply"


def test_annonce_du_serveur(soc):
    c = soc
    calls = []
    clk = Clock()
    a = c.Agent(call=model("enfin une pause", calls=calls), clock=clk)
    c.ANNOUNCE_P = 1
    a.feed(msg("JOUEUR", "re"))
    a.feed(sysmsg("SERVER RESTART IN 5 MINUTES"))
    d = a.step()
    assert d["kind"] == "announce" and "Annonce du serveur" in calls[-1]
    a.feed(sysmsg("JOUEUR LEFT THE GAME"))
    assert a.pending is None


def test_etat_persistant(soc):
    c = soc
    clk = Clock()
    a = c.Agent(call=model("yo"), clock=clk)
    a.feed(msg("JOUEUR", "MON_COPAIN salut"))
    a.step()
    st = json.loads((a.players.path.rsplit("/", 2)[0] + "/out/state.json") and
                    open(c.OUT + "/state.json").read())
    assert st["limits"]["per_hour"] == 30 and st["awaiting_player"] is True and st["unanswered"] == {"JOUEUR": 1}
    b = c.Agent(call=model("yo"), clock=clk)
    assert b.awaiting_player and b.unanswered == {"JOUEUR": 1}


def test_bienvenue_tirage(soc):
    c = soc
    c.GREET_P = 0.2
    clk = Clock()
    calls = []
    rolls = iter([0.5, 0.1, 0.05, 0.19, 0.0])
    a = c.Agent(call=model(["bienvenue chez les mineurs, sale parpaing mal cuit",
                            "bienvenue chez les mineurs, sale parpaing mal cuit",     # même texte : redemandé
                            "Lea, t'arrives enfin, le serveur sentait le vide",
                            "salam aleykoum khoulia, installe-toi"], calls=calls),
                clock=clk, rand=lambda: next(rolls))
    a.feed(sysmsg("MON_COPAIN JOINED THE GAME"))           # nous-mêmes : pas de tirage
    a.feed(sysmsg("BOB JOINED THE GAME"))                  # 0.5 : perdu
    assert a.pending is None
    assert [d["result"] for d in a.greet_draws] == ["nous-mêmes", "perdu"]
    a.feed(sysmsg("BOB JOINED THE GAME"))                  # 0.1 : gagné
    d = a.step()
    assert d["kind"] == "greet" and d["draw"] == {"roll": 0.1, "p": 0.2}
    assert d["text"].startswith("BOB ") and len(d["text"]) <= 80       # pseudo ajouté s'il manquait
    assert "vient de se connecter" in calls[-1] and "cite son pseudo BOB" in calls[-1]
    assert a.greet_draws[-1]["result"] == "gagné" and a.greet_draws[-1]["outcome"] == "proposé"
    # aucun joueur n'a parlé depuis : la bienvenue passe quand même (seules les limites générales restent)
    clk.t += 25
    a.feed(sysmsg("Lea JOINED THE GAME"))                  # 0.05 : gagné ; 1er texte déjà utilisé -> redemandé
    d = a.step()
    assert d["text"] == "Lea, t'arrives enfin, le serveur sentait le vide" and not d["blocked"]
    assert "Bienvenues déjà utilisées" in calls[-2] and "répète" in calls[-1]
    # déjà accueilli il y a moins de 6 h : pas de tirage
    clk.t += 3600
    a.feed(sysmsg("BOB JOINED THE GAME"))
    assert a.greet_draws[-1]["result"] == "déjà accueilli (6 h)" and a.pending is None
    # limite générale : moins de 20 s après une proposition, la bienvenue attend puis part
    clk.t += 5 * 3600
    a.feed(msg("X", "MON_COPAIN yo"))
    a.feed(sysmsg("BOB JOINED THE GAME"))                  # 0.19 : gagné, mais la réponse à X passe d'abord
    assert a.step()["kind"] == "reply"
    assert a.greet_draws[-1]["outcome"] == "pas envoyé : une réponse directe passait avant"
    a.feed(sysmsg("ZED JOINED THE GAME"))                  # 0.0 : gagné
    assert a.step() is None                                 # 20 s pas écoulées
    clk.t += 21
    assert a.step()["kind"] == "greet"
    import json
    st = json.loads(open(c.OUT + "/state.json").read())
    assert st["greet_p"] == 0.2 and st["greet_draws"][-1]["player"] == "ZED"
