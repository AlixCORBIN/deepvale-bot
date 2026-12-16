#!/bin/sh
# Ajoute UNE ligne à bridge/brain_journal.md (jamais d'écrasement) : brain/journal.sh "PERIODIC : ... -> ..."
set -eu
[ "$#" -eq 1 ] && [ -n "$1" ] || { echo "une ligne entre guillemets" >&2; exit 2; }
line=$(printf '%s' "$1" | tr '\n\r' '  ' | cut -c1-600)
printf -- '- %s %s\n' "$(date '+%Y-%m-%d %H:%M')" "$line" >> /workspace/bridge/brain_journal.md
echo "noté"
