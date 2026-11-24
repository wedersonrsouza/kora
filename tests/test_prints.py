"""Prints e fotos enviados direto ao bot, sem link."""
import asyncio
import io
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

from kora import bot, prints, worker
from kora.config import Settings
from kora.db import CONCLUIDO, Queue
from kora.vault import ler_nota


def png(texto: str) -> bytes:
    img = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(img).text((30, 100), texto, fill="black", font=ImageFont.load_default(size=70))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def env(tmp_path, monkeypatch):
    settings = Settings(telegram_bot_token="t", telegram_allowed_chat_id=1, vault_path=tmp_path / "vault",
                        db_path=tmp_path / "q.sqlite", _env_file=None)
    sent = []
    monkeypatch.setattr(worker, "send_message", lambda token, chat, text, reply: sent.append(text))
    queue = Queue(settings.db_path)
    yield queue, settings, sent
    queue.close()


def enfileirar_print(queue, legenda="", unico="AQADxyz"):
    url = prints.url_do_print(unico)
    return queue.enqueue(url, url, prints.PLATAFORMA, chat_id=1, message_id=7,
                         arquivo_id="FILE123", legenda=legenda)[0]


def test_fila_guarda_arquivo_e_legenda(env):
    queue, *_ = env
    item = enfileirar_print(queue, legenda="anotação")
    assert item.arquivo_id == "FILE123" and item.legenda == "anotação"
    assert prints.eh_print(item)
    _, criado = queue.enqueue(item.url, item.url, prints.PLATAFORMA, arquivo_id="OUTRO")
    assert criado is False  # mesma imagem (file_unique_id) não entra duas vezes


def test_migracao_de_banco_antigo(tmp_path):
    import sqlite3
    caminho = tmp_path / "velho.sqlite"
    con = sqlite3.connect(caminho)
    con.executescript("""CREATE TABLE itens (id INTEGER PRIMARY KEY, url TEXT NOT NULL, url_canonica TEXT NOT NULL UNIQUE,
        plataforma TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'na_fila', tentativas INTEGER NOT NULL DEFAULT 0,
        erro TEXT, titulo TEXT, nota_path TEXT, chat_id INTEGER, message_id INTEGER,
        proxima_em REAL NOT NULL DEFAULT 0, criado_em REAL NOT NULL, atualizado_em REAL NOT NULL);""")
    con.close()
    q = Queue(caminho)
    item, _ = q.enqueue("tg://print/a", "tg://print/a", "telegram", arquivo_id="f", legenda="l")
    assert item.arquivo_id == "f"
    q.close()


def test_meta_do_print_le_texto_e_guarda_imagem(env):
    _, settings, _ = env
    item = enfileirar_print(env[0], legenda="Ideia de suporte\nsegunda linha")
    meta = prints.meta_do_print(item, settings, baixar=lambda token, fid: (png("SUPORTE CELULAR"), ".png"))
    assert meta.titulo == "Ideia de suporte"
    assert meta.conteudo_tipo == "imagens" and "SUPORTE" in meta.conteudo.upper()
    assert meta.imagens_salvar and meta.imagens_salvar[0][0] == ".png"
    assert meta.imagens_visao == []  # visão desligada


def test_visao_ligada_manda_o_print(env):
    _, settings, _ = env
    settings.imagens_visao = True
    item = enfileirar_print(env[0])
    meta = prints.meta_do_print(item, settings, baixar=lambda token, fid: (png("OI"), ".jpg"))
    assert len(meta.imagens_visao) == 1 and meta.imagens_visao[0][:2] == b"\xff\xd8"
    assert meta.titulo.startswith("Print de ")


def test_worker_salva_nota_do_print(env, monkeypatch):
    queue, settings, sent = env
    item = enfileirar_print(queue, legenda="Mesa de cockpit")
    monkeypatch.setattr(prints, "baixar_arquivo", lambda token, fid: (png("METALON 30X30"), ".png"))
    monkeypatch.setattr(worker, "fetch_meta", lambda *a: pytest.fail("print não passa pelo extrator de links"))
    assert worker.run_once(queue, settings) is True
    got = queue.get(item.id)
    assert got.status == CONCLUIDO
    meta, _ = ler_nota(next(settings.saved_dir.rglob("*.md")))
    assert meta.plataforma == "telegram" and meta.url == item.url_canonica
    assert meta.imagens_links  # a imagem foi para _anexos
    assert sent == ["salvo (sem IA): Mesa de cockpit"]


# --- bot ---------------------------------------------------------------------

def chamar(q, msg):
    respostas = []

    async def reply(texto, **kw):
        respostas.append(texto)

    msg.reply_text = reply
    msg.chat_id, msg.message_id = 1, 9
    update = SimpleNamespace(effective_message=msg)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={"queue": q}))
    asyncio.run(bot.on_imagem(update, context))
    return respostas


def foto(unico="U1", caption=None):
    tamanhos = [SimpleNamespace(file_id="pequena", file_unique_id=unico + "p"),
                SimpleNamespace(file_id="grande", file_unique_id=unico)]
    return SimpleNamespace(photo=tamanhos, document=None, caption=caption)


def test_bot_enfileira_a_maior_foto(env):
    queue, *_ = env
    assert chamar(queue, foto()) == ["print na fila"]
    item = queue.claim_next()
    assert item.arquivo_id == "grande" and item.url_canonica == "tg://print/U1"
    assert chamar(queue, foto()) == ["print já está na fila"]


def test_bot_aceita_imagem_como_arquivo(env):
    queue, *_ = env
    doc = SimpleNamespace(file_id="doc", file_unique_id="D1", mime_type="image/png")
    assert chamar(queue, SimpleNamespace(photo=[], document=doc, caption=None)) == ["print na fila"]


def test_bot_enfileira_links_da_legenda(env):
    queue, *_ = env
    respostas = chamar(queue, foto(caption="olha isso https://example.com/artigo?utm_source=x"))
    assert respostas[-1] == "print na fila"
    assert "na fila: https://example.com/artigo" in respostas[0]
    assert queue.counts()["na_fila"] == 2
