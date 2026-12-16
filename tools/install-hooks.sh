#!/bin/bash
# Installe le hook pre-push (gitleaks) dans .git/hooks/. Copie, pas de lien : le hook actif ne change
# pas si le fichier suivi est modifié, il faut relancer ce script.
set -euo pipefail
top=$(git rev-parse --show-toplevel)
install -m 755 "$top/tools/pre-push" "$top/.git/hooks/pre-push"
echo "hook pre-push installé"
