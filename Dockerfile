# syntax=docker/dockerfile:1

# ---- web UI ---------------------------------------------------------------
FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- backend --------------------------------------------------------------
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app

# The page renderer typesets CJK; without a CJK font every glyph is tofu.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ backend/
COPY examples/ examples/
COPY --from=ui /ui/dist frontend/dist

# Loopback would be unreachable from outside the container.
ENV AUTOMANGA_HOST=0.0.0.0
EXPOSE 5180
CMD ["python", "-m", "backend.main", "5180"]
