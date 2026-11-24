import httpx
import pytest

from kora import media
from kora.config import Settings
from kora.extractors import imagens, reddit
from kora.extractors.meta import Meta, _fontes
from kora.llm.prompt import user_prompt
from kora.urls import canonicalize, needs_resolution, platform_of


def post(**campos) -> dict:
    base = {
        "id": "abc123", "title": "Como organizo minhas notas", "author": "fulano",
        "subreddit_name_prefixed": "r/ObsidianMD", "created_utc": 1_790_000_000.0,
        "selftext": "", "is_self": True, "url": "https://www.reddit.com/r/ObsidianMD/comments/abc123/como/",
    }
    return {**base, **campos}


def comentario(autor, corpo, pontos=1, **extra) -> dict:
    return {"kind": "t1", "data": {"author": autor, "body": corpo, "score": pontos, "stickied": False, **extra}}


def listagem(dados_post: dict, comentarios: list[dict] = ()) -> list:
    return [
        {"kind": "Listing", "data": {"children": [{"kind": "t3", "data": dados_post}]}},
        {"kind": "Listing", "data": {"children": [*comentarios, {"kind": "more", "data": {}}]}},
    ]


# --- URLs ---

@pytest.mark.parametrize("url", [
    "https://www.reddit.com/r/python/comments/abc123/titulo/",
    "https://old.reddit.com/r/python/comments/abc123/",
    "https://reddit.com/r/python/s/Xyz123",
    "https://redd.it/abc123",
    "https://new.reddit.com/user/fulano/comments/abc123/x",
])
def test_platform_of_reddit(url):
    assert platform_of(url) == "reddit"


def test_imagem_direta_do_reddit_nao_e_post():
    assert platform_of("https://i.redd.it/abc.jpg") == "web"


@pytest.mark.parametrize("raw, esperado", [
    ("https://www.reddit.com/r/Python/comments/abc123/um_titulo/?utm_source=share&share_id=z",
     "https://www.reddit.com/r/python/comments/abc123"),
    ("https://old.reddit.com/r/python/comments/abc123/", "https://www.reddit.com/r/python/comments/abc123"),
    ("https://m.reddit.com/r/python/comments/abc123/x/def456/?context=3",
     "https://www.reddit.com/r/python/comments/abc123"),
    ("https://redd.it/abc123", "https://www.reddit.com/comments/abc123"),
    ("https://www.reddit.com/r/python/", "https://www.reddit.com/r/python"),
])
def test_canonicalize_reddit(raw, esperado):
    assert canonicalize(raw) == esperado
    assert canonicalize(esperado) == esperado


def test_links_curtos_do_reddit_precisam_de_resolucao():
    assert needs_resolution("https://redd.it/abc123")
    assert needs_resolution("https://www.reddit.com/r/python/s/Xyz123")
    assert not needs_resolution("https://www.reddit.com/r/python/comments/abc123")


# --- extrator ---

@pytest.mark.parametrize("url, esperado", [
    ("https://www.reddit.com/r/python/comments/abc123", "abc123"),
    ("https://www.reddit.com/comments/abc123", "abc123"),
    ("https://redd.it/abc123", "abc123"),
])
def test_id_do_post(url, esperado):
    assert reddit.id_do_post(url) == esperado


def test_id_do_post_invalido():
    with pytest.raises(ValueError):
        reddit.id_do_post("https://www.reddit.com/r/python")


def test_parse_post_de_texto_com_comentarios():
    dados = listagem(post(selftext="Uso pastas por **ano**."), [
        comentario("AutoModerator", "Lembrete das regras", 1),
        comentario("fixado", "Leia o FAQ", 50, stickied=True),
        comentario("beltrano", "Eu uso tags.\n\nMuito melhor.", 120),
        comentario("[deleted]", "[deleted]", 30),
        comentario("ciclano", "[removed]", 10),
        comentario("sicrana", "Dataview resolve.", 40),
    ])
    info = reddit.parse(dados)
    assert info["titulo"] == "Como organizo minhas notas"
    assert info["autor"] == "u/fulano (r/ObsidianMD)"
    assert info["descricao"] == "Uso pastas por **ano**."
    assert info["publicado"] == "2026-09-21"
    assert info["comentarios"] == "u/beltrano (120): Eu uso tags. Muito melhor.\nu/sicrana (40): Dataview resolve."
    assert not info["tem_midia"]


def test_parse_post_de_link_cita_a_pagina():
    info = reddit.parse(listagem(post(is_self=False, url="https://exemplo.com/artigo", selftext="")))
    assert info["descricao"] == "Link: https://exemplo.com/artigo"


def test_parse_video_marca_midia():
    video = post(is_self=False, is_video=True, url="https://v.redd.it/xyz",
                 media={"reddit_video": {"duration": 42}})
    info = reddit.parse(listagem(video))
    assert info["tem_midia"] and info["duracao"] == 42.0
    assert info["descricao"] == ""  # link para a própria mídia não é página para ler


def test_parse_crosspost_usa_o_original():
    original = post(selftext="Texto do original", author="autora", subreddit_name_prefixed="r/origem")
    info = reddit.parse(listagem(post(title="Achei isso", crosspost_parent_list=[original])))
    assert info["titulo"] == "Achei isso"
    assert info["descricao"] == "Texto do original"


def test_comentarios_limitados_e_cortados():
    muitos = [comentario(f"u{i}", "x" * 1000, 100 - i) for i in range(10)]
    linhas = reddit.parse(listagem(post(), muitos))["comentarios"].splitlines()
    assert len(linhas) == reddit.MAX_COMENTARIOS
    assert all(len(l) <= reddit.MAX_CHARS_COMENTARIO + 20 for l in linhas)


def test_fotos_de_galeria_na_ordem():
    galeria = post(is_self=False, is_gallery=True,
                   gallery_data={"items": [{"media_id": "b2"}, {"media_id": "a1"}, {"media_id": "g3"}]},
                   media_metadata={"a1": {"status": "valid", "m": "image/png"},
                                   "b2": {"status": "valid", "m": "image/jpg"},
                                   "g3": {"status": "valid", "m": "image/gif"}})
    assert reddit.parse_fotos(listagem(galeria)) == ["https://i.redd.it/b2.jpg", "https://i.redd.it/a1.png"]


def test_fotos_de_post_de_imagem_e_de_texto():
    imagem = post(is_self=False, post_hint="image", url="https://i.redd.it/foto.jpeg")
    assert reddit.parse_fotos(listagem(imagem)) == ["https://i.redd.it/foto.jpeg"]
    assert reddit.parse_fotos(listagem(post(selftext="só texto"))) == []


def test_imagem_do_post_nao_vira_link_para_ler():
    imagem = post(is_self=False, post_hint="image", url="https://i.redd.it/foto.jpeg")
    assert reddit.parse(listagem(imagem))["descricao"] == ""


def test_extract_le_o_json_pelo_id():
    pedidos = []

    def handler(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(200, json=listagem(post(selftext="corpo")))

    cliente = httpx.Client(transport=httpx.MockTransport(handler))
    info = reddit.extract("https://www.reddit.com/r/python/comments/abc123", client=cliente)
    assert info["descricao"] == "corpo"
    assert pedidos[0].url.path == "/comments/abc123.json"
    assert pedidos[0].url.params["raw_json"] == "1"
    assert "kora" in pedidos[0].headers["user-agent"]


def test_extract_bloqueado_levanta_erro():
    cliente = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    with pytest.raises(httpx.HTTPStatusError):
        reddit.extract("https://www.reddit.com/comments/abc123", client=cliente)


def test_fontes_do_reddit_tentam_o_json_primeiro():
    fontes = _fontes("reddit")
    assert fontes[0] is reddit.extract
    assert fontes.index(reddit.oembed) == len(fontes) - 2  # o oEmbed vem antes das og:tags, que podem ser o bloqueio


OEMBED = {
    "author_name": "supergeometry", "provider_name": "reddit", "type": "rich",
    "title": "I spent months building my dream CAD app for any device.",
    "html": '<blockquote class="reddit-embed-bq">\n<a href="https://www.reddit.com/r/3DPrintingTools/comments/1y3q56b/'
            'i_spent/">I spent months</a><br> by\n<a href="https://www.reddit.com/user/supergeometry/">u/supergeometry</a>'
            ' in\n<a href="https://www.reddit.com/r/3DPrintingTools/">3DPrintingTools</a>\n</blockquote>',
}


def test_parse_oembed_traz_titulo_autor_e_subreddit():
    info = reddit.parse_oembed(OEMBED)
    assert info["titulo"] == "I spent months building my dream CAD app for any device."
    assert info["autor"] == "u/supergeometry (r/3DPrintingTools)"
    assert info["descricao"] == ""


def test_parse_oembed_sem_titulo_falha():
    with pytest.raises(ValueError):
        reddit.parse_oembed({"author_name": "x", "html": ""})


def test_oembed_usa_o_endpoint_oficial():
    """O JSON do post é bloqueado (403), mas o oEmbed, feito para sites incorporarem posts, responde."""
    pedidos = []

    def handler(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(200, json=OEMBED)

    info = reddit.oembed("https://www.reddit.com/r/3dprintingtools/comments/1y3q56b",
                         client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert info["autor"] == "u/supergeometry (r/3DPrintingTools)"
    assert str(pedidos[0].url).startswith("https://www.reddit.com/oembed?")
    assert pedidos[0].url.params["url"] == "https://www.reddit.com/r/3dprintingtools/comments/1y3q56b"
    assert "kora" in pedidos[0].headers["user-agent"]


def test_listar_imagens_do_reddit(monkeypatch):
    monkeypatch.setattr(reddit, "fotos", lambda url: ["https://i.redd.it/1.jpg", "https://i.redd.it/2.jpg"])
    assert imagens.listar("https://www.reddit.com/comments/abc123", "reddit", maximo=1) == ["https://i.redd.it/1.jpg"]
    assert "reddit" in imagens.PLATAFORMAS


# --- comentários na nota ---

@pytest.fixture
def settings(tmp_path):
    return Settings(telegram_bot_token="t", telegram_allowed_chat_id=1, vault_path=tmp_path, _env_file=None)


def test_comentarios_viram_conteudo_quando_nada_mais_preencheu():
    meta = Meta(url="u", plataforma="reddit", titulo="t", comentarios="u/a (3): oi")
    media.attach_comentarios(meta)
    assert (meta.conteudo, meta.conteudo_tipo) == ("u/a (3): oi", "comentarios")


def test_comentarios_nao_tomam_o_lugar_de_outro_conteudo():
    meta = Meta(url="u", plataforma="reddit", titulo="t", conteudo="artigo", conteudo_tipo="link",
                comentarios="u/a (3): oi")
    media.attach_comentarios(meta)
    assert meta.conteudo == "artigo"


def test_nota_com_comentarios_vai_e_volta(tmp_path):
    from kora.vault import ler_nota, write_note
    meta = Meta(url="https://www.reddit.com/comments/abc123", plataforma="reddit", titulo="T",
                conteudo="u/a (3): oi\nu/b (2): tchau", conteudo_tipo="comentarios")
    nota = write_note(tmp_path, meta, 1)
    assert "## Comentários" in nota.read_text(encoding="utf-8")
    lido, _ = ler_nota(nota)
    assert (lido.conteudo, lido.conteudo_tipo) == (meta.conteudo, "comentarios")


def test_prompt_rotula_comentarios():
    meta = Meta(url="u", plataforma="reddit", titulo="t", conteudo="u/a (3): oi", conteudo_tipo="comentarios")
    assert "Comentários principais do post" in user_prompt(meta, 4000)


def test_fetch_meta_leva_os_comentarios(monkeypatch):
    from kora.extractors import meta as modulo
    monkeypatch.setattr(reddit, "extract", lambda url: {"titulo": "T", "descricao": "d", "comentarios": "u/a (1): x"})
    assert modulo.fetch_meta("https://www.reddit.com/comments/abc123", "reddit").comentarios == "u/a (1): x"


# --- aviso no bot quando o Reddit bloqueia ---

def test_resposta_sugere_print_quando_reddit_vem_sem_texto():
    from kora import worker
    pobre = Meta(url="https://www.reddit.com/comments/abc123", plataforma="reddit", titulo="t", categoria="IA",
                 resumo="Resumo curto.")
    assert worker.DICA_REDDIT in worker.resposta(pobre)
    sem_ia = Meta(url="https://www.reddit.com/comments/abc123", plataforma="reddit", titulo="t")
    assert worker.DICA_REDDIT in worker.resposta(sem_ia)


def test_resposta_sem_dica_quando_ha_texto_ou_nao_e_reddit():
    from kora import worker
    lido = Meta(url="u", plataforma="reddit", titulo="t", categoria="IA", resumo="R.", conteudo="comentários",
                conteudo_tipo="comentarios")
    outro = Meta(url="u", plataforma="x", titulo="t", categoria="IA", resumo="R.")
    assert worker.DICA_REDDIT not in worker.resposta(lido)
    assert worker.DICA_REDDIT not in worker.resposta(outro)


def test_falha_definitiva_no_reddit_tambem_sugere_print(tmp_path, monkeypatch):
    from kora import worker
    from kora.db import Queue
    s = Settings(telegram_bot_token="t", telegram_allowed_chat_id=1, vault_path=tmp_path,
                 db_path=tmp_path / "q.sqlite", _env_file=None)
    q = Queue(s.db_path)
    q.enqueue("https://www.reddit.com/comments/abc123", "https://www.reddit.com/comments/abc123", "reddit",
              chat_id=1, message_id=2)
    monkeypatch.setattr(worker, "process", lambda *a: (_ for _ in ()).throw(RuntimeError("403 Forbidden")))
    monkeypatch.setattr(q, "fail", lambda item_id, erro: q.get(item_id).__class__(
        **{**q.get(item_id).__dict__, "status": worker.FALHOU, "tentativas": 3}))
    enviados = []
    monkeypatch.setattr(worker, "notify", lambda settings, item, texto: enviados.append(texto))
    worker.run_once(q, s)
    assert enviados and worker.DICA_REDDIT in enviados[0]
    q.close()
