import httpx


def send_message(token: str, chat_id: int, text: str, reply_to: int | None = None) -> int | None:
    """Resposta síncrona via Bot API; o worker não depende do python-telegram-bot."""
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if reply_to:
        payload["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage", json=payload, timeout=15)
    r.raise_for_status()
    return r.json().get("result", {}).get("message_id")  # id da resposta, para a correção por resposta


MAX_ARQUIVO = 20 * 1024 * 1024  # limite de download da Bot API


def baixar_arquivo(token: str, file_id: str) -> tuple[bytes, str]:
    """Baixa um arquivo enviado ao bot. Devolve (bytes, extensão com ponto)."""
    r = httpx.get(f"https://api.telegram.org/bot{token}/getFile", params={"file_id": file_id}, timeout=15)
    r.raise_for_status()
    caminho = r.json().get("result", {}).get("file_path") or ""
    if not caminho:
        raise RuntimeError("o Telegram não devolveu o caminho do arquivo")
    r = httpx.get(f"https://api.telegram.org/file/bot{token}/{caminho}", timeout=60)
    r.raise_for_status()
    if len(r.content) > MAX_ARQUIVO:
        raise RuntimeError("imagem grande demais")
    ext = "." + caminho.rsplit(".", 1)[-1].lower() if "." in caminho.rsplit("/", 1)[-1] else ".jpg"
    return r.content, ext
