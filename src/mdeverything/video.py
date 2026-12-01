"""Keep a playable video in a job only when the user requests it."""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from yt_dlp.utils import DownloadError

from . import bilibili, douyin
from .embedded import TEXT_CODECS
from .pipeline import _QuietLogger, validate_url


def _mux(inputs, output):
    # Repackage the streams without re-encoding. The uppercase V excludes cover art.
    input_args = []
    for source in inputs:
        input_args += [
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "mov,matroska,webm,avi,flv,mpegts,mpeg,ogg,asf",
            "-i",
            str(source),
        ]
    # Preserve selectable text captions so a saved file can still skip ASR.
    tracks = []
    if len(inputs) == 1:
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                *input_args,
                "-select_streams",
                "s",
                "-show_entries",
                "stream=index,codec_name",
                "-of",
                "json",
            ],
            capture_output=True,
        )
        if probe.returncode:
            raise ValueError("Could not inspect downloaded video.")
        tracks = [
            s for s in json.loads(probe.stdout).get("streams", []) if s.get("codec_name") in TEXT_CODECS
        ]
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        *input_args,
        "-map",
        "0:V:0",
        "-map",
        "1:a:0" if len(inputs) == 2 else "0:a:0?",
    ]
    for track in tracks:
        args += ["-map", f"0:{track['index']}"]
    args += [
        "-c",
        "copy",
        "-c:s",
        "mov_text",
        "-movflags",
        "+faststart",
        str(output),
    ]
    result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode or not output.is_file() or not 0 < output.stat().st_size <= bilibili.MAX_MEDIA:
        raise ValueError("Could not create a playable MP4 within the 2 GiB limit.")


def _bilibili_video(url, directory, output, progress):
    transport = bilibili.Transport(None)
    params, title, _ = bilibili.video_part(url, transport)
    play = transport.api("/x/player/playurl", {**params, "fnval": 16, "qn": 80, "fourk": 0})
    dash = play.get("dash") or {}
    inputs = []
    for kind in ("video", "audio"):
        tracks = dash.get(kind) or []
        if not tracks:
            raise bilibili.DownloadError(f"No accessible Bilibili {kind} stream.")
        # Prefer a widely playable AVC video and the highest bitrate at that resolution.
        tracks = sorted(
            tracks,
            key=lambda t: (
                str(t.get("codecs", "")).startswith("avc"),
                t.get("height", 0),
                t.get("bandwidth", 0),
            ),
            reverse=True,
        )
        urls = []
        for track in tracks[:2]:
            urls.append(track.get("baseUrl") or track.get("base_url"))
            urls.extend(track.get("backupUrl") or track.get("backup_url") or [])
        target = directory / (kind + ".m4s")
        bilibili.download_stream(transport, [u for u in urls if u], target, progress, kind=kind)
        inputs.append(target)
    _mux(inputs, output)
    return title


def _generic_video(url, directory, output, progress):
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    def check_size(event):
        if event.get("downloaded_bytes", 0) > bilibili.MAX_MEDIA:
            raise DownloadError("Video exceeds 2 GiB.")

    options = {
        "format": "bv*+ba/b/bv",
        "format_sort": ["vcodec:h264", "acodec:aac"],
        "outtmpl": str(directory / "media.%(ext)s"),
        "noplaylist": True,
        "playlistend": 1,
        "quiet": True,
        "logger": _QuietLogger(),
        "socket_timeout": 30,
        "retries": 2,
        "max_filesize": bilibili.MAX_MEDIA,
        "js_runtimes": {name: {} for name in ("deno", "node") if shutil.which(name)},
        "progress_hooks": [check_size],
    }
    with YoutubeDL(options) as downloader:
        info = downloader.extract_info(url, download=False)
        if (
            not info
            or info.get("_type") in ("playlist", "multi_video")
            or info.get("entries") is not None
            or info.get("is_live")
        ):
            raise ValueError("Choose one finished video.")
        progress("Downloading video", 8)
        saved = downloader.process_ie_result(info, download=True)
        source = Path(downloader.prepare_filename(saved))
        if source.parent != directory or not source.is_file():
            raise ValueError("Video download did not finish.")
        _mux([source], output)
        return saved.get("title") or "video"


def save_video(url, folder, progress):
    """Publish only the finished MP4. Job cancellation cleans its temporary files."""
    url = validate_url(url)
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is required to save video.")
    scratch = folder / "tmp"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        directory = Path(temp)
        output = directory / "final.mp4"
        if bilibili.supports(url):
            try:
                title = _bilibili_video(url, directory, output, progress)
            except (bilibili.DownloadError, ValueError):
                output.unlink(missing_ok=True)
                progress("Trying alternate video downloader", 8)
                title = _generic_video(url, directory, output, progress)
        else:
            try:
                title = _generic_video(url, directory, output, progress)
            except DownloadError as exc:
                if not douyin.should_retry(url, exc):
                    raise
                title = douyin.download(url, output, progress)
        output.replace(folder / "video.mp4")
        return title
