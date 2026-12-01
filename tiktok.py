# Telegram helper bot — TikTok downloader
import asyncio
import os
import tempfile
from pathlib import Path

import yt_dlp


async def download_tiktok(url: str) -> str | None:
    """
    Скачивает видео с TikTok.
    Возвращает путь к файлу или None при ошибке.
    """
    tmp_dir = tempfile.mkdtemp(prefix="tt_")
    outtmpl = str(Path(tmp_dir) / "%(id)s.%(ext)s")

    ydl_opts = {
        "outtmpl": outtmpl,
        "format": "mp4/best",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        },
    }

    loop = asyncio.get_event_loop()

    def _download():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                return None
            filename = ydl.prepare_filename(info)
            if not os.path.exists(filename):
                files = list(Path(tmp_dir).glob("*"))
                if files:
                    return str(files[0])
                return None
            return filename

    try:
        path = await loop.run_in_executor(None, _download)
        return path
    except Exception:
        return None


def cleanup_file(path: str | None):
    if path and os.path.exists(path):
        try:
            os.remove(path)
            parent = Path(path).parent
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
        except Exception:
            pass