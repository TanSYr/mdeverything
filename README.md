# mdeverything

**Turn videos and recordings into Markdown you can quote, with timestamps you can check.**

Paste a video link, drop a recording, or open a subtitle file. mdeverything looks for captions first and uses local Whisper when it needs to listen. Each timed conversion produces a readable transcript, an SRT subtitle file and structured JSON.

**English** · [简体中文](README.zh-CN.md) · [Play the interactive demo](https://tansyr.github.io/mdeverything/?lang=en) · [Run locally](#try-it) · [Example gallery](examples/README.md) · [Releases](https://github.com/TanSYr/mdeverything/releases)

**Download the desktop app** · [macOS · Apple Silicon](https://github.com/TanSYr/mdeverything/releases/download/v0.3.1/mdeverything-0.3.1-mac-arm64.dmg) · [macOS · Intel](https://github.com/TanSYr/mdeverything/releases/download/v0.3.1/mdeverything-0.3.1-mac-x64.dmg) · [Windows · x64](https://github.com/TanSYr/mdeverything/releases/download/v0.3.1/mdeverything-0.3.1-win-x64.exe)

![The local workspace converting the included subtitles and opening the resulting Markdown](docs/demo.gif)

## See what comes out

| Try this input | What to look for | Open the actual output |
| --- | --- | --- |
| [Mean vs. median · MP4](examples/latency/latency.mp4) | The clip has two subtitle tracks. Select Chinese and jump to **00:04** for the calculation that gives a mean of 40 ms. | [Markdown](examples/latency/document.md) · [SRT](examples/latency/document.srt) |
| [A field interview with rolling captions](examples/field-interview/field-interview.vtt) | Two submissions created two tickets. Find the original quote at **00:09** and see how the repeated interviewer prompt is deduplicated. | [Markdown](examples/field-interview/document.md) · [JSON](examples/field-interview/document.json) |
| [A voice memo with no captions](tests/fixtures/original-speech.wav) | Listen to the 11-second synthetic recording. The recognizer heard the project name as “MD everything” and the output preserves that reading. | [Markdown](examples/voice-note/document.md) · [SRT](examples/voice-note/document.srt) |

The examples include the inputs, commands and generated files, so you can rerun them and inspect the differences. [Reproduce the cases](examples/README.md)

## Try it

With [uv](https://docs.astral.sh/uv/) installed, launch the local workspace directly from GitHub:

```sh
uvx --python 3.11 --from git+https://github.com/TanSYr/mdeverything.git mde serve
```

Open **http://127.0.0.1:8765** and click **Try demo**. It runs an original subtitle file through the real converter. This first conversion needs no API key, FFmpeg or speech model.

Desktop installers include Python and FFmpeg. Open **Try demo** to convert the included subtitles. Speech weights download the first time you choose a model. macOS packages are ad-hoc signed and have no Apple notarization. The Windows installer is unsigned. [Installation guide](docs/installation.md) · [Checksums](https://github.com/TanSYr/mdeverything/releases/download/v0.3.1/SHA256SUMS)

### Convert from the terminal

```sh
git clone https://github.com/TanSYr/mdeverything.git
cd mdeverything
uv run --python 3.11 mde convert examples/demo.vtt -o notes
```

Open `notes/demo/document.md`. The same folder contains `document.srt` for your editor and `document.json` with the source, extraction method and timed segments. [Read the checked-in Markdown](examples/demo.md)

To transcribe the bundled voice memo, enable the speech dependencies and let the first run download the model:

```sh
uv run --python 3.11 --extra transcribe mde convert tests/fixtures/original-speech.wav --language en --model base -o notes
```

For links or media containers, install FFmpeg with `ffprobe`. The Python edition can also enable the optional Chromium runtime for Douyin. [Runtime setup](docs/installation.md)

### Resume a batch

Put one file path or video URL per line in `inputs.txt`. Use the same command after an interruption:

```sh
uv run --extra transcribe mde convert --batch inputs.txt --resume -o notes
```

Completed items are reused after their exported files pass SHA-256 verification. An edited export, a changed local input or different conversion options trigger a fresh output directory. An interrupted recording starts again from the beginning of that recording. [Batch resume details](docs/batch-resume.md)

## How a link becomes a document

| Source | Extraction route |
| --- | --- |
| YouTube and other supported video pages | yt-dlp looks for manual or automatic captions in the requested language. When usable captions are missing, mdeverything downloads audio and transcribes locally. YouTube and Bilibili timestamps link back to playback. |
| Bilibili BV links | A dedicated adapter checks captions, tries alternate audio CDN addresses, verifies byte ranges and decodes the completed audio. yt-dlp provides a second route when the adapter cannot download. |
| Public Douyin videos | If yt-dlp reports HTTP 403, fresh cookies or an unsupported Douyin URL, the worker tries the official public player in an isolated guest browser. A combined video-and-text job reuses its saved MP4. |
| Local video, audio, SRT and VTT | Read an embedded text track or parse the subtitle file. For audio, the Apple Silicon desktop build uses whisper.cpp with Metal; the CPU backend uses faster-whisper with int8 inference. |
| WeChat public **articles** | Extract the formatted body, byline, date and supported inline images when available. Export Markdown and JSON. WeChat Channels and WeCom mini-program recordings have no built-in adapter. |

The workspace also offers **Video only** and **Transcript and video** for video links. Availability depends on the source and its access rules. Ongoing live streams and DRM-protected media are outside the supported inputs. [Bilibili download verification](docs/download-validation.md) · [Article extraction verification](docs/wechat-validation.md)

## Under the hood

- **One document model.** The CLI and web worker use the same pipeline and exporters. A timed segment carries its start, end and text. Markdown renders it for reading, SRT for editing and JSON for downstream tools. [Document schema](src/mdeverything/models.py) · [Exporters](src/mdeverything/export.py)
- **A queue that survives a restart.** A local SQLite database tracks jobs. Each active conversion runs in its own worker process, so you can cancel it or retry a failed job from the library. [Job lifecycle](src/mdeverything/jobs.py)
- **Offline recordings after setup.** Model downloads are resumable and verified against pinned revisions. Optionally run Ollama to add labeled notes alongside the full transcript. A remote Ollama endpoint receives the text you ask it to process. [Model management](src/mdeverything/speech_models.py) · [Privacy and deployment](SECURITY.md)

## Development

```sh
uv run --extra dev python -m pytest
uv run --extra dev ruff check .
uv run --extra dev ruff format --check .
```

The project grew out of Video2Text and credits DownVid for the desktop workflow inspiration. Issues with a small reproducible subtitle or a public video URL help improve the next adapter. [Contributing](CONTRIBUTING.md) · [Architecture](docs/design.md) · [MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
