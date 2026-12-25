#!/bin/bash
# Session graphique (uid 1000) : Xvfb -> x11vnc (boucle locale) -> noVNC -> Chromium -> bot (si activé).
# Si Xvfb meurt, le conteneur sort et Docker le relance. Les autres processus sont relancés en boucle.
set -uo pipefail

W=${SCREEN_W:-1280}; H=${SCREEN_H:-720}
URL=${GAME_URL:-https://deepvale.lvm-labs.com/}
PROFILE=/data/chromium-profile
mkdir -p "$HOME" /tmp/vnc

log() { echo "$(date '+%F %T') [entrypoint] $*"; }

# Relance une commande quand elle s'arrête, avec une pause croissante (5 s -> 60 s max).
keep() {
  local name=$1; shift
  local delay=5
  while true; do
    local t0=$SECONDS
    "$@"
    log "$name arrêté (code $?)"
    (( SECONDS - t0 > 60 )) && delay=5
    sleep "$delay"; delay=$(( delay < 60 ? delay * 2 : 60 ))
  done
}

# 1. Écran virtuel
rm -f /tmp/.X99-lock
Xvfb :99 -screen 0 "${W}x${H}x24" -nolisten tcp -ac +extension RANDR &
XVFB=$!
for _ in $(seq 50); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.2; done
xdpyinfo >/dev/null 2>&1 || { log "Xvfb ne répond pas"; exit 1; }
log "Xvfb prêt (${W}x${H})"

# 2. VNC : mot de passe dans un fichier en tmpfs, écoute sur la boucle locale seulement
[ -n "${VNC_PASSWORD:-}" ] || { log "VNC_PASSWORD absent"; exit 1; }
x11vnc -storepasswd "$VNC_PASSWORD" /tmp/vnc/passwd >/dev/null 2>&1
unset VNC_PASSWORD
keep x11vnc x11vnc -display :99 -rfbauth /tmp/vnc/passwd -localhost -rfbport 5900 \
  -forever -shared -noxdamage -quiet &

# 3. noVNC (seul port publié par le compose)
keep novnc websockify --web /usr/share/novnc 0.0.0.0:6080 127.0.0.1:5900 &

# 4. Chromium normal, plein écran, profil persistant
CHROME=$(find /ms-playwright -type f -name chrome -path '*chrome-linux*' ! -path '*headless*' | head -1)
[ -x "$CHROME" ] || { log "Chromium introuvable"; exit 1; }
start_chrome() {
  # Objectif du classement atteint : le jeu ne se rouvre plus tant qu'Alix n'a pas supprimé GOAL_REACHED.
  while [ -e "${BRIDGE_DIR:-/bridge}/control/GOAL_REACHED" ]; do sleep 30; done
  # Verrous d'un ancien conteneur (autre nom d'hôte) et bandeau « restaurer » après un arrêt brutal.
  rm -f "$PROFILE"/Singleton*
  [ -f "$PROFILE/Default/Preferences" ] && \
    sed -i 's/"exit_type":"Crashed"/"exit_type":"Normal"/' "$PROFILE/Default/Preferences"
  # --remote-debugging-port : CDP sur 127.0.0.1 seulement (défaut de Chromium), dans le conteneur, non publié.
  # Le bot s'en sert en lecture seule (trames websocket reçues, game/bot/netwatch.py) ; règle : on lit, on ne
  # modifie pas.
  # --disable-accelerated-2d-canvas : le jeu relit chaque petit texte (getImageData) ; depuis la carte graphique, cela prenait 27 % de chaque
  # image et le jeu tournait au ralenti (13 images/s). Dessins 2D en mémoire : 36 ms -> 2 ms par image au banc d'essai. La 3D reste sur la carte.
  # --no-sandbox : le bac à sable de Chromium exige des espaces de noms que le seccomp Docker refuse.
  # Le conteneur compense : utilisateur non root, aucune capacité, no-new-privileges, racine en lecture seule.
  "$CHROME" \
    --user-data-dir="$PROFILE" \
    --no-sandbox --test-type \
    --kiosk --window-position=0,0 --window-size="$W,$H" \
    --no-first-run --no-default-browser-check --disable-default-apps \
    --password-store=basic --disable-features=Translate,MediaRouter \
    --hide-crash-restore-bubble --disable-infobars --lang=fr-FR \
    --remote-debugging-port="${CDP_PORT:-9222}" \
    --disable-accelerated-2d-canvas \
    ${CHROME_GL_FLAGS:---use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader --ignore-gpu-blocklist} \
    "$URL"
}
keep chromium start_chrome &

# 5. Bot (désactivé tant que les phases 3+ ne sont pas faites)
if [ "${BOT_ENABLED:-0}" = 1 ] && [ -f /app/bot/bot.py ]; then
  /app/bot/run_bot.sh &      # superviseur : instance unique, relance après reload ou plantage
fi

wait "$XVFB"
log "Xvfb s'est arrêté, sortie du conteneur"
exit 1
