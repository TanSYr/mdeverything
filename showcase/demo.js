"use strict";

const cases = {
  latency: {
    title: "One slow request",
    method: "Embedded captions · Chinese",
    type: "video",
    file: "examples/latency/latency.mp4",
  },
  "voice-note": {
    title: "A spoken project note",
    method: "Local Whisper · English",
    type: "audio",
    file: "tests/fixtures/original-speech.wav",
  },
  "field-interview": {
    title: "A field interview",
    method: "Rolling WebVTT · Chinese",
    type: "text",
    file: "examples/field-interview/field-interview.vtt",
  },
};
const el = (id) => document.getElementById(id);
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
      time.setAttribute("aria-label", "Play from " + time.textContent);
      time.onclick = () => {
        media.currentTime = segment.start;
        media.play().catch(() => {});
      };
    }
    row.append(time, document.createTextNode(segment.text));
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
  for (const button of el("cases").querySelectorAll("button"))
    button.setAttribute("aria-pressed", button.dataset.id === id);
  el("title").textContent = item.title;
  el("method").textContent = item.method;
  for (const name of ["material", "downloads", "source-links"])
    el(name).replaceChildren();
  el("preview").textContent = "Loading example…";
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
    el("source-links").append(link("Download source", item.file, true));
    for (const ext of ["md", "srt", "json"])
      el("downloads").append(
        link(
          ext === "md" ? "Download Markdown ↓" : ext.toUpperCase(),
          base + "document." + ext,
          true,
        ),
      );
    render();
  } catch {
    if (revision === generation)
      el("preview").textContent =
        "This example could not load. Choose it again to retry.";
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
select("latency");
