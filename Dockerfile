FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System dependencies (curl for healthchecks, espeak-ng for lightweight offline TTS)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    espeak-ng \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml requirements.txt requirements-termux.txt ./

ARG INSTALL_FULL=false
RUN if [ "$INSTALL_FULL" = "true" ]; then \
        pip install -r requirements.txt; \
    else \
        pip install -r requirements-termux.txt; \
    fi

COPY . .

RUN mkdir -p /app/data /app/workspace

EXPOSE 8000 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://localhost:8000/api/health || exit 1

CMD ["python", "main.py", "serve", "--host", "0.0.0.0", "--port", "8000"]
