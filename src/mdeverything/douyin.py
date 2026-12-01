"""Read a public Douyin embed as a guest when the regular downloader is refused."""

import re
import subprocess
import time
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from .bilibili import MAX_MEDIA

PAGE_HOSTS = {
    "www.douyin.com",
    "douyin.com",
    "www.iesdouyin.com",
    "iesdouyin.com",
    "open.douyin.com",
    "v.douyin.com",
}
MEDIA_DOMAINS = ("douyinvod.com", "zjcdn.com", "douyin.com", "bytecdn.cn")


class PlayerUnavailable(ValueError):
    """Safe diagnostic for the library; never contains signed media URLs."""


def _https_host(url):
    parsed = urlsplit(url)
    if parsed.scheme == "https" and not (parsed.username or parsed.password) and parsed.port in (None, 443):
        return parsed.hostname
    return None


def supports(url):
    return _https_host(url) in PAGE_HOSTS


def should_retry(url, error):
    return supports(url) and bool(re.search(r"fresh cookies|\b403\b|unsupported url", str(error), re.I))


def video_id(url, client):
    for _ in range(5):
        if not supports(url):
            break
        p = urlsplit(url)
        if p.hostname == "open.douyin.com" and p.path == "/player/video":
            value = parse_qs(p.query).get("vid", [""])[0]
        else:
            match = re.fullmatch(r"/(?:share/)?video/(\d{10,22})/?", p.path)
            value = match[1] if match else ""
        if re.fullmatch(r"\d{10,22}", value):
            return value
        if p.hostname != "v.douyin.com":
            break
        with client.stream("GET", url) as response:
            if not response.is_redirect or not response.headers.get("location"):
                break
            url = urljoin(url, response.headers["location"])
    raise PlayerUnavailable("无法从抖音链接确认作品编号，请粘贴单条作品的分享链接。")


def _media_url(url):
    host = _https_host(url)
    return bool(host and any(host == d or host.endswith("." + d) for d in MEDIA_DOMAINS))


def _player(vid):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise PlayerUnavailable("缺少抖音播放器运行环境。源码版请安装 douyin 扩展和 Chromium。") from None

    try:
        with sync_playwright() as pw:
            with pw.chromium.launch(chromium_sandbox=True) as browser:
                page = browser.new_page(accept_downloads=False, service_workers="block")
                page.goto(
                    f"https://open.douyin.com/player/video?vid={vid}&autoplay=0",
                    wait_until="domcontentloaded",
                    timeout=30000,
                )
                handle = page.wait_for_function(
                    """() => {
                    const v = document.querySelector('video');
                    if (!v) return null;
                    v.muted = true;
                    if (v.paused) v.play().catch(() => {});
                    return v.currentSrc.startsWith('https://') ? v.currentSrc : null;
                }""",
                    timeout=30000,
                    polling=500,
                )
                url = handle.json_value()
                if not _media_url(url):
                    raise PlayerUnavailable("官方播放器未提供受支持的视频地址。")
                return url
    except Error as exc:
        if "Executable doesn't exist" in str(exc):
            raise PlayerUnavailable(
                "找不到播放器内核。请重新安装桌面版；源码版请运行 playwright install --only-shell chromium。"
            ) from None
        raise PlayerUnavailable(
            "yt-dlp 无法解析，抖音官方播放器也未能在访客模式提供视频。请打开原作品检查可见性或稍后重试。"
        ) from None


def _transfer(client, src, part, progress):
    deadline = time.monotonic() + 1800
    validator = None
    total = None
    received = 0
    for attempt in range(3):
        headers = {"Accept-Encoding": "identity"}
        if received and validator and total and received < total:
            headers.update({"Range": f"bytes={received}-", "If-Range": validator})
        if attempt:
            progress("抖音视频传输中断，正在重新连接", 10)
        try:
            with client.stream("GET", src, headers=headers) as response:
                if response.status_code == 200:
                    received = 0
                    etag = response.headers.get("etag", "")
                    validator = etag if etag.startswith('"') else response.headers.get("last-modified")
                    length = response.headers.get("content-length", "")
                    total = int(length) if length.isdecimal() else None
                elif response.status_code == 206 and "Range" in headers:
                    if response.headers.get("content-range") != f"bytes {received}-{total - 1}/{total}":
                        raise PlayerUnavailable("抖音媒体续传区间不匹配，已停止拼接。")
                else:
                    raise PlayerUnavailable(f"抖音播放器媒体下载失败（HTTP {response.status_code}）。")
                if total is not None and not 0 < total <= MAX_MEDIA:
                    raise PlayerUnavailable("抖音视频为空或超过 2 GiB。")
                last = -1
                with part.open("ab" if received else "wb") as file:
                    for chunk in response.iter_bytes(1024**2):
                        received += len(chunk)
                        if received > (total or MAX_MEDIA) or time.monotonic() > deadline:
                            raise PlayerUnavailable("抖音媒体超过预期大小或下载时限。")
                        file.write(chunk)
                        pct = 10 + min(18, 18 * received // total) if total else 10
                        if pct != last:
                            progress("正在下载抖音播放器视频", pct)
                            last = pct
                if received and (total is None or received == total):
                    return
        except httpx.TransportError:
            if time.monotonic() > deadline:
                break
    raise PlayerUnavailable("抖音视频多次下载未完成，请稍后重试。")


def download(url, output, progress):
    progress("正在尝试抖音官方播放器", 8)
    part = output.with_suffix(".part")
    try:
        with httpx.Client(timeout=httpx.Timeout(30, connect=12), follow_redirects=False) as client:
            vid = video_id(url, client)
            src = _player(vid)
            title = f"抖音视频 {vid}"
            try:
                meta = client.get(
                    "https://open.douyin.com/api/douyin/v1/video/get_iframe_by_video",
                    params={"video_id": vid},
                )
                name = meta.json().get("data", {}).get("video_title") if meta.is_success else None
                if isinstance(name, str) and name.strip():
                    title = name.strip()
            except (httpx.HTTPError, ValueError, AttributeError):
                pass
            _transfer(client, src, part, progress)
        # Require an actual decoded frame from both tracks before publishing the MP4.
        verified = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-protocol_whitelist",
                "file",
                "-f",
                "mov",
                "-i",
                str(part),
                "-map",
                "0:V:0",
                "-map",
                "0:a:0",
                "-t",
                "1",
                "-f",
                "null",
                "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
        if verified.returncode:
            raise PlayerUnavailable("官方播放器返回的文件缺少可读取的画面或音轨。")
        part.replace(output)
        return title
    except httpx.HTTPError:
        raise PlayerUnavailable("抖音播放器网络请求失败，请稍后重试。") from None
    finally:
        part.unlink(missing_ok=True)
