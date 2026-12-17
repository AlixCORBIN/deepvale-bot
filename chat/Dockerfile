# deepvale-chat : agent de chat (claude -p sans outil, modèle Haiku). Propose des réponses dans chat_out/.
FROM node:22-slim
ARG CLAUDE_CODE_VERSION=2.1.349
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && npm cache clean --force
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_TELEMETRY=1 DISABLE_ERROR_REPORTING=1
WORKDIR /app
COPY entrypoint.sh chatd.py prompt.py memory.py ./
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["python3", "/app/chatd.py"]
