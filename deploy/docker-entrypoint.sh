#!/bin/sh
# Entrada dos containers da Kora. Com KORA_ATUALIZAR_YTDLP=1 (o worker), atualiza o yt-dlp a cada partida:
# os sites mudam e quebram versões antigas, e a imagem congela a versão do dia em que foi construída.
set -e

if [ "${KORA_ATUALIZAR_YTDLP:-0}" = "1" ]; then
    uv pip install --quiet --python /app/.venv/bin/python --upgrade "yt-dlp[default]" \
        && echo "yt-dlp $(yt-dlp --version)" \
        || echo "aviso: não consegui atualizar o yt-dlp; seguindo com a versão da imagem"
fi

if [ ! -f "${KORA_ENV_FILE:-.env}" ]; then
    echo "Falta ${KORA_ENV_FILE:-.env}: copie o .env.example para config/.env e preencha o token do bot." >&2
    exit 1
fi

exec "$@"
