import json
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from mdeverything import api, video, worker
from mdeverything.embedded import read_captions
from mdeverything.models import Document, Segment


@pytest.mark.skipif(not all(shutil.which(n) for n in ("ffmpeg", "ffprobe")), reason="requires FFmpeg")
def test_mux_preserves_embedded_captions_and_rejects_audio_only(tmp_path):
    vtt = tmp_path / "s.vtt"
    vtt.write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nFrom captions\n")
    movie = tmp_path / "source.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=size=16x16:duration=1",
            "-i",
            str(vtt),
            "-c:v",
            "mpeg4",
            "-c:s",
            "srt",
            str(movie),
        ],
        check=True,
    )
    saved = tmp_path / "movie.mp4"
    video._mux([movie], saved)
    segments, _ = read_captions(saved, "auto")
    assert segments[0].text == "From captions"
    audio = tmp_path / "voice.m4a"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc", "-t", "0.1", str(audio)], check=True
    )
    with pytest.raises(ValueError, match="playable MP4"):
        video._mux([audio], tmp_path / "not-video.mp4")


@pytest.mark.parametrize("keep,failed", [(False, False), (True, False), (True, True)])
def test_worker_optional_video_does_not_block_document(tmp_path, monkeypatch, keep, failed):
    url = "https://example.com/movie"
    (tmp_path / "request.json").write_text(
        json.dumps(dict(input=url, language="en", model="base", notes=False, keep_video=keep))
    )
    calls = []

    def save(source, directory, progress):
        calls.append(source)
        if failed:
            raise ValueError("no media")
        (directory / "video.mp4").write_bytes(b"complete")
        return "Example"

    def convert(source, **options):
        assert options["saved_video"] == (tmp_path / "video.mp4" if keep and not failed else None)
        return Document("Example", source, "en", "captions", [Segment(0, 1, "Original caption")])

    monkeypatch.setattr(worker, "save_video", save)
    monkeypatch.setattr(worker, "convert", convert)
    assert worker.main(tmp_path) == 0
    assert calls == ([url] if keep else [])
    assert (tmp_path / "document.md").exists()


def test_video_download_requires_complete_artifact_and_retry_preserves_choice(tmp_path):
    app = api.create_app(tmp_path)
    manager = app.state.manager
    client = TestClient(app, base_url="http://localhost")
    j = client.post(
        "/api/jobs",
        json={"urls": ["https://example.com/x"], "keep_video": True},
        headers={"X-MDE-Client": "web"},
    ).json()["jobs"][0]
    endpoint = "/api/jobs/" + j["id"] + "/video"
    path = manager.path(j["id"])
    (path / "video.mp4.part").write_bytes(b"partial")
    assert client.get(endpoint).status_code == 404
    (path / "video.mp4").write_bytes(b"complete")
    manager.update(j["id"], status="error", title="A video")
    response = client.get(endpoint)
    assert response.content == b"complete"
    assert "A%20video.mp4" in response.headers["content-disposition"]
    assert manager.retry(j["id"])["keep_video"]
    manager.delete(j["id"])
    assert client.get(endpoint).status_code == 404


@pytest.mark.parametrize("fails", [False, True])
def test_video_only_never_enters_transcription(tmp_path, monkeypatch, fails):
    url = "https://example.com/video"
    (tmp_path / "request.json").write_text(json.dumps({"input": url, "video_only": True}))

    def save(source, folder, progress):
        if fails:
            raise ValueError("no stream")
        (folder / "video.mp4").write_bytes(b"complete")
        return "My video"

    monkeypatch.setattr(worker, "save_video", save)
    monkeypatch.setattr(worker, "convert", lambda *a, **kw: pytest.fail("video-only ran conversion"))
    assert worker.main(tmp_path) == int(fails)
    assert (tmp_path / "video.mp4").exists() != fails
    assert not (tmp_path / "document.md").exists()
