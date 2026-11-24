import hashlib
import re
from dataclasses import dataclass, field

from . import article, fallback, linkedin, reddit, ytdlp


MIN_DESCRICAO = 200  # abaixo disso, sem transcrição/artigo/imagens, a nota é marcada `conteudo: pobre`


@dataclass
class Meta:
    url: str
    plataforma: str
    titulo: str
    autor: str = ""
    descricao: str = ""
    publicado: str = ""  # AAAA-MM-DD
    conteudo: str = ""  # texto do artigo, legenda do site ou transcrição
    conteudo_tipo: str = ""  # artigo | legenda | transcricao | imagens | link
    relacionadas: list[str] = field(default_factory=list)  # linhas "- [[nota]]" da seção ## Relacionado
    link_url: str = ""  # página citada na legenda de onde veio o conteúdo (conteudo_tipo "link")
    tem_midia: bool = False
    duracao: float = 0.0
    legendas: dict = field(default_factory=dict)
    comentarios: str = ""  # comentários principais (Reddit); viram conteúdo se nada mais preencher
    capa_url: str = ""  # imagem principal do link (og:image, miniatura do vídeo...), ainda não baixada
    capa: str = ""  # caminho no vault da capa gravada (capas.py)
    # Preenchidos pela IA (Fase 3); sem eles a nota fica com status pendente.
    resumo: str = ""
    pontos_chave: list[str] = field(default_factory=list)
    categoria: str = ""
    ferramentas: list[dict] = field(default_factory=list)  # [{"nome", "url"}] citadas no post
    assunto: str = ""  # subdivisão da categoria (taxonomia.ASSUNTOS), opcional
    tags: list[str] = field(default_factory=list)
    ia: str = ""  # provedor/modelo que classificou
    imagens_visao: list[bytes] = field(default_factory=list, repr=False)  # JPEGs reduzidos, só em memória
    imagens_salvar: list[tuple[str, bytes]] = field(default_factory=list, repr=False)  # (extensão, bytes) a gravar no vault
    imagens_links: list[str] = field(default_factory=list)  # caminhos no vault das imagens guardadas
    criado: str = ""  # AAAA-MM-DD da nota original, preservado ao reprocessar

    @property
    def id(self) -> str:
        """Identificador estável do link salvo: "k" + 8 hex do SHA-1 da URL canônica.

        Depende só da URL, então o mesmo link tem o mesmo id em qualquer máquina, com ou sem fila,
        e dá para calcular o id das notas antigas sem guardar estado.
        """
        return "k" + hashlib.sha1(self.url.strip().encode("utf-8")).hexdigest()[:8]

    @property
    def pobre(self) -> bool:
        """Sem texto além da legenda e com legenda curta: quase nada para resumir de verdade."""
        return not self.conteudo and len(self.descricao.strip()) < MIN_DESCRICAO


def _titulo(raw: str | None, descricao: str, url: str) -> str:
    raw = (raw or "").strip()
    if raw and not re.match(r"^(Video|Photo|Post) by ", raw):
        return raw
    first = descricao.strip().splitlines()[0] if descricao.strip() else ""
    return first[:80] or raw or url


def _fontes(plataforma: str):
    """Ordem de tentativa. Página comum: artigo primeiro; o yt-dlp genérico só se não houver texto."""
    if plataforma == "web":
        return [article.extract, ytdlp.extract, fallback.web]
    if plataforma == "reddit":
        # O JSON traz texto e comentários; o yt-dlp acha vídeo; bloqueados os dois, o oEmbed oficial ainda dá
        # título, autor e subreddit.
        return [reddit.extract, ytdlp.extract, reddit.oembed, fallback.web]
    if plataforma == "linkedin":
        # O JSON-LD da página pública traz o post inteiro; sem ele (tela de login), as og:tags dão o mínimo.
        return [linkedin.extract, fallback.web]
    return [ytdlp.extract, lambda url: fallback.extract(url, plataforma)]


def _completar_x(url: str, info: dict) -> dict:
    """O yt-dlp corta tweets longos (~300 caracteres) e deixa t.co; o FixTweet traz o texto inteiro."""
    try:
        completo = fallback.x(url)
    except Exception:
        return info
    if len(completo["descricao"]) <= len(info.get("descricao") or ""):
        return info
    return {**info, "descricao": completo["descricao"], "titulo": completo["titulo"] or info.get("titulo")}


def fetch_meta(url: str, plataforma: str) -> Meta:
    erros = []
    for fonte in _fontes(plataforma):
        try:
            info = fonte(url)
            break
        except Exception as e:
            erros.append(str(e).splitlines()[0][:150] if str(e) else type(e).__name__)
    else:
        raise RuntimeError(" | ".join(erros))
    if plataforma == "x":
        info = _completar_x(url, info)
    descricao = (info.get("descricao") or "").strip()
    return Meta(
        url=url,
        plataforma=plataforma,
        titulo=_titulo(info.get("titulo"), descricao, url),
        autor=info.get("autor") or "",
        descricao=descricao,
        publicado=info.get("publicado") or "",
        conteudo=info.get("conteudo") or "",
        conteudo_tipo=info.get("conteudo_tipo") or "",
        tem_midia=info.get("tem_midia", False),
        duracao=info.get("duracao", 0.0),
        legendas=info.get("legendas") or {},
        comentarios=info.get("comentarios") or "",
        capa_url=info.get("capa") or "",
    )
