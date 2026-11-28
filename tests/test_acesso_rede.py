"""Interface web pela rede local (livre) e pelo Cloudflare Tunnel (login do Cloudflare Access)."""
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

from kora.config import get_settings
from kora.web import ajustes, cloudflare
from kora.web import app as webapp
from kora.web.app import app, decidir_acesso

TUNEL = "kora.exemplo.com"
EU = "eu@exemplo.com"


def decide(host="192.168.1.50", ip="192.168.1.20", usuario="", metodo="GET", origem=None, tipo="",
           hosts=(), usuarios=(), rede_local=True, cf=False):
    return decidir_acesso(host, usuario, metodo, origem, tipo, set(hosts), set(usuarios),
                          ip=ip, rede_local=rede_local, cloudflare=cf)


# --- Rede local ---

def test_rede_local_entra_livre_pelo_ip_do_servidor():
    assert decide() == (None, False)  # nível local: pode mudar até quem entra de fora


def test_rede_local_desligada_recusa():
    erro, _ = decide(rede_local=False)
    assert erro and "WEB_REDE_LOCAL" in erro


def test_rede_local_aceita_nome_da_lista_mas_nao_qualquer_nome():
    assert decide(host="kora.lan", hosts={"kora.lan"}) == (None, False)
    # Um site malicioso que aponta o próprio domínio para o IP do servidor (DNS rebinding) chega com o nome dele.
    assert decide(host="evil.example")[0] == "Host não permitido"


@pytest.mark.parametrize("ip", ["8.8.8.8", "2001:4860::8888"])
def test_ip_publico_nao_e_rede_local(ip):
    assert decide(ip=ip)[0]


def test_host_local_forjado_de_outra_maquina_sem_rede_local_e_recusado():
    assert decide(host="127.0.0.1", rede_local=False)[0]
    assert decide(host="127.0.0.1", ip="127.0.0.1", rede_local=False) == (None, False)


def test_escrita_na_rede_local_confere_a_origem():
    post = dict(metodo="POST", tipo="application/json")
    assert decide(**post, origem="http://192.168.1.50:8765")[0] is None
    assert decide(**post, origem="https://evil.example")[0] == "Origem não permitida"


# --- Cloudflare Tunnel ---

def test_cloudflare_exige_host_da_lista_e_email_autorizado():
    ok = dict(host=TUNEL, ip="172.18.0.5", cf=True, hosts={TUNEL}, usuarios={EU})
    assert decide(**ok, usuario=EU) == (None, True)
    assert decide(**ok, usuario="outro@x.com")[0] == "Usuário não autorizado"
    assert decide(**ok, usuario="")[0] == "Usuário não autorizado"
    assert decide(**{**ok, "hosts": set()}, usuario=EU)[0] == "Host não permitido"


def test_cloudflare_nao_vira_rede_local_mesmo_vindo_de_ip_privado():
    # O cloudflared costuma rodar na mesma rede: o que vem por ele é internet, não rede local.
    assert decide(host="192.168.1.50", cf=True, usuario="")[0]


# --- Token do Cloudflare Access ---

@pytest.fixture(scope="module")
def chave():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks(chave, kid="k1") -> dict:
    publica = jwt.algorithms.RSAAlgorithm.to_jwk(chave.public_key(), as_dict=True)
    return {"keys": [{**publica, "kid": kid, "alg": "RS256", "use": "sig"}]}


def token(chave, kid="k1", aud="aud123", email=EU, iss="https://minha.cloudflareaccess.com", exp=None) -> str:
    dados = {"aud": [aud], "email": email, "iss": iss, "exp": exp or int(time.time()) + 300}
    return jwt.encode(dados, chave, algorithm="RS256", headers={"kid": kid})


def access(chave, pedidos=None, equipe="minha"):
    def handler(request):
        if pedidos is not None:
            pedidos.append(str(request.url))
        return httpx.Response(200, json=jwks(chave))
    return cloudflare.Access(equipe, "aud123", client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_token_valido_devolve_o_email(chave):
    pedidos = []
    a = access(chave, pedidos)
    assert a.email(token(chave, email="Eu@Exemplo.com")) == EU
    assert a.email(token(chave)) == EU
    assert pedidos == ["https://minha.cloudflareaccess.com/cdn-cgi/access/certs"]  # chaves em cache


def test_equipe_aceita_o_dominio_inteiro(chave):
    assert access(chave, equipe="minha.cloudflareaccess.com").email(token(chave)) == EU


@pytest.mark.parametrize("ruim", [
    dict(aud="outra-aplicacao"),
    dict(iss="https://outra.cloudflareaccess.com"),
    dict(exp=int(time.time()) - 10),
    dict(kid="desconhecida"),
])
def test_token_invalido_e_recusado(chave, ruim):
    with pytest.raises(ValueError):
        access(chave).email(token(chave, **ruim))


def test_token_assinado_por_outra_chave_e_recusado(chave):
    outra = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(ValueError):
        access(chave).email(token(outra))


def test_lixo_no_lugar_do_token_e_recusado(chave):
    with pytest.raises(ValueError):
        access(chave).email("nao-e-um-jwt")


# --- Pela interface ---

@pytest.fixture
def s(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for k, v in {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_ALLOWED_CHAT_ID": "1", "VAULT_PATH": str(tmp_path / "v"),
                 "DB_PATH": str(tmp_path / "q.sqlite"), "WEB_REDE_LOCAL": "true", "WEB_HOSTS": TUNEL,
                 "WEB_ALLOWED_USERS": EU, "CF_ACCESS_EQUIPE": "minha", "CF_ACCESS_AUD": "aud123"}.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


def test_pagina_pela_rede_local(s):
    c = TestClient(app, base_url="http://192.168.1.50:8765", client=("192.168.1.20", 50000))
    r = c.get("/")
    assert r.status_code == 200 and "Acesso de fora" not in r.text


def test_pagina_pelo_tunel_com_token(s, monkeypatch):
    monkeypatch.setattr(webapp, "email_cloudflare", lambda settings, tok: EU if tok == "bom" else "")
    c = TestClient(app, base_url=f"https://{TUNEL}", client=("172.18.0.5", 50000))
    cf = {"cf-ray": "abc", "cf-connecting-ip": "200.1.2.3"}
    r = c.get("/", headers={**cf, "cf-access-jwt-assertion": "bom"})
    assert r.status_code == 200 and f"Acesso de fora como {EU}" in r.text
    assert c.get("/", headers=cf).status_code == 403
    assert c.get("/", headers={**cf, "cf-access-jwt-assertion": "ruim"}).status_code == 403
    c.cookies.set("CF_Authorization", "bom")
    assert c.get("/", headers=cf).status_code == 200


def test_tunel_sem_access_configurado_recusa(s, monkeypatch):
    monkeypatch.setenv("CF_ACCESS_AUD", "")
    get_settings.cache_clear()
    c = TestClient(app, base_url=f"https://{TUNEL}", client=("172.18.0.5", 50000))
    r = c.get("/api/ollama/modelos", headers={"cf-ray": "abc", "cf-access-jwt-assertion": "x"})
    assert r.status_code == 403 and "CF_ACCESS" in r.json()["erro"]


def test_ajustes_validam_os_campos_novos():
    assert ajustes.validar({"WEB_REDE_LOCAL": "True", "CF_ACCESS_EQUIPE": " Minha ", "CF_ACCESS_AUD": "abc123"}) == \
        {"WEB_REDE_LOCAL": "true", "CF_ACCESS_EQUIPE": "minha", "CF_ACCESS_AUD": "abc123"}
    for ruim in ({"WEB_REDE_LOCAL": "sim"}, {"CF_ACCESS_EQUIPE": "https://minha"}, {"CF_ACCESS_AUD": "a b"}):
        with pytest.raises(ajustes.ErroDeAjuste):
            ajustes.validar(ruim)


def test_quem_vem_pelo_tunel_nao_muda_o_acesso(s, monkeypatch):
    monkeypatch.setattr(webapp, "email_cloudflare", lambda settings, tok: EU)
    c = TestClient(app, base_url=f"https://{TUNEL}", client=("172.18.0.5", 50000),
                   headers={"cf-ray": "abc", "cf-access-jwt-assertion": "bom", "origin": f"https://{TUNEL}"})
    r = c.put("/api/ajustes", json={"env": {"WEB_REDE_LOCAL": "false"}})
    assert r.status_code == 403


def test_login_do_tailscale_forjado_na_rede_nao_entra():
    # Com a porta aberta na rede, qualquer um escreve o cabeçalho do Tailscale; só vale vindo do tailscale serve.
    ts = dict(host="pc.rede.ts.net", usuario=EU, hosts={"pc.rede.ts.net"}, usuarios={EU})
    assert decide(**ts, ip="127.0.0.1", rede_local=False) == (None, True)
    assert decide(**ts, ip="192.168.1.20", rede_local=False)[0]
    assert decide(**ts, ip="172.17.0.1", rede_local=True) == (None, True)  # Docker: chega pelo gateway


def test_recusa_registra_host_ip_e_caminho_no_log(s, caplog, monkeypatch):
    monkeypatch.setattr(webapp, "email_cloudflare", lambda settings, tok: EU)
    c = TestClient(app, base_url="https://192.168.1.50:8765", client=("172.18.0.5", 50000))
    with caplog.at_level("WARNING", logger="kora.web"):
        r = c.get("/", headers={"cf-ray": "abc", "cf-access-jwt-assertion": "x"}, )
    assert r.status_code == 403
    linha = next(m for m in caplog.messages if "acesso recusado" in m)
    assert "host=192.168.1.50" in linha and "ip=172.18.0.5" in linha and "cloudflare=sim" in linha
    assert "dica" in r.text.lower() and "HTTP Host Header" in r.text


@pytest.mark.parametrize("token, email, trecho", [
    (None, "", "sem o token"),
    ("x", "", "CF_ACCESS_AUD"),
    ("x", "outro@x.com", "outro@x.com"),
])
def test_tunel_explica_por_que_o_usuario_nao_entrou(s, monkeypatch, token, email, trecho):
    monkeypatch.setattr(webapp, "email_cloudflare", lambda settings, tok: email)
    c = TestClient(app, base_url=f"https://{TUNEL}", client=("172.18.0.5", 50000))
    cabecalhos = {"cf-ray": "abc", **({"cf-access-jwt-assertion": token} if token else {})}
    r = c.get("/", headers=cabecalhos)
    assert r.status_code == 403 and "Usuário não autorizado" in r.text and trecho in r.text


def test_recusa_por_aud_ou_emissor_diz_o_que_chegou_no_token(chave):
    with pytest.raises(ValueError, match="aud123-errada") as e:
        cloudflare.Access("minha", "outra", client=access(chave).client).email(token(chave, aud="aud123-errada"))
    assert "CF_ACCESS_AUD" in str(e.value)
    with pytest.raises(ValueError, match="https://outra.cloudflareaccess.com"):
        access(chave).email(token(chave, iss="https://outra.cloudflareaccess.com"))
