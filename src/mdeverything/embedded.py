"""Read selectable text subtitles from local media before loading any speech engine."""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from .subtitles import parse_subtitles

VIDEO_FORMATS = "mov,matroska,webm,avi,asf"
TEXT_CODECS = {"subrip", "webvtt", "ass", "ssa", "mov_text", "text"}
LANGUAGES = {
    "eng": "en",
    "zho": "zh",
    "chi": "zh",
    "jpn": "ja",
    "kor": "ko",
    "spa": "es",
    "fra": "fr",
    "fre": "fr",
    "deu": "de",
    "ger": "de",
}


def read_captions(path, language):
    if path.suffix.lower() not in {".mp4", ".mkv", ".mov", ".m4v", ".webm", ".avi", ".m4a"}:
        return None
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        return None
    source = [
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        VIDEO_FORMATS,
        "-i",
        str(path.resolve()),
    ]
    probe = subprocess.run(
        [
            "ffprobe",
            *source,
            "-select_streams",
            "s",
            "-show_entries",
            "stream=index,codec_name:stream_tags=language:stream_disposition=default,forced",
            "-of",
            "json",
        ],
        capture_output=True,
    )
    if probe.returncode:
        return None
    streams = json.loads(probe.stdout).get("streams", [])
    streams.sort(key=lambda s: -s.get("disposition", {}).get("default", 0))
    with tempfile.TemporaryDirectory(prefix="mde-captions-") as folder:
        output = Path(folder) / "track.srt"
        for stream in streams:
            tag = stream.get("tags", {}).get("language", "und").lower()
            lang = LANGUAGES.get(tag, tag)
            if stream["codec_name"] not in TEXT_CODECS or stream.get("disposition", {}).get("forced"):
                continue
            if language != "auto" and lang.split("-")[0] != language.split("-")[0]:
                continue
            size_limit = 20 * 1024**2
            run = subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-y",
                    *source,
                    "-map",
                    f"0:{stream['index']}",
                    "-c:s",
                    "srt",
                    "-fs",
                    str(size_limit),
                    str(output),
                ],
                capture_output=True,
            )
            if run.returncode or not output.exists() or output.stat().st_size >= size_limit:
                continue
            try:
                return parse_subtitles(output.read_text(encoding="utf-8-sig")), lang
            except ValueError:
                continue
    return None
