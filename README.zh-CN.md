# mdeverything

**把视频和录音变成可引用的 Markdown，每段文字都保留时间戳。**

粘贴视频链接，拖入录音，或打开字幕文件。mdeverything 会先找已有字幕，需要识别语音时才在本机运行 Whisper。一份素材可以同时得到可阅读的 Markdown、剪辑用的 SRT 和方便程序处理的 JSON。

[English](README.md) · **简体中文** · [打开交互演示](https://tansyr.github.io/mdeverything/?lang=zh) · [本地运行](#立即体验) · [案例集](examples/README.zh-CN.md) · [GitHub Releases](https://github.com/TanSYr/mdeverything/releases)

**下载桌面版** · [macOS · Apple Silicon](https://github.com/TanSYr/mdeverything/releases/download/v0.3.1/mdeverything-0.3.1-mac-arm64.dmg) · [macOS · Intel](https://github.com/TanSYr/mdeverything/releases/download/v0.3.1/mdeverything-0.3.1-mac-x64.dmg) · [Windows · x64](https://github.com/TanSYr/mdeverything/releases/download/v0.3.1/mdeverything-0.3.1-win-x64.exe)

![工作台把内置字幕转换为文档，并打开 Markdown 原文](docs/demo.gif)

## 先看成品

| 示例素材 | 可以验证什么 | 实际导出 |
| --- | --- | --- |
| [均值与中位数 · MP4](examples/latency/latency.mp4) | 片中有中英文两条字幕轨。选中文，跳到 **00:04**，就能看到平均耗时 40 毫秒是怎么算出来的。 | [Markdown](examples/latency/document.md) · [SRT](examples/latency/document.srt) |
| [带滚动字幕的中文访谈](examples/field-interview/field-interview.vtt) | 搜索「两张工单」定位 **00:09** 的受访者原话，再对照导出结果，检查重复显示的提问是如何去重的。 | [Markdown](examples/field-interview/document.md) · [JSON](examples/field-interview/document.json) |
| [一段没有字幕的语音备忘](tests/fixtures/original-speech.wav) | 试听 11 秒英文合成录音。Whisper 把第一句里的项目名听成了“MD everything”，导出稿保留了这个识别结果。 | [Markdown](examples/voice-note/document.md) · [SRT](examples/voice-note/document.srt) |

每个案例都附输入、命令和生成的文件，可以自己跑一遍。[复现全部案例](examples/README.zh-CN.md)

## 立即体验

已安装 [uv](https://docs.astral.sh/uv/) 时，用一条命令从 GitHub 启动本地工作台：

```sh
uvx --python 3.11 --from git+https://github.com/TanSYr/mdeverything.git mde serve
```

打开 **http://127.0.0.1:8765**，点 **Try demo / 体验演示**。内置原创字幕会走一遍真实转换流程，这个例子无需 API Key、FFmpeg 或语音模型。

安装包自带 Python 和 FFmpeg。打开后点「试用示例」就能转换自带字幕，首次转录无字幕音视频时再下载模型。macOS 包使用临时签名，未经 Apple 公证。Windows 安装包未做发行者签名。[安装说明](docs/installation.md) · [校验文件](https://github.com/TanSYr/mdeverything/releases/download/v0.3.1/SHA256SUMS)

### 在终端转换

```sh
git clone https://github.com/TanSYr/mdeverything.git
cd mdeverything
uv run --python 3.11 mde convert examples/demo.vtt -o notes
```

打开 `notes/demo/document.md` 阅读全文。同目录下的 `document.srt` 可以导入剪辑软件，`document.json` 包含来源、提取方式和每段的起止时间。[查看仓库中的 Markdown 成品](examples/demo.md)

要试录音转文字，可以直接处理仓库里的语音备忘。下面的命令会安装语音识别依赖，首次运行时下载模型：

```sh
uv run --python 3.11 --extra transcribe mde convert tests/fixtures/original-speech.wav --language en --model base -o notes
```

处理视频链接或媒体容器时请安装 FFmpeg 和 ffprobe。Python 版的抖音备用播放器另需启用 Chromium。[运行环境配置](docs/installation.md)

### 继续上次的批量转换

在 `inputs.txt` 里每行放一个视频链接或文件路径。首次转换和中断后继续都运行同一条命令：

```sh
uv run --extra transcribe mde convert --batch inputs.txt --resume -o notes
```

程序会核验已完成文件的 SHA-256，匹配后跳过那份素材。修改过导出稿、本地输入或转换选项时，会另建目录保存新结果。如果中断时正在转录某段录音，会从该录音的开头重新转录。[批处理续跑机制](docs/batch-resume.md)

## 一条链接如何变成文档

| 来源 | 处理路径 |
| --- | --- |
| YouTube 等视频网页 | yt-dlp 按指定语言查找人工字幕和自动字幕；缺少可用字幕时下载音频，在本机转录。YouTube 和 B 站文档里的时间戳可以跳回原视频对应位置。 |
| B 站 BV 链接 | 独立适配器先取字幕；需要音频时可切换 CDN 地址，校验分段下载的字节范围，并解码检查完整音轨。独立下载路径失效时再试 yt-dlp。 |
| 抖音公开视频 | yt-dlp 遇到 403、提示需要新的 Cookie，或无法识别抖音链接时，自动尝试在独立的访客浏览器里打开官方公开播放器。「转文字并下载视频」会复用已经保存的 MP4。 |
| 本地音视频、SRT、VTT | 优先读取视频中的文本字幕轨，字幕文件可直接转换。需要转录时，Apple 芯片 Mac 桌面构建使用 whisper.cpp 和 Metal；CPU 后端使用 faster-whisper 的 int8 推理。 |
| 微信公众号**文章** | 提取可访问的正文、署名、日期及支持的内嵌图片，导出 Markdown 和 JSON。微信视频号、企业微信直播小程序目前没有内置适配器。 |

视频链接还可以选择「仅下载视频」或「转文字并下载视频」。平台改版、作品权限会影响可用性。进行中的直播和 DRM 保护媒体不在支持范围内。[B 站下载验证记录](docs/download-validation.md) · [公众号文章验证记录](docs/wechat-validation.md)

## 实现细节

- **三种导出共用同一份数据。** CLI 和网页任务调用同一条转换流水线。每个带时间戳的片段包含开始时间、结束时间和原文，分别可以渲染成 Markdown、SRT 和 JSON。[文档模型](src/mdeverything/models.py) · [导出实现](src/mdeverything/export.py)
- **可恢复的任务队列。** 本地 SQLite 保存任务记录；每次转换在独立工作进程里运行，可以取消，失败后也可以从历史记录重试。[任务生命周期](src/mdeverything/jobs.py)
- **模型就绪后，录音可以离线转录。** 语音模型固定上游版本，下载支持续传和校验。选配 Ollama 后可在完整原文旁生成单独标记的笔记；配置远程 Ollama 地址时，生成笔记所需的文字会发往该地址。[模型管理](src/mdeverything/speech_models.py) · [隐私与部署](SECURITY.md)

## 参与开发

```sh
uv run --extra dev python -m pytest
uv run --extra dev ruff check .
uv run --extra dev ruff format --check .
```

项目延续了 Video2Text 的工作流，桌面交互借鉴了 DownVid。欢迎提交能复现问题的小字幕文件或公开作品链接。[贡献指南](CONTRIBUTING.md) · [架构说明](docs/design.md) · [MIT 协议](LICENSE) · [第三方组件](THIRD_PARTY_NOTICES.md)
