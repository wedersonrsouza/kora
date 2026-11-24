import pytest


@pytest.fixture(autouse=True)
def _fora_do_projeto(tmp_path, monkeypatch):
    """Roda cada teste numa pasta temporária: caminhos relativos padrão (`data/queue.sqlite`, `.env`) não
    alcançam a fila e as configurações reais de quem roda os testes na própria máquina da Kora."""
    monkeypatch.chdir(tmp_path)
