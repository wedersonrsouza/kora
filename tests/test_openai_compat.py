"""Provedor genérico no padrão OpenAI (/chat/completions)."""
import json

import httpx
import pytest

from kora.config import Settings
from kora.llm import build_provider
from kora.llm.base import ProviderError
from kora.llm.openai_compat import OpenAICompatProvider
from kora.web import ajustes

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


def resposta(conteudo, finish="stop"):
    return httpx.Response(200, json={"choices": [{"message": {"content": conteudo}, "finish_reason": finish}]})


def provider(handler, **kw):
    return OpenAICompatProvider("m", "http://api.local/v1/", 5, client=httpx.Client(transport=httpx.MockTransport(handler)), **kw)


def test_pedido_com_json_schema_e_chave():
    vistos = []

    def handler(req):
        vistos.append(req)
        return resposta('{"ok": true}')

    p = provider(handler, api_key="sk-x")
    assert p.complete("sys", "user", SCHEMA) == '{"ok": true}'
    req = vistos[0]
    assert str(req.url) == "http://api.local/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer sk-x"
    corpo = json.loads(req.content)
    assert corpo["model"] == "m"
    assert corpo["response_format"]["type"] == "json_schema"
    assert corpo["response_format"]["json_schema"]["schema"] == SCHEMA


def test_sem_chave_nao_manda_authorization():
    vistos = []
    p = provider(lambda req: vistos.append(req) or resposta('{"ok": true}'))
    p.complete("s", "u", SCHEMA)
    assert "authorization" not in vistos[0].headers


def test_desce_de_modo_quando_o_servidor_recusa_e_lembra():
    modos = []

    def handler(req):
        fmt = json.loads(req.content).get("response_format", {}).get("type", "texto")
        modos.append(fmt)
        if fmt in ("json_schema", "json_object"):
            return httpx.Response(400, json={"error": "response_format não suportado"})
        assert "schema" in json.loads(req.content)["messages"][0]["content"]  # schema vai no prompt
        return resposta('```json\n{"ok": true}\n```')

    p = provider(handler)
    assert p.complete("s", "u", SCHEMA) == '{"ok": true}'  # cerca ```json removida
    assert modos == ["json_schema", "json_object", "texto"]
    p.complete("s", "u", SCHEMA)
    assert modos[-1] == "texto" and len(modos) == 4  # já sabe o modo; não tenta os outros de novo


def test_user_agent_identifica_a_kora():
    vistos = []
    provider(lambda req: vistos.append(req) or resposta('{"ok": true}')).complete("s", "u", SCHEMA)
    assert vistos[0].headers["user-agent"].startswith("kora/")


def test_outros_servidores_nao_recebem_sessao():
    vistos = []
    provider(lambda req: vistos.append(req) or resposta('{"ok": true}')).complete("s", "u", SCHEMA)
    assert "x-opencode-session" not in vistos[0].headers


def test_opencode_recebe_uma_sessao_por_nota():
    """O OpenCode Go recusa pedidos sem `x-opencode-session` (400 MissingSessionID)."""
    sessoes = []

    def handler(req):
        sessoes.append(req.headers.get("x-opencode-session"))
        if json.loads(req.content).get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, json={})
        return resposta('{"ok": true}')

    p = OpenAICompatProvider("m", "https://opencode.ai/inference/go/v1", 5,
                             client=httpx.Client(transport=httpx.MockTransport(handler)))
    p.complete("s", "nota 1", SCHEMA)
    p.complete("s", "nota 2", SCHEMA)
    assert all(sessoes) and len(sessoes) == 3
    assert sessoes[0] == sessoes[1]  # as tentativas de formato da mesma nota são uma conversa só
    assert sessoes[2] != sessoes[0]  # nota nova, sessão nova


def test_limite_de_saida_cabe_o_raciocinio():
    """Modelos que raciocinam gastam 3 a 4 mil tokens antes do JSON; 4096 cortava a resposta."""
    vistos = []
    provider(lambda req: vistos.append(req) or resposta('{"ok": true}')).complete("s", "u", SCHEMA)
    assert json.loads(vistos[0].content)["max_tokens"] >= 16000


def test_raciocinio_so_vai_quando_configurado():
    vistos = []
    provider(lambda req: vistos.append(req) or resposta('{"ok": true}')).complete("s", "u", SCHEMA)
    provider(lambda req: vistos.append(req) or resposta('{"ok": true}'), raciocinio="none").complete("s", "u", SCHEMA)
    assert "reasoning_effort" not in json.loads(vistos[0].content)
    assert json.loads(vistos[1].content)["reasoning_effort"] == "none"


def test_erro_que_nao_e_de_formato_propaga():
    p = provider(lambda req: httpx.Response(401, json={}))
    with pytest.raises(httpx.HTTPStatusError):
        p.complete("s", "u", SCHEMA)


@pytest.mark.parametrize("r", [resposta(""), resposta('{"ok"', finish="length"),
                               httpx.Response(200, json={"choices": []})])
def test_resposta_ruim_vira_provider_error(r):
    with pytest.raises(ProviderError):
        provider(lambda req: r).complete("s", "u", SCHEMA)


def test_imagens_so_com_visao_ligada():
    corpos = []
    handler = lambda req: corpos.append(json.loads(req.content)) or resposta('{"ok": true}')  # noqa: E731
    provider(handler).complete("s", "u", SCHEMA, imagens=[b"\xff\xd8jpg"])
    assert corpos[-1]["messages"][1]["content"] == "u"
    p = provider(handler, visao=True)
    assert p.suporta_visao
    p.complete("s", "u", SCHEMA, imagens=[b"\xff\xd8jpg"])
    partes = corpos[-1]["messages"][1]["content"]
    assert partes[0] == {"type": "text", "text": "u"}
    assert partes[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def settings(tmp_path, **kw):
    return Settings(telegram_bot_token="t", telegram_allowed_chat_id=1, vault_path=tmp_path, _env_file=None, **kw)


def test_fabrica(tmp_path):
    p = build_provider(settings(tmp_path, llm_provider="openai", openai_model="gpt-x",
                                openai_base_url="http://localhost:1234/v1", openai_visao=True,
                                openai_raciocinio="none"))
    assert isinstance(p, OpenAICompatProvider) and p.label == "openai/gpt-x" and p.suporta_visao
    assert p.raciocinio == "none"
    with pytest.raises(ValueError, match="OPENAI_MODEL"):
        build_provider(settings(tmp_path, llm_provider="openai"))


def test_painel_valida_campos_novos():
    assert ajustes.validar({"LLM_PROVIDER": "openai", "OPENAI_BASE_URL": "https://openrouter.ai/api/v1",
                            "OPENAI_MODEL": "x", "OPENAI_VISAO": "TRUE", "OPENAI_API_KEY": ""}) == {
        "LLM_PROVIDER": "openai", "OPENAI_BASE_URL": "https://openrouter.ai/api/v1", "OPENAI_MODEL": "x",
        "OPENAI_VISAO": "true"}
    assert ajustes.validar({"OPENAI_RACIOCINIO": "None"}) == {"OPENAI_RACIOCINIO": "none"}
    assert ajustes.validar({"OPENAI_RACIOCINIO": ""}) == {"OPENAI_RACIOCINIO": ""}
    for ruim in ({"OPENAI_BASE_URL": "openrouter.ai"}, {"OPENAI_VISAO": "talvez"}, {"OPENAI_RACIOCINIO": "pouco"}):
        with pytest.raises(ajustes.ErroDeAjuste):
            ajustes.validar(ruim)
