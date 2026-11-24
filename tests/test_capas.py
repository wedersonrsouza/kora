import io

import httpx
import pytest
from PIL import Image

from kora import capas, vault
from kora.config import Settings
from kora.extractors import article, fallback, linkedin, reddit, ytdlp
from kora.extractors.meta import Meta


@pytest.fixture
def settings(tmp_path):
    return Settings(telegram_bot_token="t", telegram_allowed_chat_id=1, vault_path=tmp_path / "vault",
                    db_path=tmp_path / "q.sqlite", _env_file=None)


def png(largura=1200, altura=630, cor=(200, 30, 90)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (largura, altura), cor).save(buf, "PNG")
    return buf.getvalue()


def meta(**campos) -> Meta:
    return Meta(**{"url": "https://github.com/fulana/basalt", "plataforma": "web", "titulo": "Basalt",
                   "categoria": "IA", **campos})


# --- De onde vem a capa ---

def test_ytdlp_devolve_a_miniatura(monkeypatch):
    class Falso:
        def __init__(self, *a, **k): ...
        def __enter__(self): return self
        def __exit__(self, *a): ...
        def extract_info(self, url, download=False):
            return {"title": "t", "thumbnail": "https://i.ytimg.com/vi/x/hq.jpg"}
    monkeypatch.setattr(ytdlp.yt_dlp, "YoutubeDL", Falso)
    assert ytdlp.extract("https://youtu.be/x")["capa"] == "https://i.ytimg.com/vi/x/hq.jpg"


def test_artigo_devolve_a_og_image():
    page = ('<html><head><title>T</title><meta property="og:image" content="https://site.com/capa.png"></head>'
            f'<body><article><p>{"texto do artigo " * 30}</p></article></body></html>')
    assert article.parse(page, "https://site.com/a")["capa"] == "https://site.com/capa.png"


def test_og_image_nas_paginas_e_no_tiktok():
    assert fallback.og('<meta property="og:image" content="https://a.com/i.jpg?x=1&amp;y=2">', "image") == \
        "https://a.com/i.jpg?x=1&y=2"


def test_tweet_usa_a_primeira_foto_ou_a_miniatura_do_video():
    base = {"text": "oi", "author": {"name": "A", "screen_name": "a"}}
    foto = {"tweet": {**base, "media": {"photos": [{"url": "https://pbs.twimg.com/f.jpg"}]}}}
    video = {"tweet": {**base, "media": {"videos": [{"thumbnail_url": "https://pbs.twimg.com/v.jpg"}]}}}
    assert fallback.parse_fxtwitter(foto)["capa"] == "https://pbs.twimg.com/f.jpg"
    assert fallback.parse_fxtwitter(video)["capa"] == "https://pbs.twimg.com/v.jpg"
    assert fallback.parse_fxtwitter({"tweet": base})["capa"] == ""


def test_linkedin_usa_a_imagem_do_post():
    import json
    dados = {"@type": "SocialMediaPosting", "articleBody": "texto", "author": {"name": "F"},
             "image": {"url": "https://media.licdn.com/p.jpg", "@type": "ImageObject"}}
    page = f'<script type="application/ld+json">{json.dumps(dados)}</script>'
    assert linkedin.parse(page)["capa"] == "https://media.licdn.com/p.jpg"


def test_reddit_usa_a_previa_ou_a_primeira_da_galeria():
    post = {"title": "t", "author": "a", "subreddit_name_prefixed": "r/x", "selftext": "", "is_self": False,
            "url": "https://i.redd.it/abc.jpg", "post_hint": "image",
            "preview": {"images": [{"source": {"url": "https://preview.redd.it/abc.jpg?w=1"}}]}}
    data = [{"data": {"children": [{"data": post}]}}, {"data": {"children": []}}]
    assert reddit.parse(data)["capa"] == "https://preview.redd.it/abc.jpg?w=1"
    assert reddit.parse_oembed({"title": "t", "thumbnail_url": "https://b.thumbs.redditmedia.com/t.jpg"})["capa"] == \
        "https://b.thumbs.redditmedia.com/t.jpg"


def test_fetch_meta_leva_a_capa(monkeypatch):
    from kora.extractors import meta as m
    monkeypatch.setattr(m, "_fontes", lambda p: [lambda url: {"titulo": "T", "capa": "https://a.com/c.jpg"}])
    assert m.fetch_meta("https://a.com", "web").capa_url == "https://a.com/c.jpg"


# --- Gravação ---

def test_imagem_baixada_vira_webp_reduzido_no_vault(settings):
    pedidos = []
    m = meta(capa_url="https://site.com/capa.png")
    capas.anexar(settings, m, baixar=lambda url: pedidos.append(url) or png())
    arquivo = settings.vault_path / m.capa
    assert m.capa == f"Referencias/Salvos/_anexos/capas/{m.id}.webp"
    assert pedidos == ["https://site.com/capa.png"]
    with Image.open(arquivo) as img:
        assert img.format == "WEBP" and img.width == capas.LARGURA


def test_sem_imagem_gera_capa_com_sigilo_cor_e_dominio(settings):
    m = meta()
    capas.anexar(settings, m, baixar=lambda url: pytest.fail("não deveria baixar"))
    assert m.capa.endswith(f"{m.id}.svg")
    svg = (settings.vault_path / m.capa).read_text(encoding="utf-8")
    assert svg.startswith("<svg") and "github.com" in svg
    assert capas.CORES["orbita"] in svg  # categoria IA
    assert "<script" not in svg


def test_texto_da_capa_gerada_e_escapado(settings):
    m = meta(url="https://a.com/x", titulo="<b>&</b>", autor='"x"<y>')
    capas.anexar(settings, m)
    svg = (settings.vault_path / m.capa).read_text(encoding="utf-8")
    assert "<b>" not in svg and "<y>" not in svg


def test_falha_ao_baixar_cai_na_capa_gerada(settings):
    def falha(url):
        raise httpx.ConnectError("sem rede")
    m = meta(capa_url="https://site.com/capa.png")
    capas.anexar(settings, m, baixar=falha)
    assert m.capa.endswith(".svg")


def test_imagem_invalida_cai_na_capa_gerada(settings):
    m = meta(capa_url="https://site.com/capa.png")
    capas.anexar(settings, m, baixar=lambda url: b"<html>nao e imagem</html>")
    assert m.capa.endswith(".svg")


def test_print_usa_a_propria_imagem(settings):
    m = meta(url="tg://print/AbC", plataforma="telegram")
    m.imagens_salvar = [(".png", png(800, 1600))]
    capas.anexar(settings, m)
    assert m.capa.endswith(".webp")
    assert m.imagens_salvar  # a imagem do print continua indo para ## Imagens


def test_capa_real_antiga_e_mantida_se_a_nova_falhar(settings):
    m = meta(capa_url="https://site.com/capa.png")
    capas.anexar(settings, m, baixar=lambda url: png())
    antiga = m.capa
    de_novo = meta(capa_url="https://site.com/capa.png", capa=antiga)
    capas.anexar(settings, de_novo, baixar=lambda url: None)
    assert de_novo.capa == antiga and (settings.vault_path / antiga).exists()


def test_trocar_de_imagem_para_gerada_apaga_a_outra(settings):
    m = meta(capa_url="https://site.com/capa.png")
    capas.anexar(settings, m, baixar=lambda url: png())
    webp = settings.vault_path / m.capa
    m2 = meta()
    capas.anexar(settings, m2)
    assert m2.capa.endswith(".svg") and not webp.exists()


def test_baixar_recusa_o_que_nao_e_imagem_e_arquivos_grandes():
    def handler(request):
        if "grande" in str(request.url):
            return httpx.Response(200, headers={"content-type": "image/jpeg",
                                                "content-length": str(capas.MAX_BYTES + 1)}, content=b"x")
        if "html" in str(request.url):
            return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>")
        return httpx.Response(200, headers={"content-type": "image/png"}, content=png(10, 10))
    c = httpx.Client(transport=httpx.MockTransport(handler))
    assert capas.baixar("https://a.com/ok.png", client=c)
    assert capas.baixar("https://a.com/html", client=c) is None
    assert capas.baixar("https://a.com/grande.jpg", client=c) is None
    assert capas.baixar("file:///etc/passwd", client=c) is None


# --- Nota ---

def test_capa_vai_para_o_frontmatter_e_volta(settings, tmp_path):
    m = meta(capa="Referencias/Salvos/_anexos/capas/k1234abcd.webp", resumo="R.")
    texto = vault.render(m, "2026-11-24")
    assert 'capa: "[[Referencias/Salvos/_anexos/capas/k1234abcd.webp]]"' in texto
    nota = tmp_path / "n.md"
    nota.write_text(texto, encoding="utf-8")
    assert vault.ler_nota(nota)[0].capa == "Referencias/Salvos/_anexos/capas/k1234abcd.webp"


def test_definir_capa_numa_nota_existente(tmp_path):
    nota = tmp_path / "n.md"
    nota.write_text(vault.render(meta(), "2026-11-24"), encoding="utf-8")
    vault.definir_capa(nota, "Referencias/Salvos/_anexos/capas/k1.svg")
    vault.definir_capa(nota, "Referencias/Salvos/_anexos/capas/k1.webp")
    texto = nota.read_text(encoding="utf-8")
    assert texto.count("capa:") == 1 and "k1.webp" in texto
    assert vault.ler_nota(nota)[0].titulo == "Basalt"


def test_mudar_categoria_refaz_a_capa_gerada(settings):
    m = meta()
    capas.anexar(settings, m)
    nota = vault.write_note(settings.saved_dir / "IA", m, 1)
    vault.mover_categoria(settings, nota, "design")
    svg = (settings.vault_path / m.capa).read_text(encoding="utf-8")
    assert capas.CORES["espiral"] in svg and capas.CORES["orbita"] not in svg


# --- Notas antigas ---

def test_preencher_da_capa_so_as_notas_sem_capa(settings):
    sem = vault.write_note(settings.saved_dir / "IA", meta(url="https://a.com/1", titulo="Um"), 1)
    com = meta(url="https://a.com/2", titulo="Dois", capa="Referencias/Salvos/_anexos/capas/k00000000.webp")
    com_path = vault.write_note(settings.saved_dir / "IA", com, 2)
    antes = com_path.read_text(encoding="utf-8")
    pedidos = []
    n = capas.preencher(settings, buscar=lambda url, plat: pedidos.append(url) or "https://a.com/c.png",
                        baixar=lambda url: png(), espera=0)
    assert n == 1 and pedidos == ["https://a.com/1"]
    assert vault.ler_nota(sem)[0].capa.endswith(".webp")
    assert com_path.read_text(encoding="utf-8") == antes


def test_preencher_print_usa_a_imagem_guardada_e_falha_vira_gerada(settings):
    m = meta(url="tg://print/X", plataforma="telegram", titulo="Print")
    m.imagens_salvar = [(".png", png(400, 300))]
    vault.salvar_imagens(settings, m, 7)
    p = vault.write_note(settings.saved_dir / "IA", m, 7)
    erro = vault.write_note(settings.saved_dir / "IA", meta(url="https://b.com", titulo="Erro"), 8)

    def buscar(url, plat):
        assert not url.startswith("tg://")
        raise RuntimeError("bloqueado")

    capas.preencher(settings, buscar=buscar, baixar=lambda url: None, espera=0)
    assert vault.ler_nota(p)[0].capa.endswith(".webp")
    assert vault.ler_nota(erro)[0].capa.endswith(".svg")


def test_preencher_tenta_de_novo_as_geradas(settings):
    m = meta(url="https://a.com/3", titulo="Tres")
    capas.anexar(settings, m)
    p = vault.write_note(settings.saved_dir / "IA", m, 3)
    assert capas.preencher(settings, buscar=lambda u, pl: "", baixar=lambda u: None, espera=0) == 1
    assert capas.preencher(settings, buscar=lambda u, pl: "https://a.com/c.png", baixar=lambda u: png(), espera=0) == 1
    assert vault.ler_nota(p)[0].capa.endswith(".webp")
    assert not (capas.pasta(settings) / f"{m.id}.svg").exists()


def test_definir_capa_mantem_a_data_de_modificacao(tmp_path):
    import os
    nota = tmp_path / "n.md"
    nota.write_text(vault.render(meta(), "2026-11-24"), encoding="utf-8")
    os.utime(nota, (1_700_000_000, 1_700_000_000))
    vault.definir_capa(nota, "Referencias/Salvos/_anexos/capas/k1.webp")
    assert nota.stat().st_mtime == 1_700_000_000
