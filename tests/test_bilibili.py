import pytest

from mdeverything import bilibili


def test_range_rejects_wrong_offset_and_truncated_chunk():
    assert bilibili.validate_range(206, {"content-range": "bytes 0-3/8"}, 4, 0, 3) == 8
    for headers, size in [
        ({"content-range": "bytes 1-4/8"}, 4),
        ({"content-range": "bytes 0-3/8"}, 3),
        ({"content-range": "bytes 0-3/*"}, 4),
    ]:
        with pytest.raises(bilibili.DownloadError):
            bilibili.validate_range(206, headers, size, 0, 3)


def test_full_response_only_allowed_at_start_and_with_exact_length():
    assert bilibili.validate_range(200, {"content-length": "3"}, 3, 0, 3) == 3
    with pytest.raises(bilibili.DownloadError):
        bilibili.validate_range(200, {"content-length": "3"}, 3, 4, 7)
    with pytest.raises(bilibili.DownloadError):
        bilibili.validate_range(200, {"content-length": "9"}, 3, 0, 3)


@pytest.mark.parametrize(
    "url",
    [
        "https://localhost/a",
        "https://127.0.0.1/a",
        "https://bilivideo.com.evil.test/a",
        "https://user:pass@a.bilivideo.com/a",
        "http://a.bilivideo.com/a",
        "https://a.bilivideo.com:444/a",
    ],
)
def test_untrusted_asset_rejected(url):
    with pytest.raises(bilibili.DownloadError):
        bilibili.check_url(url)


def test_bilibili_detection_does_not_claim_other_hosts():
    assert bilibili.supports("https://www.bilibili.com/video/BV1test12345/?p=2")
    assert not bilibili.supports("https://evil.test/video/BV1test12345/")
    assert not bilibili.supports("https://www.bilibili.com/cheese/play/ep1")


def test_download_switches_cdn_without_appending_bad_partial(tmp_path, monkeypatch):
    transport = bilibili.Transport(None)
    monkeypatch.setattr(bilibili, "CHUNK_BYTES", 4)
    calls = []

    def fetch(url, target, limit, headers):
        calls.append((url, headers["Range"]))
        if "bad" in url:
            target.write_bytes(b"bad")
            raise bilibili.DownloadError("HTTP 403")
        start = int(headers["Range"].split("=")[1].split("-")[0])
        target.write_bytes(b"abcdefgh"[start : start + 4])
        return 206, {"content-range": f"bytes {start}-{start + 3}/8"}

    monkeypatch.setattr(transport, "fetch", fetch)
    target = tmp_path / "audio.m4a"
    bilibili.download_stream(
        transport, ["https://bad.bilivideo.com/a", "https://good.bilivideo.com/a"], target, lambda *a: None
    )
    assert target.read_bytes() == b"abcdefgh"
    assert calls[-1][1] == "bytes=4-7"
    assert not target.with_suffix(".part").exists()


def test_independent_resolver_selects_part_and_uses_audio_backups(tmp_path, monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())

    def api(self, endpoint, params):
        if endpoint.endswith("/view"):
            return {
                "title": "Lecture",
                "cid": 1,
                "pages": [{"page": 1, "cid": 1}, {"page": 2, "cid": 2, "part": "Second"}],
            }
        assert params["cid"] == 2
        if endpoint.endswith("/v2"):
            return {"subtitle": {"subtitles": []}, "view_points": [{"from": 0, "content": "Intro"}]}
        return {
            "timelength": 1000,
            "dash": {
                "audio": [
                    {
                        "bandwidth": 100,
                        "baseUrl": "https://a.bilivideo.com/a",
                        "backupUrl": ["https://b.bilivideo.com/a"],
                    }
                ]
            },
        }

    monkeypatch.setattr(bilibili.Transport, "api", api)
    seen = []

    def download(transport, urls, target, progress, **kwargs):
        seen.extend(urls)
        target.write_bytes(b"fixture")

    monkeypatch.setattr(bilibili, "download_stream", download)
    monkeypatch.setattr(bilibili, "verify_audio", lambda *a: None)
    result = bilibili.resolve(
        "https://www.bilibili.com/video/BV1test12345/?p=2", "zh", tmp_path, lambda *a: None, None
    )
    assert result.info["title"] == "Lecture — P2 Second"
    assert result.info["chapters"] == [{"start_time": 0.0, "title": "Intro"}]
    assert result.path.read_bytes() == b"fixture"
    assert len(seen) == 2


def test_bilibili_failure_falls_back_without_swallowing_transcription_error(tmp_path, monkeypatch):
    from mdeverything import pipeline

    monkeypatch.setattr(
        bilibili, "resolve", lambda *a: (_ for _ in ()).throw(bilibili.DownloadError("HTTP 403"))
    )
    marker = object()
    monkeypatch.setattr(pipeline, "_remote_ytdlp", lambda *a: marker)
    assert (
        pipeline._remote(
            "https://www.bilibili.com/video/BV1test12345/", "zh", "base", tmp_path, lambda *a: None, None
        )
        is marker
    )


def test_real_audio_validation_detects_wrong_duration_and_non_media(tmp_path):
    pytest.importorskip("av")
    from pathlib import Path

    fixture = Path(__file__).parent / "fixtures/original-speech.wav"
    bilibili.verify_audio(fixture, 0)
    with pytest.raises(bilibili.DownloadError, match="truncated"):
        bilibili.verify_audio(fixture, 2000)
    bad = tmp_path / "bad.m4a"
    bad.write_text("<html>Access denied</html>")
    with pytest.raises(bilibili.DownloadError, match="decoded"):
        bilibili.verify_audio(bad, 1)


def test_transcription_failure_does_not_restart_network_download(tmp_path, monkeypatch):
    from mdeverything import pipeline

    monkeypatch.setattr(
        bilibili, "resolve", lambda *a: bilibili.Result({"title": "Fixture"}, path=tmp_path / "audio")
    )

    def transcribe(*args):
        raise RuntimeError("Model disk is full")

    monkeypatch.setattr(pipeline, "_transcribe", transcribe)
    monkeypatch.setattr(pipeline, "_remote_ytdlp", lambda *a: pytest.fail("Unexpected repeated download"))
    with pytest.raises(RuntimeError, match="disk is full"):
        pipeline._remote(
            "https://www.bilibili.com/video/BV1test12345/", "zh", "base", tmp_path, lambda *a: None, None
        )


def test_transport_curl_fallback_uses_private_config_and_api_only_cookies(tmp_path, monkeypatch):
    import json
    import subprocess
    from pathlib import Path

    import httpx

    seen = []

    class Unavailable:
        def __init__(self, **kw):
            raise httpx.ConnectError("SECRET_SIGNED_URL")

    monkeypatch.setattr(bilibili.httpx, "Client", Unavailable)
    monkeypatch.setattr(bilibili, "curl_path", lambda: "/usr/bin/curl")

    class Process:
        returncode = 0

        def __init__(self, args, **kw):
            assert args[1] == "--disable" and "--http1.1" in args
            assert kw["stdin"] == subprocess.DEVNULL
            cfg = Path(args[3])
            text = cfg.read_text()
            seen.append(text)
            assert "SECRET" not in " ".join(args)
            values = {
                k: json.loads(v)
                for k, v in (line.split(" = ", 1) for line in text.splitlines())
                if k != "header"
            }
            Path(values["output"]).write_bytes(b"data")
            # curl writes the wire-format header bytes on every operating system.
            Path(values["dump-header"]).write_bytes(
                b"HTTP/1.1 200 Connection established\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\n"
            )

        def poll(self):
            return 0

    monkeypatch.setattr(bilibili.subprocess, "Popen", Process)
    t = bilibili.Transport(None)
    t.cookie_header = "SESSDATA=SECRET"
    status, headers = t.fetch("https://api.bilibili.com/test", tmp_path / "api", 10)
    assert status == 200 and headers["content-length"] == "4"
    assert "Cookie: SESSDATA=SECRET" in seen[0]
    assert "User-Agent" not in seen[0]
    t.fetch("https://a.bilivideo.com/test?auth_key=SECRET", tmp_path / "media", 10)
    assert "Cookie:" not in seen[1]


def test_caption_language_selection_avoids_audio_download(tmp_path, monkeypatch):
    def api(self, endpoint, params):
        if endpoint.endswith("/view"):
            return {"title": "Lesson", "cid": 1}
        return {
            "view_points": [{"from": 0, "content": "Opening"}],
            "subtitle": {
                "subtitles": [
                    {"lan": "ai-en", "subtitle_url": "https://aisubtitle.hdslb.com/en"},
                    {"lan": "ai-zh", "subtitle_url": "https://aisubtitle.hdslb.com/zh"},
                ]
            },
        }

    def read(self, url):
        assert url.endswith("/zh")
        return {"body": [{"from": 0, "to": 2, "content": "原始中文"}]}

    monkeypatch.setattr(bilibili.Transport, "api", api)
    monkeypatch.setattr(bilibili.Transport, "json", read)
    monkeypatch.setattr(
        bilibili, "download_stream", lambda *a: pytest.fail("Captions need no media download")
    )
    result = bilibili.resolve(
        "https://www.bilibili.com/video/BV1test12345/", "zh", tmp_path, lambda *a: None, None
    )
    assert result.method == "auto-captions" and result.segments[0].text == "原始中文"
    assert result.info["chapters"] == [{"start_time": 0.0, "title": "Opening"}]


def test_invalid_media_tries_next_cdn_before_publishing(tmp_path, monkeypatch):
    transport = bilibili.Transport(None)
    target = tmp_path / "audio.m4a"

    def fetch(url, path, limit, headers):
        path.write_bytes(b"bad!" if "bad" in url else b"good")
        return 200, {"content-length": "4"}

    def verify(path):
        assert not target.exists()
        if path.read_bytes() != b"good":
            raise bilibili.DownloadError("Downloaded audio is truncated")

    monkeypatch.setattr(transport, "fetch", fetch)
    bilibili.download_stream(
        transport,
        ["https://bad.bilivideo.com/a", "https://good.bilivideo.com/a"],
        target,
        lambda *a: None,
        verify=verify,
    )
    assert target.read_bytes() == b"good"
    assert not target.with_suffix(".part").exists()


def test_missing_speech_dependencies_explained_before_audio_download(tmp_path, monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)

    def api(self, endpoint, params):
        assert not endpoint.endswith("/playurl"), "Must check dependencies before obtaining audio"
        return {"title": "Lesson", "cid": 1} if endpoint.endswith("/view") else {}

    monkeypatch.setattr(bilibili.Transport, "api", api)
    with pytest.raises(RuntimeError, match="speech extra"):
        bilibili.resolve(
            "https://www.bilibili.com/video/BV1test12345/", "zh", tmp_path, lambda *a: None, None
        )


def test_slow_drip_deadline_checked_on_each_received_chunk(tmp_path, monkeypatch):
    clock = iter([0, 1, 61])
    monkeypatch.setattr(bilibili.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(bilibili, "curl_path", lambda: None)

    class Stream:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def iter_bytes(self):
            yield b"a"
            yield b"b"
            pytest.fail("Deadline was not enforced")

    class Client(Stream):
        def __init__(self, **kwargs):
            pass

        def stream(self, *args, **kwargs):
            return Stream()

    monkeypatch.setattr(bilibili.httpx, "Client", Client)
    target = tmp_path / "audio"
    with pytest.raises(bilibili.DownloadError, match="time limit"):
        bilibili.Transport(None).fetch("https://a.bilivideo.com/a", target, 10)
    assert not target.exists()


def test_media_total_cannot_change_mid_download(tmp_path, monkeypatch):
    monkeypatch.setattr(bilibili, "CHUNK_BYTES", 4)
    t = bilibili.Transport(None)

    def fetch(url, target, limit, headers):
        start = int(headers["Range"].split("=")[1].split("-")[0])
        target.write_bytes(b"abcd")
        return 206, {"content-range": f"bytes {start}-{start + 3}/{8 if start == 0 else 9}"}

    monkeypatch.setattr(t, "fetch", fetch)
    target = tmp_path / "a.m4a"
    with pytest.raises(bilibili.DownloadError, match="size changed"):
        bilibili.download_stream(t, ["https://a.bilivideo.com/test"], target, lambda *a: None)
    assert not target.exists() and not target.with_suffix(".part").exists()
