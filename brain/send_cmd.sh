#!/bin/sh
# Ajoute UNE commande au bot dans bridge/cmd.txt (verrou partagé avec le bot et l'interface, jamais de renommage).
# Usage : brain/send_cmd.sh "resume"   |   brain/send_cmd.sh "quest_field prism 5"
# Refuse les lignes vides, multiples, trop longues ou avec des caractères de contrôle. « chat » est refusé par le bot.
set -eu
line="${1:-}"
[ "$#" -eq 1 ] || { echo "une seule commande, entre guillemets" >&2; exit 2; }
[ -n "$line" ] || { echo "commande vide" >&2; exit 2; }
[ "${#line}" -le 120 ] || { echo "commande trop longue" >&2; exit 2; }
case "$line" in *"
"*) echo "une seule ligne" >&2; exit 2 ;; esac
printf '%s' "$line" | LC_ALL=C grep -q '[^ -~]' && { echo "caractères refusés (ASCII imprimable seulement)" >&2; exit 2; }
# Une seule main sur le bot : refusé si la session interactive est revenue (battement de moins d'1 h), sauf ordre d'Alix.
CTL=/workspace/bridge/control
if [ ! -e "$CTL/operator_override" ] && [ -e "$CTL/session_heartbeat" ] \
    && [ $(( $(date +%s) - $(stat -c %Y "$CTL/session_heartbeat") )) -lt 3600 ]; then
    echo "refusé : la session interactive pilote le bot. Note où tu en es dans SUIVI.md et termine." >&2
    exit 3
fi
CMD=/workspace/bridge/cmd.txt
exec 9>>"$CMD"
flock -w 5 9
printf '%s\n' "$line" >&9
echo "envoyé : $line"
