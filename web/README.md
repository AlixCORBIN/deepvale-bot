# deepvale-web

Interface de suivi et de pilotage du bot : écran en direct, état, événements, journal, suivi, mémoire.
FastAPI et HTML/JS sans framework, DA Alix (`static/da/`, copie du paquet design-system sans la barre latérale)
et icônes Papicons (MIT, `static/da/LICENSE-papicons.txt`).

- Lit le pont `bridge/` (monté en lecture seule) et le dépôt (lecture seule, liste fermée de fichiers servis).
- Aucun secret, aucun socket Docker. Hôtes acceptés : `WEB_ALLOWED_HOSTS`. Écritures protégées par jeton CSRF.
- Le texte venant du jeu n'est jamais inséré comme HTML (`textContent`, canvas).

Tests, dans un conteneur jetable :

```bash
docker build -t deepvale-web:0.1.0 web
docker run --rm -u 1000:1000 -e HOME=/tmp -w /srv -v "$PWD/web/tests:/srv/tests:ro" deepvale-web:0.1.0 \
  sh -c 'pip install -q --user pytest httpx && python -m pytest -q -p no:cacheprovider tests'
```
