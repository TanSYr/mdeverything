# Product and architecture

mdeverything turns videos into documents you own. Its first release deliberately focuses on video, audio, and subtitles. “Everything” is a direction, not a claim that every URL or file type works.

## Why this exists

Video2Text established the local download → audio → faster-whisper workflow. DownVid demonstrates the value of making yt-dlp accessible through a coherent interface, dependency guidance and well-presented open-source documentation. mdeverything builds an independent implementation around the resulting document: source, timestamps, chapters, complete transcript and optional local AI notes.

## v0.1 contract

- Paste individual video URLs (batch up to 20), or upload a local media/subtitle file.
- Prefer captions in the requested language; use local speech recognition when unavailable. Auto language prefers original/manual captions. Language selection controls transcription, not translation.
- Preserve evidence: timestamped transcript and available source chapters. Never replace transcript with a summary.
- Export self-contained Markdown, SRT and JSON. No image dependencies.
- Local browser workspace and CLI share the same conversion pipeline. No account or paid API key.
- Optional Ollama notes are explicitly generated, may contain errors, and cannot change the underlying transcript. Long transcripts are processed in bounded chunks.
- Durable single-worker queue, honest stage updates, cancellation, retry and searchable history.

## Modules

`models` is the document contract. `subtitles` parses and deduplicates rolling captions. `pipeline` resolves input, obtains captions or audio and transcribes. `export` emits portable outputs. `notes` is the optional local generation adapter. `worker` is an isolated process per job, allowing cancellation to terminate model work. `jobs` persists jobs and supervises the worker. `api` serves only the workspace and generated artifacts. `cli` exposes conversion and local serving.

Data flows from URL/upload → job request → worker → document model → exports. The UI reads job state and documents; it never receives arbitrary filesystem access. SQLite and job files are stored in the user-selected data directory. Uploads and intermediate media stay local and can be deleted with the job.

## Boundaries

Desktop installers wrap the local API in a sandboxed Electron window and bundle a PyInstaller engine plus media runtimes. No OCR, diarization, translation or PDF support. No hosted public multi-user service. yt-dlp platform support changes over time; authenticated content may need a user-provided cookies file via CLI. No bundled credentials, signing helpers, browser scraping fallback, telemetry or tracking. Models require an initial download. Docker is provided as a source build, not an already-published registry image.


## Desktop and speech setup (0.2)

Electron owns one engine process and one window. A random loopback port and session token isolate the API; the token is injected by the main process for the exact local origin, not exposed in URLs. Renderer Node access is disabled, context isolation/sandbox are enabled, and external links leave the application. Closing the application closes the engine stdin; its lifespan stops job and model workers. Frozen workers re-enter the same executable with explicit dispatch flags.

`speech_models` installs a fixed catalog of upstream models at pinned commits. Downloads resume into partial files, verify SHA-256 (LFS) or Git blob hashes, then atomically become available. A cross-process file lock prevents simultaneous downloads of the same model. Jobs and optional setup downloads share this cache. No model host is contacted when a complete cached model exists. `model_downloads` supervises the setup subprocess; model setup never imports inference libraries into the web server. The UI distinguishes speech engine installation from downloaded weights. Interrupted downloads retain partial data and can resume.

Desktop preferences are stored through validated local API settings because the loopback port changes between launches. Source-edition browser preferences remain in localStorage. Documents/uploads and models are outside the installed application so upgrades preserve them. Initial desktop packages are unsigned and not notarized; do not describe them as warning-free installation.

## Independent Bilibili downloads (0.2.1)

`bilibili` resolves standard BV video pages and explicit `?p=N` parts through Bilibili public web metadata/player APIs. It checks requested-language captions before obtaining DASH audio. This adapter is independent of yt-dlp. If its download fails, `pipeline` tries the existing yt-dlp route; transcription/model failures do not trigger another download. Other sites and Bilibili short links still use yt-dlp.

Audio transfer validates each contiguous 1 MiB HTTP range and the stable total size before atomic publication. It tries API-provided primary/backup CDN URLs without appending partial bytes from different candidates. HTTPX falls back to OS curl with HTTP/1.1 when requests fail; a working curl transport is reused for that host. Curl is optional (macOS `/usr/bin/curl`, Windows `%SystemRoot%/System32/curl.exe`, otherwise PATH). No extra binary is downloaded. Both transports have size/time bounds and refuse automatic redirects; only explicit Bilibili/CDN HTTPS hosts are accepted. Missing curl or unavailable CDNs produces a real failure, never a synthetic success.

Complete media must decode as audio and cover its expected duration before Whisper runs. Signed URLs and cookies are not exposed in subprocess arguments or normal errors. Explicit CLI cookie files are scoped to the Bilibili API, never CDN requests. App credentials are not extracted from browsers. Closing/cancelling the worker also kills its curl child using the existing process-tree handling.

Design references: [Download Anything Bilibili driver](https://github.com/nengong/download-anything/blob/f3db92847c14245ee9afae881ecb307e27d8d829/drivers/social/bilibili.py), [its HTTP/curl fetcher](https://github.com/nengong/download-anything/blob/f3db92847c14245ee9afae881ecb307e27d8d829/core/fetcher.py), and [Lux Bilibili adapter](https://github.com/iawia002/lux/blob/master/extractors/bilibili/bilibili.go). Independently implemented; not vendored. DA also has TV-client paths; these are not implemented here.


## WeChat public articles (0.2.2)

The `wechat` adapter handles `mp.weixin.qq.com/s` links before video routing. It requests public article HTML using a browser user agent, with a single `scene=1` alternative if needed, preserving original parameters/source. Requests are HTTPS-only, time/size bounded and manually follow at most three same-host redirects. No browser login state or third-party parsing service is used. Missing/empty article bodies are errors, never transcripts.

BeautifulSoup selects `#js_content` and source metadata; markdownify converts sanitized structure. Active HTML is discarded, links only retain HTTP(S), and images are fetched only from explicit WeChat CDN hosts. PNG/JPEG/GIF/WebP are embedded as data URIs (3 MiB per image, 15 MiB total, 64 images and a bounded processing window); unavailable images get text placeholders and warnings. The UI uses text nodes and validated data-image elements, with the existing CSP unchanged.

`Document.body_markdown` distinguishes articles from timed transcripts. Optional author/publisher/published_at fields have backward-compatible defaults. Articles export Markdown and JSON, never fabricated timestamps or SRT. Old video jobs remain readable. Optional local notes use article text without embedded image bytes. This does not transcribe article-embedded audio/video, bypass WeChat verification, or add arbitrary website conversion.
