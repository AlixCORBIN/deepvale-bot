#!/bin/bash
# Capture l'écran du jeu dans bridge/frame.jpg (ou bridge/<nom>.jpg). Pixels seulement.
# Rien n'est capturé pendant une saisie d'identifiants (/tmp/guard/typing).
set -euo pipefail
name=${1:-frame}
[[ "$name" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "nom invalide"; exit 1; }
docker exec -u 1000 deepvale-game python3 -W ignore -c "
import os, sys, mss, cv2, numpy as np
if os.path.exists('/tmp/guard/typing'): sys.exit('saisie en cours, pas de capture')
with mss.MSS() as m: img = np.array(m.grab(m.monitors[1]))[:, :, :3]
tmp = '/bridge/.$name.tmp.jpg'
cv2.imwrite(tmp, img, [cv2.IMWRITE_JPEG_QUALITY, 70]); os.replace(tmp, '/bridge/$name.jpg')"
echo "bridge/$name.jpg (dans le dossier DEEPVALE_RUNTIME)"
