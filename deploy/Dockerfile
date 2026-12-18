FROM ghcr.io/astral-sh/uv:0.9.18 AS uv
FROM python:3.12-slim

ENV TZ=America/Sao_Paulo \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-por tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system collector \
    && useradd --system --gid collector --home-dir /app collector \
    && mkdir -p /app/data \
    && chown collector:collector /app/data

COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-cache

USER collector
ENTRYPOINT ["job-searcher"]
CMD ["serve"]
