# 案例集

[English](README.md) · **简体中文** · [打开交互演示](https://tansyr.github.io/mdeverything/?lang=zh)

用桌面版打开表中的素材，或安装 CLI 后，在仓库根目录运行下面的命令。每个案例都附原始文件，以及 mdeverything 实际导出的 Markdown、SRT 和 JSON。

| 原始素材 | 可以验证什么 | 实际导出 |
| --- | --- | --- |
| [带双语字幕的性能小课 · MP4](latency/latency.mp4) | 选中文字幕，跳到 00:04 核对平均耗时的计算。也可以选择英文字幕轨。 | [Markdown](latency/document.md) · [SRT](latency/document.srt) · [JSON](latency/document.json) |
| [地铁里的一次重复提交 · WebVTT](field-interview/field-interview.vtt) | 一段虚构的访谈记录了网络中断时的体验。00:09 可以找到受访者提到两张工单的原话。 | [Markdown](field-interview/document.md) · [SRT](field-interview/document.srt) · [JSON](field-interview/document.json) |
| [没有字幕的语音备忘 · WAV](../tests/fixtures/original-speech.wav) | 听开头的项目名，再看 Whisper 实际把它拼成了什么。 | [Markdown](voice-note/document.md) · [SRT](voice-note/document.srt) · [JSON](voice-note/document.json) |

## 选择视频中的字幕轨

![七次请求分别耗时 20 毫秒，第八次耗时 180 毫秒](latency/preview.png)

这段 12 秒的无声视频内含中英文两条字幕轨。00:04 的图表展示平均耗时 40 毫秒的计算过程，00:08 切换到中位数 20 毫秒。可以在桌面版把转录语言设置为中文，或用下面两条命令分别导出中英文。读取内嵌字幕需要 FFmpeg 和 ffprobe，桌面构建已包含两者。

```sh
mde convert examples/latency/latency.mp4 --language zh -o ./notes/zh
mde convert examples/latency/latency.mp4 --language en -o ./notes/en
```

打开 `notes/zh/latency/document.md`，在 **00:00:04** 可以读到「总耗时是 320 毫秒，除以八次请求，平均耗时是 40 毫秒。」导出的 JSON 记录了 `method: "captions"` 和三个带时间戳的片段。

## 从访谈结论找到受访者原话

```sh
mde convert examples/field-interview/field-interview.vtt --language zh -o ./notes
```

访谈员问「你在地铁里提交报修单时，看到了什么？」原始 WebVTT 在相邻的两段滚动字幕中重复显示这句提问，导出后只保留一次。搜索「两张工单」可以定位到 **00:00:09**，再到 JSON 中查看这句原话的起止时间。这个案例只需基础安装，可以离线复现。

## 在本机转录录音

```sh
mde convert tests/fixtures/original-speech.wav --language en --model base -o ./notes
```

这段 11 秒的英文合成录音专为本项目制作。首次运行时可能需要下载 Base 模型。仓库中的原始导出使用 Apple 芯片 Mac 的 Metal 后端和已缓存的 Base 模型。Whisper 把开头的项目名“mdeverything”识别为“MD everything”，导出文件保留了这一结果。不同后端或模型的措辞、分段边界可能略有差异。[录音原稿](../tests/fixtures/README.md)

视频、访谈及录音原稿均为本项目原创示例，采用仓库的 [MIT 许可](../LICENSE)。图表使用模拟耗时，访谈人物为虚构角色。
