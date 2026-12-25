#!/bin/bash
# Superviseur du bot (uid 1000, dans deepvale-game) : une seule instance, relance automatique.
#  - sortie 0 (commande reload) : relance après 2 s ;
#  - plantage : relance après 10 s, puis 20, 40... (max 300 s) ;
#  - au plus MAX_STARTS démarrages par heure, sinon événement BOT_RESTART_LIMIT et attente.
BRIDGE=${BRIDGE_DIR:-/bridge}
MAX_STARTS=${BOT_MAX_STARTS_PER_HOUR:-30}
OUT=/tmp/bot_run.log

exec 9>/tmp/bot_supervisor.lock
flock -n 9 || { echo "superviseur déjà actif"; exit 0; }

event() {  # type, data JSON
  printf '{"ts": "%s", "type": "%s", "data": %s}\n' "$(date +%FT%T%z)" "$1" "$2" >> "$BRIDGE/events.log"
}

# Objectif du classement atteint (goal.py) : le bot ne repart plus, quoi qu'il arrive (plantage, reload, redémarrage du conteneur,
# reboot), tant qu'Alix n'a pas supprimé le fichier. Le bilan est généré une seule fois, après l'arrêt ; s'il échoue (3 essais),
# l'arrêt reste valable et l'erreur est dans bilan.log.
GOAL="$BRIDGE/control/GOAL_REACHED"
BILAN=${BILAN_SCRIPT:-/bilan/generer.py}
goal_hold() {
  [ -e "$GOAL" ] || return 0
  local mark; mark=$(stat -c %Y "$GOAL" 2>/dev/null)
  if [ "$(cat "$BRIDGE/bilan_fait" 2>/dev/null)" != "$mark" ]; then
    echo "$mark" > "$BRIDGE/bilan_fait"
    local ok=0
    for n in 1 2 3; do
      if [ ! -f "$BILAN" ]; then echo "$(date '+%F %T') script absent : $BILAN" >> "$BRIDGE/bilan.log"; break; fi
      echo "$(date '+%F %T') bilan final, essai $n" >> "$BRIDGE/bilan.log"
      if timeout 900 nice python3 -I "$BILAN" --final >> "$BRIDGE/bilan.log" 2>&1; then ok=1; break; fi
      sleep "${BILAN_RETRY_S:-60}"
    done
    event BILAN "{\"ok\": $ok}"
  fi
  while [ -e "$GOAL" ]; do sleep "${GOAL_POLL_S:-30}"; done
}

starts=()
delay=10
while true; do
  goal_hold
  now=$(date +%s)
  recent=()
  for t in "${starts[@]}"; do (( now - t < 3600 )) && recent+=("$t"); done
  starts=("${recent[@]}")
  if (( ${#starts[@]} >= MAX_STARTS )); then
    event BOT_RESTART_LIMIT "{\"starts_last_hour\": ${#starts[@]}}"
    sleep $(( 3600 - (now - starts[0]) + 1 ))
    continue
  fi
  starts+=("$now")
  # Journal de sortie limité à ~5 Mo.
  [ -f "$OUT" ] && [ "$(stat -c %s "$OUT")" -gt 5000000 ] && mv -f "$OUT" "$OUT.1"
  t0=$SECONDS
  python3 -u -W ignore /app/bot/bot.py >> "$OUT" 2>&1
  rc=$?
  # Toujours relâcher souris et touches (le bot a pu s'arrêter clic ou touche enfoncés).
  xdotool mouseup 1 2>/dev/null; for k in w a s d Up Down Left Right; do xdotool keyup "$k" 2>/dev/null; done
  if (( rc == 0 )); then
    event BOT_EXIT '{"code": 0, "restart_in_s": 2}'
    delay=10
    sleep 2
  else
    (( SECONDS - t0 > 600 )) && delay=10
    event BOT_EXIT "{\"code\": $rc, \"restart_in_s\": $delay}"
    sleep "$delay"
    delay=$(( delay < 300 ? delay * 2 : 300 ))
  fi
done
