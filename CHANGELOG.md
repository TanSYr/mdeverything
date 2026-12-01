# Changelog

## 0.3.1

- Switch between English and Chinese in the public gallery and reproduction guides.
- Retain the exact hash-verified PyAV build recipe after its upstream tag disappeared. Target macOS 14 when building the bundled FFmpeg.
- Ad-hoc sign the macOS app and verify its signature and frozen conversion engine from the mounted DMG.

## 0.3.0

- Resume CLI batches with `mde convert --resume`. Reuse completed exports after checking the source, options and output digests.
- Explore three reproducible examples with original media, timestamped Markdown, SRT and JSON in the browser gallery.

## 0.2.7

- Automatically fall back to the official public Douyin player for video and transcript jobs.


## 0.2.6 — local build

- Accept local audio/video uploads up to 2 GiB per file, with a single workspace copy.

## 0.2.5 — local build

- Video-only jobs download an MP4 without transcription, notes, or model setup.

## 0.2.4 — local build

- Optionally keep an MP4 from video URLs. Saved videos can be exported even if the transcript is still running or fails.

## 0.2.3 — local build

- Apple Silicon desktop runs local Whisper with Metal. Embedded text subtitle tracks in supported containers take priority over speech recognition.


## 0.2.2 — local candidate

Adds a dedicated WeChat public-article adapter before video routing. Keeps title, author, publisher, publication time, formatted body and bounded embedded raster images. Article preview and Markdown/JSON export need no speech model; SRT is explicitly unavailable for articles. Error/captcha pages are not accepted as article bodies. Existing video paths and timed exports remain compatible.

## 0.2.1 — local candidate

Adds an independent public Bilibili BV-page adapter alongside yt-dlp. Captions remain first; audio uses validated HTTP byte ranges, primary/backup CDN candidates and optional OS curl HTTP/1.1 fallback. Downloads must decode as audio with expected duration before transcription. CLI-provided cookies are scoped to Bilibili API requests. No browser cookie scraping or third-party parsing service. Other platforms keep the existing yt-dlp path.

## 0.2.0 — 2026-10-23

Desktop preview for macOS arm64/x64 and Windows x64. Electron shell, frozen Python engine, embedded faster-whisper, FFmpeg and Node. No system Python required. Speech models download on demand with real progress, resumable partial files, integrity checks and a shared offline cache. Adds model management, persistent desktop preferences, session-token isolation, native export saves and multi-platform installer builds.

Initial desktop packages are unsigned/not notarized. Model setup requires access to Hugging Face; optional Ollama notes still need a separate installation. CPU transcription only, no automatic application updater.

## 0.1.0 — 2026-10-23

Initial alpha: local web workspace and CLI for converting video/audio/subtitles into timestamped Markdown, SRT and JSON. Includes captions-first yt-dlp integration, optional local faster-whisper transcription, persistent task queue, cancellation/retry, safe document preview, English/Chinese UI, an original demo, optional Ollama notes, Docker source build and cross-platform CI.

Known limits: no native desktop installer, playlist expansion, OCR, translation, diarization, PDF/web conversion or public multi-user hosting. Live site compatibility remains dependent on yt-dlp and platform policies.
