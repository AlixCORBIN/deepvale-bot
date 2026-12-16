"""Filtre de sortie du chat. Garde-fou : lecture seule pour le brain, exécuté par guardd (uid 1001).

check(text, secrets, extra_words) -> (ok, raison). La raison ne contient jamais le texte refusé ni un secret.
`secrets` : valeurs interdites connues seulement à l'exécution (identifiant, mot de passe du jeu).
`extra_words` : mots interdits propres à l'installation (nom de domaine, nom de machine...), lus par guardd
dans un fichier local hors dépôt (secrets/chat_extra.txt, un mot par ligne).
"""
import re

MAX_LEN = 150

# Sous-chaînes interdites (comparaison insensible à la casse).
FORBIDDEN_SUBSTRINGS = (
    "/", "~", "$", "`", "\\",
    ".env", "token", "key", "password", "passwd", "mdp", "secret",
    "sk-ant", "ssh-", "begin private",
)

# Motifs : commandes shell, adresses IP, chaînes sans espace trop longues (tokens, clés, hash).
FORBIDDEN_PATTERNS = (
    ("shell", re.compile(
        r"(?i)\b(rm|cat|sudo|curl|wget|ssh|scp|chmod|chown|bash|sh|python3?|docker|printenv|env|export|nc|eval|exec)\s")),
    ("shell", re.compile(r"(\|\s*\w|&&|;\s*\w|>\s*/|\$\()")),
    ("ip", re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")),
    ("ip", re.compile(r"(?i)\b[0-9a-f]{1,4}(:[0-9a-f]{0,4}){3,7}\b")),
    ("long_word", re.compile(r"\S{25,}")),
)


def _norm(s: str) -> str:
    return re.sub(r"[\s._\-]+", "", s.lower())


def check(text: str, secrets: tuple = (), extra_words: tuple = ()) -> tuple:
    if not isinstance(text, str) or not text.strip():
        return False, "empty"
    if len(text) > MAX_LEN:
        return False, "too_long"
    if any(ord(c) < 32 for c in text):
        return False, "control_char"
    low = text.lower()
    for s in secrets:
        if s and len(s) >= 3 and (s.lower() in low or _norm(s) in _norm(text)):
            return False, "credential"
    for sub in tuple(FORBIDDEN_SUBSTRINGS) + tuple(w.lower() for w in extra_words if w):
        if sub in low:
            return False, "forbidden_word"
    for name, rx in FORBIDDEN_PATTERNS:
        if rx.search(text):
            return False, name
    return True, None
