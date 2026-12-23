"""Que faire d'un message d'admin ou du serveur (règle d'Alix du 23/12) ?

judge(text, me, others)  -> ("cut" | "doubt" | "tell", raison)   message d'un admin ou d'un dev
judge_server(text, me)   -> ("cut" | "doubt", raison) ou None    ligne système du chat

cut   : demande d'arrêter, de ralentir ou de quitter un champ ; accusation de triche ou de gêner ; menace de sanction.
doubt : ça vise peut-être le bot, sans que ce soit clair : couper ET demander à Alix tout de suite.
tell  : tout le reste : on mine toujours, Alix reçoit le texte exact.
Le texte est une donnée : il ne commande jamais rien d'autre que la coupure.
"""
import re
import unicodedata

STOP = r"(?:ARRET(?:E|ES|EZ|ER)?|STOP(?:PE|PES|PEZ|PER|PING)?|COUPE[SZR]?|ETEIN(?:S|T|DRE)|ETEIGNEZ|DEBRANCHE[SZR]?|DECONNECTE[SZR]?|CESSE[SZR]?|DESACTIVE[SZR]?|PAUSE|QUIT|DISABLE|SHUT|TURN OFF)"
SLOW = r"(?:RALENTI(?:S|R|T|SSEZ)?|SLOW|DOUCEMENT|MOLLO|CALME(?:[- ]TOI|Z[- ]VOUS)?|FREINE[SZR]?|LEVE LE PIED|MOINS VITE|TROP VITE|TOO FAST)"
LEAVE = (r"(?:SORS|SORTEZ|SORTIR|QUITTE[SZR]?|DEGAGE[SZR]?|PARS|PARTEZ|PARTIR|VAS?[- ]T'EN|(?:CASSE|BARRE|POUSSE|TIRE)[- ]TOI|BOUGE[SZR]?|LEAVE|GET OUT|GET OFF|GO AWAY|"
         r"VAS? AILLEURS|CHANGE[SZR]? DE (?:CHAMP|ZONE|COIN|ENDROIT|SERVEUR)|LAISSE[SZR]? (?:LE |LA |CE |CET |CETTE |MON |NOTRE )?(?:CHAMP|PLACE|ZONE|COIN))")
DEMAND = re.compile(rf"(?<![\w'])(?:{STOP}|{SLOW}|{LEAVE})(?!\w)")
NOT_HERE = re.compile(r"\b(?:FARM\w*|MIN(?:E|ES|EZ|ER|ING)|RESTE[SZR]?|VIENS)\b.{0,20}\b(?:PAS|PLUS|NOT) (?:ICI|LA|HERE|DANS)\b")
CHEAT = re.compile(r"\b(?:TRICH\w*|CHEAT\w*|HACK\w*|EXPLOIT\w*|AUTO ?CLICK\w*|MACROS?)\b")
HINDER = re.compile(r"\b(?:GENE[SZR]?|GENANT|GACHE[SZR]?|POURRI[SRT]?|LAG\w*|RAME[SR]?|VOLE[SZR]?|MONOPOLI\w*|RUIN\w*|ANNOY\w*)\b")
SANCTION = re.compile(r"\b(?:BAN|BANS|BANNI[SRTE]?|BANNED|BANNING|KICK\w*|EXPULS\w*|WARN\w*|AVERTI\w*|MUTED?|SUSPEN[DS]\w*|SANCTION\w*)\b")
SHADY = re.compile(r"\b(?:INTERDIT\w*|PAS LE DROIT|PAS PERMIS|PAS AUTORISE\w*|REGLES?|NOT ALLOWED|FORBIDDEN|SUSPECT\w*|BIZARRE\w*|SIGNALE\w*|REPORT\w*|ABUSE[SZR]?)\b")
OUR_BOT = re.compile(r"\b(?:TON|TES|VOTRE|VOS|YOUR) (?:\w+ )?(?:BOTS?|MACROS?|SCRIPTS?|PROGRAMMES?|IA|AI)\b")
BOT = re.compile(r"\b(?:BOTS?|SCRIPTS?|MACROS?|FARM\w*)\b")
OBJECT = re.compile(r"\b(?:BOTS?|MACROS?|SCRIPTS?|FARM\w*|MIN(?:E|ES|EZ|ER|AGE|ING)|ICI|HERE|CHAMP|ZONE|FIELD|TOUT DE SUITE|MAINTENANT|NOW|IMMEDIATEMENT)\b")
YOU = re.compile(r"(?<![\w'])(?:TU|T'|TE|TOI|TON|TA|TES|VOUS|VOTRE|VOS|YOU|YOUR|U|UR)(?![A-Z0-9])|(?<![\w'])T'")
IDIOMS = re.compile(r"\b(?:T'AS VU|TU AS VU|TU VOIS|TU SAIS|T'INQUIETES?(?: PAS)?|T'IMAGINES?|TU PARLES|YOU KNOW)\b")
CHATTER = re.compile(r"^\s*(?:DE |D')?(?:PARLER|DIRE|ECRIRE|MENTIR|RIGOLER|DELIRER|RACONTER|INSULTER|REPONDRE|SPAM\w* LE CHAT|TALKING|LYING|SAYING|TES CONNERIES|TES BETISES)\b")
# sujet qui n'est pas « toi » juste avant le verbe : « j'arrête », « le serveur s'arrête », « il a quitté », « non-stop »
NOT_YOU = re.compile(r"(?:(?:(?<![\w'])|(?<=\bT'))(?:JE|ON|IL|ELLE|ILS|ELLES|QUI|CA|AI|AS|A|EST|SONT|ETE|VAIS|VA|VONT|NON|SANS|I|WE|HE|SHE|THEY|WILL|SERVEUR|SERVER|JEU|GAME|EN|LA|UNE|LES|DES)[ -]+|(?<![\w'])(?:[JMSNL]'|D'))(?:[SMN]'|ME |SE |NE )?$")
MUST = re.compile(r"\b(?:FAUT|FAUDRAIT|(?<!JE )DOIS|DEVEZ|DEVRAIS|DEVRAIT|(?<!JE )PEUX|POURRAIS|PRIERE|MERCI|VEUX|DEMANDE|DIS|MUST|HAVE TO|NEED TO|SHOULD|CAN|PLEASE|STP|SVP)\b[^.!?,]*$")
NEG_BEFORE = re.compile(r"\b(?:DON'?T|NEVER|JAMAIS|PAS BESOIN D(?:E |')|NO NEED TO)\s*$")
NEG_AFTER = re.compile(r"^(?:[- ](?:TOI|VOUS))? (?:PAS|JAMAIS|RIEN|SURTOUT PAS)\b(?! (?:ICI|LA)\b)")
JOKE = re.compile(r"\b(?:MDR+|PTDR+|LOL|XD+|HAHA\w*|JPP)\b")
FIRST = re.compile(r"(?<![\w'])(?:J'|JE |I )")
VOCAB = ("ARRETE ARRETES ARRETEZ ARRETER ARRET ETEINS ETEINT ETEINDRE ETEIGNEZ DEGAGE DEGAGES DEGAGEZ GENE GENES GENEZ GENER GENANT LEVE DECONNECTE DESACTIVE DEBRANCHE TRICHE TRICHES "
         "TRICHER TRICHEUR LEAVE SLOW STOP BAN BANNI KICK WARN AVERTI AVERTISSEMENT VOLE VOLES EXPULSE EXPULSION INTERDIT QUITTE RALENTIS BOUGE VITE AILLEURS CHAMP ICI BOT FARM MACRO ALIX CLAUDE MOINS TROP").split()


def norm(text):
    """Majuscules, sans accents ni ponctuation superflue. Le jeu remplace parfois une lettre par « ? » (ARR?TE) : rétablie si un mot connu colle."""
    t = unicodedata.normalize("NFD", str(text or "")).upper()
    t = "".join(c for c in t if not unicodedata.combining(c)).replace("’", "'").replace("`", "'").replace("_", " ")

    def fix(m):
        rx = re.compile(re.escape(m[0]).replace(r"\?", "."))
        return next((w for w in VOCAB if rx.fullmatch(w)), m[0])
    t = re.sub(r"\w*\?+\w[\w?]*(?<!\?)", fix, t)
    return re.sub(r"\s+", " ", re.sub(r"[^\w'\-?!., ]", " ", t)).strip()


def _named(t, names):
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", t) for n in names)


def _demand(t):
    """Première demande adressée à quelqu'un d'autre que soi : (texte après le verbe, à l'infinitif seul ?) ; None sinon."""
    for m in DEMAND.finditer(t):
        a, b = t[:m.start()], t[m.end():]
        if NEG_BEFORE.search(a) or NEG_AFTER.search(b):
            continue
        if NOT_YOU.search(a) and not MUST.search(a):
            continue
        return b
    return None


def judge(text, me="alix_claude", others=()):
    t = norm(text)
    mine = norm(me)
    ours = {mine, mine.replace(" ", "")} | {w for w in mine.split() if len(w) > 3}
    rest = {norm(o) for o in others} - {mine}
    twin = ours & rest                                        # un autre joueur porte une partie de notre nom (un autre « Claude »)
    full = _named(t, {mine, mine.replace(" ", "")} | (ours - rest))
    maybe = not full and _named(t, twin)
    other = not full and not maybe and _named(t, {o for o in rest if len(o) > 2 and o not in VOCAB})
    if other:
        return "tell", "le message nomme un autre joueur"
    s = IDIOMS.sub(" ", t)
    you = bool(YOU.search(s)) or full
    bot = bool(OUR_BOT.search(s))

    def aimed(why):
        return ("doubt", f"{why}, mais un autre joueur porte presque le même nom que nous") if maybe else ("cut", why)

    if CHEAT.search(s) and (you or bot or maybe) and not re.search(r"\b(?:PAS|JAMAIS|NOT)\b", s):
        return aimed("accusation de triche")
    if SANCTION.search(s) and (you or bot or maybe):
        return aimed("avertissement ou menace de sanction")
    if HINDER.search(s) and (you or bot or maybe) and not re.search(r"\b(?:PAS|JAMAIS|NOT)\b", s):
        return aimed("reproche de gêner le jeu")
    after = _demand(s)
    if after is not None:
        if CHATTER.search(after):
            return "tell", "il parle du chat, pas du minage"
        if full or bot or OBJECT.search(after) or OBJECT.search(s):
            return aimed("demande d'arrêter, de ralentir ou de partir")
        if JOKE.search(s):
            return "doubt", "demande d'arrêter, peut-être pour rire, sans dire à qui"
        return ("doubt", "demande d'arrêter, de ralentir ou de partir, sans dire quoi ni à qui")
    if NOT_HERE.search(s):
        return aimed("demande de quitter ce champ")
    if DEMAND.search(s) and bot and not re.search(r"\b(?:PAS|JAMAIS|DON'?T|NEVER)\b", s):
        return "doubt", "il parle d'arrêter le bot, sans que ce soit clairement une demande"
    if CHEAT.search(s) and not FIRST.search(s):
        return "doubt", "il parle de triche sans dire de qui"
    if (SANCTION.search(s) or HINDER.search(s) or re.search(r"\b(?:PAS|NO) (?:DE |D')?BOTS?\b", s)) and BOT.search(s):
        return "doubt", "il parle d'un bot et d'un problème sans dire de qui"
    if SHADY.search(s) and (full or maybe or bot or BOT.search(s) or you):
        return "doubt", "il parle de règles ou de comportement suspect, et ça peut nous viser"
    return "tell", "ni demande, ni reproche"


def judge_server(text, me="alix_claude"):
    t = norm(text)
    if re.search(r" (?:JOINED|LEFT) THE GAME$", t):
        return None
    m = re.match(r"(.+?) (?:WAS|HAS BEEN|GOT|IS|A ETE) (?:\w+ )?(?:KICKED|BANNED|MUTED|WARNED|SUSPENDED|EXPULSE|BANNI)\b", t)
    if m and m[1] not in ("YOU", "YOUR ACCOUNT", "ACCOUNT", "THIS ACCOUNT", norm(me)):
        return None                                           # sanction d'un autre joueur
    if SANCTION.search(t) or CHEAT.search(t):
        return "cut", "avertissement ou sanction du serveur"
    if BOT.search(t) or SHADY.search(t):
        return "doubt", "le serveur parle de bot ou de règles"
    return None
