"""Posts do LinkedIn pela página pública: o post inteiro vem num JSON-LD `SocialMediaPosting`.

O trafilatura pega o mesmo texto, mas com sobras da página ("See more comments") e repetido em legenda e
conteúdo. Os links do post vêm encurtados em `lnkd.in`, que abre um aviso de link externo com o destino.
"""
import html
import json
import re

import httpx

USER_AGENT = "kora/0.1 (catalogo pessoal de links)"
MAX_LINKS = 5

_LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
_LNKD_RE = re.compile(r"https?://lnkd\.in/[A-Za-z0-9_-]+")
_DESTINO_RE = re.compile(r'data-tracking-control-name="external_url_click"[^>]*?href="([^"]+)"', re.S)


def _posts(page: str):
    for bloco in _LD_RE.findall(page):
        try:
            dados = json.loads(bloco)
        except ValueError:
            continue
        for d in dados if isinstance(dados, list) else [dados]:
            if isinstance(d, dict) and d.get("@type") == "SocialMediaPosting":
                yield d


def parse(page: str) -> dict:
    post = next(_posts(page), None)
    texto = ((post or {}).get("articleBody") or "").strip()
    if not texto:
        # Sem o JSON-LD é a tela de login (authwall) ou outra página que não é o post.
        raise ValueError("página do LinkedIn sem o post")
    autor = post.get("author") or {}
    imagem = post.get("image") or {}
    if isinstance(imagem, list):
        imagem = imagem[0] if imagem else {}
    return {
        "titulo": (post.get("headline") or "").strip(),
        "autor": autor.get("name", "") if isinstance(autor, dict) else "",
        "descricao": texto,
        "publicado": (post.get("datePublished") or "")[:10],
        "capa": (imagem.get("url") if isinstance(imagem, dict) else imagem) or "",
    }


def destino_lnkd(page: str) -> str:
    m = _DESTINO_RE.search(page)
    return html.unescape(m.group(1)).strip() if m else ""


def _expandir_links(texto: str, client: httpx.Client) -> str:
    """Troca `lnkd.in/…` pelo endereço real; o que não responder fica como está."""
    for curto in list(dict.fromkeys(_LNKD_RE.findall(texto)))[:MAX_LINKS]:
        try:
            r = client.get(curto, headers={"User-Agent": USER_AGENT})
            destino = destino_lnkd(r.text) if r.status_code == 200 else ""
        except httpx.HTTPError:
            destino = ""
        if destino:
            texto = texto.replace(curto, destino)
    return texto


def extract(url: str, client: httpx.Client | None = None) -> dict:
    client = client or httpx.Client(timeout=20, follow_redirects=True)
    r = client.get(url, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    info = parse(r.text)
    info["descricao"] = _expandir_links(info["descricao"], client)
    return info
