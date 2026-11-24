import json

import httpx
import pytest

from kora.extractors import fallback, linkedin
from kora.extractors.meta import Meta, _fontes
from kora.urls import canonicalize, platform_of

POST = "https://www.linkedin.com/posts/fulana-dev_localai-llm-activity-7529592978487545856-JS5A"
CANONICA = "https://www.linkedin.com/feed/update/urn:li:activity:7529592978487545856"


def pagina(**campos) -> str:
    """Página pública do post: o LinkedIn põe o post inteiro num JSON-LD `SocialMediaPosting`."""
    dados = {
        "@context": "http://schema.org", "@type": "SocialMediaPosting",
        "datePublished": "2026-11-20T17:14:19.142Z",
        "headline": "108,9 tokens/s já era impressionante.",
        "articleBody": "108,9 tokens/s já era impressionante.\nO Basalt é open source: https://lnkd.in/eyZDz-e9 #LocalAI",
        "author": {"@type": "Person", "name": "Fulana Dev", "url": "https://br.linkedin.com/in/fulana-dev"},
        **campos,
    }
    return (
        '<html><head><title>#localai | Fulana Dev | 15 comments</title>'
        '<meta property="og:title" content="Fulana Dev | Empresa | 127 likes · 15 comments | LinkedIn">'
        f'<script type="application/ld+json">{json.dumps(dados)}</script></head>'
        '<body>See more comments</body></html>'
    )


AVISO_LNKD = (
    '<html><head><title>LinkedIn</title></head><body><h1>This link will take you to a page that’s not on LinkedIn</h1>'
    '<a class="artdeco-button" data-tracking-control-name="external_url_click" data-tracking-will-navigate '
    'href="https://github.com/fulana/basalt">\n  https://github.com/fulana/basalt\n</a></body></html>'
)


def cliente(paginas: dict[str, str], pedidos: list | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if pedidos is not None:
            pedidos.append(request)
        for prefixo, corpo in paginas.items():
            if str(request.url).startswith(prefixo):
                return httpx.Response(200, text=corpo)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


# --- URLs ---

@pytest.mark.parametrize("url", [
    POST,
    "https://br.linkedin.com/posts/fulana-dev_localai-activity-7529592978487545856-JS5A?utm_source=share",
    "https://linkedin.com/feed/update/urn:li:activity:7529592978487545856/",
    "https://www.linkedin.com/feed/update/urn:li:activity:7529592978487545856?updateEntityUrn=x",
])
def test_linkedin_e_plataforma_propria_e_o_post_tem_uma_url_so(url):
    assert platform_of(url) == "linkedin"
    assert canonicalize(url) == CANONICA


def test_linkedin_share_e_ugcpost_mantem_o_tipo_do_urn():
    assert canonicalize("https://www.linkedin.com/feed/update/urn:li:share:7111/") == \
        "https://www.linkedin.com/feed/update/urn:li:share:7111"
    assert canonicalize("https://www.linkedin.com/posts/fulana_tema-ugcPost-7222-AbCd") == \
        "https://www.linkedin.com/feed/update/urn:li:ugcPost:7222"


def test_outras_paginas_do_linkedin_perdem_o_rastreio_e_o_idioma():
    assert canonicalize("https://br.linkedin.com/in/fulana-dev/?trk=public_post") == \
        "https://www.linkedin.com/in/fulana-dev"
    assert platform_of("https://lnkd.in/eyZDz-e9") == "web"


# --- Página do post ---

def test_parse_le_o_json_ld_do_post():
    info = linkedin.parse(pagina())
    assert info["autor"] == "Fulana Dev"
    assert info["publicado"] == "2026-11-20"
    assert info["titulo"] == "108,9 tokens/s já era impressionante."
    assert info["descricao"].startswith("108,9 tokens/s já era impressionante.\nO Basalt")
    assert "conteudo" not in info  # o texto do post é a legenda; não se repete em ## Conteúdo
    assert "See more comments" not in info["descricao"]


def test_parse_sem_post_falha_para_nao_virar_nota_da_tela_de_login():
    with pytest.raises(ValueError):
        linkedin.parse("<html><head><title>Sign Up | LinkedIn</title></head></html>")
    with pytest.raises(ValueError):
        linkedin.parse(pagina(articleBody=""))


def test_parse_ignora_outros_json_ld_e_aceita_lista():
    outro = '<script type="application/ld+json">{"@type": "Organization", "name": "LinkedIn"}</script>'
    html = pagina().replace("<head>", f"<head>{outro}")
    assert linkedin.parse(html)["autor"] == "Fulana Dev"


def test_destino_do_lnkd_in_vem_do_aviso_de_link_externo():
    assert linkedin.destino_lnkd(AVISO_LNKD) == "https://github.com/fulana/basalt"
    assert linkedin.destino_lnkd("<html>nada</html>") == ""


def test_extract_troca_os_links_lnkd_in_pelo_destino():
    pedidos = []
    c = cliente({"https://www.linkedin.com/feed/update/": pagina(), "https://lnkd.in/": AVISO_LNKD}, pedidos)
    info = linkedin.extract(CANONICA, client=c)
    assert "https://github.com/fulana/basalt" in info["descricao"]
    assert "lnkd.in" not in info["descricao"]
    assert all("kora" in p.headers["user-agent"] for p in pedidos)


def test_extract_mantem_o_lnkd_in_quando_o_aviso_nao_responde():
    c = cliente({"https://www.linkedin.com/feed/update/": pagina()})
    info = linkedin.extract(CANONICA, client=c)
    assert "https://lnkd.in/eyZDz-e9" in info["descricao"]


def test_fontes_do_linkedin():
    fontes = _fontes("linkedin")
    assert fontes[0] is linkedin.extract
    assert fontes[-1] is fallback.web


def test_tela_de_login_do_linkedin_e_bloqueio():
    assert fallback.BLOQUEIO_RE.search("Sign Up | LinkedIn")
    assert fallback.BLOQUEIO_RE.search("LinkedIn Login, Sign in | LinkedIn")
    assert not fallback.BLOQUEIO_RE.search("Fulana Dev | Empresa | 127 likes · 15 comments | LinkedIn")


# --- Bot ---

def test_post_do_linkedin_sem_texto_sugere_print():
    from kora import worker
    pobre = Meta(url=CANONICA, plataforma="linkedin", titulo="t")
    assert worker.DICAS["linkedin"] in worker.resposta(pobre)
    lido = Meta(url=CANONICA, plataforma="linkedin", titulo="t", descricao="x" * 300)
    assert worker.DICAS["linkedin"] not in worker.resposta(lido)
