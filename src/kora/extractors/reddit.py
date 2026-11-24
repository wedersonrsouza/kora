"""Posts do Reddit pelo JSON público (`/comments/<id>.json`): título, texto, imagens e comentários principais.

A página HTML do Reddit quase não tem texto para o trafilatura; o JSON traz tudo numa requisição só.
"""
import re
import time
from urllib.parse import urlsplit

import httpx

MAX_COMENTARIOS = 5
MAX_CHARS_COMENTARIO = 500
# O Reddit bloqueia agentes genéricos; pede um nome que identifique o cliente.
USER_AGENT = "kora/0.1 (catalogo pessoal de links)"
EXTENSOES = {"jpg", "jpeg", "png", "webp"}
AUTORES_IGNORADOS = {"[deleted]", "AutoModerator"}
CORPOS_IGNORADOS = {"[deleted]", "[removed]"}

_ID_RE = re.compile(r"/comments/([a-z0-9]+)", re.I)


def id_do_post(url: str) -> str:
    partes = urlsplit(url)
    if (partes.hostname or "").lower() == "redd.it":
        post_id = partes.path.strip("/").split("/")[0]
    else:
        m = _ID_RE.search(partes.path)
        post_id = m.group(1) if m else ""
    if not post_id:
        raise ValueError("URL do Reddit sem id de post")
    return post_id.lower()


def _post(data: list) -> dict:
    return data[0]["data"]["children"][0]["data"]


def _original(post: dict) -> dict:
    """Crosspost: o conteúdo (texto, link, mídia) está no post original."""
    return (post.get("crosspost_parent_list") or [post])[0]


def _eh_midia(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host.endswith(("redd.it", "reddit.com", "redditmedia.com"))


def _descricao(post: dict) -> str:
    texto = (post.get("selftext") or "").strip()
    link = post.get("url_overridden_by_dest") or post.get("url") or ""
    if not post.get("is_self") and link and not _eh_midia(link):
        texto = f"{texto}\n\nLink: {link}".strip()
    return texto


def _comentarios(data: list) -> str:
    linhas = []
    filhos = data[1]["data"]["children"] if len(data) > 1 else []
    for filho in filhos:
        c = filho.get("data") or {}
        if filho.get("kind") != "t1" or c.get("stickied"):
            continue
        autor, corpo = c.get("author") or "", " ".join((c.get("body") or "").split())
        if autor in AUTORES_IGNORADOS or corpo in CORPOS_IGNORADOS or not corpo:
            continue
        if len(corpo) > MAX_CHARS_COMENTARIO:
            corpo = corpo[:MAX_CHARS_COMENTARIO].rstrip() + " […]"
        linhas.append(f"u/{autor} ({c.get('score', 0)}): {corpo}")
        if len(linhas) == MAX_COMENTARIOS:
            break
    return "\n".join(linhas)


def _capa(post: dict) -> str:
    """Prévia que o Reddit gera (link, vídeo, imagem); na galeria, a primeira imagem."""
    previa = ((post.get("preview") or {}).get("images") or [{}])[0].get("source", {}).get("url")
    if previa:
        return previa
    fotos = parse_fotos([{"data": {"children": [{"data": post}]}}])
    return fotos[0] if fotos else ""


def parse(data: list) -> dict:
    post = _post(data)
    original = _original(post)
    video = (original.get("media") or {}).get("reddit_video") or {}
    criado = post.get("created_utc")
    return {
        "titulo": post.get("title"),
        "autor": f"u/{post.get('author', '')} ({post.get('subreddit_name_prefixed', '')})",
        "descricao": _descricao(original),
        "publicado": time.strftime("%Y-%m-%d", time.gmtime(criado)) if criado else "",
        "tem_midia": bool(original.get("is_video")),
        "duracao": float(video.get("duration") or 0),
        "comentarios": _comentarios(data),
        "capa": _capa(original),
    }


def parse_fotos(data: list) -> list[str]:
    post = _original(_post(data))
    if post.get("is_gallery"):
        metadados = post.get("media_metadata") or {}
        urls = []
        for item in (post.get("gallery_data") or {}).get("items") or []:
            m = metadados.get(item.get("media_id")) or {}
            ext = (m.get("m") or "").removeprefix("image/")
            if m.get("status") == "valid" and ext in EXTENSOES:
                urls.append(f"https://i.redd.it/{item['media_id']}.{ext}")
        return urls
    if post.get("post_hint") == "image" and post.get("url"):
        return [post["url"]]
    return []


def _json(url: str, client: httpx.Client | None = None) -> list:
    client = client or httpx.Client(timeout=20, follow_redirects=True)
    r = client.get(
        f"https://www.reddit.com/comments/{id_do_post(url)}.json",
        params={"raw_json": 1, "sort": "top", "limit": 20, "depth": 1},
        headers={"User-Agent": USER_AGENT},
    )
    r.raise_for_status()
    return r.json()


def extract(url: str, client: httpx.Client | None = None) -> dict:
    return parse(_json(url, client))


def fotos(url: str) -> list[str]:
    return parse_fotos(_json(url))


_SUB_RE = re.compile(r"reddit\.com/r/([^/\"]+)/", re.I)


def parse_oembed(data: dict) -> dict:
    titulo = (data.get("title") or "").strip()
    if not titulo:
        raise ValueError("oEmbed do Reddit sem título")
    sub = _SUB_RE.search(data.get("html") or "")
    autor = f"u/{data['author_name']}" if data.get("author_name") else ""
    if sub:
        autor = f"{autor} (r/{sub.group(1)})".strip()
    return {"titulo": titulo, "autor": autor, "descricao": "", "capa": data.get("thumbnail_url") or ""}


def oembed(url: str, client: httpx.Client | None = None) -> dict:
    """Título, autor e subreddit pelo oEmbed oficial, feito para sites incorporarem posts.

    Sem o texto do post, mas responde quando o JSON está bloqueado. Precisa da URL com `/r/<sub>/`.
    """
    client = client or httpx.Client(timeout=20, follow_redirects=True)
    r = client.get("https://www.reddit.com/oembed", params={"url": url}, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return parse_oembed(r.json())
