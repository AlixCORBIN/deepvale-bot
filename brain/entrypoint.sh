#!/bin/sh
# deepvale-brain : démarre en root le temps de lire le jeton (fichier root:600 monté en lecture seule),
# puis lance le watcher en uid 1000, sans capacité ni groupe supplémentaire.
# Seule la variable CLAUDE_CODE_OAUTH_TOKEN est reprise du fichier ; il n'est jamais affiché ni écrit.
set -eu
SECRET=/run/secrets/claude.env
if [ "$(id -u)" = 0 ]; then
    if [ ! -r "$SECRET" ]; then
        echo "deepvale-brain: $SECRET absent ou illisible" >&2
        exit 1
    fi
    CLAUDE_CODE_OAUTH_TOKEN=$(sed -n 's/^[[:space:]]*\(export[[:space:]]\+\)\?CLAUDE_CODE_OAUTH_TOKEN=//p' "$SECRET" \
        | head -n 1 | sed 's/^["'\'']//; s/["'\'']$//')
    if [ -z "$CLAUDE_CODE_OAUTH_TOKEN" ]; then
        echo "deepvale-brain: CLAUDE_CODE_OAUTH_TOKEN absent de $SECRET" >&2
        exit 1
    fi
    export CLAUDE_CODE_OAUTH_TOKEN
    exec setpriv --reuid 1000 --regid 1000 --clear-groups --inh-caps=-all \
        env HOME=/tmp/home sh -c 'mkdir -p /tmp/home /tmp/watcher && exec "$0" "$@"' "$@"
fi
exec "$@"
