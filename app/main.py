import os
import re
import logging
import asyncio
from typing import Optional

from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv
import httpx

from utils import download_and_convert_youtube, get_file_size_mb

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
DOWNLOAD_BASE_URL = os.getenv("DOWNLOAD_BASE_URL", "http://localhost:8000/downloads")
WEBHOOK_HOST = os.getenv("WEBHOOK_HOST", "http://localhost:8000")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET")  # opcional: secreto para la URL del webhook
MEDIA_DIR = os.path.join(os.path.dirname(__file__), "media")
MAX_TELEGRAM_MB = 50

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN no está configurado")

app = FastAPI(title="Convertidor MP3 Telegram")

# Servir descargas estaticas
app.mount("/downloads", StaticFiles(directory=MEDIA_DIR), name="downloads")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


# --- Utilidades Telegram (HTTP simple con httpx) ---
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

async def tg_send_message(chat_id: int, text: str) -> None:
    url = f"{TELEGRAM_API}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(url, json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"})
            if r.status_code != 200:
                logging.error("Telegram sendMessage %s: %s", r.status_code, r.text)
            else:
                logging.info("Telegram sendMessage OK to chat_id=%s", chat_id)
    except Exception as e:
        logging.exception("Error enviando sendMessage a Telegram: %s", e)

async def tg_send_document(chat_id: int, file_path: str, filename: Optional[str] = None) -> None:
    url = f"{TELEGRAM_API}/sendDocument"
    filename = filename or os.path.basename(file_path)
    try:
        async with httpx.AsyncClient(timeout=None) as client:
            with open(file_path, "rb") as f:
                files = {"document": (filename, f, "audio/mpeg")}
                data = {"chat_id": str(chat_id)}
                r = await client.post(url, data=data, files=files)
                if r.status_code != 200:
                    logging.error("Telegram sendDocument %s: %s", r.status_code, r.text)
                else:
                    logging.info("Telegram sendDocument OK to chat_id=%s filename=%s", chat_id, filename)
    except Exception as e:
        logging.exception("Error enviando sendDocument a Telegram: %s", e)


# --- Webhook ---

def validate_token(token: str) -> bool:
    # Si WEBHOOK_SECRET está definido, se usa para validar la URL del webhook.
    # En caso contrario, se mantiene compatibilidad validando con el token del bot.
    expected = WEBHOOK_SECRET or TELEGRAM_BOT_TOKEN
    return token == expected


@app.post("/webhook/{token}")
async def telegram_webhook(token: str, request: Request, background_tasks: BackgroundTasks):
    if not validate_token(token):
        logging.warning("Token inválido en webhook")
        raise HTTPException(status_code=403, detail="Token inválido")

    data = await request.json()
    try:
        logging.info("Webhook update recibido. keys=%s", list(data.keys()))
    except Exception:
        logging.info("Webhook update recibido (no se pudieron listar claves)")
    message = data.get("message") or data.get("edited_message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")

    if not chat_id:
        logging.info("Update sin chat_id; ignorando.")
        return JSONResponse({"ok": True})

    text = message.get("text", "")
    logging.info("Mensaje recibido chat_id=%s texto=%r", chat_id, text)

    await tg_send_message(chat_id, "🎵 Descargando...")

    # Acepta cualquier URL, luego filtra por YouTube
    url_regex = r"(https?://[^\s]+)"
    match = re.search(url_regex, text)
    if not match:
        logging.info("No se detectó URL en el texto: %r", text)
        await tg_send_message(chat_id, "❌ No encontré ningún enlace.")
        return JSONResponse({"ok": True})

    raw_url = match.group(0)
    logging.info("URL detectada: %s", raw_url)
    
    if not ("youtube.com" in raw_url or "youtu.be" in raw_url or "music.youtube.com" in raw_url):
        logging.info("URL no es de YouTube: %s", raw_url)
        await tg_send_message(chat_id, "❌ Solo acepto enlaces de YouTube.")
        return JSONResponse({"ok": True})

    yt_url = normalize_youtube_url(raw_url)
    logging.info("URL normalizada: %s", yt_url)

    background_tasks.add_task(process_youtube, yt_url, chat_id)
    logging.info("Tarea de procesamiento encolada para chat_id=%s", chat_id)
    return JSONResponse({"ok": True})


async def process_youtube(yt_url: str, chat_id: int):
    try:
        logging.info("Iniciando procesamiento de YouTube para chat_id=%s url=%s", chat_id, yt_url)
        # Ejecutar operación bloqueante en threadpool para no bloquear el event loop
        filename = await asyncio.get_event_loop().run_in_executor(
            None, download_and_convert_youtube, yt_url, MEDIA_DIR
        )
        file_path = os.path.join(MEDIA_DIR, filename)
        size_mb = get_file_size_mb(file_path)
        logging.info("Archivo convertido: %s (%.2f MB)", filename, size_mb)

        if size_mb < MAX_TELEGRAM_MB:
            logging.info("Enviando documento por Telegram (chat_id=%s)", chat_id)
            await tg_send_document(chat_id, file_path, filename)
            await tg_send_message(chat_id, "✅ ¡Listo!")
        else:
            download_url = f"{DOWNLOAD_BASE_URL}/{filename}"
            logging.info("Archivo supera límite (%s MB). Enviando enlace: %s", size_mb, download_url)
            await tg_send_message(
                chat_id,
                f"📁 Archivo grande ({size_mb:.1f}MB)\n{download_url}"
            )
    except Exception as e:
        logging.exception("Error en proceso de conversión para chat_id=%s url=%s: %s", chat_id, yt_url, str(e))
        await tg_send_message(chat_id, "❌ Error al procesar el video.")


# --- Descargas ---
@app.get("/downloads/{filename}")
async def serve_mp3(filename: str):
    file_path = os.path.join(MEDIA_DIR, filename)
    if not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    return FileResponse(file_path, media_type="audio/mpeg", filename=filename)


# --- Salud ---
@app.get("/")
async def root():
    return {"ok": True, "service": "convertidor-mp3", "downloads": "/downloads/{filename}"}


# --- Helpers ---
def normalize_youtube_url(url: str) -> str:
    """
    Devuelve forma canónica https://www.youtube.com/watch?v=VIDEOID
    Soporta shorts, youtu.be, music.youtube.com y elimina parámetros que
    causan problemas (playlist radio, index, t, start, list, etc.)
    """
    try:
        # Shorts
        m = re.search(r"youtube\.com/shorts/([A-Za-z0-9_-]{11})", url)
        if m:
            return f"https://www.youtube.com/watch?v={m.group(1)}"
        # Standard or youtu.be
        m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", url)
        if m:
            vid = m.group(1)
            return f"https://www.youtube.com/watch?v={vid}"
    except Exception:
        pass
    return url
