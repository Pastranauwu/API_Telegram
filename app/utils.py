import os
import uuid
import yt_dlp
import subprocess
from typing import Tuple, Optional

AUDIO_BR = "192k"
AUDIO_AR = "44100"


def safe_filename(name: str) -> str:
    # Limpia el nombre de archivo de caracteres problemáticos
    keep = "-_.() abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "".join(c for c in name if c in keep).strip().replace(" ", "_")


def download_audio_best(yt_url: str, out_path_no_ext: str) -> Tuple[str, str]:
    """
    Descarga el mejor audio usando yt-dlp.
    Devuelve: (ruta_descargada, titulo_video)
    """
    # Opcional: cookies desde archivo si se define YT_COOKIES_FILE
    cookies_file: Optional[str] = os.getenv("YT_COOKIES_FILE")

    # Configuración dinámica de clientes y PO Token
    # YT_PLAYER_CLIENTS: lista separada por comas (ej: "ios,web,android")
    # Por defecto usamos ios,web para evitar necesidad de PO Token
    player_clients = [c.strip() for c in os.getenv("YT_PLAYER_CLIENTS", "ios,web").split(",") if c.strip()]
    po_token = os.getenv("YT_PO_TOKEN")  # Token opcional para cliente android
    enable_missing_pot = os.getenv("YT_ENABLE_MISSING_POT", "false").lower() in {"1", "true", "yes"}

    extractor_args_youtube = {
        "player_client": player_clients
    }
    if po_token:
        # Formato esperado por yt-dlp: po_token=android+XXXX para cliente android
        extractor_args_youtube["po_token"] = [po_token]
    if enable_missing_pot:
        # Permite habilitar formatos marcados como missing_pot
        extractor_args_youtube["formats"] = ["missing_pot"]

    common_opts = {
        "outtmpl": out_path_no_ext + ".%(ext)s",
        "noplaylist": True,
        "quiet": True,
        "nocheckcertificate": True,
        "retries": 5,
        "fragment_retries": 5,
        "ignoreerrors": False,
        "noprogress": True,
        "concurrent_fragment_downloads": 4,
        "trim_file_name": 220,
        "geo_bypass": True,
        # Cabeceras típicas para evitar bloqueo por UA
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        },
        # Preferir ffmpeg para remux/mux
        "prefer_ffmpeg": True,
        "extractor_args": {"youtube": extractor_args_youtube},
    }

    if cookies_file and os.path.exists(cookies_file):
        common_opts["cookiefile"] = cookies_file

    # Intento 1: formatos de audio prioritarios (m4a, webm opus) de mayor tasa
    try_formats = [
        # Audio-only primero (m4a/mp4a), luego webm opus
        "ba[ext=m4a]/bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio",
        "ba[ext=webm]/bestaudio[ext=webm]/bestaudio",
        # Fallback: cualquier 'best' (puede ser video+audio). Luego extraemos solo audio.
        "bestvideo*+bestaudio/best",
        "best",
    ]

    last_err = None
    for fmt in try_formats:
        ydl_opts = dict(common_opts)
        ydl_opts["format"] = fmt
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(yt_url, download=True)
                title = info.get("title") or str(uuid.uuid4())
                # Determinar nombre final descargado; puede venir de _filename
                downloaded = info.get("_filename")
                if not downloaded:
                    ext = info.get("ext") or "m4a"
                    downloaded = out_path_no_ext + f".{ext}"
                if not os.path.exists(downloaded):
                    # Fallback: buscar por glob
                    base = os.path.dirname(out_path_no_ext)
                    stem = os.path.basename(out_path_no_ext)
                    for f in os.listdir(base):
                        if f.startswith(stem + "."):
                            downloaded = os.path.join(base, f)
                            break
                # Validar tamaño > 0
                try:
                    if os.path.getsize(downloaded) <= 0:
                        raise RuntimeError("Archivo descargado vacío")
                except FileNotFoundError:
                    raise RuntimeError("No se encontró archivo descargado")
                return downloaded, title
        except Exception as e:
            last_err = e
            continue

    # Intento final con formato genérico
    ydl_opts = dict(common_opts)
    ydl_opts["format"] = "bestaudio/best"
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(yt_url, download=True)
        title = info.get("title") or str(uuid.uuid4())
        downloaded = info.get("_filename") or out_path_no_ext + f".{info.get('ext','m4a')}"
        if not os.path.exists(downloaded) or os.path.getsize(downloaded) <= 0:
            # Repropagar el último error significativo si lo hubo
            if last_err:
                raise last_err
            raise RuntimeError("La descarga resultó vacía")
        return downloaded, title


def convert_to_mp3(src_path: str, dst_path: str) -> None:
    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-i", src_path,
        "-vn",
        "-acodec", "libmp3lame",
        "-ab", AUDIO_BR,
        "-ar", AUDIO_AR,
        dst_path,
    ]
    subprocess.run(cmd, check=True)


def download_and_convert_youtube(yt_url: str, media_dir: str) -> str:
    """
    Descarga el audio de YouTube y lo convierte a MP3 en media_dir.
    Retorna el nombre de archivo MP3 final.
    """
    os.makedirs(media_dir, exist_ok=True)
    temp_id = str(uuid.uuid4())
    out_no_ext = os.path.join(media_dir, temp_id)

    downloaded_path, title = download_audio_best(yt_url, out_no_ext)

    clean_title = safe_filename(title) or temp_id
    mp3_filename = f"{clean_title}_{temp_id}.mp3"
    mp3_path = os.path.join(media_dir, mp3_filename)

    convert_to_mp3(downloaded_path, mp3_path)

    # Limpieza
    if os.path.exists(downloaded_path):
        try:
            os.remove(downloaded_path)
        except Exception:
            pass

    return mp3_filename


def get_file_size_mb(file_path: str) -> float:
    size = os.path.getsize(file_path)
    return round(size / (1024 * 1024), 2)
