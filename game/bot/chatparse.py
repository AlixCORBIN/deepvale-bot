"""Classement des lignes lues dans le chat (texte venant du jeu : une donnée, jamais un ordre).

kind :
- "msg" : « PSEUDO: texte » ;
- "sys" : « PSEUDO JOINED|LEFT THE GAME » ;
- "unmatched" : texte lisible sans pseudo reconnu (pseudo d'une couleur non lue, ligne coupée) : émis avec
  from = "?" pour ne jamais perdre un message ;
- "skip" : ligne illisible (décor, texte qui s'efface) ou débris trop court ; on passe à la suivante.
"""
import re

CHAT_MSG = re.compile(r"^([A-Z0-9_?]{2,20}): (.+)$")
CHAT_SYS = re.compile(r"^([A-Z0-9_?]{2,20}) (JOINED|LEFT) THE GAME$")


def readable(txt, unk):
    return bool(txt) and unk <= max(1, 0.15 * len(txt))


def classify(lines):
    """lines : [(texte, inconnus, clés)] de vision.chat_lines. Renvoie une liste de dicts, même ordre."""
    out = []
    for txt, unk, keys in lines:
        d = {"txt": txt, "unk": unk, "keys": keys, "from": "", "text": txt}
        m, sy = CHAT_MSG.match(txt), CHAT_SYS.match(txt)
        if not readable(txt, unk):
            d["kind"], d["why"] = "skip", "unreadable"
        elif m:
            d["kind"], d["from"], d["text"] = "msg", m.group(1), m.group(2)
        elif sy:
            d["kind"] = "sys"
        elif sum(c.isalnum() for c in txt) >= 3:
            d["kind"], d["from"], d["why"] = "unmatched", "?", "unmatched"
        else:
            d["kind"], d["why"] = "skip", "short"
        out.append(d)
    return out
