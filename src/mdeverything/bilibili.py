"""Independent public Bilibili extraction and bounded, verified range downloads.

Design references (no copied implementation): Download Anything's platform drivers
and curl fallback; Lux's public web playback API. No browser credential scraping.
"""

import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from .models import Segment

CHUNK_BYTES = 1024 * 1024
MAX_MEDIA = 2 * 1024**3
MAX_JSON = 8 * 1024**2
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/", "Accept-Encoding": "identity"}


class DownloadError(RuntimeError):
    """Safe user-visible failure, never includes CDN query strings or credentials."""


def supports(url):
    parsed = urlsplit(url)
    return parsed.hostname in {"www.bilibili.com", "bilibili.com", "m.bilibili.com"} and bool(
        re.fullmatch(r"/video/BV[A-Za-z0-9]{10}/?", parsed.path)
    )


def check_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    trusted = (
        host == "api.bilibili.com"
        or any(host.endswith("." + domain) for domain in ("bilivideo.com", "bilivideo.cn", "hdslb.com"))
        or (host.startswith("upos-") and host.endswith(".akamaized.net"))
    )
    if (
        not trusted
        or parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
    ):
        raise DownloadError("Bilibili returned an unsupported media host.")
    if any(ord(c) < 32 for c in url):
        raise DownloadError("Invalid media URL.")


def curl_path():
    if os.name == "nt":
        candidate = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/curl.exe"
    else:
        candidate = Path("/usr/bin/curl")
    return str(candidate) if candidate.is_file() else shutil.which("curl")


class Transport:
    def __init__(self, cookies):
        self.cookie_header = ""
        self._curl_hosts = set()
        if cookies:
            jar = http.cookiejar.MozillaCookieJar(cookies)
            jar.load(ignore_discard=True)
            self.cookie_header = "; ".join(
                f"{c.name}={c.value}"
                for c in jar
                if c.domain.lstrip(".") in {"bilibili.com", "api.bilibili.com"} and not c.is_expired()
            )

    def fetch(self, url, target, limit, headers=None):
        check_url(url)
        headers = {**HEADERS, **(headers or {})}
        if urlsplit(url).hostname == "api.bilibili.com" and self.cookie_header:
            headers["Cookie"] = self.cookie_header
        reason = "network error"
        host = urlsplit(url).hostname
        try:
            if host in self._curl_hosts:
                raise DownloadError("using working curl transport")
            with httpx.Client(timeout=httpx.Timeout(20, connect=10), follow_redirects=False) as client:
                with client.stream("GET", url, headers=headers) as response:
                    if response.status_code not in (200, 206):
                        raise DownloadError(f"HTTP {response.status_code}")
                    size = 0
                    deadline = time.monotonic() + 60
                    with target.open("wb") as output:
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > limit or time.monotonic() > deadline:
                                raise DownloadError("Transfer exceeded its size or time limit.")
                            output.write(chunk)
                    return response.status_code, dict(response.headers)
        except (httpx.HTTPError, DownloadError) as exc:
            reason = str(exc) if isinstance(exc, DownloadError) else type(exc).__name__
            target.unlink(missing_ok=True)
        executable = curl_path()
        if not executable:
            raise DownloadError(f"HTTP transport failed ({reason}); curl is unavailable.")
        # Private config keeps signed URLs/cookies out of process arguments and logs.
        with tempfile.TemporaryDirectory(prefix="mde-transfer-") as folder:
            config = Path(folder) / "request.cfg"
            header_file = Path(folder) / "headers"

            def quoted(value):
                if any(ord(c) < 32 for c in value):
                    raise DownloadError("Invalid request header.")
                return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

            lines = [
                "url = " + quoted(url),
                "output = " + quoted(str(target.resolve())),
                "dump-header = " + quoted(str(header_file)),
            ]
            # Keep curl's native API user agent; do not turn every fallback into
            # the same browser-shaped request that the first transport used.
            lines += [
                "header = " + quoted(f"{k}: {v}")
                for k, v in headers.items()
                if not (host == "api.bilibili.com" and k.lower() == "user-agent")
            ]
            config.write_text("\n".join(lines), encoding="utf-8")
            config.chmod(0o600)
            options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
            process = subprocess.Popen(
                [
                    executable,
                    "--disable",
                    "--config",
                    str(config),
                    "--silent",
                    "--fail",
                    "--http1.1",
                    "--connect-timeout",
                    "10",
                    "--max-time",
                    "60",
                    "--max-filesize",
                    str(limit),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **options,
            )
            try:
                deadline = time.monotonic() + 65
                while process.poll() is None:
                    if (target.exists() and target.stat().st_size > limit) or time.monotonic() > deadline:
                        raise DownloadError("Transfer exceeded its size or time limit.")
                    time.sleep(0.1)
                raw = header_file.read_text(errors="replace") if header_file.exists() else ""
                blocks = re.split(r"\r?\n\r?\n", raw.strip())
                block = next((b for b in reversed(blocks) if b.startswith("HTTP/")), "")
                status = int(block.splitlines()[0].split()[1]) if block else 0
                if process.returncode or status not in (200, 206):
                    raise DownloadError(
                        f"HTTP transport: {reason}; curl: HTTP {status}, exit {process.returncode}."
                    )
                if not target.exists() or target.stat().st_size > limit:
                    raise DownloadError("Invalid transfer size.")
                result = dict(line.split(":", 1) for line in block.splitlines()[1:] if ":" in line)
                self._curl_hosts.add(host)
                return status, {k.lower().strip(): v.strip() for k, v in result.items()}
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                if process.returncode:
                    target.unlink(missing_ok=True)

    def json(self, url):
        with tempfile.TemporaryDirectory(prefix="mde-json-") as folder:
            path = Path(folder) / "response.json"
            self.fetch(url, path, MAX_JSON)
            try:
                return json.loads(path.read_bytes())
            except (ValueError, UnicodeError) as exc:
                raise DownloadError("Bilibili returned an invalid JSON response.") from exc

    def api(self, endpoint, params):
        response = self.json("https://api.bilibili.com" + endpoint + "?" + urlencode(params))
        if (
            not isinstance(response, dict)
            or response.get("code") != 0
            or not isinstance(response.get("data"), dict)
        ):
            code = response.get("code") if isinstance(response, dict) else "invalid"
            raise DownloadError(f"Bilibili API refused the request (code {code}).")
        return response["data"]


def validate_range(status, headers, size, start, end):
    if status == 200 and start == 0:
        if (
            not headers.get("content-length", "").isdigit()
            or int(headers["content-length"]) != size
            or size == 0
        ):
            raise DownloadError("Incomplete full media response.")
        return size
    match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", headers.get("content-range", ""))
    if status != 206 or not match:
        raise DownloadError("Invalid media range response.")
    first, last, total = map(int, match.groups())
    if first != start or last != min(end, total - 1) or last < first or size != last - first + 1:
        raise DownloadError("Incomplete or mismatched media range.")
    return total


def download_stream(transport, urls, target, progress, verify=None, kind="audio"):
    partial = target.with_suffix(".part")
    chunk_path = target.with_suffix(".chunk")
    failures = []
    try:
        for index, url in enumerate(dict.fromkeys(urls)):
            if index >= 6:
                break
            partial.unlink(missing_ok=True)
            start, total = 0, None
            progress(f"Downloading Bilibili {kind} — source {index + 1}", 22)
            try:
                with partial.open("wb") as output:
                    while total is None or start < total:
                        end = min(start + CHUNK_BYTES, total or MAX_MEDIA) - 1
                        status, headers = transport.fetch(
                            url, chunk_path, MAX_MEDIA, {"Range": f"bytes={start}-{end}"}
                        )
                        size = chunk_path.stat().st_size
                        measured = validate_range(status, headers, size, start, end)
                        if measured > MAX_MEDIA or (total is not None and measured != total):
                            raise DownloadError("Media size changed or exceeded 2 GiB.")
                        total = measured
                        with chunk_path.open("rb") as chunk:
                            shutil.copyfileobj(chunk, output)
                        start += size
                        progress(
                            f"Downloading Bilibili {kind} — {start / 1024**2:.1f}/{total / 1024**2:.1f} MiB",
                            22 + min(7, int(start / total * 7)),
                        )
                if verify:
                    progress(f"Verifying complete Bilibili {kind}", 29)
                    verify(partial)
                partial.replace(target)
                return
            except (DownloadError, httpx.HTTPError) as exc:
                failures.append(str(exc) if isinstance(exc, DownloadError) else type(exc).__name__)
        raise DownloadError("Bilibili media sources failed: " + "; ".join(failures))
    finally:
        partial.unlink(missing_ok=True)
        chunk_path.unlink(missing_ok=True)


def verify_audio(path, expected_duration):
    import av

    try:
        with av.open(str(path)) as container:
            if not container.streams.audio:
                raise DownloadError("Downloaded media contains no audio track.")
            decoded = False
            last = 0.0
            for frame in container.decode(audio=0):
                decoded = True
                if frame.time is not None:
                    last = max(last, frame.time + frame.samples / frame.sample_rate)
            if not decoded or (
                expected_duration and last < expected_duration - max(2, expected_duration * 0.02)
            ):
                raise DownloadError("Downloaded audio is truncated; transcription was not started.")
    except (av.FFmpegError, ValueError) as exc:
        raise DownloadError("Downloaded audio could not be decoded.") from exc


@dataclass
class Result:
    info: dict
    path: Path | None = None
    segments: list[Segment] | None = None
    language: str = "zh"
    method: str = "whisper"


def video_part(url, transport):
    parsed = urlsplit(url)
    bvid = parsed.path.strip("/").split("/")[1]
    try:
        page = int(parse_qs(parsed.query).get("p", ["1"])[0])
    except ValueError as exc:
        raise DownloadError("Invalid Bilibili part number.") from exc
    data = transport.api("/x/web-interface/view", {"bvid": bvid})
    pages = data.get("pages") or [{"page": 1, "cid": data.get("cid")}]
    selected = next((p for p in pages if p.get("page") == page), None)
    if selected is None or not selected.get("cid"):
        raise DownloadError("Requested Bilibili part does not exist.")
    params = {"bvid": bvid, "cid": selected["cid"]}
    title = data.get("title") or bvid
    if len(pages) > 1:
        title += f" — P{page} {selected.get('part', '')}"
    return params, title, selected


def resolve(url, language, directory, progress, cookies, saved_video=None):
    transport = Transport(cookies)
    progress("Reading Bilibili source with independent resolver", 5)
    params, title, selected = video_part(url, transport)
    info = {"title": title}
    try:
        player = transport.api("/x/player/wbi/v2", params)
        info["chapters"] = [
            {"start_time": float(p["from"]), "title": str(p["content"])}
            for p in player.get("view_points", [])
            if isinstance(p, dict)
            and isinstance(p.get("from"), (int, float))
            and p["from"] >= 0
            and p.get("content")
        ]
        tracks = (player.get("subtitle") or {}).get("subtitles") or []
        tracks = [
            t
            for t in tracks
            if language == "auto"
            or t.get("lan", "").removeprefix("ai-").split("-")[0] == language.split("-")[0]
        ]
        tracks.sort(key=lambda t: (t.get("lan", "").startswith("ai-"), not t.get("lan", "").endswith("zh")))
        for track in tracks[:2]:
            sub_url = track.get("subtitle_url", "")
            if sub_url.startswith("//"):
                sub_url = "https:" + sub_url
            body = transport.json(sub_url).get("body") or []
            segments = [
                Segment(float(s["from"]), float(s["to"]), s["content"].strip())
                for s in body
                if s.get("content", "").strip()
            ]
            if segments:
                progress("Using existing Bilibili captions", 20)
                return Result(
                    info,
                    segments=segments,
                    language=track["lan"].removeprefix("ai-"),
                    method="auto-captions" if track["lan"].startswith("ai-") else "captions",
                )
    except (DownloadError, ValueError, KeyError, TypeError):
        pass  # Captions are optional; audio still has its own independent path.
    if saved_video is not None:
        return Result(info, path=saved_video)
    import importlib.util

    if importlib.util.find_spec("av") is None or importlib.util.find_spec("faster_whisper") is None:
        raise RuntimeError('No usable captions. Install the speech extra: pip install -e ".[transcribe]".')
    play = transport.api("/x/player/playurl", {**params, "fnval": 16, "qn": 0, "fourk": 1})
    audios = (play.get("dash") or {}).get("audio") or []
    urls = []
    for audio in sorted(audios, key=lambda a: a.get("bandwidth", 0), reverse=True)[:2]:
        urls.extend([audio.get("baseUrl") or audio.get("base_url")])
        urls.extend(audio.get("backupUrl") or audio.get("backup_url") or [])
    if not any(urls):
        raise DownloadError("Bilibili did not provide an accessible audio stream.")
    path = directory / "bilibili-audio.m4a"
    expected = float(play.get("timelength") or selected.get("duration", 0) * 1000) / 1000
    download_stream(
        transport,
        [u for u in urls if u],
        path,
        progress,
        verify=lambda candidate: verify_audio(candidate, expected),
    )
    return Result(info, path=path)
