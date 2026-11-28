"""Login pelo Cloudflare Access: quem chega pelo Cloudflare Tunnel traz um token assinado (JWT) com o e-mail.

O Access põe o token no cabeçalho `Cf-Access-Jwt-Assertion` (e no cookie `CF_Authorization`). A Kora confere a
assinatura com as chaves públicas da equipe, a aplicação (AUD), o emissor e a validade. Um cabeçalho de e-mail
sozinho não serviria: qualquer um que alcance a porta poderia escrevê-lo.
"""
import time

import httpx
import jwt

CACHE_CHAVES = 3600.0


def dominio_da_equipe(equipe: str) -> str:
    equipe = equipe.strip().lower()
    return equipe if equipe.endswith(".cloudflareaccess.com") else f"{equipe}.cloudflareaccess.com"


class Access:
    def __init__(self, equipe: str, aud: str, client: httpx.Client | None = None):
        self.emissor = f"https://{dominio_da_equipe(equipe)}"
        self.aud = aud.strip()
        self.client = client or httpx.Client(timeout=10)
        self._chaves: dict[str, jwt.PyJWK] = {}
        self._lidas_em = 0.0

    def _buscar_chaves(self) -> None:
        r = self.client.get(f"{self.emissor}/cdn-cgi/access/certs")
        r.raise_for_status()
        self._chaves = {k["kid"]: jwt.PyJWK(k) for k in r.json().get("keys", []) if k.get("kid")}
        self._lidas_em = time.monotonic()

    def _chave(self, kid: str) -> jwt.PyJWK:
        if not self._chaves or time.monotonic() - self._lidas_em > CACHE_CHAVES:
            self._buscar_chaves()
        if kid not in self._chaves:  # o Cloudflare troca as chaves de tempos em tempos
            self._buscar_chaves()
        if kid not in self._chaves:
            raise ValueError("token assinado por chave desconhecida")
        return self._chaves[kid]

    @staticmethod
    def _nao_conferido(token: str, campo: str) -> str:
        valor = jwt.decode(token, options={"verify_signature": False}).get(campo, "")
        return ", ".join(valor) if isinstance(valor, list) else str(valor)

    def email(self, token: str) -> str:
        """E-mail de quem fez login, em minúsculas. ValueError se o token não vale."""
        try:
            kid = jwt.get_unverified_header(token).get("kid") or ""
            dados = jwt.decode(token, self._chave(kid).key, algorithms=["RS256"], audience=self.aud,
                               issuer=self.emissor, options={"require": ["exp", "aud", "iss"]})
        except jwt.InvalidAudienceError as e:
            # AUD e emissor não são segredo: mostrar o que veio poupa caçar o valor no painel do Cloudflare.
            raise ValueError(f"AUD diferente: o token veio da aplicação {self._nao_conferido(token, 'aud')}; "
                             "use esse valor em CF_ACCESS_AUD") from e
        except jwt.InvalidIssuerError as e:
            raise ValueError(f"equipe diferente: o token veio de {self._nao_conferido(token, 'iss')}; "
                             "use esse nome em CF_ACCESS_EQUIPE") from e
        except (jwt.PyJWTError, httpx.HTTPError, KeyError) as e:
            raise ValueError(f"token do Cloudflare Access inválido: {e}") from e
        email = str(dados.get("email") or "").strip().lower()
        if not email:
            raise ValueError("token do Cloudflare Access sem e-mail")
        return email
