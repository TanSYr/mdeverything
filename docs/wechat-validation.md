# WeChat article validation — 2026-11-22

Local candidate: 0.2.2, macOS arm64. Windows and Intel macOS installers were not rebuilt or validated for this candidate.

- 88 Python tests passed, including article routing without yt-dlp/Whisper, body and metadata extraction, source links, embedded images, active HTML removal, missing-body/error-page rejection, untrusted host and cross-host redirect rejection, transfer size limits, image response validation, and article-only Markdown/JSON export. Existing video tests passed.
- Ruff checks/formatting and source/wheel builds passed. Electron's two security tests passed.
- Browser article checks verified eight decoded images, safe rendering, Markdown/JSON downloads, unavailable SRT, and desktop/390px layouts. The existing real demo/upload/export browser smoke also passed. Screenshots were visually inspected.
- The supplied public article was fetched without browser credentials. All 63 nontrivial source text nodes were found in the converted body; eight images were embedded, with no missing-image warnings. The original article and its media are not committed to this repository.
- The frozen engine passed native dependency and minimal-PATH smoke checks. After upgrading the installed application while idle, a real URL job ran through its authenticated queue and frozen worker, saved the article in the user's document library, and downloaded the Markdown through the native application download flow. All eight images decoded in the installed app and no renderer errors occurred. Version 0.2.2 was verified and existing data/preferences were retained.

This checks extraction and portability, not the factual accuracy of claims made in the article. Support is scoped to readable WeChat public article pages; it does not add arbitrary website extraction or bypass access verification.
