"""Prints e fotos enviados direto ao bot (sem link): viram nota com o texto lido da imagem.

Cada imagem ganha uma URL sintética `tg://print/<file_unique_id>`. O `file_unique_id` é o mesmo
para a mesma imagem reenviada, então a fila reconhece repetidos como faz com links.
"""
import logging
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from . import ocr
from .config import Settings
from .db import Item
from .extractors.meta import Meta
from .telegram_api import baixar_arquivo

log = logging.getLogger("kora.prints")

PLATAFORMA = "telegram"
PREFIXO = "tg://print/"


def url_do_print(file_unique_id: str) -> str:
    return PREFIXO + file_unique_id


def eh_print(item: Item) -> bool:
    return item.plataforma == PLATAFORMA and bool(item.arquivo_id)


def _titulo(legenda: str) -> str:
    primeira = legenda.strip().splitlines()[0][:80] if legenda.strip() else ""
    return primeira or f"Print de {time.strftime('%d/%m/%Y')}"


def meta_do_print(item: Item, settings: Settings,
                  baixar: Callable[[str, str], tuple[bytes, str]] | None = None) -> Meta:
    """Baixa a imagem, lê o texto (OCR) e monta o Meta. A imagem sempre vai para o vault: ela é o conteúdo."""
    legenda = (item.legenda or "").strip()
    dados, ext = (baixar or baixar_arquivo)(settings.telegram_bot_token, item.arquivo_id)
    meta = Meta(url=item.url_canonica, plataforma=PLATAFORMA, titulo=_titulo(legenda), descricao=legenda,
                publicado=time.strftime("%Y-%m-%d"))
    meta.imagens_salvar = [(ext, dados)]
    with tempfile.TemporaryDirectory(prefix="kora-print-") as tmp:
        arquivo = Path(tmp) / f"print{ext}"
        arquivo.write_bytes(dados)
        try:
            if texto := ocr.ler(arquivo):
                meta.conteudo, meta.conteudo_tipo = texto, "imagens"
        except Exception:
            log.warning("OCR falhou no print #%s", item.id, exc_info=True)
        # Um print só: com a visão ligada vale mandar sempre, porque muito print é foto de produto,
        # interface ou gráfico, e o OCR não conta o que a imagem mostra.
        if settings.imagens_visao:
            try:
                meta.imagens_visao = [ocr.reduzir(arquivo)]
            except Exception:
                log.warning("não consegui preparar o print #%s para a visão", item.id, exc_info=True)
    return meta
