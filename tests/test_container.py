"""Rodar no Docker: .env em outro caminho, recarga sem systemd e a web escutando fora do 127.0.0.1."""
import os

import pytest

from kora import recarga, worker
from kora.config import Settings
from kora.db import Queue
from kora.web import ajustes


def test_vigia_percebe_quando_o_env_muda(tmp_path):
    env = tmp_path / ".env"
    env.write_text("A=1\n", encoding="utf-8")
    vigia = recarga.Vigia(env)
    assert not vigia.mudou()
    env.write_text("A=2\n", encoding="utf-8")
    os.utime(env, ns=(1, 1))
    assert vigia.mudou()


def test_vigia_aguenta_env_que_some_e_volta(tmp_path):
    env = tmp_path / ".env"
    vigia = recarga.Vigia(env)
    assert not vigia.mudou()
    env.write_text("A=1\n", encoding="utf-8")
    assert vigia.mudou()


def test_caminho_do_env_vem_de_kora_env_file(monkeypatch, tmp_path):
    monkeypatch.setenv("KORA_ENV_FILE", str(tmp_path / "config" / ".env"))
    assert recarga.env_path() == tmp_path / "config" / ".env"
    monkeypatch.delenv("KORA_ENV_FILE")
    assert recarga.env_path().name == ".env"


def test_worker_continuo_sai_quando_o_env_muda(tmp_path, monkeypatch):
    s = Settings(telegram_bot_token="t", telegram_allowed_chat_id=1, vault_path=tmp_path / "v",
                 db_path=tmp_path / "q.sqlite", _env_file=None)
    q = Queue(s.db_path)
    rodadas = []

    class Vigia:
        def mudou(self):
            return len(rodadas) >= 3

    monkeypatch.setattr(worker, "run_once", lambda *a: rodadas.append(1) or False)
    monkeypatch.setattr(worker.time, "sleep", lambda _: None)
    worker.loop_continuo(q, s, None, vigia=Vigia())  # volta em vez de ficar em loop
    assert len(rodadas) == 3
    q.close()


@pytest.fixture
def no_container(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(recarga, "ATIVO", True)
    monkeypatch.setattr(ajustes, "ENV", tmp_path / ".env")
    chamadas = []
    monkeypatch.setattr(ajustes, "_sistema", lambda *a: chamadas.append(a) or (False, "systemctl indisponível"))
    return chamadas


def test_ajustes_no_container_nao_chama_systemctl(no_container):
    passos = ajustes.aplicar({"LOG_LEVEL": "INFO"}, None, {"primeiro_min": 30, "intervalo_h": 4})
    assert no_container == []
    assert all(p.ok for p in passos)
    assert any("recarregam sozinhos" in p.nome for p in passos)


def test_web_aceita_host_de_escuta(monkeypatch):
    from kora.web import app
    chamado = {}
    monkeypatch.setattr(app.uvicorn, "run", lambda *a, **k: chamado.update(k))
    monkeypatch.setattr("sys.argv", ["kora-web", "--host", "0.0.0.0"])
    monkeypatch.setattr(app, "configurar", lambda *a: None)
    monkeypatch.setattr(app, "get_settings", lambda: type("S", (), {"log_level": "INFO"})())
    app.main()
    assert chamado["host"] == "0.0.0.0" and chamado["port"] == app.PORTA_PADRAO
