#!/bin/bash
# Démarre en root, le temps de lancer guardd (seul lecteur du fichier d'identifiants, qui passe
# lui-même en uid 1001), puis bascule définitivement en uid 1000 sans aucune capacité pour la session.
# (Le bounding set n'est pas vidé : il faudrait CAP_SETPCAP. no-new-privileges empêche déjà tout
# regain de privilèges par un binaire setuid ou à capacités.)
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "entrypoint : root requis au démarrage"; exit 1; }

(
  delay=5
  while true; do
    python3 -I /opt/guard/guardd.py
    rc=$?
    echo "$(date '+%F %T') [entrypoint] guardd arrêté (code $rc)"
    sleep "$delay"; delay=$(( delay < 60 ? delay * 2 : 60 ))
  done
) &

for _ in $(seq 50); do [ -S /tmp/guard/guard.sock ] && break; sleep 0.1; done

# RENDER_GID (facultatif) : groupe du périphérique GPU /dev/dri/renderD*, gardé pour la session.
if [ -n "${RENDER_GID:-}" ]; then groups=(--groups "$RENDER_GID"); else groups=(--clear-groups); fi
exec setpriv --reuid=1000 --regid=1000 "${groups[@]}" \
  --inh-caps=-all --ambient-caps=-all \
  /usr/local/bin/session.sh
