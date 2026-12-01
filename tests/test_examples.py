from pathlib import Path
from shutil import which

import pytest

from mdeverything.export import write_document
from mdeverything.pipeline import convert

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize(
    ("case", "input_name"),
    [("latency", "latency.mp4"), ("field-interview", "field-interview.vtt")],
)
def test_published_caption_exports_match_cli_pipeline(case, input_name, tmp_path, monkeypatch):
    if input_name.endswith(".mp4") and not (which("ffmpeg") and which("ffprobe")):
        pytest.skip("embedded subtitle extraction requires FFmpeg and ffprobe")

    def unexpected_transcription(*args, **kwargs):
        pytest.fail("caption examples must work without a speech model")

    monkeypatch.setattr("mdeverything.pipeline._transcribe", unexpected_transcription)
    example = EXAMPLES / case
    doc = convert(str(example / input_name), language="zh")
    write_document(doc, tmp_path)
    for name in ("document.md", "document.json", "document.srt"):
        assert (tmp_path / name).read_text(encoding="utf-8") == (example / name).read_text(encoding="utf-8")
