# Arbiter in one container (Northflank, or any host that runs a Dockerfile).
# ARBITER_ROLE=all (default): the website and the worker together, the cheapest way to run it.
# ARBITER_ROLE=web / worker: run them as two services instead (both built from this same file).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production \
    ARBITER_ROLE=all \
    ARBITER_UPLOADS=/tmp/arbiter-cache \
    PORT=8080

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --create-home arbiter && mkdir -p /tmp/arbiter-cache && chown arbiter /tmp/arbiter-cache
USER arbiter

EXPOSE 8080
CMD ["sh", "start.sh"]
