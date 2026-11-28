"""Interface web local da Kora: galeria dos links salvos, fila e ajustes.

Uso: uv run kora-web [--porta 8765]
Escuta só em 127.0.0.1 e confere Host e Origin: página de outro site não consegue acionar o painel.
De fora da máquina só entra pelo Tailscale Serve (veja "Acesso de fora" no README).
"""
import argparse
import asyncio
import ipaddress
import logging
import re
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import uvicorn
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from .. import capas, taxonomia
from ..agenda import consultar, ler_execucao
from ..config import get_settings
from ..db import CONCLUIDO, FALHOU, NA_FILA, PROCESSANDO, Queue
from ..logs import configurar
from ..reclassificar import pendentes as notas_pendentes
from ..status import estado_ia, idade, linhas_worker
from ..vault import ler_nota, mover_categoria
from . import acervo, ajustes
from . import cloudflare as cloudflare_access
from .sigilos import chave_do_sigilo

log = logging.getLogger("kora.web")
AQUI = Path(__file__).parent
PORTA_PADRAO = 8765



def _contexto(req: Request) -> dict:
    with fila() as q:
        contagem = q.counts()
    return {"remoto": getattr(req.state, "remoto", False), "usuario": getattr(req.state, "usuario", ""),
            # o selo da aba Fila: o que ainda vai ser processado (falhas têm a sua seção na página)
            "fila_total": contagem.get(NA_FILA, 0) + contagem.get(PROCESSANDO, 0)}


templates = Jinja2Templates(directory=AQUI / "templates", context_processors=[_contexto])


def estatico(arquivo: str) -> str:
    """URL do arquivo com a data de modificação: o navegador baixa de novo sempre que ele muda."""
    try:
        versao = int((AQUI / "static" / arquivo).stat().st_mtime)
    except OSError:
        versao = 0
    return f"/static/{arquivo}?v={versao}"


templates.env.globals["estatico"] = estatico
templates.env.globals["sigilo_chave"] = chave_do_sigilo
templates.env.filters["data_br"] = acervo.data_br


@contextmanager
def fila():
    # SQLite não deixa a conexão cruzar threads; cada requisição abre a sua.
    q = Queue(get_settings().db_path)
    try:
        yield q
    finally:
        q.close()


# --- segurança ----------------------------------------------------------------------------------

LOCAIS = {"127.0.0.1", "localhost", "::1"}
# Cabeçalho que o `tailscale serve` põe com o login de quem está na rede privada. Só vale porque o servidor
# escuta em 127.0.0.1: o único caminho de fora até aqui é o próprio Tailscale, que sobrescreve esse cabeçalho.
CABECALHO_USUARIO = "tailscale-user-login"


def _ip(texto: str | None):
    try:
        return ipaddress.ip_address((texto or "").strip("[]"))
    except ValueError:
        return None


def _loopback(ip: str | None) -> bool:
    """Sem endereço (socket local, testes) conta como a própria máquina."""
    endereco = _ip(ip)
    return endereco is None or endereco.is_loopback


def _rede_local(ip: str | None) -> bool:
    endereco = _ip(ip)
    return endereco is not None and endereco.is_private and not endereco.is_loopback


def decidir_acesso(host: str, usuario: str, metodo: str, origem: str | None, tipo: str,
                   hosts_extras: set[str], usuarios: set[str], *, ip: str | None = None,
                   rede_local: bool = False, cloudflare: bool = False) -> tuple[str | None, bool]:
    """(motivo da recusa ou None, acesso remoto?). Função pura para ser testada sem subir servidor.

    - Cloudflare Tunnel: remoto; Host de WEB_HOSTS e e-mail (do token do Access, já conferido) em WEB_ALLOWED_USERS.
    - Própria máquina: Host local vindo do loopback.
    - Rede local (WEB_REDE_LOCAL): IP privado e Host que seja um IP ou um nome de WEB_HOSTS. Um nome qualquer
      não entra: é assim que um site malicioso apontaria o próprio domínio para o servidor (DNS rebinding).
    - Tailscale: remoto; Host de WEB_HOSTS e o login do Tailscale em WEB_ALLOWED_USERS.
    Em toda escrita: JSON e Origin do próprio host ou de um host aceito.
    """
    if cloudflare:
        remoto = True
    elif host in LOCAIS and (_loopback(ip) or (rede_local and _rede_local(ip))):
        remoto = False
    elif _rede_local(ip) and (_ip(host) or host in hosts_extras) and not usuario:
        if not rede_local:
            return "Acesso pela rede local desligado: ligue WEB_REDE_LOCAL", True
        remoto = False
    else:
        remoto = True
        # O login do Tailscale é um cabeçalho que qualquer um na rede poderia escrever: só vale vindo do
        # `tailscale serve` desta máquina. Com a rede local liberada, forjá-lo não dá mais do que ela já dá.
        if usuario and not (_loopback(ip) or rede_local):
            return "Login do Tailscale só vale pelo tailscale serve desta máquina", remoto
    if remoto and host not in hosts_extras:
        return "Host não permitido", remoto
    if remoto and not usuarios:
        return "Acesso remoto sem usuários autorizados: defina WEB_ALLOWED_USERS no .env", remoto
    if remoto and usuario.lower() not in usuarios:
        return "Usuário não autorizado", remoto
    if metodo not in ("GET", "HEAD", "OPTIONS"):
        if origem and urlsplit(origem).hostname not in LOCAIS | hosts_extras | {host}:
            return "Origem não permitida", remoto
        if not tipo.startswith("application/json"):
            return "Envie JSON", remoto
    return None, remoto


CABECALHOS_CLOUDFLARE = ("cf-ray", "cf-connecting-ip", "cf-access-jwt-assertion")
_access: dict[tuple[str, str], cloudflare_access.Access] = {}


def email_cloudflare(settings, token: str) -> str:
    """E-mail do token do Cloudflare Access, ou "" se ele não vale."""
    chave = (settings.cf_access_equipe, settings.cf_access_aud)
    if chave not in _access:
        _access[chave] = cloudflare_access.Access(*chave)
    try:
        return _access[chave].email(token)
    except ValueError as e:
        log.warning("acesso pelo Cloudflare recusado: %s", str(e)[:300])
        return ""


class SoLocal:
    """Só aceita Host local, ou os de WEB_HOSTS vindos de um usuário autorizado; escrita só com JSON e Origin ok."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            req = Request(scope)
            s = get_settings()
            # O que passa pelo Cloudflare sempre chega com estes cabeçalhos (a borda do Cloudflare os põe).
            pelo_cloudflare = any(req.headers.get(c) for c in CABECALHOS_CLOUDFLARE)
            erro = None
            if pelo_cloudflare:
                token = req.headers.get("cf-access-jwt-assertion") or req.cookies.get("CF_Authorization", "")
                if not (s.cf_access_equipe and s.cf_access_aud):
                    erro = "Acesso pelo Cloudflare sem o Access configurado: defina CF_ACCESS_EQUIPE e CF_ACCESS_AUD"
                usuario = email_cloudflare(s, token) if token and not erro else ""
                if not token:
                    motivo_cf = ("o pedido chegou sem o token do Cloudflare Access: crie no Access uma aplicação "
                                 "Self-hosted para este hostname")
                elif not usuario:
                    motivo_cf = ("o token do Cloudflare Access não foi aceito: confira CF_ACCESS_EQUIPE e "
                                 "CF_ACCESS_AUD (o motivo exato está no log da web)")
                else:
                    motivo_cf = f"o Cloudflare Access informou {usuario}, que não está em WEB_ALLOWED_USERS"
            else:
                usuario = req.headers.get(CABECALHO_USUARIO, "")
            host = (urlsplit("//" + req.headers.get("host", "")).hostname or "").lower()
            ip = (scope.get("client") or (None,))[0]
            if not erro:
                erro, remoto = decidir_acesso(
                    host, usuario, req.method, req.headers.get("origin"), req.headers.get("content-type", ""),
                    s.web_hosts_lista, s.web_users_lista, ip=ip, rede_local=s.web_rede_local,
                    cloudflare=pelo_cloudflare)
            if erro:
                log.warning("acesso recusado: %s (host=%s ip=%s cloudflare=%s %s %s)", erro, host, ip,
                            "sim" if pelo_cloudflare else "não", req.method, req.url.path)
                if pelo_cloudflare and erro == "Usuário não autorizado":
                    erro += f": {motivo_cf}"
                if pelo_cloudflare and erro == "Host não permitido":
                    erro += (f". Nome recebido: {host}. Dica: ponha esse nome em WEB_HOSTS ou, no Cloudflare "
                             "Tunnel, defina o HTTP Host Header do public hostname com o seu domínio")
                resposta = JSONResponse({"erro": erro}, status_code=403) if req.url.path.startswith("/api/") \
                    else PlainTextResponse(erro, status_code=403)
                await resposta(scope, receive, send)
                return
            scope.setdefault("state", {}).update(remoto=remoto, usuario=usuario)
        await self.app(scope, receive, send)


# --- galeria ------------------------------------------------------------------------------------

def _filtro(req: Request) -> acervo.Filtro:
    q = req.query_params
    dias = q.get("d", "")
    try:
        limite = max(acervo.LOTE, min(int(q.get("n", acervo.LOTE)), 5000))
    except ValueError:
        limite = acervo.LOTE
    return acervo.Filtro(
        q=q.get("q", "").strip(), categoria=q.get("c", ""), plataforma=q.get("p", ""), tag=q.get("t", ""),
        dias=int(dias) if dias in ("7", "30", "365") else 0, pendentes=q.get("pend") == "1", limite=limite)


def _consulta(f: acervo.Filtro, **troca) -> str:
    """Query string do filtro atual com trocas; valor vazio tira o parâmetro. Os links do rail usam isto."""
    base = {"q": f.q, "c": f.categoria, "p": f.plataforma, "t": f.tag, "d": f.dias or "",
            "pend": "1" if f.pendentes else "", "n": ""}
    base.update(troca)
    texto = urlencode({k: v for k, v in base.items() if v not in ("", None)})
    return f"/?{texto}" if texto else "/"


async def pagina_acervo(req: Request):
    s = get_settings()
    todas = acervo.listar(s)
    f = _filtro(req)
    achadas = acervo.filtrar(todas, f)
    visiveis = achadas[:f.limite]
    ordem = list(taxonomia.carregar())
    return templates.TemplateResponse(req, "acervo.html", {
        "pagina": "salvos", "f": f, "fac": acervo.facetas(todas, ordem), "total_filtrado": len(achadas),
        "grupos": [] if f.q else acervo.agrupar_por_dia(visiveis), "lista": visiveis if f.q else [],
        "mais": _consulta(f, n=f.limite + acervo.LOTE) if len(achadas) > f.limite else "",
        "link": lambda **t: _consulta(f, **t), "categorias": ordem,
    })


def _nota_ou_404(req: Request):
    s = get_settings()
    rel = req.query_params.get("p", "")
    path = acervo.resolver(s, rel)
    if not path:
        raise HTTPException(404, "Nota não encontrada")
    entrada = next((e for e in acervo.listar(s) if e.rel == path.relative_to(s.saved_dir.resolve()).as_posix()), None)
    if not entrada:
        raise HTTPException(404, "Nota não encontrada")
    return entrada


CAPA_RE = re.compile(r"k[0-9a-f]{8}\.(webp|svg)")
TIPOS_CAPA = {"webp": "image/webp", "svg": "image/svg+xml"}


def capa_src(meta) -> str:
    """Endereço da capa na interface, ou "" se a nota não tem capa (ou o arquivo sumiu)."""
    nome = meta.capa.rsplit("/", 1)[-1]
    if not CAPA_RE.fullmatch(nome) or not (get_settings().vault_path / meta.capa).is_file():
        return ""
    return f"/capa/{nome}"


templates.env.globals["capa_src"] = capa_src


async def capa(req: Request):
    """Só arquivos `<id>.webp|svg` da pasta de capas; o SVG sai sem poder rodar nada."""
    nome = req.path_params["nome"]
    arquivo = capas.pasta(get_settings()) / nome
    if not CAPA_RE.fullmatch(nome) or not arquivo.is_file():
        raise HTTPException(404, "Capa não encontrada")
    return FileResponse(arquivo, media_type=TIPOS_CAPA[nome.rsplit(".", 1)[1]], headers={
        "Cache-Control": "no-cache", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})


async def pagina_nota(req: Request):
    entrada = _nota_ou_404(req)
    modelo = "_nota.html" if req.headers.get("x-fragmento") else "nota.html"
    return templates.TemplateResponse(req, modelo, {
        "e": entrada, "categorias": list(taxonomia.carregar()), "pagina": "salvos"})


async def api_categoria(req: Request):
    s = get_settings()
    corpo = await req.json()
    path = acervo.resolver(s, str(corpo.get("p", "")))
    categoria = {c.lower(): c for c in taxonomia.carregar()}.get(str(corpo.get("categoria", "")).strip().lower())
    if not path:
        return JSONResponse({"erro": "Nota não encontrada"}, status_code=404)
    if not categoria:
        return JSONResponse({"erro": "Categoria desconhecida"}, status_code=400)
    novo = mover_categoria(s, path, categoria)
    meta, _ = ler_nota(novo)
    with fila() as q:  # a fila guarda o caminho da nota; o /buscar e a correção do bot dependem dele
        item = q.by_canonica(meta.url)
        if item:
            q.set_nota(item.id, item.titulo or meta.titulo, str(novo))
    return JSONResponse({"categoria": categoria, "p": novo.relative_to(s.saved_dir).as_posix()})


# --- fila ---------------------------------------------------------------------------------------

async def pagina_fila(req: Request):
    s = get_settings()
    agora = time.time()
    with fila() as q:
        contagem = q.counts()
        itens = {NA_FILA: q.listar(NA_FILA, 30), PROCESSANDO: q.listar(PROCESSANDO, 5),
                 FALHOU: q.falhas_recentes(30)}
    agenda = consultar()
    return templates.TemplateResponse(req, "fila.html", {
        "pagina": "fila", "contagem": contagem, "itens": itens, "agora": agora, "idade": idade,
        "pendentes": [acervo._ler(s.saved_dir, p, 0) for p in notas_pendentes(s)][:30],
        "worker": [linha.lstrip("• ") for linha in linhas_worker(s, agora, agenda)],
        "rodando": agenda.rodando, "ia": estado_ia(s), "ultima": ler_execucao(s.execucao_path),
        "CONCLUIDO": CONCLUIDO, "NA_FILA": NA_FILA, "FALHOU": FALHOU, "PROCESSANDO": PROCESSANDO,
    })


async def api_lote(req: Request):
    return JSONResponse({"resultado": ajustes.lote_agora()})


# --- ajustes ------------------------------------------------------------------------------------

async def pagina_ajustes(req: Request):
    return templates.TemplateResponse(req, "ajustes.html", {
        "pagina": "ajustes", "a": ajustes.estado(get_settings())})


async def api_salvar_ajustes(req: Request):
    corpo = await req.json()
    try:
        env = ajustes.validar(corpo.get("env") or {})
        if req.state.remoto and ajustes.acesso_mudou(env, get_settings()):
            return JSONResponse({"erro": "Quem pode entrar de fora só se muda a partir desta máquina"},
                                status_code=403)
        categorias = ajustes.validar_categorias(corpo["categorias"]) if "categorias" in corpo else None
        lotes = ajustes.validar_intervalo(**corpo["lotes"]) if corpo.get("lotes") else None
    except (ajustes.ErroDeAjuste, TypeError, KeyError) as e:
        return JSONResponse({"erro": str(e)}, status_code=400)
    passos = ajustes.aplicar(env, categorias, lotes)
    return JSONResponse({"passos": [p.__dict__ for p in passos], "estado": ajustes.estado(get_settings())})


async def api_testar(req: Request):
    corpo = await req.json()
    try:
        env = ajustes.validar(corpo.get("env") or {})
    except ajustes.ErroDeAjuste as e:
        return JSONResponse({"erro": str(e)}, status_code=400)
    sobre = {"anthropic_api_key": env.get("ANTHROPIC_API_KEY"), "deepseek_api_key": env.get("DEEPSEEK_API_KEY"),
             "anthropic_model": env.get("ANTHROPIC_MODEL"), "deepseek_model": env.get("DEEPSEEK_MODEL"),
             "ollama_model": env.get("OLLAMA_MODEL"), "ollama_base_url": env.get("OLLAMA_BASE_URL"),
             "openai_api_key": env.get("OPENAI_API_KEY"), "openai_model": env.get("OPENAI_MODEL"),
             "openai_base_url": env.get("OPENAI_BASE_URL"), "openai_visao": env.get("OPENAI_VISAO"),
             "openai_raciocinio": env.get("OPENAI_RACIOCINIO")}
    # Teste lento (modelo local carregando): fora do loop.
    passo = await asyncio.to_thread(ajustes.testar_conexao, str(corpo.get("provedor", "")), sobre)
    return JSONResponse(passo.__dict__)


async def api_modelos_ollama(req: Request):
    url = req.query_params.get("url") or get_settings().ollama_base_url
    return JSONResponse({"modelos": await asyncio.to_thread(ajustes.modelos_ollama, url)})


async def erro(req: Request, exc: HTTPException):
    if req.url.path.startswith("/api/"):
        return JSONResponse({"erro": exc.detail}, status_code=exc.status_code)
    return templates.TemplateResponse(req, "erro.html", {"pagina": "", "codigo": exc.status_code,
                                                         "mensagem": exc.detail}, status_code=exc.status_code)


app = Starlette(
    routes=[
        Route("/", pagina_acervo),
        Route("/nota", pagina_nota),
        Route("/capa/{nome}", capa),
        Route("/fila", pagina_fila),
        Route("/ajustes", pagina_ajustes),
        Route("/api/categoria", api_categoria, methods=["POST"]),
        Route("/api/lote", api_lote, methods=["POST"]),
        Route("/api/ajustes", api_salvar_ajustes, methods=["PUT"]),
        Route("/api/ajustes/testar", api_testar, methods=["POST"]),
        Route("/api/ollama/modelos", api_modelos_ollama),
        Route("/salvos", lambda r: RedirectResponse("/")),
        Mount("/static", StaticFiles(directory=AQUI / "static"), name="static"),
    ],
    middleware=[Middleware(SoLocal)],
    exception_handlers={HTTPException: erro},
)


def main() -> None:
    ap = argparse.ArgumentParser(description="Interface web local da Kora.")
    ap.add_argument("--porta", type=int, default=PORTA_PADRAO)
    # Só o Docker usa 0.0.0.0, e publica a porta apenas no 127.0.0.1 da máquina: a checagem de Host confia
    # que ninguém de fora chega aqui a não ser pelo Tailscale.
    ap.add_argument("--host", default="127.0.0.1", help="endereço de escuta (padrão: 127.0.0.1)")
    args = ap.parse_args()
    configurar(get_settings().log_level)
    log.info("Kora em http://%s:%s", args.host, args.porta)
    uvicorn.run(app, host=args.host, port=args.porta, log_level="warning")


if __name__ == "__main__":
    main()
