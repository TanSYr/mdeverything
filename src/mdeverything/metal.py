"""Run the packaged Apple Silicon whisper.cpp CLI in the conversion worker's process group."""

import json
import re
import subprocess
import tempfile
from pathlib import Path

from .models import Segment
from .speech_models import ensure_model

# Exclude playlist and other indirect demuxers when decoding a local upload.
MEDIA_FORMATS = "mov,matroska,webm,avi,mp3,wav,flac,ogg,aac,aiff,asf,mpegts,mpeg"


def transcribe(path, language, model, progress, executable):
    weights = ensure_model(model, progress)
    with tempfile.TemporaryDirectory(prefix="mde-metal-") as temporary:
        root = Path(temporary)
        audio = root / "audio.wav"
        progress("Decoding audio for local transcription", 35)
        decoded = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                MEDIA_FORMATS,
                "-i",
                str(path.resolve()),
                "-map",
                "0:a:0",
                "-vn",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(audio),
            ],
            capture_output=True,
        )
        if decoded.returncode:
            raise ValueError("Could not decode the audio track. Check that the file contains readable audio.")
        prefix = root / "result"
        args = [
            executable,
            "-m",
            str(weights / f"ggml-{model}.bin"),
            "-l",
            language.split("-")[0],
            "--vad",
            "--vad-model",
            str(weights / "ggml-silero-v6.2.0.bin"),
            "-pp",
            "-oj",
            "-of",
            str(prefix),
            "-f",
            str(audio),
        ]
        stage = "Loading local speech model"
        progress(stage, 35)
        with subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        ) as proc:
            for line in proc.stderr:
                if re.search(r"whisper_backend_init_gpu: using MTL\d+ backend", line):
                    stage = "Transcribing with Metal GPU"
                    progress(stage, 36)
                elif (
                    "whisper_backend_init_gpu: no GPU found" in line and stage == "Loading local speech model"
                ):
                    stage = "Transcribing on CPU (Metal unavailable)"
                    progress(stage, 36)
                elif match := re.search(r"progress =\s*(\d+)%", line):
                    progress(stage, 36 + min(100, int(match[1])) * 52 // 100)
            if proc.wait() or not prefix.with_suffix(".json").is_file():
                raise RuntimeError(
                    "Local whisper.cpp transcription failed. Check available memory or try a smaller model."
                )
        output = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
        segments = [
            Segment(s["offsets"]["from"] / 1000, s["offsets"]["to"] / 1000, s["text"].strip())
            for s in output["transcription"]
            if s["text"].strip()
        ]
        if not segments:
            raise ValueError("No speech detected. Check that the recording contains audible speech.")
        return segments, output["result"]["language"]
