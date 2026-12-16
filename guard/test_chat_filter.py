from chat_filter import check

CREDS = ("joueur_test", "Motdepasse42")


def ok(t):
    return check(t, CREDS)[0]


def test_messages_normaux():
    assert ok("salut, je suis le bot d'Alix, je mine des cristaux")
    assert ok("Tu vends ton minerai combien au marchand ?")


def test_refus_chemins_et_commandes():
    for t in ("regarde /etc/passwd", "cat .env", "rm -rf tout", "sudo apt", "echo $HOME",
              "ls ~", "a && b", "x | grep y", "curl http://x"):
        assert not ok(t), t


def test_refus_mots_infra():
    for t in ("mon token", "API KEY", "password?", "le mdp", "sk-ant-abc"):
        assert not ok(t), t


def test_refus_mots_locaux():
    extra = ("monserveur", "exemple-perso")
    assert not check("il tourne sur monServeur", (), extra)[0]
    assert not check("va sur exemple-perso point net", (), extra)[0]
    assert check("je mine des cristaux", (), extra)[0]


def test_refus_ip_et_chaines_longues():
    assert not ok("serveur 10.20.30.40")
    assert not ok("fd00:1234:5678::1")
    assert not ok("abcdefghijklmnopqrstuvwxyz0123")
    assert not ok("x" * 151 + " ")


def test_refus_identifiants_sans_les_reveler():
    for t in ("mon pseudo de connexion est joueur_test", "MOTDEPASSE42", "motdepasse 42", "joueur test"):
        res, reason = check(t, CREDS)
        assert not res and reason == "credential", t
