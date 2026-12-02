"""Bot: instabilidade do Telegram sem traceback e vigia do .env (Docker) sem tarefa solta."""
import asyncio
import logging
from types import SimpleNamespace

import pytest
from telegram.error import NetworkError, TimedOut

from kora import bot, recarga


@pytest.mark.parametrize("erro", [NetworkError("Bad Gateway"), TimedOut()])
def test_rede_instavel_do_telegram_vira_uma_linha_de_aviso(caplog, erro):
    with caplog.at_level(logging.WARNING, logger="kora.bot"):
        asyncio.run(bot.on_error(None, SimpleNamespace(error=erro)))
    registro = [r for r in caplog.records if r.name == "kora.bot"]
    assert len(registro) == 1 and registro[0].levelno == logging.WARNING and registro[0].exc_info is None


def test_erro_de_verdade_continua_com_traceback(caplog):
    with caplog.at_level(logging.ERROR, logger="kora.bot"):
        asyncio.run(bot.on_error(None, SimpleNamespace(error=ValueError("quebrou"))))
    assert any(r.levelno == logging.ERROR and r.exc_info for r in caplog.records)


class AppFalso:
    def __init__(self):
        self.bot_data, self.parou = {}, False

    def stop_running(self):
        self.parou = True


def test_vigia_e_cancelada_quando_o_bot_para(monkeypatch):
    monkeypatch.setattr(recarga, "ATIVO", True)
    monkeypatch.setattr(recarga, "Vigia", lambda: SimpleNamespace(mudou=lambda: False))

    async def cenario():
        app = AppFalso()
        await bot.ao_iniciar(app)
        tarefa = app.bot_data["vigia_env"]
        await asyncio.sleep(0)
        await bot.ao_parar(app)
        return tarefa

    tarefa = asyncio.run(cenario())
    assert tarefa.cancelled()


def test_vigia_para_o_bot_quando_o_env_muda(monkeypatch):
    monkeypatch.setattr(recarga, "INTERVALO", 0)
    monkeypatch.setattr(recarga, "Vigia", lambda: SimpleNamespace(mudou=lambda: True))
    app = AppFalso()
    asyncio.run(bot.vigiar_env(app))
    assert app.parou
