#!/bin/bash
# Superviseur du bot (uid 1000, dans deepvale-game) : une seule instance, relance automatique.
#  - sortie 0 (commande reload) : relance après 2 s ;
#  - plantage : relance après 10 s, puis 20, 40... (max 300 s) ;
#  - cinq plantages de suite : arrêt des essais (relances_epuisees) ;
#  - au plus MAX_STARTS démarrages par heure, sinon événement BOT_RESTART_LIMIT et attente.
BRIDGE=${BRIDGE_DIR:-/bridge}
MAX_STARTS=${BOT_MAX_STARTS_PER_HOUR:-30}
OUT=/tmp/bot_run.log

exec 9>/tmp/bot_supervisor.lock
flock -n 9 || { echo "superviseur déjà actif"; exit 0; }

event() {  # type, data JSON
  printf '{"ts": "%s", "type": "%s", "data": %s}\n' "$(date +%FT%T%z)" "$1" "$2" >> "$BRIDGE/events.log"
}

# Cinq plantages de suite (moins de 10 min chacun) : le bot n'est plus relancé, la page d'état passe en erreur (bot muet) et reste ainsi
# tant que le fichier existe. Alix l'enlève avec « reprends le minage » ou à la main.
GIVE_UP="$BRIDGE/control/relances_epuisees"
MAX_CRASH=${BOT_MAX_CRASHES:-5}
give_up() {
  local msg="J'ARRÊTE D'ESSAYER : le programme du bot a planté $MAX_CRASH fois de suite (détails : bot_run.log). Quand le problème est réglé, écris « reprends le minage », ou supprime bridge/control/relances_epuisees."
  mkdir -p "$BRIDGE/control" "$BRIDGE/outbox"
  printf '{"ts": "%s", "why": "plantages du bot", "relances": %d}' "$(date +%FT%T)" "$MAX_CRASH" > "$GIVE_UP"
  printf '{"ts": "%s", "text": "%s"}' "$(date +%FT%T)" "$msg" > "$BRIDGE/outbox/$(date +%Y%m%dT%H%M%S)-superviseur.json"
  event RELAUNCH_LIMIT "{\"crashes\": $MAX_CRASH}"
  while [ -e "$GIVE_UP" ]; do sleep "${GIVE_UP_POLL_S:-30}"; done
}

crashes=0
starts=()
delay=10
while true; do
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
    delay=10 crashes=0
    sleep 2
  else
    (( SECONDS - t0 > 600 )) && delay=10 crashes=0
    crashes=$(( crashes + 1 ))
    event BOT_EXIT "{\"code\": $rc, \"restart_in_s\": $delay}"
    if (( crashes >= MAX_CRASH )); then give_up; delay=10 crashes=0; continue; fi
    sleep "$delay"
    delay=$(( delay < 300 ? delay * 2 : 300 ))
  fi
done
