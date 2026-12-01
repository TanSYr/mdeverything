"""WeChat public articles: bounded fetch, sanitized Markdown, portable raster images."""

import base64
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup
from markdownify import MarkdownConverter

from .export import escape
from .models import Document

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MAX_HTML = 8 * 1024**2
MAX_IMAGE = 3 * 1024**2
MAX_IMAGES_TOTAL = 15 * 1024**2
IMAGE_HOSTS = {"mmbiz.qpic.cn", "mmbiz.qlogo.cn", "mmecoa.qpic.cn"}


class ArticleError(RuntimeError):
    pass


def supports(url):
    return urlsplit(url).hostname == "mp.weixin.qq.com"


def checked_url(url, image=False):
    try:
        p = urlsplit(url)
        allowed = IMAGE_HOSTS if image else {"mp.weixin.qq.com"}
        if (
            p.scheme != "https"
            or p.hostname not in allowed
            or p.username
            or p.password
            or p.port not in (None, 443)
            or any(ord(c) < 33 for c in url)
        ):
            raise ValueError()
    except ValueError as exc:
        raise ArticleError("Unsupported article or image address.") from exc
    return url


def fetch(url, *, image=False, limit=None):
    limit = limit or (MAX_IMAGE if image else MAX_HTML)
    checked_url(url, image)
    deadline = time.monotonic() + 45
    try:
        with httpx.Client(timeout=httpx.Timeout(20, connect=10), follow_redirects=False) as client:
            for _ in range(4):
                checked_url(url, image)
                with client.stream(
                    "GET", url, headers={"User-Agent": USER_AGENT, "Referer": "https://mp.weixin.qq.com/"}
                ) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        redirected = urljoin(url, response.headers.get("location", ""))
                        if urlsplit(redirected).hostname != urlsplit(url).hostname:
                            raise ArticleError("WeChat redirected outside the expected host.")
                        url = redirected
                        continue
                    if response.status_code != 200:
                        raise ArticleError(f"WeChat returned HTTP {response.status_code}.")
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        if len(data) + len(chunk) > limit or time.monotonic() > deadline:
                            raise ArticleError("Article or image exceeded the download limit.")
                        data.extend(chunk)
                    return bytes(data)
    except httpx.HTTPError as exc:
        raise ArticleError("无法连接微信公众号，请检查网络后重试。") from exc
    raise ArticleError("WeChat redirected too many times.")


def safe_link(value, source):
    if not value:
        return None
    try:
        url = urljoin(source, value)
        p = urlsplit(url)
        if p.scheme not in ("https", "http") or not p.hostname or p.username or p.password:
            return None
        if any(ord(c) < 32 for c in url):
            return None
        return quote(url, safe=":/?&=%#@+;,$-_.!~*")
    except ValueError:
        return None


def image_mime(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ArticleError("Image response is not a supported raster image.")


class ArticleMarkdown(MarkdownConverter):
    def escape(self, text, parent_tags):
        return escape(text)

    def convert_img(self, el, text, parent_tags):
        # Only sanitized data raster images reach this converter; captions stay text.
        return f"\n\n![{escape(el.get('alt') or '图片')}]({el['src']})\n\n"

    def convert_pre(self, el, text, parent_tags):
        fence = "`" * max(3, max((len(m[0]) + 1 for m in re.finditer(r"`+", text)), default=0))
        return f"\n\n{fence}\n{text.strip()}\n{fence}\n\n"


def parse(html, source, progress):
    soup = BeautifulSoup(html, "html.parser")
    body = soup.select_one("#js_content")
    title_node = soup.select_one("#activity-name") or soup.select_one('meta[property="og:title"]')
    title = (title_node.get("content") or title_node.get_text(" ", strip=True)) if title_node else ""
    if not body or not title or not (body.get_text(strip=True) or body.find("img")):
        raise ArticleError(
            "未获取到公众号正文，可能需要微信验证、文章已删除或访问受限。请在浏览器打开原文确认后重试。"
        )
    author_node = soup.select_one('meta[name="author"]') or soup.select_one("#js_author_name")
    author = (author_node.get("content") or author_node.get_text(" ", strip=True)) if author_node else ""
    publisher_node = soup.select_one("#js_name")
    publisher = publisher_node.get_text(" ", strip=True) if publisher_node else ""
    date_node = soup.select_one("#publish_time")
    published = date_node.get_text(" ", strip=True) if date_node else ""
    if not published:
        match = re.search(r'\bvar\s+(?:ct|create_time|oriCreateTime)\s*=\s*["\'](\d{10})["\']', html)
        if match:
            published = datetime.fromtimestamp(int(match[1]), timezone(timedelta(hours=8))).isoformat()
    warnings = []
    progress("Extracting WeChat article", 20)
    for node in body.select("script, style, iframe, object, embed, form, input, button, noscript, svg"):
        node.decompose()
    # These tags need player interaction; preserve a visible limitation rather than silence.
    if body.select("video, audio, mpvoice, mpvideo"):
        warnings.append("原文含音视频，本文档保留文章正文，未转录嵌入媒体。")
        for node in body.select("video, audio, mpvoice, mpvideo"):
            node.replace_with(soup.new_string("[嵌入音视频，请查看原文]"))
    budget = MAX_IMAGES_TOTAL
    deadline = time.monotonic() + 90
    images = body.select("img")
    cache = {}
    failed = 0
    for index, img in enumerate(images):
        url = img.get("data-src") or img.get("src") or ""
        if url.startswith("//"):
            url = "https:" + url
        if url.startswith("http://"):
            url = "https://" + url[7:]
        alt = img.get("alt", "")
        try:
            checked_url(url, image=True)
            if index >= 64 or time.monotonic() > deadline or budget <= 0:
                raise ArticleError("Image budget exceeded.")
            data = cache.get(url)
            if data is None:
                data = fetch(url, image=True, limit=min(MAX_IMAGE, budget))
                cache[url] = data
            if len(data) > budget:
                raise ArticleError("Image budget exceeded.")
            mime = image_mime(data)
            budget -= len(data)
            img.attrs = {"src": f"data:{mime};base64," + base64.b64encode(data).decode("ascii"), "alt": alt}
        except ArticleError:
            failed += 1
            img.replace_with(soup.new_string("[图片未能保存" + (f"：{alt}" if alt else "") + "]"))
        progress("Saving WeChat article images", 25 + int(55 * (index + 1) / max(1, len(images))))
    if failed:
        warnings.append(f"{failed} 张图片未能内嵌保存，正文已保留；请查看原文对应图片。")
    for node in body.find_all(True):
        if node.name == "img":
            continue
        href = safe_link(node.get("href") or node.get("data-href"), source) if node.name == "a" else None
        # No scripts/events/styles or HTML attributes are copied to Markdown.
        node.attrs = {"href": href} if href else {}
    content = (
        ArticleMarkdown(heading_style="ATX", bullets="-", autolinks=False, bs4_options="html.parser")
        .convert(str(body))
        .strip()
    )
    if not content:
        raise ArticleError("公众号正文为空，请打开原文检查。")
    return Document(
        title,
        source,
        "zh",
        "wechat-article",
        [],
        warnings=warnings,
        body_markdown=content,
        author=author or None,
        publisher=publisher or None,
        published_at=published or None,
    )


def resolve(url, progress):
    p = urlsplit(url)
    if p.path != "/s" and not p.path.startswith("/s/"):
        raise ArticleError("请粘贴公众号文章链接（mp.weixin.qq.com/s/...）。")
    if p.scheme == "http":
        url = urlunsplit(p._replace(scheme="https"))
    checked_url(url)
    progress("Reading WeChat article", 5)
    query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
    query["scene"] = "1"
    alternate = urlunsplit(urlsplit(url)._replace(query=urlencode(query)))
    last_error = None
    for candidate in dict.fromkeys([url, alternate]):
        try:
            raw = fetch(candidate)
            return parse(raw.decode("utf-8-sig", errors="replace"), url, progress)
        except ArticleError as exc:
            last_error = exc
    raise last_error
