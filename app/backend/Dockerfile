# =============================================================
# Stage 1 — Build the React frontend
# =============================================================
FROM node:22-alpine AS frontend-build

WORKDIR /frontend
COPY app/frontend/package.json app/frontend/package-lock.json* ./
# --legacy-peer-deps needed because @azure/msal-react has loose peer deps on React 19
RUN npm ci --legacy-peer-deps

COPY app/frontend/ ./
RUN npm run build
# Output: /frontend/dist/

# =============================================================
# Stage 2 — Python backend + copy frontend dist as static files
# =============================================================
FROM python:3.12-slim AS backend

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Copy pyproject.toml AND source together so pip install . can read both.
# Deps are the outer layer — only rebuilt when pyproject.toml changes.
COPY pyproject.toml ./
COPY app/backend/ ./

RUN pip install --no-cache-dir ".[cosmos,speech]"

# Copy the React build from Stage 1 into the static folder FastAPI serves
COPY --from=frontend-build /frontend/dist/ ./static/

RUN adduser --disabled-password --gecos "" appuser && chown -R appuser /app
USER appuser

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
