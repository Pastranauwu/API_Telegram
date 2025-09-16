import os
import re
import uuid
import yt_dlp
import subprocess
from typing import Tuple
from yt_dlp.utils import DownloadError, ExtractorError

AUDIO_BR = "192k"
AUDIO_AR = "44100"

YDL_BASE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "*/*",
}

AUDIO_FORMAT_CHAIN = [
    # Prioriza m4a / mp4a
    "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio",
    # Fallback opus/webm
    "bestaudio[ext=webm]/bestaudio",
    # Ultimo recurso
    "bestaudio/best",
    "best"
]


def sanitize_filename(name: str) -> str:
    """Limpia el nombre de archivo de caracteres problemáticos"""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")


def _ydl_opts(base_out: str, fmt: str, noplaylist: bool = True):
    """Configuración base para yt-dlp con postprocesador MP3"""
    return {
        "quiet": True,
        "noprogress": True,
        "ignoreerrors": False,
        "no_warnings": False,
        "outtmpl": base_out + ".%(ext)s",
        "restrictfilenames": True,
        "format": fmt,
        "noplaylist": noplaylist,
        "concurrent_fragment_downloads": 4,
        "retries": 5,
        "fragment_retries": 10,
        "http_headers": YDL_BASE_HEADERS,
        "prefer_ffmpeg": True,
        # Eliminar client android para evitar PO Token warnings
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }


def download_audio_best(yt_url: str, out_dir: str) -> Tuple[str, str]:
    """
    Intenta una cadena de formatos. Si falla por 'Requested format is not available'
    reintenta con siguiente. Último intento permite playlist (solo primer elemento).
    Retorna (nombre_archivo_final, titulo)
    """
    video_id = None
    vid_match = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", yt_url)
    if vid_match:
        video_id = vid_match.group(1)

    base_uuid = str(uuid.uuid4())
    base_out = os.path.join(out_dir, base_uuid)

    last_err = None
    # Primer pase: sin playlist
    for idx, fmt in enumerate(AUDIO_FORMAT_CHAIN):
        try:
            with yt_dlp.YoutubeDL(_ydl_opts(base_out, fmt, noplaylist=True)) as ydl:
                info = ydl.extract_info(yt_url, download=True)
                title = info.get("title") or video_id or base_uuid
                # yt-dlp ya convirtió a mp3 por postprocessor
                candidate = base_out + ".mp3"
                if not os.path.isfile(candidate) or os.path.getsize(candidate) == 0:
                    raise RuntimeError("Archivo MP3 vacío tras conversión.")
                final_name = sanitize_filename(f"{title}_{base_uuid}.mp3")
                final_path = os.path.join(out_dir, final_name)
                os.replace(candidate, final_path)
                return final_name, title
        except (DownloadError, ExtractorError, RuntimeError) as e:
            last_err = e
            continue

    # Segundo pase: permitir playlist (si era un radio/list) -> toma primer entry
    try:
        with yt_dlp.YoutubeDL(_ydl_opts(base_out, "bestaudio/best", noplaylist=False)) as ydl:
            info = ydl.extract_info(yt_url, download=False)
            # Si es playlist/radio, intenta primer video
            if info.get("_type") == "playlist":
                entries = info.get("entries") or []
                for entry in entries:
                    if not entry:
                        continue
                    real_url = entry.get("url") or entry.get("webpage_url")
                    if not real_url:
                        continue
                    # descarga solo primer entrada válida
                    with yt_dlp.YoutubeDL(_ydl_opts(base_out, "bestaudio/best", noplaylist=True)) as y2:
                        info2 = y2.extract_info(real_url, download=True)
                        title = info2.get("title") or info2.get("id") or base_uuid
                        candidate = base_out + ".mp3"
                        if not os.path.isfile(candidate) or os.path.getsize(candidate) == 0:
                            raise RuntimeError("Archivo MP3 vacío tras conversión (playlist).")
                        final_name = sanitize_filename(f"{title}_{base_uuid}.mp3")
                        final_path = os.path.join(out_dir, final_name)
                        os.replace(candidate, final_path)
                        return final_name, title
                raise RuntimeError("No se pudo obtener ningún elemento de la playlist.")
            else:
                # No era playlist, descargar ahora
                info = ydl.extract_info(yt_url, download=True)
                title = info.get("title") or video_id or base_uuid
                candidate = base_out + ".mp3"
                if not os.path.isfile(candidate) or os.path.getsize(candidate) == 0:
                    raise RuntimeError("Archivo MP3 vacío tras conversión (segunda fase).")
                final_name = sanitize_filename(f"{title}_{base_uuid}.mp3")
                final_path = os.path.join(out_dir, final_name)
                os.replace(candidate, final_path)
                return final_name, title
    except (DownloadError, ExtractorError, RuntimeError) as e:
        last_err = e

    raise RuntimeError(f"No se pudo descargar el audio: {last_err}")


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
    import logging
    os.makedirs(media_dir, exist_ok=True)
    
    logging.info("Iniciando descarga de audio para URL: %s", yt_url)
    
    # La nueva función ya devuelve el archivo final convertido
    filename, title = download_audio_best(yt_url, media_dir)
    
    logging.info("Descarga completada exitosamente: %s (título: %s)", filename, title)
    return filename


def get_file_size_mb(file_path: str) -> float:
    size = os.path.getsize(file_path)
    return round(size / (1024 * 1024), 2)
