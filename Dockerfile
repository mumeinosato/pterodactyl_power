FROM python:3.11-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR /build

COPY requirements.txt ./
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --upgrade pip \
 && /opt/venv/bin/pip install -r requirements.txt

FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    STATE_FILE=/data/state.json

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY main.py ./
COPY app ./app

RUN useradd --system --create-home --uid 10001 bot \
 && mkdir -p /data \
 && chown -R bot:bot /data

USER bot
VOLUME ["/data"]

CMD ["python", "main.py"]
