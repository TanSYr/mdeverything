import json

import pytest

from mdeverything import pipeline
from mdeverything.export import markdown, srt, write_document
from mdeverything.models import Document

URL = "https://mp.weixin.qq.com/s/fixture"
HTML = """<html><head><meta name="author" content="原创作者"></head><body>
<h1 id="activity-name">原始标题 &amp; 引用</h1><a id="js_name">测试公众号</a>
<script>var ct = "1795336092";</script><div id="js_content" style="visibility:hidden">
<h2>第一节</h2><p>完整正文 <strong>重点</strong> &lt;script&gt;文字&lt;/script&gt;</p>
<blockquote>原文引用</blockquote><ol><li>第一项</li><li>第二项</li></ol>
<pre><code>x = 1\ny = 2</code></pre>
<p><a href="https://example.org/a(b)">来源</a><a href="javascript:alert(1)">危险链接</a></p>
<img data-src="https://mmbiz.qpic.cn/test.png" alt="插图">
<img data-src="http://127.0.0.1/private" alt="不可信图片">
<script>alert('discard')</script><iframe src="https://evil.test"></iframe>
</div><footer>阅读数和评论不能混进正文</footer></body></html>"""
PNG = __import__("base64").b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jJ1sAAAAASUVORK5CYII="
)


def test_article_contract_has_no_fabricated_timestamps(tmp_path):
    doc = Document(
        "Article",
        "https://example.org",
        "zh",
        "wechat-article",
        [],
        body_markdown="## Heading\n\nFull body",
        author="Writer",
    )
    output = markdown(doc)
    assert "## Heading" in output and "Full body" in output and "Writer" in output
    assert "Transcript" not in output and "duration_seconds" not in output
    assert r"[https://example\.org](https://example.org)" in output
    write_document(doc, tmp_path)
    assert not (tmp_path / "document.srt").exists()
    assert json.loads((tmp_path / "document.json").read_text())["body_markdown"] == doc.body_markdown
    with pytest.raises(ValueError, match="timestamps"):
        srt(doc)


def test_extract_wechat_preserves_content_and_embeds_images(monkeypatch):
    from mdeverything import wechat

    fetched = []

    def fetch(url, **kwargs):
        fetched.append(url)
        return PNG

    monkeypatch.setattr(wechat, "fetch", fetch)
    doc = wechat.parse(HTML, URL, lambda *a: None)
    output = markdown(doc)
    assert doc.title == "原始标题 & 引用" and doc.author == "原创作者" and doc.publisher == "测试公众号"
    assert doc.published_at.startswith("2026-11-22T16:28:12+08:00")
    assert "## 第一节" in output and "**重点**" in output and "> 原文引用" in output
    assert "1. 第一项" in output and "```" in output
    assert "https://example.org/a%28b%29" in output
    assert "data:image/png;base64," in output
    assert "<script>" not in output and "javascript:" not in output and "discard" not in output
    assert "阅读数和评论" not in output and "iframe" not in output
    assert fetched == ["https://mmbiz.qpic.cn/test.png"]
    assert doc.warnings


@pytest.mark.parametrize(
    "html",
    ["<html>环境异常，完成验证</html>", '<div id="js_content"></div>', "<h1>该内容已被发布者删除</h1>"],
)
def test_error_pages_never_become_successful_articles(html):
    from mdeverything import wechat

    with pytest.raises(wechat.ArticleError):
        wechat.parse(html, URL, lambda *a: None)


def test_article_route_never_uses_whisper_or_ytdlp(monkeypatch):
    from mdeverything import wechat

    monkeypatch.setattr(
        wechat,
        "resolve",
        lambda *a: Document("A", URL, "zh", "wechat-article", [], body_markdown="Article body"),
    )
    monkeypatch.setattr(pipeline, "_remote_ytdlp", lambda *a: pytest.fail("Article sent to video downloader"))
    monkeypatch.setattr(pipeline, "_transcribe", lambda *a: pytest.fail("Article sent to Whisper"))
    assert pipeline.convert(URL).body_markdown == "Article body"


def test_fallback_preserves_original_query_and_source(monkeypatch):
    from mdeverything import wechat

    seen = []

    def fetch(url, **kwargs):
        seen.append(url)
        return (
            HTML.replace("<img", "<disabled-image") if len(seen) > 1 else "<title>未知错误</title>"
        ).encode()

    monkeypatch.setattr(wechat, "fetch", fetch)
    url = "https://mp.weixin.qq.com/s?__biz=abc&mid=123&idx=1&sn=def"
    doc = wechat.resolve(url, lambda *a: None)
    assert doc.source == url
    assert "__biz=abc&mid=123&idx=1&sn=def" in seen[1] and "scene=1" in seen[1]


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.test/s/a",
        "http://127.0.0.1/a",
        "https://mmbiz.qpic.cn.evil.test/a",
        "file:///tmp/a",
        "https://user:pass@mp.weixin.qq.com/s/a",
        "https://mp.weixin.qq.com:444/s/a",
    ],
)
def test_fetch_rejects_unsafe_hosts_before_network(url):
    from mdeverything import wechat

    with pytest.raises(wechat.ArticleError):
        wechat.fetch(url)


def test_fetch_bounds_stream_and_rejects_cross_host_redirect(monkeypatch):
    import httpx

    from mdeverything import wechat

    real_client = httpx.Client
    called = []

    def handler(request):
        called.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://127.0.0.1/private"})

    monkeypatch.setattr(
        wechat.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw)
    )
    with pytest.raises(wechat.ArticleError, match="redirected outside"):
        wechat.fetch(URL)
    assert called == [URL]

    def large(request):
        return httpx.Response(200, content=b"12345")

    monkeypatch.setattr(
        wechat.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(large), **kw)
    )
    with pytest.raises(wechat.ArticleError, match="download limit"):
        wechat.fetch(URL, limit=4)


def test_image_response_html_is_not_embedded(monkeypatch):
    from mdeverything import wechat

    monkeypatch.setattr(wechat, "fetch", lambda *a, **kw: b'<svg onload="evil()"></svg>')
    doc = wechat.parse(HTML, URL, lambda *a: None)
    assert "data:image/" not in doc.body_markdown
    assert "evil()" not in doc.body_markdown
    assert doc.warnings and "完整正文" in doc.body_markdown


def test_article_image_bytes_do_not_enter_local_ai_prompt(monkeypatch):
    import httpx

    from mdeverything import notes

    real_client = httpx.Client

    def handler(request):
        body = json.loads(request.content)
        assert "data:image" not in body["prompt"] and "AAAA" not in body["prompt"]
        assert "Original article words" in body["prompt"]
        return httpx.Response(200, json={"response": "Source-based notes"})

    monkeypatch.setattr(
        notes.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw)
    )
    doc = Document(
        "Article",
        URL,
        "en",
        "wechat-article",
        [],
        body_markdown="Original article words\n\n![figure](data:image/png;base64,AAAA)",
    )
    assert notes.generate_notes(doc) == "Source-based notes"


def test_article_api_exports_markdown_json_but_not_srt(tmp_path):
    from fastapi.testclient import TestClient

    from mdeverything.api import create_app

    app = create_app(tmp_path)
    with TestClient(app, base_url="http://localhost") as client:
        # Stop queue dispatch before seeding a deterministic original article fixture.
        manager = app.state.manager
        manager.stop()
        job = manager.create(URL)
        write_document(
            Document("Original article", URL, "zh", "wechat-article", [], body_markdown="Original body"),
            manager.path(job["id"]),
        )
        manager.update(job["id"], status="done", title="Original article")
        assert (
            client.get(f"/api/jobs/{job['id']}/document").json()["document"]["body_markdown"]
            == "Original body"
        )
        for fmt in ("md", "json"):
            assert client.get(f"/api/jobs/{job['id']}/download?format={fmt}").status_code == 200
        assert client.get(f"/api/jobs/{job['id']}/download?format=srt").status_code == 422
