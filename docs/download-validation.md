# Bilibili fallback validation — 2026-11-22

Scope: local 0.2.1 candidate, macOS arm64. This record is not a claim that every Bilibili video or every supported website works. Windows and Intel macOS packages were not rebuilt or tested for this candidate in this session.

## Deterministic checks

- Python: 71 tests passed, including independent parsing, part selection, caption language and chapter retention, API-only cookie scope, private curl configuration, invalid host rejection, range continuity/size checks, slow-transfer deadline, CDN failover after invalid media, missing speech dependency guidance, and avoiding re-download on model errors.
- Ruff checks and formatting passed; wheel and source distribution built.
- Electron security tests: 2 passed.
- Browser smoke, model settings, and preferences checks passed, including desktop and 390px layouts.

## Live provider check

A public Bilibili video was resolved independently of yt-dlp. Initial audio/CDN candidates failed; a later API-provided candidate completed using range transfers. The complete 245.366-second audio passed byte-range validation and full PyAV decoding. The frozen desktop engine then transcribed that downloaded file with the locally cached Small model: 95 segments, final timestamp 245.21 seconds, with Markdown/SRT/JSON exports. These were separate download and transcription checks using the same complete audio file. No transcript, media, signed CDN URLs, or cookies are included in this repository.

## Packaged application

The rebuilt native engine passed dependency self-checks and the minimal-PATH smoke test without a developer Python on PATH: authenticated API, subtitle conversion, export, and graceful parent shutdown. The packaged Electron application passed sandbox, clipboard, document export, and native save-dialog checks; its screenshot was visually inspected. The installed application was updated while idle and reopened through the existing desktop shortcut. Version 0.2.1, its running engine, and retained Chinese/Small preferences were verified. Models and history remain in the existing user-data directory.

The locally rebuilt macOS arm64 DMG is an unsigned preview. Public v0.2.0 assets do not contain this change. Provider availability remains dependent on the current link, network, and platform access rules.
