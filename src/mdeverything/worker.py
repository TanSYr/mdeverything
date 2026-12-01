"""One disposable process per conversion; stdout carries structured events."""

import json
import sys
from pathlib import Path

from . import douyin, wechat
from .export import write_document
from .pipeline import convert
from .video import save_video


def emit(**data):
    print("::mde::" + json.dumps(data, ensure_ascii=False), flush=True)


def main(directory=None):
    directory = Path(directory if directory is not None else sys.argv[1])
    request = json.loads((directory / "request.json").read_text(encoding="utf-8"))
    video_only = request.get("video_only", False)
    keep_video = request.get("keep_video") and not wechat.supports(request["input"])

    def progress(stage, percent):
        emit(stage=stage, progress=20 + int(percent * 0.8) if keep_video else percent)

    try:
        saved_video = None
        if video_only and wechat.supports(request["input"]):
            raise ValueError("此链接是公众号文章。请选择「只转文字」，或粘贴视频链接。")
        if video_only or keep_video:
            try:
                emit(stage="Downloading video", progress=5)
                video_title = save_video(
                    request["input"],
                    directory,
                    lambda stage, pct: emit(stage=stage, progress=min(20, 5 + pct // 2)),
                )
                saved_video = directory / "video.mp4"
                emit(video_ready=True, title=video_title)
            except douyin.PlayerUnavailable:
                raise
            except Exception:
                # A stream may be unavailable even when the platform serves captions.
                # Never persist signed CDN URLs or local credentials in diagnostics.
                if video_only:
                    raise ValueError(
                        "未能下载视频，请检查链接是否包含可下载的视频，以及当前网络能否访问。"
                    ) from None
                emit(video_failed=True)
        if video_only:
            return 0
        doc = convert(
            request["input"],
            language=request["language"],
            model=request["model"],
            notes=request["notes"],
            title=request.get("title")
            or (video_title if saved_video and douyin.supports(request["input"]) else None),
            progress=progress,
            saved_video=saved_video,
        )
        if request.get("display_source"):
            doc.source = request["display_source"]
        write_document(doc, directory)
        emit(title=doc.title, stage="Ready to read", progress=100)
    except Exception as exc:
        emit(error=str(exc)[:1500] or type(exc).__name__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
