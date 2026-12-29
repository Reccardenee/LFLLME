# Multi-stage Dockerfile for LFLLME — backend + frontend
# Usage: docker compose build ; docker compose --profile web up -d

# ── Stage 1: Python deps ──────────────────────────────────────────────────────
FROM python:3.13-slim AS python-deps
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── Stage 2: Node deps ───────────────────────────────────────────────────────
FROM node:20-alpine AS node-deps
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci

# ── Stage 3: Backend runtime ─────────────────────────────────────────────────
FROM python:3.13-slim AS backend
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
COPY --from=python-deps /usr/local/lib/python3.13/site-packages /usr/local/lib/python3.13/site-packages
COPY --from=python-deps /usr/local/bin /usr/local/bin
COPY backend/ .
# Also copy alembic config if at repo root
COPY backend/alembic.ini ./alembic.ini
COPY backend/alembic ./alembic
EXPOSE 8000
# Entrypoint will run alembic upgrade then uvicorn
COPY backend/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]

# ── Stage 4: Frontend build ──────────────────────────────────────────────────
FROM node:20-alpine AS frontend-builder
WORKDIR /app
COPY --from=node-deps /app/node_modules ./node_modules
COPY frontend/ .
RUN npm run build

# ── Stage 5: Frontend runtime (nginx) ────────────────────────────────────────
FROM nginx:alpine AS frontend
COPY --from=frontend-builder /app/dist /usr/share/nginx/html
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]

# ── Stage 6: Electron builder (artifacts only, no runtime) ───────────────────
FROM node:20-alpine AS electron-builder
WORKDIR /app
COPY --from=node-deps /app/node_modules ./node_modules
COPY frontend/ .
RUN npm run build && npm run electron:build || echo "electron build skipped (no display)"
# Outputs to /app/dist-electron — mount as volume to extract
