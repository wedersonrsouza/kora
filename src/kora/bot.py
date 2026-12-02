import asyncio
import logging

from telegram import Update
from telegram.error import NetworkError, TimedOut
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from . import recarga
from .agenda import iniciar_lote
from .busca import buscar, formatar
from .config import get_settings
from .logs import configurar
from .status import texto_status
from .correcao import corrigir_categoria, pedido_de_categoria
from .db import CONCLUIDO, FALHOU, NA_FILA, Queue
from .prints import PLATAFORMA as PLATAFORMA_PRINT, url_do_print
from .urls import canonicalize, extract_urls, needs_resolution, platform_of, quer_imagens, resolve_redirects

log = logging.getLogger("kora.bot")


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    pedido = pedido_de_categoria(msg.text)
    if pedido and msg.reply_to_message:
        resposta = corrigir_categoria(
            context.application.bot_data["queue"], context.application.bot_data["settings"],
            msg.chat_id, msg.reply_to_message.message_id, pedido)
        await msg.reply_text(resposta)
        return
    urls = extract_urls(msg.text or "")
    if not urls:
        await msg.reply_text("Mande um link para eu salvar.")
        return
    queue: Queue = context.application.bot_data["queue"]
    imagens = quer_imagens(msg.text or "")
    replies = []
    for url in urls:
        if needs_resolution(url):
            url = await asyncio.to_thread(resolve_redirects, url)
        canonica = canonicalize(url)
        item, created = queue.enqueue(
            url, canonica, platform_of(url), chat_id=msg.chat_id, message_id=msg.message_id,
            guardar_imagens=imagens,
        )
        if not created and imagens and not item.guardar_imagens:
            item = queue.pedir_imagens(item.id)
            replies.append(f"refazendo com as imagens: {canonica}")
            continue
        if created:
            replies.append(f"na fila{' (com imagens)' if imagens else ''}: {canonica}")
        elif item.status == CONCLUIDO:
            replies.append(f"já salvo: {item.titulo}")
        elif item.status == FALHOU:
            queue.retry(item.id)
            replies.append(f"tentando de novo: {canonica}")
        else:
            replies.append(f"já está na fila: {canonica}")
    await msg.reply_text("\n".join(replies), disable_web_page_preview=True)


def _imagem(msg):
    """(file_id, file_unique_id) da imagem da mensagem: a maior versão da foto ou o arquivo de imagem."""
    if msg.photo:
        foto = msg.photo[-1]  # o Telegram manda várias resoluções; a última é a maior
        return foto.file_id, foto.file_unique_id
    doc = msg.document
    if doc and (doc.mime_type or "").startswith("image/"):
        return doc.file_id, doc.file_unique_id
    return None


async def on_imagem(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Print ou foto enviada direto: entra na fila como item próprio. Links na legenda entram também."""
    msg = update.effective_message
    achada = _imagem(msg)
    if not achada:
        return
    file_id, unico = achada
    queue: Queue = context.application.bot_data["queue"]
    legenda = msg.caption or ""
    url = url_do_print(unico)
    item, created = queue.enqueue(url, url, PLATAFORMA_PRINT, chat_id=msg.chat_id, message_id=msg.message_id,
                                  arquivo_id=file_id, legenda=legenda)
    if created:
        resposta = "print na fila"
    elif item.status == CONCLUIDO:
        resposta = f"print já salvo: {item.titulo}"
    elif item.status == FALHOU:
        queue.retry(item.id)
        resposta = "tentando o print de novo"
    else:
        resposta = "print já está na fila"
    if extract_urls(legenda):
        await _enfileirar_links(context, msg, legenda)
    await msg.reply_text(resposta)


async def _enfileirar_links(context, msg, texto: str) -> None:
    """Mesma entrada dos links de texto, para os links que vierem na legenda de uma imagem."""
    queue: Queue = context.application.bot_data["queue"]
    linhas = []
    for url in extract_urls(texto):
        if needs_resolution(url):
            url = await asyncio.to_thread(resolve_redirects, url)
        canonica = canonicalize(url)
        _, created = queue.enqueue(url, canonica, platform_of(url), chat_id=msg.chat_id, message_id=msg.message_id)
        linhas.append(f"{'na fila' if created else 'já conhecido'}: {canonica}")
    await msg.reply_text("\n".join(linhas), disable_web_page_preview=True)


async def on_buscar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    consulta = " ".join(context.args).strip()
    if not consulta:
        await msg.reply_text("Uso: /buscar <termos>. Ex.: /buscar motion claude")
        return
    # Lê as notas do vault; fora do loop para não travar o bot.
    resultados = await asyncio.to_thread(buscar, context.application.bot_data["settings"], consulta)
    await msg.reply_text(formatar(resultados, consulta), disable_web_page_preview=True)


async def on_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Varre o vault para contar pendentes; fora do loop para não travar o bot.
    texto = await asyncio.to_thread(texto_status, context.application.bot_data["settings"])
    await update.effective_message.reply_text(texto, disable_web_page_preview=True)


async def on_processar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    na_fila = context.application.bot_data["queue"].counts().get(NA_FILA, 0)
    if not na_fila:
        await update.effective_message.reply_text("A fila está vazia, nada a processar.")
        return
    resultado = await asyncio.to_thread(iniciar_lote)
    await update.effective_message.reply_text({
        "iniciado": f"Lote iniciado: {na_fila} na fila. Aviso cada link quando ficar pronto.",
        "andamento": "Já tem um lote rodando; os links novos entram nele ou no próximo.",
        "indisponivel": "Não consegui iniciar o lote: o serviço kora-worker não está instalado (deploy/install.sh).",
    }[resultado])


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Sem isto, uma falha num comando só aparece no log e o usuário vê o bot mudo."""
    if isinstance(context.error, (NetworkError, TimedOut)) and not isinstance(update, Update):
        # O Telegram oscila (502, timeout) e a biblioteca tenta de novo sozinha: não é defeito da Kora.
        log.warning("Telegram instável (%s); tentando de novo", context.error)
        return
    log.error("erro ao tratar a mensagem", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text("Deu erro aqui. Detalhes no log do bot.")


async def vigiar_env(app: Application) -> None:
    """Docker: sai quando o .env muda (a aba Ajustes salvou); o Docker sobe o bot de novo com ele."""
    vigia = recarga.Vigia()
    while not vigia.mudou():
        await asyncio.sleep(recarga.INTERVALO)
    log.info(".env mudou; saindo para recarregar as configurações")
    app.stop_running()


async def ao_iniciar(app: Application) -> None:
    # Tarefa própria (não app.create_task, que reclama antes de o bot rodar) e cancelada em ao_parar.
    if recarga.ATIVO:
        app.bot_data["vigia_env"] = asyncio.get_running_loop().create_task(vigiar_env(app))


async def ao_parar(app: Application) -> None:
    tarefa = app.bot_data.pop("vigia_env", None)
    if tarefa and not tarefa.done():
        tarefa.cancel()
        try:
            await tarefa
        except asyncio.CancelledError:
            pass


def main() -> None:
    settings = get_settings()
    configurar(settings.log_level)
    app = (Application.builder().token(settings.telegram_bot_token)
           .post_init(ao_iniciar).post_stop(ao_parar).build())
    app.bot_data["queue"] = Queue(settings.db_path)
    app.bot_data["settings"] = settings
    only_me = filters.Chat(chat_id=settings.telegram_allowed_chat_id)
    app.add_handler(CommandHandler("buscar", on_buscar, filters=only_me))
    app.add_handler(CommandHandler("status", on_status, filters=only_me))
    app.add_handler(CommandHandler("processar", on_processar, filters=only_me))
    app.add_handler(MessageHandler(only_me & filters.TEXT & ~filters.COMMAND, on_message))
    app.add_handler(MessageHandler(only_me & (filters.PHOTO | filters.Document.IMAGE), on_imagem))
    app.add_error_handler(on_error)
    log.info("bot iniciado (long polling)")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
