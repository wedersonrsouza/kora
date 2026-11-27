"""Recarga das configurações sem systemd (Docker).

Fora do container, salvar a aba Ajustes reinicia o bot pelo systemd. No container não há systemd, e a interface
web não tem (nem deve ter) acesso ao Docker. Com `KORA_RECARREGAR=1`, o bot e o worker vigiam o `.env` e saem
quando ele muda; o Docker os sobe de novo (`restart: unless-stopped`) já lendo o arquivo novo.
"""
import os
from pathlib import Path

ATIVO = os.environ.get("KORA_RECARREGAR") == "1"
INTERVALO = 5.0


def env_path() -> Path:
    """O `.env` da Kora. No container ele fica numa pasta montada (`KORA_ENV_FILE`), porque um arquivo montado
    sozinho não pode ser substituído, e é assim que a aba Ajustes grava."""
    return Path(os.environ.get("KORA_ENV_FILE", ".env"))


class Vigia:
    def __init__(self, path: Path | None = None):
        self.path = path or env_path()
        self.marca = self._ler()

    def _ler(self) -> int | None:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return None

    def mudou(self) -> bool:
        return self._ler() != self.marca
