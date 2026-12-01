import httpx
import pytest
from yt_dlp.utils import DownloadError

from mdeverything import douyin, pipeline, video

URL = "https://www.douyin.com/video/1234567890123456789"


def test_short_link_follows_only_official_redirects():
    def redirect(request):
        assert request.url.host == "v.douyin.com"
        return httpx.Response(302, headers={"location": URL})

    with httpx.Client(transport=httpx.MockTransport(redirect)) as client:
        assert douyin.video_id("https://v.douyin.com/abcd/", client) == URL.rsplit("/", 1)[1]
        assert douyin.video_id(URL + "?source=foo", client) == URL.rsplit("/", 1)[1]
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                302, headers={"location": "https://example.com/video/1234567890123456789"}
            )
        )
    ) as client:
        with pytest.raises(douyin.PlayerUnavailable):
            douyin.video_id("https://v.douyin.com/abcd/", client)
    assert not douyin._media_url("https://zjcdn.com.invalid.example/example")
    assert not douyin._media_url("http://example.zjcdn.com/example")


def refused(*args):
    raise DownloadError("Fresh cookies (not necessarily logged in) are needed")


def test_save_and_reuse_fallback(tmp_path, monkeypatch):
    calls = []

    def download(url, path, progress):
        calls.append(url)
        path.write_bytes(b"fixture video")
        return "title"

    monkeypatch.setattr(video, "_generic_video", refused)
    monkeypatch.setattr(douyin, "download", download)
    monkeypatch.setattr(video.shutil, "which", lambda _: "ffmpeg")

    def noop(*_):
        pass

    assert video.save_video(URL, tmp_path, noop) == "title"
    monkeypatch.setattr(pipeline, "_remote_ytdlp", refused)
    monkeypatch.setattr(pipeline, "_from_saved_video", lambda path, *_: path.read_bytes())
    assert (
        pipeline._remote(URL, "zh", "base", tmp_path, noop, None, tmp_path / "video.mp4") == b"fixture video"
    )
    assert calls == [URL]
    assert pipeline._remote(URL, "zh", "base", tmp_path, noop, None) == b"fixture video"
    assert calls == [URL, URL]
    with pytest.raises(DownloadError):
        pipeline._remote("https://example.com/video/1", "zh", "base", tmp_path, noop, None)
    assert not douyin.should_retry(URL, RuntimeError("audio model unavailable"))


@pytest.mark.parametrize("resume", [True, False])
def test_interrupted_transfer_resumes_or_replaces_partial(tmp_path, resume):
    first = b"x" * (1024**2)

    class Interrupted(httpx.SyncByteStream):
        def __iter__(self):
            yield first
            raise httpx.ReadError("connection closed")

    size = len(first) + 3

    def serve(request):
        if "Range" not in request.headers:
            return httpx.Response(
                200, headers={"Content-Length": str(size), "ETag": '"v1"'}, stream=Interrupted()
            )
        assert request.headers["Range"] == f"bytes={len(first)}-"
        assert request.headers["If-Range"] == '"v1"'
        if resume:
            return httpx.Response(
                206, headers={"Content-Range": f"bytes {len(first)}-{size - 1}/{size}"}, content=b"end"
            )
        return httpx.Response(200, content=b"new file")

    part = tmp_path / "video.part"
    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        douyin._transfer(client, "https://cdn.zjcdn.com/video", part, lambda *_: None)
    assert part.read_bytes() == (first + b"end" if resume else b"new file")
