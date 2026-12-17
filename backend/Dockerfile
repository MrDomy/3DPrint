# syntax=docker/dockerfile:1

# ---------- base: зависимости и код ----------
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=100 \
    PIP_RETRIES=10

WORKDIR /app

RUN useradd -m appuser

# true: ставим ещё и pytest, pytest-django, flake8 (разработка и CI);
# false (по умолчанию): только runtime-зависимости (релиз)
ARG INSTALL_DEV=false
# Необязательно: адрес зеркала PyPI
ARG PIP_INDEX_URL=https://pypi.org/simple

COPY requirements.txt requirements-dev.txt ./
COPY manager_console/requirements.txt ./manager_console/

RUN --mount=type=cache,target=/root/.cache/pip \
    if [ "$INSTALL_DEV" = "true" ]; then \
        pip install -r requirements-dev.txt; \
    else \
        pip install -r requirements.txt; \
    fi

COPY . .

# Каталоги для статики и загруженных моделей (в релизе это тома)
RUN mkdir -p /app/staticfiles /app/media_private \
    && sed -i 's/\r$//' /app/docker/entrypoint.sh \
    && chmod +x /app/docker/entrypoint.sh \
    && chown -R appuser:appuser /app

USER appuser
EXPOSE 8000

# ---------- prod: gunicorn (релиз; собирается с target: prod) ----------
FROM base AS prod
CMD ["sh", "/app/docker/entrypoint.sh"]

# ---------- dev: сервер разработки (последний этап = цель по умолчанию,
# поэтому docker-compose.yml для разработки менять не нужно) ----------
FROM base AS dev
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
