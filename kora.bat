@echo off
rem Kora no Windows: sobe o bot, o worker e a interface web, cada um na sua janela.
rem
rem   kora.bat           inicia os três e abre a interface no navegador
rem   kora.bat parar     encerra os três
rem   kora.bat status    mostra quais estão rodando
rem
rem Fechar uma janela também encerra o serviço dela. Um item que o worker estava processando volta para a
rem fila na próxima partida.
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "SERVICOS=kora-bot kora-worker kora-web"

if /i "%~1"=="parar" goto parar
if /i "%~1"=="status" goto status
if not "%~1"=="" (
    echo Uso: kora.bat [parar ^| status]
    exit /b 2
)

where uv >nul 2>&1 || (
    echo O uv não está instalado. Veja https://docs.astral.sh/uv/
    exit /b 1
)
if not exist ".env" (
    echo Falta o arquivo .env. Copie o .env.example para .env e preencha o token do bot.
    exit /b 1
)

rem Dois bots com o mesmo token disputam as mensagens: não sobe nada se algum já estiver rodando.
set "RODANDO="
for %%s in (%SERVICOS%) do (
    tasklist /fi "imagename eq %%s.exe" 2>nul | find /i "%%s.exe" >nul && (
        echo %%s já está rodando.
        set "RODANDO=1"
    )
)
if defined RODANDO (
    echo Use "kora.bat parar" antes, ou feche as janelas abertas.
    exit /b 1
)

echo Atualizando as dependências...
uv sync --quiet || (
    echo O uv sync falhou. Confira a mensagem acima.
    exit /b 1
)

start "kora-bot" cmd /k uv run --no-sync kora-bot
start "kora-worker" cmd /k uv run --no-sync kora-worker
start "kora-web" cmd /k uv run --no-sync kora-web

rem Dá tempo de a interface subir antes de abrir o navegador.
ping -n 5 127.0.0.1 >nul
start "" http://127.0.0.1:8765
echo Kora iniciada: bot, worker e interface em http://127.0.0.1:8765
exit /b 0

:parar
for %%s in (%SERVICOS%) do (
    taskkill /f /t /im %%s.exe >nul 2>&1 && echo %%s encerrado. || echo %%s não estava rodando.
)
exit /b 0

:status
for %%s in (%SERVICOS%) do (
    tasklist /fi "imagename eq %%s.exe" 2>nul | find /i "%%s.exe" >nul && echo %%s: rodando || echo %%s: parado
)
exit /b 0
