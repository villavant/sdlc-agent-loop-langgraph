# Imagen única del SDLC Agent Loop: FastAPI + la build de React.
# Local:  docker compose up --build        Azure: Web App for Containers (ver docs/despliegue-azure.md)
#
# Proveedores de LLM: todos siguen disponibles. Los de API (azure_foundry,
# openai, anthropic, groq, google_genai) funcionan con la imagen base. Los de
# CLI (claude_code, copilot) necesitan sus CLIs: --build-arg AGENT_CLIS=1 los
# instala, y se autentican con CLAUDE_CODE_OAUTH_TOKEN / COPILOT_GITHUB_TOKEN.

# --- 1. build del frontend ---
FROM node:22-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- 2. CLIs de agentes (opcional): Node 22 + Claude Code + Copilot en /opt/clis ---
FROM node:22-slim AS clis
ARG AGENT_CLIS=0
RUN mkdir -p /opt/clis/bin \
    && if [ "$AGENT_CLIS" = "1" ]; then \
         npm install -g --prefix /opt/clis @anthropic-ai/claude-code @github/copilot \
         && cp /usr/local/bin/node /opt/clis/bin/node; \
       fi

# --- 3. runtime ---
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    SDLC_DB_PATH=/app/data/app.db \
    KG_VAULT_DIR=/app/vault \
    PATH=/opt/clis/bin:$PATH
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=clis /opt/clis /opt/clis

COPY requirements.txt requirements-azure.txt ./
RUN pip install -r requirements-azure.txt

COPY . .
COPY --from=frontend /src/frontend/dist ./frontend/dist

# Datos persistentes: en Azure, data/, artifacts/ y vault/ son montajes de Azure Files (infra/main.bicep).
RUN mkdir -p data artifacts vault recordings \
    && useradd --create-home --uid 1000 sdlc && chown -R sdlc:sdlc /app
USER sdlc

EXPOSE 8200
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8200/api/health')"
CMD ["python", "server.py", "--host", "0.0.0.0", "--port", "8200"]
