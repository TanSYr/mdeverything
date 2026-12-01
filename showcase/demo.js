"use strict";

const cases = {
  latency: {
    type: "video",
    file: "examples/latency/latency.mp4",
  },
  "voice-note": {
    type: "audio",
    file: "tests/fixtures/original-speech.wav",
  },
  "field-interview": {
    type: "text",
    file: "examples/field-interview/field-interview.vtt",
  },
};

const copy = {
  en: {
    pageTitle: "Examples · mdeverything",
    description: "Play original examples, inspect timestamped transcripts and download the exact Markdown exported by mdeverything.",
    languageMenu: "Interface language",
    headline: "Media to",
    intro: "Explore three real exports. Select a timestamp to play the video or audio, or compare the subtitle file with its transcript.",
    examples: "Examples",
    videoTab: "Captioned video",
    audioTab: "Voice note",
    textTab: "Rolling subtitles",
    source: "Source",
    output: "Export",
    transcript: "Transcript",
    guide: "Reproduce the examples ↗",
    loading: "Loading example…",
    error: "This example could not load. Choose it again to retry.",
    downloadSource: "Download source",
    downloadMarkdown: "Download Markdown ↓",
    playFrom: (stamp) => "Play from " + stamp,
    cases: {
      latency: {
        title: "One slow request",
        method: "Embedded captions · Chinese",
        hint: "Jump to 00:04 for the mean of eight requests. This export uses the video’s Chinese subtitle track. The source MP4 also includes an English track.",
      },
      "voice-note": {
        title: "A spoken project note",
        method: "Local Whisper · English",
        hint: "Play the opening line and listen for the project name. The English transcript preserves Whisper’s spelling, “MD everything”.",
      },
      "field-interview": {
        title: "A field interview",
        method: "Rolling WebVTT · Chinese",
        hint: "Compare the first two cues in the source file with the opening line of the Chinese transcript. The repeated question appears once in the export.",
      },
    },
  },
  zh: {
    pageTitle: "案例演示 · mdeverything",
    description: "播放原创示例，对照带时间戳的逐字稿，下载 mdeverything 实际导出的 Markdown。",
    languageMenu: "界面语言",
    headline: "把影音变成",
    intro: "看三份实际导出。点击时间戳，从对应位置播放视频或录音；也可以对照原始字幕，查看整理后的逐字稿。",
    examples: "选择案例",
    videoTab: "带字幕的视频",
    audioTab: "语音备忘",
    textTab: "滚动字幕",
    source: "原始素材",
    output: "导出结果",
    transcript: "逐字稿",
    guide: "复现这些案例 ↗",
    loading: "正在加载案例…",
    error: "案例加载失败，请再点一次这个案例重试。",
    downloadSource: "下载原始素材",
    downloadMarkdown: "下载 Markdown ↓",
    playFrom: (stamp) => "从 " + stamp + " 开始播放",
    cases: {
      latency: {
        title: "一次慢请求",
        method: "提取内嵌字幕 · 中文",
        hint: "跳到 00:04，看八次请求的平均耗时怎么算。这份导出使用中文字幕轨，原始 MP4 同时包含英文字幕轨。",
      },
      "voice-note": {
        title: "一段关于项目的语音备忘",
        method: "本地 Whisper 转录 · 英文",
        hint: "听听第一句里的项目名。英文逐字稿保留了 Whisper 实际识别出的拼写“MD everything”。",
      },
      "field-interview": {
        title: "地铁里的一次重复提交",
        method: "整理 WebVTT 滚动字幕 · 中文",
        hint: "把原字幕前两段和中文逐字稿的开头对照。连续显示两次的提问，在导出稿里只出现一次。",
      },
    },
  },
};

const languageKey = "mdeverything-gallery-language";
const guideBase = "https://github.com/TanSYr/mdeverything/blob/main/examples/";
function preferredLanguage() {
  const requested = new URL(location.href).searchParams.get("lang");
  if (requested === "zh" || requested === "en") return requested;
  try {
    const saved = localStorage.getItem(languageKey);
    if (saved === "zh" || saved === "en") return saved;
  } catch {
    // Browsers may disable local storage.
  }
  for (const locale of navigator.languages || [navigator.language]) {
    const primary = locale.toLowerCase().split("-")[0];
    if (primary === "zh" || primary === "en") return primary;
  }
  return "en";
}
const el = (id) => document.getElementById(id);
let language = preferredLanguage();
let activeCase = "latency";
let loadMessage = "loading";
let generation = 0,
  documentData,
  markdown,
  media,
  raw = false;
function link(text, href, download = false) {
  const a = document.createElement("a");
  a.textContent = text;
  a.href = href;
  if (download) a.download = "";
  return a;
}
function updateCaseCopy() {
  const strings = copy[language].cases[activeCase];
  for (const key of ["title", "method", "hint"]) el(key).textContent = strings[key];
}
function localize() {
  const strings = copy[language];
  document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
  document.title = strings.pageTitle;
  document.querySelector('meta[name="description"]').content = strings.description;
  for (const node of document.querySelectorAll("[data-copy]"))
    node.textContent = strings[node.dataset.copy];
  for (const node of document.querySelectorAll("[data-label]"))
    node.setAttribute("aria-label", strings[node.dataset.label]);
  for (const button of document.querySelectorAll("[data-language]"))
    button.setAttribute("aria-pressed", button.dataset.language === language);
  for (const time of el("preview").querySelectorAll("button.stamp"))
    time.setAttribute("aria-label", strings.playFrom(time.textContent));
  el("home").href = "./?lang=" + language;
  el("guide").href = guideBase + (language === "zh" ? "README.zh-CN.md" : "README.md");
  if (!documentData) el("preview").textContent = strings[loadMessage];
  updateCaseCopy();
}
for (const button of document.querySelectorAll("[data-language]")) {
  button.onclick = () => {
    language = button.dataset.language;
    const url = new URL(location.href);
    url.searchParams.set("lang", language);
    history.replaceState(null, "", url);
    try {
      localStorage.setItem(languageKey, language);
    } catch {
      // The shareable URL retains this choice when storage is unavailable.
    }
    localize();
  };
}
async function file(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error("Example file unavailable");
  return r;
}
function updateTime() {
  if (!media) return;
  const t = media.currentTime;
  el("preview")
    .querySelectorAll(".cue")
    .forEach((node, i) => {
      const s = documentData.segments[i];
      node.classList.toggle("active", t >= s.start && t < s.end);
    });
}
function render() {
  el("raw").setAttribute("aria-pressed", raw);
  el("read").setAttribute("aria-pressed", !raw);
  if (!documentData) return;
  const preview = el("preview");
  preview.replaceChildren();
  if (raw) {
    const pre = document.createElement("pre");
    pre.lang = documentData.language;
    pre.textContent = markdown;
    preview.append(pre);
    return;
  }
  for (const segment of documentData.segments) {
    const row = document.createElement("div");
    row.className = "cue";
    const time = document.createElement(media ? "button" : "span");
    time.className = "stamp";
    const t = Math.floor(segment.start);
    time.textContent =
      String(Math.floor(t / 60)).padStart(2, "0") +
      ":" +
      String(t % 60).padStart(2, "0");
    if (media) {
      time.setAttribute("aria-label", copy[language].playFrom(time.textContent));
      time.onclick = () => {
        media.currentTime = segment.start;
        media.play().catch(() => {});
      };
    }
    const text = document.createElement("span");
    text.lang = documentData.language;
    text.textContent = segment.text;
    row.append(time, text);
    preview.append(row);
  }
  updateTime();
}
async function select(id) {
  const revision = ++generation,
    item = cases[id],
    base = "examples/" + id + "/";
  if (media) media.pause();
  media = null;
  documentData = null;
  activeCase = id;
  loadMessage = "loading";
  for (const button of el("cases").querySelectorAll("button"))
    button.setAttribute("aria-pressed", button.dataset.id === id);
  updateCaseCopy();
  for (const name of ["material", "downloads", "source-links"])
    el(name).replaceChildren();
  el("preview").textContent = copy[language].loading;
  try {
    const [doc, md, captionSource] = await Promise.all([
      file(base + "document.json").then((r) => r.json()),
      file(base + "document.md").then((r) => r.text()),
      item.type === "text" ? file(item.file).then((r) => r.text()) : "",
    ]);
    if (revision !== generation) return;
    documentData = doc;
    markdown = md;
    if (item.type === "text") {
      const pre = document.createElement("pre");
      pre.lang = doc.language;
      pre.textContent = captionSource;
      el("material").append(pre);
    } else {
      media = document.createElement(item.type);
      media.controls = true;
      media.preload = "metadata";
      if (item.type === "video") {
        media.playsInline = true;
        media.poster = base + "preview.png";
      }
      media.src = item.file;
      media.ontimeupdate = updateTime;
      el("material").append(media);
    }
    const source = link(copy[language].downloadSource, item.file, true);
    source.dataset.copy = "downloadSource";
    el("source-links").append(source);
    for (const ext of ["md", "srt", "json"]) {
      const download = link(ext.toUpperCase(), base + "document." + ext, true);
      if (ext === "md") {
        download.dataset.copy = "downloadMarkdown";
        download.textContent = copy[language].downloadMarkdown;
      }
      el("downloads").append(download);
    }
    render();
  } catch {
    if (revision === generation) {
      loadMessage = "error";
      el("preview").textContent = copy[language].error;
    }
  }
}
el("cases").addEventListener("click", (e) => {
  if (e.target.dataset.id) select(e.target.dataset.id);
});
el("read").onclick = () => {
  raw = false;
  render();
};
el("raw").onclick = () => {
  raw = true;
  render();
};
localize();
select(activeCase);
