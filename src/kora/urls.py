import re
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
TRAILING = ".,;:!?)]}»"

# Encurtadores que precisam de uma requisição para revelar o destino.
SHORTENERS = {"vt.tiktok.com", "vm.tiktok.com", "t.co", "instagr.am", "bit.ly"}

TRACKING_PARAMS = {
    "fbclid", "gclid", "igshid", "igsh", "si", "feature", "ref", "ref_src",
    "s", "t", "_r", "_t", "srtk", "psln", "exln", "is_from_webview",
}

# Plataformas em que a identidade do conteúdo está toda no caminho.
PATH_ONLY = {"instagram", "tiktok", "x", "reddit", "linkedin"}

# Post do Reddit: `/r/<sub>/comments/<id>/<slug>/<comentário>`; o que vem depois do id não muda o post.
REDDIT_POST_RE = re.compile(r"^/(?:(r|u|user)/([^/]+)/)?comments/([a-z0-9]+)", re.I)
# Link curto de compartilhamento (`/r/<sub>/s/<código>`): só o Reddit sabe para qual post aponta.
REDDIT_CURTO_RE = re.compile(r"^/r/[^/]+/s/", re.I)
# Post do LinkedIn: `/posts/<autor>_<slug>-activity-<id>-<código>` ou `/feed/update/urn:li:activity:<id>`.
LINKEDIN_POST_RE = re.compile(r"[-:_](activity|share|ugcPost)[-:](\d+)", re.I)


def extract_urls(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for m in URL_RE.finditer(text):
        seen.setdefault(m.group(0).rstrip(TRAILING), None)
    return list(seen)


PALAVRAS_IMAGEM = {"ref", "refs", "referencia", "referência", "imagem", "imagens", "img", "foto", "fotos"}


def quer_imagens(text: str) -> bool:
    """Palavra solta (`ref`, `imagem`, `#ref`…) fora dos links pede para guardar as imagens do post."""
    sem_links = URL_RE.sub(" ", text or "")
    return any(p.strip("#.,;:!?").lower() in PALAVRAS_IMAGEM for p in sem_links.split())


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.").removeprefix("m.")


def platform_of(url: str) -> str:
    host = _host(url)
    if host.endswith("instagram.com") or host == "instagr.am":
        return "instagram"
    if host.endswith("tiktok.com"):
        return "tiktok"
    if host in {"x.com", "twitter.com", "mobile.twitter.com", "fxtwitter.com", "vxtwitter.com"}:
        return "x"
    if host in {"youtube.com", "music.youtube.com", "youtu.be"}:
        return "youtube"
    if host == "reddit.com" or host.endswith(".reddit.com") or host == "redd.it":
        return "reddit"
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        return "linkedin"
    return "web"


def needs_resolution(url: str) -> bool:
    if platform_of(url) == "reddit":
        return _host(url) == "redd.it" or bool(REDDIT_CURTO_RE.match(urlsplit(url).path))
    return _host(url) in SHORTENERS


def _caminho_reddit(host: str, path: str) -> str:
    if host == "redd.it":
        return f"/comments/{path.strip('/').split('/')[0].lower()}"
    m = REDDIT_POST_RE.match(path)
    if not m:
        return path
    tipo, dono, post_id = m.groups()
    prefixo = f"/{'r' if tipo == 'r' else 'user'}/{dono.lower()}" if tipo else ""
    return f"{prefixo}/comments/{post_id.lower()}"


def _caminho_linkedin(path: str) -> str:
    m = LINKEDIN_POST_RE.search(path)
    if not m:
        return path
    tipo = {"activity": "activity", "share": "share", "ugcpost": "ugcPost"}[m.group(1).lower()]
    return f"/feed/update/urn:li:{tipo}:{m.group(2)}"


def canonicalize(url: str) -> str:
    """URL estável para deduplicação: sem rastreio, host normalizado, sem fragmento."""
    parts = urlsplit(url.strip())
    platform = platform_of(url)
    host = _host(url)
    path = parts.path

    if platform == "youtube":
        if host == "youtu.be":
            vid = path.strip("/")
        else:
            vid = (parse_qs(parts.query).get("v") or [""])[0]
            if not vid and path.startswith(("/shorts/", "/live/")):
                vid = path.split("/")[2]
        if vid:
            return f"https://www.youtube.com/watch?v={vid}"

    if platform == "x":
        host = "x.com"
    elif platform == "reddit":
        path = _caminho_reddit(host, path)
        host = "www.reddit.com"
    elif platform == "linkedin":
        path = _caminho_linkedin(path)
        host = "www.linkedin.com"
    elif host == "instagr.am":
        host = "www.instagram.com"
    elif host in {"instagram.com", "tiktok.com"}:
        host = f"www.{host}"
    elif platform == "web":
        host = (parts.hostname or "").lower().removeprefix("www.")
        if parts.port:
            host += f":{parts.port}"

    path = re.sub(r"/{2,}", "/", path)
    if path != "/":
        path = path.rstrip("/")
    if platform == "instagram":
        path += "/"

    if platform in PATH_ONLY:
        query = ""
    else:
        kept = [
            (k, v)
            for k, v in sorted(parse_qs(parts.query, keep_blank_values=True).items())
            if not k.startswith("utm_") and k not in TRACKING_PARAMS
            for v in v
        ]
        query = urlencode(kept)

    return urlunsplit(("https", host, path, query, ""))


def resolve_redirects(url: str, timeout: float = 10.0) -> str:
    """Segue redirecionamentos de encurtadores. Retorna a URL original se falhar."""
    from curl_cffi import requests

    try:
        r = requests.get(url, impersonate="chrome", timeout=timeout, allow_redirects=True)
        return str(r.url)
    except Exception:
        return url
