"""Os testes nunca tocam os dados reais do projeto (fila, .env), mesmo com caminhos relativos padrão."""
from pathlib import Path

from kora.config import Settings

RAIZ = Path(__file__).resolve().parent.parent


def test_caminhos_padrao_ficam_fora_do_projeto():
    s = Settings(telegram_bot_token="t", telegram_allowed_chat_id=1, vault_path=Path("v"), _env_file=None)
    assert RAIZ not in s.db_path.resolve().parents
    assert RAIZ not in Path(".env").resolve().parents
