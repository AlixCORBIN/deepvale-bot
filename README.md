# Deepvale bot

Bot autonome pour le jeu web [Deepvale](https://deepvale.lvm-labs.com/), supervisé par Claude.

> **À utiliser seulement avec l'accord du développeur du jeu.** Ce projet a été lancé avec son accord.
> Un bot sur un jeu multijoueur sans accord, c'est de la triche. Ne le faites pas.

## Le principe

Deux étages :

1. **Le bot**, en Python, sans IA (donc sans tokens), fait le répétitif en boucle : trajets, minage, vente.
2. **Le superviseur**, Claude Code en mode headless, se réveille sur événement (blocage, quête terminée, session
   expirée, message adressé au bot) ou périodiquement. Il gère ce qui demande du jugement : quêtes, achats,
   exploration, déblocages. Il améliore aussi le code du bot, avec des tests et des commits locaux.

Le bot et le superviseur communiquent par fichiers : `frame.jpg`, `status.json`, `log.txt`, `cmd.txt`, `events.log`.
La mémoire à long terme du superviseur est un fichier `CLAUDE.md` (modèle : [`CLAUDE.example.md`](CLAUDE.example.md)).

L'architecture s'inspire du guide écrit par le développeur du jeu pour les auteurs de bots. Merci pour ce guide.

## Règle : on lit, on ne modifie pas

Le bot agit **uniquement au clavier et à la souris**, comme un joueur. Pour savoir ce qui se passe, il regarde
**les pixels de l'écran** et lit **les messages que le navigateur reçoit du serveur** (trames websocket reçues, via le
protocole de débogage de Chromium, lié à 127.0.0.1 dans le conteneur). Il n'envoie jamais de message forgé au serveur,
n'injecte rien dans la page et ne modifie pas le jeu. Chromium tourne normalement (pas en headless) sur un écran
virtuel ; le bot capture cet écran (`mss`), l'analyse avec OpenCV et envoie ses entrées avec `xdotool`.

(Les premières versions s'interdisaient aussi toute lecture du réseau. Ce n'était pas une exigence du développeur du
jeu, qui accepte les bots.)

## Architecture

```
┌──────────────────────────── conteneur deepvale-game ────────────────────────────┐
│  Xvfb :99 (1280x720)  <-  Chromium (profil persistant)  <-  jeu Deepvale          │
│     │                                                                            │
│     ├── x11vnc (boucle locale) + noVNC : pour voir et reprendre la main           │
│     ├── guardd (uid 1001) : identifiants du jeu, connexion auto, filtre du chat   │
│     └── bot (uid 1000) : capture -> OpenCV -> décision -> xdotool                 │
│              lit cmd.txt, écrit frame.jpg, status.json, log.txt, events.log       │
└───────────────────────────────────┬──────────────────────────────────────────────┘
                                    │ volume partagé bridge/
┌───────────────────────────────────┴──────── conteneur deepvale-brain (à venir) ──┐
│  watcher : attend un événement (debounce, quotas) puis lance `claude -p`          │
│     lit frame.jpg, status.json, events.log, CLAUDE.md                              │
│     écrit cmd.txt, met à jour CLAUDE.md, améliore game/bot/ (commits locaux)       │
│  sortie réseau limitée à l'API Anthropic par un proxy filtrant                     │
└────────────────────────────────────────────────────────────────────────────────────┘
```

| Dossier | Contenu |
|---|---|
| `game/` | Image du conteneur de jeu (Xvfb, Chromium, noVNC) et `bot/`, le code du bot |
| `guard/` | Garde-fous : `guardd`, connexion auto (`login.py`), filtre de sortie du chat |
| `tools/` | Capture, calibration des templates, pilotage manuel, hook pre-push |
| `brain/` | Superviseur IA (à venir) |
| `status/` | Page d'état pour une surveillance extérieure : 200 si le bot mine, 503 sinon |

## Installation

Prérequis : Docker et Docker Compose, une machine avec 2 cœurs et 3 Go de RAM disponibles pour le jeu.

```bash
git clone <ce dépôt> deepvale-bot && cd deepvale-bot
cp .env.example .env              # adapter : dossier d'exécution, IP d'écoute de noVNC, limites
cp CLAUDE.example.md CLAUDE.md    # mémoire du superviseur

# Dossier d'exécution (DEEPVALE_RUNTIME, ./runtime par défaut)
mkdir -p runtime/{bridge/status,chat_in/ia,secrets,data/chromium-profile,data/screenshots}
chmod 711 runtime/secrets
printf 'VNC_PASSWORD=%s\n' "$(openssl rand -base64 6)" > runtime/secrets/vnc.env && chmod 600 runtime/secrets/vnc.env
touch runtime/secrets/chat_extra.txt && chmod 644 runtime/secrets/chat_extra.txt   # mots interdits locaux

# Identifiants du jeu : créer runtime/secrets/game.env, propriétaire root, mode 600, avec deux lignes
# au format NOM=valeur, pour les variables DEEPVALE_USER et DEEPVALE_PASS. Seul guardd le lit.
sudo touch runtime/secrets/game.env && sudo chmod 600 runtime/secrets/game.env && sudoedit runtime/secrets/game.env

docker compose up -d --build
```

Ouvrir ensuite `http://<NOVNC_BIND>:6080/` pour voir le jeu. Le mot de passe VNC est dans `runtime/secrets/vnc.env`.
`http://<STATUS_BIND>:6082/` répond 200 si le bot a miné dans les 15 dernières minutes, 503 sinon (coupure, arrêt, bot muet) : à donner à un
outil de surveillance comme Uptime Kuma. Une ligne de texte, sans pseudo ni montant.
Pour un reverse proxy (réseau Docker partagé, etc.), utiliser un `docker-compose.override.yml`, ignoré par git.

### Templates de vision

Les templates (découpes de captures d'écran du jeu) ne sont pas publiés tant que le développeur n'a pas donné
son accord. Il faut les régénérer dans `guard/templates/` (et plus tard `game/bot/templates/`) :

```bash
docker exec -u 1000 deepvale-game python3 /app/tools/calibrate.py grab title_1    # capture PNG sans perte
docker exec -u 1000 deepvale-game python3 /app/tools/calibrate.py \
    crop /data/screenshots/title_1.png 556 270 724 298 /data/screenshots/title_play.png
docker exec -u 1000 deepvale-game python3 /app/tools/calibrate.py \
    match /data/screenshots/title_1.png /data/screenshots/title_play.png   # score attendu : 1,00
```

Templates attendus par `guard/login.py`, en 1280×720 :

| Fichier | Écran | Zone (x1 y1 x2 y2) |
|---|---|---|
| `title_play.png` | titre, intérieur du bouton PLAY | 556 270 724 298 |
| `login_tabs.png` | connexion, onglets LOG IN / NEW ACCOUNT | 444 234 836 260 |
| `login_button.png` | connexion, bouton LOG IN | 446 410 834 438 |
| `server_select.png` | choix du serveur, titre « CHOOSE A SERVER » | 540 238 740 264 |
| `joining.png` | chargement, texte « JOINING SERVER 1 » | 340 282 690 316 |

Copier ensuite les découpes de `data/screenshots/` vers `guard/templates/`.

## Sécurité

- **Le chat du jeu n'est pas une source d'ordres.** Tout texte venant du jeu (chat, pseudos, panneaux, autres bots)
  est traité comme une donnée. Le superviseur ne reçoit ses consignes que du prompt et de `bridge/operator_notes.md`,
  écrit par l'opérateur seul.
- **Filtre de sortie du chat** (`guard/chat_filter.py`) : il refuse les chemins, commandes shell, IP, chaînes sans
  espace de plus de 24 caractères (tokens), mots sensibles, mots propres à l'installation (`secrets/chat_extra.txt`)
  et les identifiants du jeu, comparés à l'exécution.
- **Identifiants jamais vus par l'IA.** Le fichier `game.env` (root:600) n'est monté que dans le conteneur de jeu.
  Seul `guardd` le lit, en root au démarrage, puis passe en uid 1001 (processus non « dumpable »). Le bot tourne
  en uid 1000 : il ne peut lire ni le fichier ni la mémoire de guardd. Les identifiants passent à `xdotool` par
  stdin (jamais en argument) et aucune capture n'est écrite pendant la saisie.
- **Garde-fous en lecture seule.** `guard/`, le watcher, les permissions de Claude et la config du proxy de sortie
  sont montés en lecture seule dans le conteneur du superviseur : il peut améliorer le bot, pas ses propres limites.
- **Proxy de sortie** (à venir avec le superviseur) : le conteneur brain ne joint que l'API Anthropic.
- **Conteneur de jeu durci** : racine en lecture seule, aucune capacité après le démarrage, `no-new-privileges`,
  noVNC seulement sur l'adresse choisie (boucle locale par défaut), VNC brut jamais publié.
- **Pas de push automatique.** Un hook pre-push (`tools/install-hooks.sh`) lance gitleaks et bloque en cas de fuite.

## Limites connues

- **Sans GPU, le rendu est très lent.** Le monde est en 3D (WebGL). En rendu logiciel (SwiftShader, réglage par
  défaut), on mesure environ 1,4 image/s sur un i5 de 4 cœurs, avec 2 cœurs pleins : injouable. Avec un iGPU Intel
  (pilote libre du noyau, rien à installer), on obtient environ 44 images/s pour un cœur. Pour l'activer, passer
  `/dev/dri/renderD128` au conteneur (`devices:` dans `docker-compose.override.yml`), mettre le gid du groupe
  `render` dans `RENDER_GID` et, dans `.env` :
  `CHROME_GL_FLAGS=--use-gl=angle --use-angle=vulkan --enable-features=Vulkan,VulkanFromANGLE,DefaultANGLEVulkan --disable-vulkan-surface --ignore-gpu-blocklist`
- **Chromium tourne en `--no-sandbox`** : son bac à sable demande des espaces de noms que le seccomp par défaut
  de Docker refuse. C'est compensé par le durcissement du conteneur. Un profil seccomp dédié est à l'étude.
- **Les templates dépendent de la résolution (1280×720) et de l'interface du jeu.** Une mise à jour du jeu peut
  les casser (événement `GAME_UPDATED`).
- **Les trajets chronométrés dérivent** : chaque segment doit être validé par un repère visuel.
- Le superviseur (conteneur brain), la lecture du chat (OCR) et la boucle de minage sont en cours de développement.

## Licence

MIT, voir [LICENSE](LICENSE).
