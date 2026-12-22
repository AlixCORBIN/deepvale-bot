#!/bin/sh
# Lance un script Python de chantier/ (mesures, simulateur), sans le jeton dans l'environnement, comme run_tests.sh :
# brain/py.sh chantier/outils/mesure.py 30
set -eu
f="${1:-}"
case "$f" in *..*|"") f= ;; chantier/*.py) ;; *) f= ;; esac
[ -n "$f" ] && [ -f "/workspace/$f" ] || { echo "script de chantier/ attendu (ex. chantier/outils/mesure.py)" >&2; exit 2; }
shift
cd /workspace
exec env -u CLAUDE_CODE_OAUTH_TOKEN PYTHONDONTWRITEBYTECODE=1 nice -n 15 python3 "$f" "$@"
