"""Qualquer API no padrão OpenAI (`/chat/completions`): OpenAI, OpenRouter, Groq, Together, LM Studio,
vLLM, llama.cpp server, LocalAI...

Os servidores variam no que aceitam em `response_format`. O provedor tenta do mais rígido para o mais solto
(`json_schema` → `json_object` → sem formato, com o schema descrito no prompt) e lembra o primeiro que
o servidor aceitou, para não errar de novo nas próximas notas.

O OpenCode Go recusa pedidos sem `x-opencode-session` (um id estável por conversa); para ele, cada nota é
uma conversa.
"""
import base64
import json
import re
import uuid
from urllib.parse import urlsplit

import httpx

from .base import Provider, ProviderError

MAX_TOKENS = 16000  # modelos que raciocinam gastam 3 a 4 mil tokens antes do JSON
MODOS = ("json_schema", "json_object", "texto")
CERCA = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)
USER_AGENT = "kora/0.1"  # o OpenCode pede um nome próprio, não o do httpx


class OpenAICompatProvider(Provider):
    name = "openai"

    def __init__(self, model: str, base_url: str, timeout: float, api_key: str = "", visao: bool = False,
                 raciocinio: str = "", client: httpx.Client | None = None):
        self.model = model
        self.raciocinio = raciocinio  # `reasoning_effort`; vazio = o padrão do servidor
        self.base_url = base_url.rstrip("/")
        self.suporta_visao = visao  # nem todo modelo aceita imagem; quem sabe é o usuário
        self._headers = {"User-Agent": USER_AGENT}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"
        host = (urlsplit(self.base_url).hostname or "").lower()
        self._sessao = host == "opencode.ai" or host.endswith(".opencode.ai")
        self._client = client or httpx.Client(timeout=timeout)
        self._modo: str | None = None  # descoberto na primeira chamada
        # Os modelos novos da OpenAI (GPT-5, o-series) recusam `max_tokens` e temperatura fora do padrão.
        # Ajustado na primeira recusa e lembrado.
        self._campo_max = "max_tokens"
        self._com_temperatura = True

    def _corpo(self, system: str, user: str, schema: dict, imagens: list[bytes] | None, modo: str) -> dict:
        if modo != "json_schema":
            system += "\n\nResponda só com um objeto JSON que siga este schema:\n" + json.dumps(schema, ensure_ascii=False)
        conteudo: str | list = user
        if imagens and self.suporta_visao:
            conteudo = [{"type": "text", "text": user}] + [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(i).decode()}}
                for i in imagens]
        corpo = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": conteudo}],
            self._campo_max: MAX_TOKENS,
        }
        if self._com_temperatura:
            corpo["temperature"] = 0.2
        if self.raciocinio:
            corpo["reasoning_effort"] = self.raciocinio
        if modo == "json_schema":
            corpo["response_format"] = {"type": "json_schema",
                                        "json_schema": {"name": "nota", "schema": schema, "strict": False}}
        elif modo == "json_object":
            corpo["response_format"] = {"type": "json_object"}
        return corpo

    def complete(self, system: str, user: str, schema: dict, imagens: list[bytes] | None = None) -> str:
        modos = [self._modo] if self._modo else list(MODOS)
        headers = {**self._headers, "x-opencode-session": uuid.uuid4().hex} if self._sessao else self._headers
        i, ajustes = 0, 0
        while i < len(modos):
            modo = modos[i]
            r = self._client.post(f"{self.base_url}/chat/completions", headers=headers,
                                  json=self._corpo(system, user, schema, imagens, modo))
            if r.status_code in (400, 422):
                if ajustes < 2 and self._ajustar(_mensagem(r)):
                    ajustes += 1
                    continue  # mesmo modo, com o parâmetro corrigido
                if i < len(modos) - 1:
                    i += 1  # costuma ser "não conheço esse response_format": tenta o próximo modo
                    continue
            if r.is_error:
                raise ProviderError(f"{r.status_code} {r.reason_phrase}: {_mensagem(r)}"[:300])
            self._modo = modo
            return self._texto(r.json())
        raise ProviderError("nenhum formato de resposta foi aceito")  # pragma: no cover

    def _ajustar(self, mensagem: str) -> bool:
        """Corrige o pedido conforme a recusa do servidor. True se mudou algo."""
        texto = mensagem.lower()
        if "max_tokens" in texto and self._campo_max == "max_tokens":
            self._campo_max = "max_completion_tokens"
            return True
        if "temperature" in texto and self._com_temperatura:
            self._com_temperatura = False
            return True
        return False

    @staticmethod
    def _texto(data: dict) -> str:
        try:
            choice = data["choices"][0]
        except (KeyError, IndexError, TypeError):
            raise ProviderError("resposta sem choices") from None
        if choice.get("finish_reason") == "length":
            raise ProviderError("resposta truncada (max_tokens)")
        texto = ((choice.get("message") or {}).get("content") or "").strip()
        if m := CERCA.match(texto):  # modelos sem modo JSON adoram cercar com ```json
            texto = m.group(1).strip()
        if not texto:
            raise ProviderError("conteúdo vazio")
        return texto


def _mensagem(r: httpx.Response) -> str:
    """O motivo que o servidor deu (`error.message` no padrão OpenAI), ou o corpo cru."""
    try:
        erro = r.json().get("error")
        if isinstance(erro, dict) and erro.get("message"):
            return str(erro["message"])
        if isinstance(erro, str):
            return erro
    except (ValueError, AttributeError):
        pass
    return r.text.strip()[:200]
