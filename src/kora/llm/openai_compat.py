"""Qualquer API no padrão OpenAI (`/chat/completions`): OpenAI, OpenRouter, Groq, Together, LM Studio,
vLLM, llama.cpp server, LocalAI...

Os servidores variam no que aceitam em `response_format`. O provedor tenta do mais rígido para o mais solto
(`json_schema` → `json_object` → sem formato, com o schema descrito no prompt) e lembra o primeiro que
o servidor aceitou, para não errar de novo nas próximas notas.
"""
import base64
import json
import re

import httpx

from .base import Provider, ProviderError

MODOS = ("json_schema", "json_object", "texto")
CERCA = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class OpenAICompatProvider(Provider):
    name = "openai"

    def __init__(self, model: str, base_url: str, timeout: float, api_key: str = "", visao: bool = False,
                 client: httpx.Client | None = None):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.suporta_visao = visao  # nem todo modelo aceita imagem; quem sabe é o usuário
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.Client(timeout=timeout)
        self._modo: str | None = None  # descoberto na primeira chamada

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
            "temperature": 0.2,
            "max_tokens": 4096,
        }
        if modo == "json_schema":
            corpo["response_format"] = {"type": "json_schema",
                                        "json_schema": {"name": "nota", "schema": schema, "strict": False}}
        elif modo == "json_object":
            corpo["response_format"] = {"type": "json_object"}
        return corpo

    def complete(self, system: str, user: str, schema: dict, imagens: list[bytes] | None = None) -> str:
        modos = [self._modo] if self._modo else list(MODOS)
        for i, modo in enumerate(modos):
            r = self._client.post(f"{self.base_url}/chat/completions", headers=self._headers,
                                  json=self._corpo(system, user, schema, imagens, modo))
            # 400/422 costuma ser "não conheço esse response_format": tenta o próximo modo.
            if r.status_code in (400, 422) and i < len(modos) - 1:
                continue
            r.raise_for_status()
            self._modo = modo
            return self._texto(r.json())
        raise ProviderError("nenhum formato de resposta foi aceito")  # pragma: no cover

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
