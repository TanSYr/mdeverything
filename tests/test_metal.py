import shutil
import subprocess
from pathlib import Path

import pytest

from mdeverything import pipeline
from mdeverything.models import Segment


@pytest.mark.skipif(not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")), reason="needs FFmpeg")
def test_local_video_uses_embedded_requested_language_first(tmp_path, monkeypatch):
    caption = tmp_path / "input.srt"
    caption.write_text("1\n00:00:00,100 --> 00:00:01,000\n准确的字幕\n", encoding="utf-8")
    video = tmp_path / "video.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anullsrc",
            "-i",
            str(caption),
            "-t",
            "1",
            "-c:a",
            "aac",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            "language=zho",
            str(video),
        ],
        check=True,
    )

    def fake_asr(*args):
        return [Segment(0, 1, "English speech")], "en"

    monkeypatch.setattr(pipeline, "_transcribe", fake_asr)
    for language in ("auto", "zh"):
        doc = pipeline.convert(str(video), language=language)
        assert (doc.method, doc.language, doc.segments) == ("captions", "zh", [Segment(0.1, 1, "准确的字幕")])
    assert pipeline.convert(str(video), language="en").method == "whisper"


def test_metal_routes_before_cpu_import(monkeypatch):
    from mdeverything import metal

    args = []
    monkeypatch.setattr(pipeline, "metal_cli", lambda: "/runtime/mde-whisper-cli")
    monkeypatch.setattr(metal, "transcribe", lambda *a: args.extend(a) or ([], "zh"))
    path = Path("local.m4a")
    assert pipeline._transcribe(path, "zh", "base", print) == ([], "zh")
    assert args == [path, "zh", "base", print, "/runtime/mde-whisper-cli"]
