#!/bin/sh
# Tests du bot (captures et templates locaux), sans le jeton dans l'environnement des tests.
cd /workspace/game/bot
exec env -u CLAUDE_CODE_OAUTH_TOKEN DEEPVALE_FIXTURES=/workspace/data/screenshots/fixtures python3 -m pytest -q -p no:cacheprovider "$@"
