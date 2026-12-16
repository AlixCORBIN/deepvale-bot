# deepvale-brain : superviseur IA (Claude Code en mode headless, réveillé par watcher.py).
FROM node:22-slim
ARG CLAUDE_CODE_VERSION=2.1.349
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-yaml python3-numpy python3-opencv python3-pytest git ca-certificates util-linux \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && npm cache clean --force
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_TELEMETRY=1 DISABLE_ERROR_REPORTING=1
COPY entrypoint.sh /usr/local/bin/brain-entrypoint
ENTRYPOINT ["/usr/local/bin/brain-entrypoint"]
CMD ["python3", "/workspace/brain/watcher.py"]
