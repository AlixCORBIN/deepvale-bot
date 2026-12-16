# deepvale-game : écran virtuel + Chromium normal (pas headless) + noVNC + bot (boîte noire).
# Le Chromium vient de l'image Playwright, mais l'API Playwright n'est pas utilisée :
# le bot voit l'écran (mss) et agit au clavier/souris (xdotool), rien d'autre.
FROM mcr.microsoft.com/playwright/python:v1.65.3-noble

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      xvfb x11vnc novnc websockify xdotool x11-utils procps fonts-dejavu-core \
      mesa-vulkan-drivers vulkan-tools libgl1-mesa-dri \
 && rm -rf /var/lib/apt/lists/* \
 && ln -sf vnc.html /usr/share/novnc/index.html

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --break-system-packages --ignore-installed -r /tmp/requirements.txt && rm /tmp/requirements.txt

# Politique Chromium : aucun mot de passe enregistré, pas de synchro ni de connexion au compte Google.
# Copiée sous les trois emplacements possibles (Chromium, Chrome, Chrome for Testing).
COPY chromium-policy.json /tmp/policy.json
RUN for d in /etc/chromium/policies/managed /etc/opt/chrome/policies/managed /etc/opt/chrome_for_testing/policies/managed; do \
      mkdir -p "$d" && cp /tmp/policy.json "$d/deepvale.json"; done && rm /tmp/policy.json

COPY entrypoint.sh session.sh healthcheck.sh /usr/local/bin/
RUN chmod 755 /usr/local/bin/entrypoint.sh /usr/local/bin/session.sh /usr/local/bin/healthcheck.sh

ENV DISPLAY=:99 HOME=/tmp/home
WORKDIR /app
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
