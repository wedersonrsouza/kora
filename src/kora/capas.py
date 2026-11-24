"""Capa de cada nota: a imagem principal do link, reduzida, ou uma capa gerada quando não há imagem.

Fica em `<salvos>/_anexos/capas/<id>.webp` (ou `.svg`, a gerada) e entra no frontmatter como `capa:`. O nome é
o id da nota, que só depende da URL: reprocessar troca o arquivo no mesmo lugar. A imagem é baixada, e não só
apontada, porque os endereços das imagens do Instagram e do TikTok expiram em poucas horas.
"""
import io
import logging
from collections.abc import Callable
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from jinja2 import Environment, FileSystemLoader
from PIL import Image

from .extractors.meta import Meta

log = logging.getLogger("kora.capas")

LARGURA = 640
MAX_BYTES = 8 * 1024 * 1024
USER_AGENT = "kora/0.1 (catalogo pessoal de links)"
EXTENSOES = (".webp", ".svg")

# As mesmas cores da interface (kora.css): a capa gerada fica com a cor da categoria.
CORES = {
    "cruz": "#3DF0FF", "orbita": "#8D7BFF", "espiral": "#F046B4", "degraus": "#5EF2B0", "moeda": "#F2B705",
    "pulso": "#FF6B8B", "telhado": "#6FB6FF", "chama": "#FF9A3D", "sorriso": "#C8F03C", "ponto": "#99A3C8",
    "marca": "#F046B4",
}
NOMES_PLATAFORMA = {"x": "X", "youtube": "YouTube", "linkedin": "LinkedIn", "reddit": "Reddit",
                    "instagram": "Instagram", "tiktok": "TikTok", "telegram": "Print", "web": ""}


def pasta(settings) -> Path:
    return settings.saved_dir / "_anexos" / "capas"


def baixar(url: str, client: httpx.Client | None = None) -> bytes | None:
    """Bytes da imagem, ou None se não for imagem, for grande demais ou não responder."""
    if urlsplit(url).scheme not in ("http", "https"):
        return None
    client = client or httpx.Client(timeout=20, follow_redirects=True)
    try:
        with client.stream("GET", url, headers={"User-Agent": USER_AGENT}) as r:
            if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
                return None
            if int(r.headers.get("content-length") or 0) > MAX_BYTES:
                return None
            dados = b""
            for parte in r.iter_bytes():
                dados += parte
                if len(dados) > MAX_BYTES:
                    return None
            return dados
    except httpx.HTTPError as e:
        log.info("capa não baixou (%s): %s", url, str(e)[:100])
        return None


def _webp(dados: bytes) -> bytes:
    with Image.open(io.BytesIO(dados)) as img:
        img = img.convert("RGB")
        if img.width > LARGURA:
            img = img.resize((LARGURA, round(img.height * LARGURA / img.width)), Image.LANCZOS)
        img = img.crop((0, 0, img.width, min(img.height, img.width * 2)))  # print comprido: só o topo
        saida = io.BytesIO()
        img.save(saida, "WEBP", quality=80)
        return saida.getvalue()


_jinja = Environment(loader=FileSystemLoader(Path(__file__).parent / "web" / "templates"), autoescape=True)


def _dominio(meta: Meta) -> str:
    host = (urlsplit(meta.url).hostname or "").lower().removeprefix("www.")
    return "" if meta.url.startswith("tg://") else host


def gerar(meta: Meta) -> str:
    """SVG 640x360: fundo escuro com brilho na cor da categoria, o sigilo dela grande e o domínio do link.

    Pensada para ser lida em miniatura (160 px de largura na galeria): poucos elementos e tudo grande."""
    from .web.sigilos import chave_do_sigilo

    _jinja.globals["sigilo_chave"] = chave_do_sigilo
    chave = chave_do_sigilo(meta.categoria)
    sigilo = _jinja.get_template("_sigilo.html").module.sigilo(meta.categoria, 200)
    cor = CORES.get(chave, CORES["marca"])
    texto = (_dominio(meta) or NOMES_PLATAFORMA.get(meta.plataforma) or meta.plataforma)[:24]
    tamanho = 60 if len(texto) <= 11 else max(34, round(60 * 11 / len(texto)))
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360" width="640" height="360">'
        f'<defs><radialGradient id="g" cx="72%" cy="40%" r="75%"><stop offset="0" stop-color="{cor}" '
        'stop-opacity=".5"/><stop offset="1" stop-color="#070a1c" stop-opacity="0"/></radialGradient></defs>'
        '<rect width="640" height="360" fill="#070a1c"/><rect width="640" height="360" fill="url(#g)"/>'
        f'<g transform="translate(380 40)" color="{cor}">{sigilo}</g>'
        f'<rect x="44" y="296" width="88" height="10" fill="{cor}"/>'
        f'<text x="40" y="270" fill="#e7ecff" font-family="Segoe UI, system-ui, sans-serif" font-size="{tamanho}" '
        f'font-weight="800">{escape(texto)}</text>'
        "</svg>"
    )


def _gravar(settings, meta: Meta, ext: str, dados: bytes) -> None:
    destino = pasta(settings) / f"{meta.id}{ext}"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(dados)
    for outra in EXTENSOES:
        if outra != ext:
            (pasta(settings) / f"{meta.id}{outra}").unlink(missing_ok=True)
    meta.capa = destino.relative_to(settings.vault_path).as_posix()


def _real_existente(settings, meta: Meta) -> bool:
    return meta.capa.endswith(".webp") and (settings.vault_path / meta.capa).is_file()


def anexar(settings, meta: Meta, baixar: Callable[[str], bytes | None] = baixar) -> None:
    """Põe a capa em `meta.capa`. Ordem: imagem do link, primeira imagem guardada (prints), capa real que a
    nota já tinha, capa gerada. Nunca derruba o salvamento da nota."""
    try:
        candidatos = []
        if meta.capa_url:
            candidatos.append(lambda: baixar(meta.capa_url))
        if meta.imagens_salvar:
            candidatos.append(lambda: meta.imagens_salvar[0][1])
        for candidato in candidatos:
            try:
                if dados := candidato():
                    _gravar(settings, meta, ".webp", _webp(dados))
                    return
            except Exception as e:  # sem rede, imagem corrompida, formato que o Pillow não abre (SVG remoto)…
                log.info("capa não serviu para %s: %s", meta.url, str(e)[:100])
        if _real_existente(settings, meta):
            return
        _gravar(settings, meta, ".svg", gerar(meta).encode("utf-8"))
    except Exception:
        log.warning("não consegui fazer a capa de %s", meta.url, exc_info=True)


def _buscar_capa(url: str, plataforma: str) -> str:
    from .extractors.meta import fetch_meta
    return fetch_meta(url, plataforma).capa_url


def preencher(settings, buscar: Callable[[str, str], str] = _buscar_capa,
              baixar: Callable[[str], bytes | None] = baixar, todas: bool = False, espera: float = 1.0) -> int:
    """Dá capa às notas sem capa ou com a gerada (e a todas, com `todas`). Lê de novo só os metadados do
    link: sem transcrição e sem IA. Prints usam a imagem já guardada na nota. Devolve quantas notas mudaram."""
    import time

    from .vault import definir_capa, ler_nota

    n = 0
    for nota in sorted(settings.saved_dir.rglob("*.md")):
        try:
            if "tipo: link" not in nota.read_text(encoding="utf-8")[:2000]:
                continue
            meta, _ = ler_nota(nota)
        except (OSError, UnicodeDecodeError):
            continue
        antes = meta.capa
        if antes.endswith(".webp") and not todas:
            continue  # a gerada (.svg) tenta de novo: o site pode ter só falhado da outra vez
        if meta.url.startswith("tg://"):
            guardadas = [settings.vault_path / link for link in meta.imagens_links]
            meta.imagens_salvar = [(p.suffix, p.read_bytes()) for p in guardadas[:1] if p.is_file()]
        else:
            try:
                meta.capa_url = buscar(meta.url, meta.plataforma)
            except Exception as e:
                log.info("sem metadados de %s: %s", meta.url, str(e)[:100])
            time.sleep(espera)  # um link por vez, sem martelar os sites
        anexar(settings, meta, baixar=baixar)
        if meta.capa:
            if meta.capa != antes:
                definir_capa(nota, meta.capa)
            n += 1
            print(f"{'imagem' if meta.capa.endswith('.webp') else 'gerada'}: {nota.name}")
    return n


def main() -> None:
    import argparse

    from .config import get_settings
    from .logs import configurar

    ap = argparse.ArgumentParser(description="Dá capa às notas sem capa e tenta de novo a imagem das que "
                                             "ficaram com a capa gerada.")
    ap.add_argument("--todas", action="store_true", help="refaz também as que já têm imagem")
    args = ap.parse_args()
    s = get_settings()
    configurar(s.log_level)
    print(f"{preencher(s, todas=args.todas)} capa(s) feita(s)")


if __name__ == "__main__":
    main()
