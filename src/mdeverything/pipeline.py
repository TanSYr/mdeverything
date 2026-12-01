"""Shared local-first conversion pipeline for CLI and web workers."""

import ipaddress
import re
import shutil
import socket
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from .models import Document, Segment
from .runtime import metal_cli, speech_available
from .subtitles import parse_subtitles

MEDIA_EXTENSIONS = {
    ".mp4",
    ".mkv",
    ".mov",
    ".webm",
    ".avi",
    ".m4v",
    ".mp3",
    ".wav",
    ".m4a",
    ".flac",
    ".ogg",
    ".opus",
    ".aac",
    ".aiff",
    ".wma",
}
SUBTITLE_EXTENSIONS = {".vtt", ".srt"}
MODELS = {"tiny", "base", "small", "medium", "large-v3"}


def validate_url(value: str) -> str:
    value = value.strip()
    url = urlsplit(value)
    host = (url.hostname or "").lower().rstrip(".")
    if url.scheme not in ("https", "http") or not host or url.username or url.password:
        raise ValueError("Use an HTTP(S) video URL without embedded credentials.")
    if any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError("URLs cannot contain whitespace or control characters.")
    if (
        host == "localhost"
        or host.endswith((".localhost", ".local", ".internal"))
        or "." not in host
        and ":" not in host
    ):
        raise ValueError("Local network URLs are not supported.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            address = ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            address = None
    if address is not None and not address.is_global:
        raise ValueError("Private network URLs are not supported.")
    if url.port and url.port not in (80, 443):
        raise ValueError("Only standard HTTP(S) ports are supported.")
    if len(value) > 4096:
        raise ValueError("URL is too long.")
    return value


def choose_caption(info: dict, language: str):
    for kind in ("subtitles", "automatic_captions"):
        tracks = info.get(kind) or {}
        languages = [k for k, entries in tracks.items() if entries and k != "live_chat"]
        if language != "auto":
            languages = [k for k in languages if k == language or k.startswith(language + "-")]
        else:
            original = info.get("language") or ""
            languages.sort(key=lambda k: (k != original, k not in ("en", "zh", "zh-Hans"), k))
        if languages:
            return languages[0], kind
    return None


def _transcribe(path: Path, language: str, model: str, progress):
    if executable := metal_cli():
        from .metal import transcribe

        return transcribe(path, language, model, progress, executable)
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            'Local transcription is not installed. From the repository run: pip install -e ".[transcribe]".'
        ) from exc
    from .speech_models import ensure_model

    model_directory = ensure_model(model, progress)
    progress("Loading local speech model", 35)
    engine = WhisperModel(str(model_directory), device="cpu", compute_type="int8", local_files_only=True)
    raw, info = engine.transcribe(
        str(path), language=None if language == "auto" else language, vad_filter=True
    )
    result = []
    for segment in raw:
        if segment.text.strip():
            result.append(Segment(segment.start, segment.end, segment.text.strip()))
        progress("Transcribing on your device", min(88, 35 + int(segment.end / max(info.duration, 1) * 53)))
    if not result:
        raise ValueError("No speech detected. Check that the recording contains audible speech.")
    return result, info.language


class _QuietLogger:
    def debug(self, message):
        pass

    def warning(self, message):
        pass

    def error(self, message):
        pass


def _remote_ytdlp(
    url: str, language: str, model: str, directory: Path, progress, cookies: str | None, saved_video=None
):
    from yt_dlp import YoutubeDL

    progress("Reading source and looking for captions", 5)
    options = {
        "quiet": True,
        "no_warnings": True,
        "logger": _QuietLogger(),
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 2,
        "outtmpl": str(directory / "source.%(ext)s"),
        "restrictfilenames": True,
        "max_filesize": 2 * 1024**3,
    }
    runtimes = {name: {} for name in ("deno", "node") if shutil.which(name)}
    if runtimes:
        options["js_runtimes"] = runtimes
    if cookies:
        options["cookiefile"] = cookies
    with YoutubeDL(options) as downloader:
        downloader.params["ignore_no_formats_error"] = True
        info = downloader.extract_info(url, download=False)
    if not info or info.get("_type") in ("playlist", "multi_video") or info.get("entries") is not None:
        raise ValueError("Paste individual video URLs. Playlist expansion is not supported yet.")
    if info.get("is_live"):
        raise ValueError("Live streams are not supported. Try a finished recording.")
    choice = choose_caption(info, language)
    warnings = []
    if choice:
        lang, kind = choice
        progress("Using existing captions — no speech model needed", 20)
        try:
            caption_options = {
                **options,
                "skip_download": True,
                "ignore_no_formats_error": True,
                "writesubtitles": kind == "subtitles",
                "writeautomaticsub": kind == "automatic_captions",
                "subtitleslangs": [re.escape(lang)],
                "subtitlesformat": "vtt/srt",
            }
            with YoutubeDL(caption_options) as downloader:
                saved = downloader.extract_info(url, download=True)
            requested = (saved.get("requested_subtitles") or {}).get(lang, {})
            caption_path = requested.get("filepath")
            if not caption_path:
                candidates = list(directory.glob("*.vtt")) + list(directory.glob("*.srt"))
                caption_path = candidates[0] if candidates else None
            if not caption_path or Path(caption_path).stat().st_size > 20 * 1024**2:
                raise ValueError("Captions unavailable or larger than 20 MiB")
            segments = parse_subtitles(Path(caption_path).read_text(encoding="utf-8-sig"))
            return _document(
                info, url, lang, "auto-captions" if kind == "automatic_captions" else "captions", segments
            )
        except Exception:
            warnings.append("Captions could not be read; this document uses local speech recognition.")
    if saved_video is not None:
        return _from_saved_video(saved_video, info, url, language, model, progress, warnings)
    if not speech_available():
        raise RuntimeError(
            'No usable captions found. Install local transcription: pip install -e ".[transcribe]" from the repository.'
        )
    progress("Downloading audio for local transcription", 22)

    def hook(event):
        if event.get("status") == "downloading":
            total = event.get("total_bytes") or event.get("total_bytes_estimate") or 0
            if total:
                progress("Downloading audio", 22 + min(7, int(event.get("downloaded_bytes", 0) / total * 7)))

    with YoutubeDL({**options, "format": "bestaudio/best", "progress_hooks": [hook]}) as downloader:
        saved = downloader.extract_info(url, download=True)
        path = Path(downloader.prepare_filename(saved))
    if not path.is_file():
        raise RuntimeError("The downloader did not produce an audio file.")
    segments, detected = _transcribe(path, language, model, progress)
    doc = _document(info, url, detected, "whisper", segments)
    doc.warnings.extend(warnings)
    return doc


def _remote(
    url: str, language: str, model: str, directory: Path, progress, cookies: str | None, saved_video=None
):
    from yt_dlp.utils import DownloadError as YtdlpError

    from . import bilibili, douyin, wechat

    if wechat.supports(url):
        return wechat.resolve(url, progress)

    if not bilibili.supports(url):
        try:
            return _remote_ytdlp(url, language, model, directory, progress, cookies, saved_video)
        except YtdlpError as exc:
            if not douyin.should_retry(url, exc):
                raise
        path = saved_video or directory / "player.mp4"
        title = "抖音视频" if saved_video else douyin.download(url, path, progress)
        return _from_saved_video(path, {"title": title}, url, language, model, progress, [])
    try:
        result = bilibili.resolve(url, language, directory, progress, cookies, saved_video)
    except bilibili.DownloadError as independent_error:
        progress("Bilibili resolver failed; trying yt-dlp fallback", 5)
        try:
            return _remote_ytdlp(url, language, model, directory, progress, cookies, saved_video)
        except YtdlpError as exc:
            raise RuntimeError(
                f"Bilibili independent download: {independent_error} "
                "yt-dlp fallback also failed. The platform may require login or reject this network. "
                "Retry later, use an authorized cookies file with the CLI, or upload a local recording."
            ) from exc
    if result.segments:
        return _document(result.info, url, result.language, result.method, result.segments)
    if saved_video is not None:
        return _from_saved_video(saved_video, result.info, url, language, model, progress, [])
    segments, detected = _transcribe(result.path, language, model, progress)
    return _document(result.info, url, detected, "whisper", segments)


def _from_saved_video(path, info, url, language, model, progress, warnings):
    from .embedded import read_captions

    captions = read_captions(path, language)
    if captions:
        segments, detected = captions
        method = "captions"
    else:
        segments, detected = _transcribe(path, language, model, progress)
        method = "whisper"
    doc = _document(info, url, detected, method, segments)
    doc.warnings.extend(warnings)
    return doc


def _document(info, url, language, method, segments):
    chapters = [
        {"start": float(c.get("start_time", 0)), "title": str(c.get("title") or "Chapter")}
        for c in (info.get("chapters") or [])
    ]
    return Document(str(info.get("title") or "Untitled video"), url, language, method, segments, chapters)


def convert(
    source: str,
    *,
    language="auto",
    model="base",
    notes=False,
    progress=None,
    cookies=None,
    title=None,
    saved_video=None,
) -> Document:
    if model not in MODELS:
        raise ValueError("Unsupported speech model.")
    if not re.fullmatch(r"auto|[a-z]{2,3}(?:-[A-Za-z]{2,8})?", language):
        raise ValueError("Use auto or a language code such as en, zh, ja.")
    progress = progress or (lambda stage, percent: None)
    if source.startswith(("http://", "https://")):
        url = validate_url(source)
        with tempfile.TemporaryDirectory(prefix="mde-") as temp:
            doc = _remote(url, language, model, Path(temp), progress, cookies, saved_video)
    else:
        path = Path(source).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Input file does not exist: {path.name}")
        if path.suffix.lower() in SUBTITLE_EXTENSIONS:
            progress("Reading subtitle file", 25)
            if path.stat().st_size > 20 * 1024**2:
                raise ValueError("Subtitle files must be smaller than 20 MiB.")
            segments = parse_subtitles(path.read_text(encoding="utf-8-sig"))
            doc = Document(
                title or path.stem,
                path.name,
                "und" if language == "auto" else language,
                "subtitles",
                segments,
            )
        elif path.suffix.lower() in MEDIA_EXTENSIONS:
            from .embedded import read_captions

            captions = read_captions(path, language)
            if captions:
                progress("Using existing captions — no speech model needed", 25)
                segments, detected = captions
                method = "captions"
            else:
                segments, detected = _transcribe(path, language, model, progress)
                method = "whisper"
            doc = Document(title or path.stem, path.name, detected, method, segments)
        else:
            raise ValueError("Unsupported file. Choose video, audio, .srt or .vtt.")
    if title:
        doc.title = title
    if notes:
        from .notes import generate_notes

        progress("Writing notes with your local model", 90)
        try:
            doc.notes = generate_notes(doc)
        except Exception as exc:
            doc.warnings.append(
                f"AI notes unavailable ({type(exc).__name__}). Full source preserved. Check Ollama and MDE_OLLAMA_MODEL."
            )
    progress("Exporting your document", 98)
    return doc
