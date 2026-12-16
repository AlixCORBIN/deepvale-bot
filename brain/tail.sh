#!/bin/sh
# Fin d'un fichier de bridge/ (lecture seule) : brain/tail.sh events.log 60
# Limité aux fichiers texte directs de /workspace/bridge (pas de chemin, pas de lien).
set -eu
f="${1:-}"; n="${2:-40}"
case "$f" in ""|*/*|.*) echo "nom de fichier de bridge/ attendu (ex. events.log)" >&2; exit 2 ;; esac
case "$n" in *[!0-9]*|"") echo "nombre de lignes attendu" >&2; exit 2 ;; esac
[ "$n" -le 400 ] || n=400
p="/workspace/bridge/$f"
[ -f "$p" ] && [ ! -L "$p" ] || { echo "absent : $f" >&2; exit 1; }
exec tail -n "$n" "$p"
