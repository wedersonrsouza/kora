# Kora em container: a mesma imagem roda o bot, o worker e a interface web (veja compose.yaml).
FROM ghcr.io/astral-sh/uv:0.12.5 AS uv

FROM python:3.14-slim-trixie

# libgl1 e libglib2.0-0: o OpenCV do OCR (RapidOCR) precisa deles. tzdata: as notas usam a data local (TZ).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 tzdata ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH=/app/.venv/bin:$PATH \
    HOME=/app/cache

WORKDIR /app

# Dependências numa camada própria: mudar o código não baixa tudo de novo.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
RUN uv sync --locked --no-dev \
    # O container roda com o UID do dono do vault (KORA_UID); o venv precisa aceitar a atualização do yt-dlp.
    && chmod -R a+rwX /app/.venv \
    && mkdir -p /app/cache /app/data /app/config \
    && chmod a+rwx /app/cache /app/data /app/config

COPY deploy/docker-entrypoint.sh /usr/local/bin/kora-entrypoint
# Clonado no Windows, o script pode vir com CRLF, que o sh não entende.
RUN sed -i 's/\r$//' /usr/local/bin/kora-entrypoint && chmod +x /usr/local/bin/kora-entrypoint

ENTRYPOINT ["kora-entrypoint"]
CMD ["kora-worker"]
