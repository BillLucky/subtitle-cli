import { readProjectRecord, writeProjectRecord } from "./project-store.js";
import { customerProfiles } from "./profiles.js";
import { reviewPanel } from "./review.js";
import { timingTools } from "./timing.js";

const $ = (id) => document.getElementById(id);
const media = $("media");
const list = $("cue-list");
const form = $("inspector");
const icons = {
  wave: '<path d="M2 12h3l2-5 3 11 3-14 3 12 2-4h4"/>',
  folder: '<path d="M3 6h6l2 2h10l-2 12H3zM3 6V4h6l2 2h8v2"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4"/>',
  keyboard: '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.01m4 0h.01m4 0h.01m4 0h.01M6 13h.01m4 0h.01m4 0h.01m4 0h.01M8 16h8"/>',
  video: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9 5 3-5 3z"/>',
  play: '<path d="m8 5 12 7-12 7z" fill="currentColor" stroke="none"/>',
  pause: '<path d="M9 5v14m6-14v14" stroke-width="3"/>',
  previous: '<path d="M7 5v14m11-13-8 6 8 6z"/>',
  next: '<path d="M17 5v14M6 6l8 6-8 6z"/>',
  repeat: '<path d="M17 3l4 4-4 4m4-4H7a4 4 0 0 0-4 4m4 10-4-4 4-4m-4 4h14a4 4 0 0 0 4-4"/>',
  fullscreen: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
  locate: '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
  search: '<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 4 4"/>',
  replace: '<path d="M4 8h14m-3-3 3 3-3 3m5 5H6m3-3-3 3 3 3"/>',
  undo: '<path d="m9 5-5 5 5 5m-5-5h11a5 5 0 0 1 0 10h-3"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
};
function icon(name) {
  return '<svg viewBox="0 0 24 24" aria-hidden="true">' + icons[name] + '</svg>';
}
document.querySelectorAll("[data-icon]").forEach((node) => node.insertAdjacentHTML("afterbegin", icon(node.dataset.icon)));

let project = { id: "", title: "", cues: [] };
let reviewState = { comments: [], revisions: [] };
let launchMedia;
let cues = [];
let reviewed = new Set();
let flags = [];
let shown = [];
let selected = -1;
let active = -1;
let filter = "all";
let follow = true;
let dirty = false;
let undo = [];
let glossary = [];
let confirmChange;
let timingDrag;
let qualityProfile = "general";
let qualityReport;
let qualityRevision = 0;
let qualityRequest;
let qualityRows = [];
let reviewFilter;
let splitRequest = 0;
const HISTORY_LIMIT = 40;
let waveform = [];
let waveRate = 8;
let virtualTime = 0;
let tileStart = 0;
let mediaRevision = 0;
let objectUrl = "";
let toastTimer;

const storageKey = () => "subtitle-studio:" + (project.storageSlot || project.id);
let launchKey = "";
const formatTime = (ms, precise = false) => {
  ms = Math.max(0, Math.floor(ms || 0));
  const h = Math.floor(ms / 3600000);
  const m = Math.floor(ms / 60000) % 60;
  const s = Math.floor(ms / 1000) % 60;
  const pad = (number, width = 2) => String(number).padStart(width, "0");
  if (precise) return pad(h) + ":" + pad(m) + ":" + pad(s) + "." + pad(ms % 1000, 3);
  return (h ? pad(h) + ":" : "") + pad(m) + ":" + pad(s);
};

function parseTime(input) {
  const value = input.trim().replace(",", ".");
  if (/^\d+(?:\.\d{1,3})?$/.test(value)) return Math.round(Number(value) * 1000);
  const parts = value.split(":");
  if (parts.length < 2 || parts.length > 3 || !parts.slice(0, -1).every((part) => /^\d+$/.test(part))) return NaN;
  const seconds = parts.pop();
  const minutes = Number(parts.pop());
  if (!/^\d{1,2}(?:\.\d{1,3})?$/.test(seconds) || Number(seconds) >= 60 || minutes >= 60 && parts.length) return NaN;
  return Math.round(((Number(parts[0]) || 0) * 3600 + minutes * 60 + Number(seconds)) * 1000);
}

function duration() {
  return Number.isFinite(media.duration) ? Math.round(media.duration * 1000) : (cues.at(-1)?.end || 0);
}
function time() {
  return media.hasAttribute("src") ? media.currentTime * 1000 : virtualTime;
}
function cueAt(ms) {
  let lo = 0, hi = cues.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (cues[mid].start <= ms) lo = mid + 1;
    else hi = mid;
  }
  return lo && ms < cues[lo - 1].end ? lo - 1 : -1;
}
function width(text) {
  let count = 0;
  for (const char of text) {
    if (!/\p{Mark}/u.test(char)) count += /[\p{Script=Han}\p{Script=Hangul}\p{Script=Hiragana}\p{Script=Katakana}\u3000-\u303f\uff01-\uff60]/u.test(char) ? 2 : 1;
  }
  return count;
}
function assess(cue) {
  const notes = [];
  for (const [lang, label] of [["en", "English"], ["zh", "Chinese"]]) {
    const lines = cue[lang].split("\n");
    if (lines.length > 2 || lines.some((line) => width(line) > 42)) notes.push(label + " line length");
    if (width(lines.join("")) * 1000 > 24 * (cue.end - cue.start)) notes.push(label + " reading speed");
  }
  if (cue.end - cue.start < 830) notes.push("Short display");
  if (cue.end - cue.start > 6500) notes.push("Long display");
  return notes;
}
function save() {
  try {
    localStorage.setItem(storageKey(), JSON.stringify({ cues, reviewed: [...reviewed], undo, glossary, qualityProfile }));
    $("save-status").textContent = "Saved in this browser";
  } catch {
    $("save-status").textContent = "Draft storage full";
    toast("Draft storage is unavailable. Export to keep your edits.");
  }
}
function toast(message, canUndo = false) {
  $("toast-text").textContent = message;
  $("toast-undo").hidden = !canUndo;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").hidden = true, 4200);
}
function el(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}
function ensureDraft() {
  if (!dirty) return true;
  $("edit-error").textContent = "Apply the edit first, or press Escape to discard this draft.";
  $("edit-error").hidden = false;
  return false;
}

function updateList() {
  const query = $("search").value.trim().toLocaleLowerCase();
  shown = cues.map((_, index) => index).filter((index) => {
    if (filter === "reviewed" && !reviewed.has(index)) return false;
    if (filter === "flagged" && (!flags[index].length || reviewed.has(index))) return false;
    const cue = cues[index];
    const cueNumber = String(index + 1);
    return !query || cueNumber === query.replace(/^#/, "") ||
      formatTime(cue.start, true).includes(query) || formatTime(cue.start).includes(query) ||
      (cue.en + "\n" + cue.zh).replace(/\s+/g, " ").toLocaleLowerCase().includes(query);
  });
  const flagged = flags.filter((notes, index) => notes.length && !reviewed.has(index)).length;
  $("cue-count").textContent = (query ? shown.length + " / " : "") + cues.length.toLocaleString();
  $("flag-count").textContent = flagged.toLocaleString();
  $("review-count").textContent = reviewed.size.toLocaleString();
  const scroll = list.scrollTop;
  const fragment = document.createDocumentFragment();
  for (const index of shown) {
    const cue = cues[index];
    const row = el("button", "cue-row" + (index === selected ? " selected" : "") + (index === active ? " now" : ""));
    row.type = "button";
    row.dataset.index = index;
    row.id = "cue-" + index;
    if (index === selected) row.setAttribute("aria-current", "true");
    const stamp = el("span", "cue-time", formatTime(cue.start, true));
    stamp.append(el("span", "", "#" + (index + 1)));
    const english = el("span", "cue-text", cue.en);
    const chinese = el("span", "cue-text zh", cue.zh);
    chinese.lang = "zh-Hans";
    const status = el("span", reviewed.has(index) ? "row-indicator reviewed" : flags[index].length ? "row-indicator" : "");
    status.title = reviewed.has(index) ? "Reviewed" : flags[index].join(" · ");
    row.append(stamp, english, chinese, status);
    fragment.append(row);
  }
  if (!shown.length) fragment.append(el("div", "list-empty", cues.length ? "No matching cues." : "Open subtitle files to begin."));
  list.replaceChildren(fragment);
  list.scrollTop = scroll;
}
function scrollCue(index) {
  const row = $("cue-" + index);
  if (!row) return;
  const offset = row.getBoundingClientRect().top - list.getBoundingClientRect().top;
  if (offset < 0 || offset + row.offsetHeight > list.clientHeight)
    list.scrollTop += offset - Math.max(0, (list.clientHeight - row.offsetHeight) / 3);
}
function populateInspector() {
  form.hidden = selected < 0;
  $("edit-error").hidden = true;
  dirty = false;
  $("apply").disabled = true;
  $("undo").disabled = !undo.length;
  if (selected < 0) return;
  const cue = cues[selected];
  $("merge-button").disabled = selected + 1 >= cues.length;
  $("split-button").disabled = cue.end - cue.start < 2;
  $("restore-button").hidden = !sourceCues(cue).length;
  $("inspector-title").textContent = "Cue " + (selected + 1);
  $("cue-flag").textContent = flags[selected].join(" · ");
  $("edit-en").value = cue.en;
  $("edit-zh").value = cue.zh;
  $("edit-start").value = formatTime(cue.start, true);
  $("edit-end").value = formatTime(cue.end, true);
  const checked = reviewed.has(selected);
  $("review").setAttribute("aria-pressed", String(checked));
  $("review").title = checked ? "Clear reviewed mark" : "Mark as reviewed";
  $("review").setAttribute("aria-label", $("review").title);
  updateMeters();
  timing.refresh();
  timing.refreshWords();
}
function updateMeters() {
  for (const lang of ["en", "zh"]) {
    const lines = $("edit-" + lang).value.split("\n");
    $("" + lang + "-meter").textContent = Math.max(...lines.map(width)) + " cols";
  }
}
function setSelection(index, { jump = true, scroll = true } = {}) {
  if (index < 0 || index >= cues.length || (index !== selected && !ensureDraft())) return;
  const previous = $("cue-" + selected);
  previous?.classList.remove("selected");
  previous?.removeAttribute("aria-current");
  if (index !== selected) {
    selected = index;
    populateInspector();
  }
  const row = $("cue-" + selected);
  row?.classList.add("selected");
  row?.setAttribute("aria-current", "true");
  if (jump) seek(cues[index].start + Math.min(25, (cues[index].end - cues[index].start) / 2));
  if (scroll) scrollCue(index);
  drawTimeline();
}
function step(direction) {
  if (!shown.length || !ensureDraft()) return;
  const position = shown.indexOf(selected);
  if (position < 0) {
    setSelection(direction < 0 ? shown.at(-1) : shown[0]);
    return;
  }
  setSelection(shown[Math.max(0, Math.min(shown.length - 1, position + direction))]);
}
function seek(ms) {
  const target = Math.max(0, Math.min(duration(), ms));
  if (media.hasAttribute("src") && media.readyState) media.currentTime = target / 1000;
  else virtualTime = target;
  refreshPlayback();
}
function updateMetadata() {
  const parts = [];
  if (project.mediaName) parts.push(project.mediaName);
  if (duration()) parts.push(formatTime(duration()));
  if (cues.length) parts.push("English + 简体中文");
  $("project-details").textContent = parts.join("  ·  ") || "Open a pair of subtitle files to start reviewing.";
  $("total-time").textContent = formatTime(duration());
  $("scrub").max = duration() / 1000;
  $("scrub").disabled = !duration();
  for (const id of ["play", "speed", "fullscreen", "loop"]) $(id).disabled = !media.hasAttribute("src");
  for (const id of ["prev", "next", "replace-button", "glossary-button"]) $(id).disabled = !cues.length;
}
function updateMedia(src, name, kind) {
  const revision = ++mediaRevision;
  media.pause();
  media.removeAttribute("poster");
  if (objectUrl) URL.revokeObjectURL(objectUrl);
  objectUrl = src?.startsWith("blob:") ? src : "";
  waveform = [];
  if (src) media.src = src;
  else { media.removeAttribute("src"); media.load(); }
  project.mediaName = name || "";
  $("stage-empty").hidden = Boolean(src);
  $("stage-play").hidden = !src;
  $("audio-backdrop").hidden = kind !== "audio";
  $("wave-status").textContent = src ? "Waveform unavailable" : "Attach media for playback";
  if (src === "/media") {
    $("wave-status").textContent = "Reading audio waveform…";
    fetch("/api/waveform").then((response) => response.json()).then((payload) => {
      if (revision !== mediaRevision) return;
      waveform = payload.peaks;
      waveRate = payload.rate;
      $("wave-status").textContent = waveform.length ? "Audio waveform" : "Waveform unavailable";
      drawTimeline();
    }).catch(() => {
      if (revision === mediaRevision) $("wave-status").textContent = "Waveform unavailable";
    });
  }
  timing.setSource(src, project.hasAlignment);
  updateMetadata();
  drawTimeline();
}
function attach(file) {
  if (!file) return;
  updateMedia(URL.createObjectURL(file), file.name, file.type.startsWith("audio/") || /\.(mp3|m4a|aac|wav|flac|ogg)$/i.test(file.name) ? "audio" : "video");
}
function openProject(payload) {
  project = payload;
  qualityProfile = typeof payload.profile === "object"
    ? profiles.register(payload.profile) : profiles.value(payload.profile);
  reviewState = { comments: payload.comments || [], revisions: payload.revisions || [] };
  reviewFilter = undefined;
  $("review-next").hidden = true;
  cues = payload.cues.slice();
  undo = [];
  glossary = payload.glossary || [];
  reviewed = new Set(payload.reviewed || []);
  $("save-status").textContent = "";
  try {
    const previous = JSON.parse(localStorage.getItem(storageKey()));
    if (Array.isArray(previous?.cues) && previous.cues.length > 0 && cues.length > 0) {
      cues = previous.cues;
      reviewed = new Set(previous.reviewed);
      undo = Array.isArray(previous.undo) ? previous.undo : [];
      glossary = Array.isArray(previous.glossary) ? previous.glossary : [];
      if (profiles.includes(previous.qualityProfile)) qualityProfile = previous.qualityProfile;
      if (previous.reviewState) reviewState = previous.reviewState;
      $("save-status").textContent = "Local draft restored";
    }
  } catch {
    toast("The saved draft could not be read.");
  }
  flags = cues.map(assess);
  selected = cues.length ? 0 : -1;
  active = -1;
  virtualTime = 0;
  tileStart = 0;
  $("search").value = "";
  setFilter("all");
  $("project-title").textContent = payload.title || "Subtitle Studio";
  $("export-button").disabled = !cues.length;
  $("quality-button").disabled = !cues.length;
  $("review-button").disabled = true;
  const currentKey = storageKey();
  if (cues.length) {
    readProjectRecord(currentKey).then((savedReview) => {
      if (project !== payload) return;
      if (savedReview) reviewState = savedReview;
      $("review-button").disabled = false;
    }).catch(() => {
      if (project === payload) $("review-button").disabled = false;
    });
  }
  profiles.refresh();
  invalidateQuality();
  $("loop").setAttribute("aria-pressed", "false");
  updateMedia(payload.media, payload.mediaName, /\.(mp3|m4a|aac|wav|flac|ogg)$/i.test(payload.mediaName || "") ? "audio" : "video");
  populateInspector();
  refreshPlayback();
}
function togglePlay() {
  if (!media.hasAttribute("src")) return;
  if (media.paused) media.play().catch(() => toast("This file could not play in the browser. Try MP4 with H.264/AAC, WebM, or MP3."));
  else media.pause();
}
function showPlayState() {
  const paused = media.paused;
  $("play").innerHTML = icon(paused ? "play" : "pause");
  $("play").setAttribute("aria-label", paused ? "Play" : "Pause");
  $("stage-play").hidden = !paused || !media.hasAttribute("src");
}
function refreshPlayback() {
  let position = time();
  if (!media.paused && !media.seeking && $("loop").getAttribute("aria-pressed") === "true" && selected >= 0) {
    const cue = cues[selected];
    if (position >= cue.end || position < cue.start - 80) {
      media.currentTime = cue.start / 1000;
      position = cue.start;
    }
  }
  $("current-time").textContent = formatTime(position);
  $("scrub").value = position / 1000;
  const index = cueAt(position);
  if (index !== active) {
    $("cue-" + active)?.classList.remove("now");
    active = index;
    $("cue-" + active)?.classList.add("now");
    if (follow && !dirty && !media.paused && index >= 0) scrollCue(index);
  }
  const mode = $("display-mode").value;
  const cue = cues[index];
  const english = mode !== "off" && mode !== "zh" ? cue?.en || "" : "";
  const chinese = mode !== "off" && mode !== "en" ? cue?.zh || "" : "";
  let captionsChanged = false;
  for (const [lang, text] of [["en", english], ["zh", chinese]]) {
    const caption = $("caption-" + lang);
    if (caption.textContent !== text) {
      caption.textContent = text;
      captionsChanged = true;
    }
  }
  if (captionsChanged) updatePreviewNote();
  if (!$("timing-tools").hidden) timing.refresh();
  drawTimeline();
}
function updatePreviewNote() {
  const clipped = ["caption-en", "caption-zh"].some((id) => {
    const caption = $(id);
    return caption.scrollHeight > caption.clientHeight + 1;
  });
  $("preview-note").hidden = !clipped;
}
new ResizeObserver(updatePreviewNote).observe($("caption-overlay"));
$("inspect-caption").onclick = () => {
  if (active < 0 || !ensureDraft()) return;
  media.pause();
  revealCue(active);
};

function setFilter(value) {
  filter = value;
  document.querySelectorAll("[data-filter]").forEach((button) => {
    const on = button.dataset.filter === filter;
    button.classList.toggle("active", on);
    button.setAttribute("aria-pressed", String(on));
  });
  updateList();
  list.scrollTop = 0;
}

const canvas = $("timeline");
function drawTimeline() {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  const dpi = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(w * dpi) || canvas.height !== Math.round(h * dpi)) {
    canvas.width = Math.round(w * dpi);
    canvas.height = Math.round(h * dpi);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpi, 0, 0, dpi, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const span = Number($("zoom").value) * 1000;
  const at = time();
  if (!timingDrag && (at < tileStart || at >= tileStart + span)) tileStart = Math.floor(at / span) * span;
  const offset = (ms) => (ms - tileStart) / span * w;
  const right = tileStart + span;
  $("timeline-window").textContent = formatTime(tileStart) + "–" + formatTime(right);
  ctx.font = "10px Menlo, monospace";
  ctx.strokeStyle = "#2f3a3a";
  ctx.fillStyle = "#8d9e98";
  for (let i = 0; i < 6; i++) {
    const x = i / 6 * w;
    ctx.fillText(formatTime(tileStart + span / 6 * i), x + 4, 13);
    ctx.beginPath(); ctx.moveTo(x + .5, 19); ctx.lineTo(x + .5, h); ctx.stroke();
  }
  ctx.fillStyle = "#638880";
  ctx.fillRect(0, 49, w, 1);
  if (waveform.length) {
    const first = Math.floor(tileStart * waveRate / 1000);
    const last = Math.min(waveform.length, Math.ceil(right * waveRate / 1000));
    ctx.fillStyle = "#5e9d8b";
    const barWidth = Math.min(3, Math.max(1, w / (span * waveRate / 1000) - 1));
    for (let i = first; i < last; i++) {
      const height = Math.max(1, waveform[i] * 25);
      ctx.fillRect(offset(i * 1000 / waveRate), 49 - height, barWidth, height * 2);
    }
  }
  for (const [index, original] of cues.entries()) {
    const cue = timingDrag?.index === index ? timingDrag.cue : original;
    if (cue.start >= right) break;
    if (cue.end < tileStart) continue;
    const x = Math.max(0, offset(cue.start)), end = Math.min(w, offset(cue.end));
    ctx.fillStyle = selected === index ? "#a5e3cb" : "#3d6b5d";
    ctx.beginPath();
    ctx.roundRect(x, 80, Math.max(1, end - x - 1), 13, 3);
    ctx.fill();
    if (index === selected) {
      ctx.fillStyle = "#f4fff9";
      for (const boundary of [cue.start, cue.end]) {
        if (boundary >= tileStart && boundary < right) ctx.fillRect(offset(boundary) - 1, 76, 3, 21);
      }
    }
  }
  timing.draw(ctx, tileStart, right, offset);
  const x = offset(at);
  ctx.fillStyle = "#e7fff5";
  ctx.fillRect(Math.max(0, x - .5), 19, 1, h - 19);
  ctx.beginPath(); ctx.moveTo(x - 4, 18); ctx.lineTo(x + 4, 18); ctx.lineTo(x, 23); ctx.fill();
}

function validateEdit(cue, index, through = index) {
  if (!Number.isSafeInteger(cue.start) || !Number.isSafeInteger(cue.end) || cue.start >= cue.end) throw Error("Enter a start time before the end time.");
  if (cue.start < (cues[index - 1]?.end || 0) || cue.end > (cues[through + 1]?.start ?? Infinity)) throw Error("The cue would overlap an adjacent cue.");
  if (Number.isFinite(media.duration) && cue.end > Math.round(media.duration * 1000)) throw Error("The cue ends after the recording.");
  for (const lang of ["en", "zh"]) {
    if (!cue[lang].trim() || cue[lang].includes("-->") || cue[lang].split("\n").some((line) => !line.trim())) throw Error("Enter subtitle text in both languages without blank lines.");
  }
}
function remember(edits) {
  undo.push({ edits, reviewed: [...reviewed], selected });
  if (undo.length > HISTORY_LIMIT) undo.shift();
}
function updateAfterEdit() {
  invalidateQuality();
  flags = cues.map(assess);
  save();
  updateList();
  populateInspector();
  scrollCue(selected);
  refreshPlayback();
}
function applyChanges(changes) {
  remember(changes.map(({ index }) => ({ index, count: 1, rows: [cues[index]] })));
  for (const { index, cue } of changes) {
    cues[index] = cue;
    reviewed.delete(index);
  }
  updateAfterEdit();
}
function replaceCues(count, newRows) {
  remember([{ index: selected, count: newRows.length, rows: cues.slice(selected, selected + count) }]);
  const delta = newRows.length - count;
  reviewed = new Set([...reviewed].flatMap((index) => {
    if (index < selected) return [index];
    return index >= selected + count ? [index + delta] : [];
  }));
  cues.splice(selected, count, ...newRows);
  active = -1;
  updateAfterEdit();
}
async function post(path, payload) {
  const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw Error(error.error || "The local service did not accept this request.");
  }
  return response;
}
async function submit(event, action) {
  event.preventDefault();
  const dialogForm = event.currentTarget;
  const error = dialogForm.querySelector(".dialog-error");
  const button = dialogForm.querySelector("[type=submit]");
  error.hidden = true;
  button.disabled = true;
  try {
    if (await action() !== false) dialogForm.closest("dialog").close();
  } catch (e) {
    error.textContent = e.message;
    error.hidden = false;
  } finally { button.disabled = false; }
}

list.addEventListener("click", (event) => {
  const row = event.target.closest("[data-index]");
  if (row) setSelection(Number(row.dataset.index));
});
form.addEventListener("input", () => {
  dirty = true;
  $("apply").disabled = false;
  $("edit-error").hidden = true;
  updateMeters();
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!dirty || selected < 0) return;
  const next = { start: parseTime($("edit-start").value), end: parseTime($("edit-end").value), en: $("edit-en").value.trim(), zh: $("edit-zh").value.trim() };
  try {
    validateEdit(next, selected);
    applyChanges([{ index: selected, cue: next }]);
  } catch (error) {
    $("edit-error").textContent = error.message;
    $("edit-error").hidden = false;
  }
});
$("undo").onclick = () => {
  if (!ensureDraft() || !undo.length) return;
  const previous = undo.pop();
  for (const { index, count, rows } of previous.edits) {
    cues.splice(index, count, ...rows);
  }
  reviewed = new Set(previous.reviewed);
  selected = previous.selected;
  active = -1;
  updateAfterEdit();
  toast("Last edit undone.");
};
$("toast-undo").onclick = () => $("undo").click();

function sourceCues(cue) {
  const first = project.cues.findIndex((original) => original.start === cue.start);
  if (first < 0) return [];
  const pastLast = project.cues.findIndex((original, index) => index >= first && original.end >= cue.end);
  if (pastLast <= first || project.cues[pastLast].end !== cue.end) return [];
  return project.cues.slice(first, pastLast + 1);
}

function proposeChange(title, summary, label, action, rows = []) {
  $("change-title").textContent = title;
  $("change-summary").textContent = summary;
  $("change-confirm").textContent = label;
  $("change-form").querySelector(".dialog-error").hidden = true;
  $("change-preview").replaceChildren(...rows.flatMap((row) => [
    el("p", "change-copy", row.en),
    el("p", "change-copy", row.zh),
  ]));
  confirmChange = action;
  $("change-dialog").showModal();
}
$("change-form").onsubmit = (event) => submit(event, () => confirmChange());

$("merge-button").onclick = async () => {
  if (!ensureDraft() || !cues[selected + 1]) return;
  const index = selected;
  const first = cues[index], second = cues[index + 1];
  const profile = qualityProfile;
  const merged = { ...first, end: second.end, en: first.en + "\n" + second.en, zh: first.zh + "\n" + second.zh };
  const button = $("merge-button");
  button.disabled = true;
  try {
    const fitted = await reflowCue(merged, profile);
    const report = await (await post("/api/quality", { profile: profiles.value(profile), cues: [fitted] })).json();
    if (selected !== index || dirty || cues[index] !== first || cues[index + 1] !== second) return;
    const problems = report.cues[0].issues;
    const failed = problems.find((issue) => issue.blocking || issue.code === "long_duration");
    if (failed) throw Error(qualityIssue(failed, report.cues[0], report.limits));
    const numbers = (index + 1) + " and " + (index + 2);
    const note = problems.length ? " Review the reading speed before delivery." : "";
    proposeChange("Merge with next cue?", "Cues " + numbers + " will become one cue in both tracks." + note, "Merge both tracks", () => {
      validateEdit(fitted, index, index + 1);
      replaceCues(2, [fitted]);
      toast("Merged cues " + numbers + ".", true);
    }, [fitted]);
  } catch (error) {
    if (selected !== index) return;
    $("edit-error").textContent = "Cannot merge these cues. " + error.message;
    $("edit-error").hidden = false;
  } finally {
    button.disabled = selected + 1 >= cues.length;
  }
};

async function reflowCue(cue, profile = qualityProfile) {
  const response = await post("/api/reflow", { profile: profiles.value(profile), cue });
  return (await response.json()).cue;
}

$("reflow-button").onclick = async () => {
  if (selected < 0 || !ensureDraft()) return;
  const index = selected;
  const previous = cues[index];
  const button = $("reflow-button");
  button.disabled = true;
  try {
    const cue = await reflowCue(previous);
    if (selected !== index || dirty || cues[index] !== previous) return;
    if (cue.en === previous.en && cue.zh === previous.zh) {
      toast("This cue already fits the selected profile.");
      return;
    }
    validateEdit(cue, index);
    applyChanges([{ index, cue }]);
    toast("Reflowed both tracks. Timecodes are unchanged.", true);
  } catch (error) {
    if (selected !== index) return;
    $("edit-error").textContent = error.message + " Use Split to review a suggested cut.";
    $("edit-error").hidden = false;
  } finally {
    button.disabled = false;
  }
};
$("restore-button").onclick = () => {
  if (!ensureDraft()) return;
  const originals = sourceCues(cues[selected]);
  if (!originals.length) return;
  proposeChange("Restore original cues?", "Replace this merged cue with the " + originals.length + " cues from the imported files. This also restores their original wording.", "Restore source cues", () => {
    replaceCues(1, originals);
    toast("Restored " + originals.length + " original cues.", true);
  });
};
$("split-button").onclick = async () => {
  if (!ensureDraft() || selected < 0) return;
  const cue = cues[selected];
  const request = ++splitRequest;
  const at = Math.round(time());
  const preferred = at > cue.start + 200 && at < cue.end - 200 ? at : null;
  $("split-time").value = formatTime(preferred ?? Math.floor((cue.start + cue.end) / 2), true);
  const fields = [$("split-time")];
  for (const lang of ["en", "zh"]) {
    const [first, ...rest] = cue[lang].split("\n");
    fields.push($("split-" + lang + "-before"), $("split-" + lang + "-after"));
    $("split-" + lang + "-before").value = first;
    $("split-" + lang + "-after").value = rest.join("\n");
  }
  const initial = fields.map((field) => field.value);
  $("split-hint").textContent = "Finding a suggested cut…";
  $("split-form").querySelector(".dialog-error").hidden = true;
  $("split-dialog").showModal();
  try {
    const split = await (await post("/api/split", { cue, profile: profiles.value(qualityProfile), preferred_ms: preferred })).json();
    if (!$("split-dialog").open || request !== splitRequest) return;
    if (fields.every((field, index) => field.value === initial[index])) {
      $("split-time").value = formatTime(split.after.start, true);
      for (const side of ["before", "after"]) {
        for (const lang of ["en", "zh"]) $("split-" + lang + "-" + side).value = split[side][lang];
      }
      $("split-hint").textContent = "Suggested cut. Listen to the dialogue and confirm the shared timecode.";
    } else {
      $("split-hint").textContent = "Check the shared timecode and both sides of the cut.";
    }
  } catch {
    if ($("split-dialog").open && request === splitRequest) {
      $("split-hint").textContent = "Choose a shared timecode and divide the text in both languages.";
    }
  }
};
$("split-form").onsubmit = (event) => submit(event, async () => {
  const cue = cues[selected];
  const at = parseTime($("split-time").value);
  if (!(at > cue.start && at < cue.end)) throw Error("Choose a split time within the cue.");
  const before = { start: cue.start, end: at, en: $("split-en-before").value.trim(), zh: $("split-zh-before").value.trim() };
  const after = { start: at, end: cue.end, en: $("split-en-after").value.trim(), zh: $("split-zh-after").value.trim() };
  validateEdit(before, selected);
  validateEdit(after, selected);
  replaceCues(1, [before, after]);
  toast("Split both subtitle tracks.", true);
});
$("review").onclick = () => {
  if (!ensureDraft() || selected < 0) return;
  if (reviewed.has(selected)) reviewed.delete(selected);
  else reviewed.add(selected);
  save();
  updateList();
  populateInspector();
};
$("follow").onclick = () => {
  follow = !follow;
  $("follow").setAttribute("aria-pressed", String(follow));
  if (follow) scrollCue(active);
};
$("search").addEventListener("input", () => {
  updateList();
  if ($("search").value.trim()) list.scrollTop = 0;
  else scrollCue(selected);
});
document.querySelectorAll("[data-filter]").forEach((button) => button.onclick = () => setFilter(button.dataset.filter));
$("play").onclick = $("stage-play").onclick = togglePlay;
$("prev").onclick = () => step(-1);
$("next").onclick = () => step(1);
$("loop").onclick = () => {
  const on = $("loop").getAttribute("aria-pressed") === "true";
  $("loop").setAttribute("aria-pressed", String(!on));
  if (!on && selected >= 0) seek(cues[selected].start);
};
$("fullscreen").onclick = () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else $("stage").requestFullscreen?.().catch(() => toast("Fullscreen is unavailable."));
};
$("speed").onchange = () => media.playbackRate = Number($("speed").value);
$("display-mode").onchange = () => {
  const below = $("display-mode").value === "below";
  const overlay = $("caption-overlay");
  overlay.classList.toggle("below", below);
  if (below) $("stage").after(overlay);
  else $("stage").append(overlay);
  refreshPlayback();
};
$("scrub").oninput = () => seek(Number($("scrub").value) * 1000);
$("zoom").onchange = () => { tileStart = Math.floor(time() / (Number($("zoom").value) * 1000)) * Number($("zoom").value) * 1000; drawTimeline(); };
function timelinePoint(event) {
  const bounds = canvas.getBoundingClientRect();
  const span = Number($("zoom").value) * 1000;
  const x = event.clientX - bounds.left;
  return { time: tileStart + x / bounds.width * span, tolerance: 10 / bounds.width * span, row: event.clientY - bounds.top };
}
function timingEdge({ time: position, row, tolerance }) {
  if (selected < 0 || row < 71) return;
  const cue = cues[selected];
  const fromStart = Math.abs(position - cue.start);
  const fromEnd = Math.abs(position - cue.end);
  if (Math.min(fromStart, fromEnd) < tolerance) return fromStart < fromEnd ? "start" : "end";
}
canvas.addEventListener("pointerdown", (event) => {
  if (event.button !== 0) return;
  const boundary = timingEdge(timelinePoint(event));
  if (!boundary || !ensureDraft()) return;
  media.pause();
  canvas.setPointerCapture(event.pointerId);
  timingDrag = { boundary, pointer: event.pointerId, index: selected, cue: { ...cues[selected] } };
  event.preventDefault();
});
canvas.addEventListener("pointermove", (event) => {
  const point = timelinePoint(event);
  canvas.classList.toggle("resize-cue", Boolean(timingDrag || timingEdge(point)));
  if (timingDrag?.pointer !== event.pointerId) return;
  const { index, cue, boundary } = timingDrag;
  const minimum = boundary === "start" ? cues[index - 1]?.end ?? 0 : cue.start + 1;
  const maximum = boundary === "start" ? cue.end - 1 :
    Math.min(cues[index + 1]?.start ?? Infinity, mediaDuration() ?? Infinity);
  const snapped = timing.snap(Math.round(point.time), minimum, maximum, point.tolerance);
  cue[boundary] = Math.max(minimum, Math.min(maximum, snapped));
  $("edit-" + boundary).value = formatTime(cue[boundary], true);
  drawTimeline();
});
canvas.addEventListener("pointerup", (event) => {
  if (event.button !== 0) return;
  if (!timingDrag) {
    const target = timelinePoint(event).time;
    seek(target);
    setSelection(cueAt(target), { jump: false });
    return;
  }
  if (timingDrag.pointer !== event.pointerId) return;
  const { index, cue } = timingDrag;
  timingDrag = undefined;
  try {
    validateEdit(cue, index);
    if (cue.start !== cues[index].start || cue.end !== cues[index].end) {
      applyChanges([{ index, cue }]);
      toast("Cue timing updated in both tracks.", true);
    }
  } catch (error) {
    toast(error.message);
  }
  populateInspector();
  drawTimeline();
});
canvas.addEventListener("pointercancel", () => {
  if (!timingDrag) return;
  timingDrag = undefined;
  populateInspector();
  drawTimeline();
});
new ResizeObserver(drawTimeline).observe(canvas);
for (const type of ["timeupdate", "seeked"]) media.addEventListener(type, refreshPlayback);
for (const type of ["play", "pause", "ended"]) media.addEventListener(type, showPlayState);
media.addEventListener("loadedmetadata", () => {
  $("audio-backdrop").hidden = media.videoWidth !== 0;
  media.playbackRate = Number($("speed").value);
  updateMetadata();
  if (cues.length) seek(cues[selected >= 0 ? selected : 0].start + 25);
});
media.addEventListener("error", () => {
  if (media.hasAttribute("src")) toast("Preview format unavailable. Try MP4 with H.264/AAC, WebM, or MP3.");
});
$("attach-button").onclick = () => $("attach-file").click();
$("attach-file").onchange = () => { attach($("attach-file").files[0]); $("attach-file").value = ""; };
$("import-button").onclick = () => { if (ensureDraft()) $("import-dialog").showModal(); };
$("export-button").onclick = () => {
  if (!ensureDraft()) return;
  profiles.refresh();
  $("export-profile").value = qualityProfile;
  $("export-form").querySelector(".dialog-error").hidden = true;
  $("export-dialog").showModal();
  updateExportCheck();
};
$("help-button").onclick = () => $("help-dialog").showModal();
$("replace-button").onclick = () => {
  if (!ensureDraft()) return;
  $("replace-find").value = $("search").value;
  updateReplace();
  $("replace-dialog").showModal();
};
document.querySelectorAll("[data-close]").forEach((button) => button.onclick = () => button.closest("dialog").close());
$("import-form").onsubmit = (event) => submit(event, async () => {
  const english = $("import-en").files[0], chinese = $("import-zh").files[0];
  const file = $("import-media").files[0];
  const response = await post("/api/import", {
    title: $("import-title").value || english.name.replace(/(?:\.en)?\.[^.]+$/i, ""),
    en: { name: english.name, text: await english.text() },
    zh: { name: chinese.name, text: await chinese.text() },
  });
  const imported = await response.json();
  try {
    sessionStorage.setItem(launchKey, JSON.stringify(imported));
  } catch {
    toast("Imported project could not be saved for reload. Export to keep your work.");
  }
  openProject(imported);
  attach(file);
  event.target.reset();
});
$("export-form").onsubmit = (event) => submit(event, async () => {
  const report = await loadQuality();
  if (report.cues.some((row) => row.issues.some((issue) => issue.blocking))) {
    throw Error("Resolve the export blockers first. Review issues to jump to the affected cues.");
  }
  const response = await post("/api/export", {
    title: project.title,
    format: $("export-format").value,
    profile: profiles.value(qualityProfile),
    cues,
    duration: mediaDuration(),
  });
  const filename = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1] || "subtitles.zip";
  download(await response.blob(), filename);
  toast("Both subtitle tracks exported.");
});
function download(blob, filename) {
  const href = URL.createObjectURL(blob);
  const link = el("a");
  link.href = href;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(href), 30000);
}
function mediaDuration() {
  return Number.isFinite(media.duration) ? Math.round(media.duration * 1000) : undefined;
}

function invalidateQuality() {
  qualityRevision++;
  qualityReport = undefined;
  qualityRequest = undefined;
}

function loadQuality() {
  const key = [qualityRevision, qualityProfile, mediaDuration()].join(":");
  if (qualityRequest?.key === key) return qualityRequest.promise;
  const payload = { profile: profiles.value(qualityProfile), cues, duration: mediaDuration() };
  const promise = post("/api/quality", payload).then((response) => response.json()).catch((error) => {
    if (qualityRequest?.key === key) qualityRequest = undefined;
    throw error;
  });
  qualityRequest = { key, promise };
  return promise;
}

function qualityIssue(issue, row, limits) {
  const label = issue.lang === "zh" ? "Chinese" : "English";
  const track = row.tracks[issue.lang];
  switch (issue.code) {
    case "line_count": return label + " · " + track.lines + " lines, max 2";
    case "line_width": return label + " · " + track.width + " cols, max " + limits.columns[issue.lang];
    case "reading_speed": return label + " · " + Number(track.speed).toFixed(1) + " cols/s, max " + limits.reading_speed[issue.lang];
    case "short_duration": return "Duration · " + (row.duration / 1000).toFixed(2) + " s, min " + limits.min_duration / 1000 + " s";
    case "short_gap": return "Gap · " + issue.actual + " ms, min " + issue.minimum + " ms";
    case "long_duration": return "Duration · " + (row.duration / 1000).toFixed(2) + " s, max " + limits.max_duration / 1000 + " s";
    default: return issue.message;
  }
}

function revealCue(index) {
  $("search").value = "";
  setFilter("all");
  setSelection(index);
  $("cue-" + index)?.focus({ preventScroll: true });
}

function jumpToQualityCue(index) {
  reviewFilter = $("quality-filter").value;
  $("review-next").hidden = false;
  $("quality-dialog").close();
  media.pause();
  revealCue(index);
}

function matchesQualityFilter(issue, kind) {
  if (kind === "all") return true;
  if (kind === "blocking") return issue.blocking;
  const layout = issue.code === "line_count" || issue.code === "line_width";
  if (kind === "layout") return layout;
  if (kind === "reading_speed") return issue.code === "reading_speed";
  return !layout && issue.code !== "reading_speed";
}

async function reviewNext() {
  if (!cues.length || !ensureDraft()) return;
  const button = $("review-next");
  if (button.disabled) return;
  button.disabled = true;
  const revision = qualityRevision;
  const profile = qualityProfile;
  try {
    const report = await loadQuality();
    if (revision !== qualityRevision || dirty || profile !== qualityProfile) return;
    const kind = reviewFilter ?? "all";
    const matches = report.cues.filter((row) =>
      row.issues.some((issue) => matchesQualityFilter(issue, kind)));
    const next = matches.find((row) => row.index > selected) ?? matches[0];
    if (next) {
      media.pause();
      revealCue(next.index);
    } else {
      toast("No remaining issues in this review.");
    }
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
}

$("review-next").onclick = reviewNext;

function showQualityRows() {
  if (!qualityReport) return;
  const { limits } = qualityReport;
  const kind = $("quality-filter").value;
  qualityRows = qualityReport.cues.flatMap((row) => {
    const issues = row.issues.filter((issue) => matchesQualityFilter(issue, kind));
    return issues.length ? [{ ...row, issues }] : [];
  });
  const listNode = $("quality-list");
  listNode.replaceChildren();
  const pageSize = 50;
  function appendPage(offset) {
    const fragment = document.createDocumentFragment();
    for (const row of qualityRows.slice(offset, offset + pageSize)) {
      const button = el("button", "quality-row");
      const timecode = el("span", "cue-time", formatTime(row.start, true));
      timecode.append(el("span", "", "Cue " + (row.index + 1)));
      const details = el("span");
      details.append(
        el("span", "quality-reason", row.issues.map((issue) => qualityIssue(issue, row, limits)).join(" · ")),
        el("span", "quality-copy", cues[row.index][row.issues.some((issue) => issue.lang === "zh") ? "zh" : "en"].replaceAll("\n", " ")),
      );
      button.append(timecode, details);
      button.onclick = () => jumpToQualityCue(row.index);
      fragment.append(button);
    }
    if (offset + pageSize < qualityRows.length) {
      const more = el("button", "button subtle", "Show more cues");
      more.onclick = () => {
        more.remove();
        appendPage(offset + pageSize);
        listNode.children[offset + pageSize]?.focus({ preventScroll: true });
      };
      fragment.append(more);
    }
    listNode.append(fragment);
  }
  appendPage(0);
  if (!qualityRows.length) listNode.append(el("p", "list-empty", "No matching issues."));
  $("quality-next").disabled = !qualityRows.length;
}

async function updateQualityDialog() {
  const profile = qualityProfile;
  qualityReport = undefined;
  $("quality-list").replaceChildren();
  $("quality-limits").textContent = "";
  $("quality-download").disabled = true;
  $("quality-reflow").disabled = true;
  $("quality-next").disabled = true;
  $("quality-summary").textContent = "Checking both tracks…";
  try {
    const report = await loadQuality();
    if (!$("quality-dialog").open || profile !== qualityProfile) return;
    qualityReport = report;
    const { limits } = report;
    $("quality-limits").textContent =
      "2 lines · EN " + limits.columns.en + " cols / " + limits.reading_speed.en +
      " cols/s · 中文 " + limits.columns.zh + " cols / " + limits.reading_speed.zh +
      " cols/s · " + limits.min_duration / 1000 + "–" + limits.max_duration / 1000 + " s" +
      (limits.min_gap ? " · Gap ≥ " + limits.min_gap + " ms" : "");
    const { affected, blocked } = qualityCounts(report);
    const summary = $("quality-summary");
    summary.dataset.blocked = String(blocked > 0);
    summary.textContent = affected
      ? cueCount(affected) + " to review · " + cueCount(blocked) + " blocking export"
      : "All " + cues.length.toLocaleString() + " cues pass this profile.";
    $("quality-download").disabled = false;
    $("quality-reflow").disabled = !report.cues.some((row) =>
      row.issues.some((issue) => matchesQualityFilter(issue, "layout")));
    showQualityRows();
  } catch (error) {
    if (profile === qualityProfile) $("quality-summary").textContent = error.message;
  }
}

function cueCount(count) {
  return count.toLocaleString() + (count === 1 ? " cue" : " cues");
}

function qualityCounts(report) {
  const affected = report.cues.filter((cue) => cue.issues.length).length;
  const blocked = report.cues.filter((cue) => cue.issues.some((issue) => issue.blocking)).length;
  return { affected, blocked };
}

function openQuality(filter = "all") {
  if (!ensureDraft() || !cues.length) return;
  profiles.refresh();
  $("quality-profile").value = qualityProfile;
  $("quality-filter").value = filter;
  $("quality-dialog").showModal();
  updateQualityDialog();
}

async function updateExportCheck() {
  const profile = qualityProfile;
  const status = $("export-check");
  const button = $("export-form").querySelector("[type=submit]");
  status.textContent = "Checking both tracks…";
  status.dataset.blocked = "false";
  $("export-review").hidden = true;
  button.disabled = true;
  try {
    const report = await loadQuality();
    if (!$("export-dialog").open || profile !== qualityProfile) return;
    const { affected, blocked } = qualityCounts(report);
    status.dataset.blocked = String(blocked > 0);
    status.textContent = blocked
      ? cueCount(blocked) + (blocked === 1 ? " blocks" : " block") + " this export."
      : affected ? "Ready to export · " + affected.toLocaleString() + " timing or reading speed warnings." : "Both tracks pass.";
    $("export-review").hidden = !affected;
    $("export-review").dataset.filter = blocked ? "blocking" : "all";
    button.disabled = Boolean(blocked);
  } catch (error) {
    if (profile === qualityProfile) status.textContent = error.message;
  }
}

$("quality-button").onclick = () => openQuality();
$("export-review").onclick = () => {
  $("export-dialog").close();
  openQuality($("export-review").dataset.filter);
};
$("quality-profile").onchange = () => {
  qualityProfile = $("quality-profile").value;
  save();
  updateQualityDialog();
};
$("export-profile").onchange = () => {
  qualityProfile = $("export-profile").value;
  save();
  updateExportCheck();
};
$("quality-filter").onchange = showQualityRows;
$("quality-next").onclick = () => {
  const next = qualityRows.find((row) => row.index > selected) || qualityRows[0];
  if (next) jumpToQualityCue(next.index);
};
$("quality-reflow").onclick = async () => {
  const profile = qualityProfile;
  const revision = qualityRevision;
  const button = $("quality-reflow");
  button.disabled = true;
  $("quality-summary").textContent = "Looking for layout fixes…";
  try {
    const response = await post("/api/reflow-plan", { profile: profiles.value(profile), cues, duration: mediaDuration() });
    const { changes, skipped } = await response.json();
    if (!$("quality-dialog").open || revision !== qualityRevision || profile !== qualityProfile) return;
    if (!changes.length) {
      $("quality-summary").textContent = "These cues need a split or a text edit.";
      return;
    }
    $("quality-dialog").close();
    const note = skipped.length ? " " + cueCount(skipped.length) + " still need a split or a text edit." : "";
    proposeChange("Apply layout fixes?", "Reflow " + cueCount(changes.length) + " without changing text or timecodes." + note, "Apply reflow", () => {
      for (const { cue, index } of changes) validateEdit(cue, index);
      applyChanges(changes);
      toast("Updated the layout of " + cueCount(changes.length) + ".", true);
    }, changes.slice(0, 2).map(({ cue }) => cue));
  } catch (error) {
    if (profile === qualityProfile) $("quality-summary").textContent = error.message;
  } finally {
    if (profile === qualityProfile) button.disabled = false;
  }
};

$("quality-download").onclick = () => {
  if (!qualityReport) return;
  const name = project.title.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "") || "subtitles";
  const report = { title: project.title, ...qualityReport };
  download(new Blob([JSON.stringify(report, null, 2) + "\n"], { type: "application/json" }), name + "-quality.json");
};

function replaceMatches() {
  const lang = $("replace-lang").value, term = $("replace-find").value;
  if (!term) return [];
  const replacement = $("replace-with").value;
  return cues.flatMap((cue, index) => cue[lang].includes(term) ? [{ index, cue: { ...cue, [lang]: cue[lang].split(term).join(replacement) } }] : []);
}
function updateReplace() {
  const n = replaceMatches().length;
  $("replace-summary").textContent = n + (n === 1 ? " matching cue" : " matching cues") + " · Case-sensitive";
}
$("replace-form").addEventListener("input", updateReplace);
$("replace-form").onsubmit = (event) => submit(event, async () => {
  const changes = replaceMatches();
  if (!changes.length) throw Error("No matching cues.");
  for (const { cue, index } of changes) validateEdit(cue, index);
  applyChanges(changes);
  toast("Updated " + changes.length + " cues.", true);
});
function glossaryMatches() {
  const replacements = [];
  for (const lang of ["en", "zh"]) {
    const rules = glossary.filter((rule) => rule.lang === lang);
    if (!rules.length) continue;
    const byTerm = new Map(rules.map((rule) => [rule.find, rule.use]));
    const pattern = [...byTerm.keys()].sort((a, b) => b.length - a.length)
      .map((term) => term.replace(/[^\p{L}\p{N} ]/gu, (char) => "\\u{" + char.codePointAt(0).toString(16) + "}"))
      .join("|");
    replacements.push({ lang, byTerm, pattern: new RegExp(pattern, "gu") });
  }
  return cues.flatMap((cue, index) => {
    const changed = { ...cue };
    for (const { lang, pattern, byTerm } of replacements) {
      changed[lang] = cue[lang].replace(pattern, (match) => byTerm.get(match));
    }
    return changed.en !== cue.en || changed.zh !== cue.zh ? [{ index, cue: changed }] : [];
  });
}
function showGlossary() {
  $("glossary-rules").replaceChildren(...glossary.map((rule, index) => {
    const row = el("div", "glossary-row");
    const label = rule.lang === "en" ? "EN" : "中文";
    const remove = el("button", "button subtle", "Remove");
    remove.type = "button";
    remove.onclick = () => {
      glossary.splice(index, 1);
      save();
      showGlossary();
    };
    row.append(el("span", "", label + " · " + rule.find + " → " + rule.use), remove);
    return row;
  }));
  $("glossary-apply").disabled = !glossary.length;
}
$("glossary-button").onclick = () => {
  if (!ensureDraft()) return;
  $("glossary-error").hidden = true;
  showGlossary();
  $("glossary-dialog").showModal();
};
$("glossary-form").onsubmit = (event) => {
  event.preventDefault();
  const rule = { lang: $("glossary-lang").value, find: $("glossary-find").value.trim(), use: $("glossary-use").value.trim() };
  const error = $("glossary-error");
  error.hidden = true;
  if (!rule.find || !rule.use || rule.find === rule.use || rule.use.includes("-->")) {
    error.textContent = "Enter two different subtitle terms.";
    error.hidden = false;
    return;
  }
  const prior = glossary.findIndex((item) => item.lang === rule.lang && item.find === rule.find);
  if (prior >= 0) glossary[prior] = rule;
  else glossary.push(rule);
  $("glossary-find").value = "";
  $("glossary-use").value = "";
  save();
  showGlossary();
};
$("glossary-apply").onclick = () => {
  const changes = glossaryMatches();
  if (!changes.length) {
    $("glossary-error").textContent = "No exact matches in this project.";
    $("glossary-error").hidden = false;
    return;
  }
  $("glossary-dialog").close();
  proposeChange("Apply project glossary?", "Update " + changes.length + " cues using the saved terms. Exact matches are case-sensitive.", "Apply glossary", () => {
    for (const { cue, index } of changes) validateEdit(cue, index);
    applyChanges(changes);
    toast("Glossary applied to " + changes.length + " cues.", true);
  }, changes.slice(0, 3).map(({ cue }) => cue));
};
document.addEventListener("keydown", (event) => {
  if (event.isComposing || document.querySelector("dialog[open]")) return;
  if (event.key === "Escape" && dirty) { populateInspector(); return; }
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z" &&
      !event.shiftKey && !event.target.closest("input,textarea,[contenteditable]") && undo.length) {
    event.preventDefault();
    $("undo").click();
    return;
  }
  if ((event.metaKey || event.ctrlKey) && event.key === "Enter" && dirty) { form.requestSubmit(); return; }
  if (event.ctrlKey || event.metaKey || event.altKey || event.target.closest("input,textarea,select") || (event.key === " " && event.target.closest("button"))) return;
  const actions = {
    " ": togglePlay, ArrowUp: () => step(-1), ArrowDown: () => step(1),
    ArrowLeft: () => seek(time() - 5000), ArrowRight: () => seek(time() + 5000),
    l: () => $("loop").click(), n: reviewNext, "/": () => $("search").focus(),
    ",": () => timing.stepFrame(-1), ".": () => timing.stepFrame(1),
  };
  if (actions[event.key]) { event.preventDefault(); actions[event.key](); }
});
window.addEventListener("beforeunload", (event) => {
  if (dirty) { event.preventDefault(); event.returnValue = ""; }
});
function draftBoundary(edge) {
  if (selected < 0 || !ensureDraft()) return;
  if (media.hasAttribute("src") && media.seeking) {
    toast("Wait for the playhead to settle.");
    return;
  }
  const current = cues[selected];
  const at = timing.playheadBoundary();
  try {
    validateEdit({ ...current, [edge]: at }, selected);
    const field = $("edit-" + edge);
    field.value = formatTime(at, true);
    field.dispatchEvent(new Event("input", { bubbles: true }));
    field.focus({ preventScroll: true });
    toast("Check the new boundary and apply the edit.");
  } catch (error) {
    $("edit-error").textContent = error.message;
    $("edit-error").hidden = false;
    toast(error.message);
  }
}

const timing = timingTools({
  element: $, media, post, position: time, seek, formatTime, redraw: drawTimeline,
  boundary: draftBoundary, selectedCue: () => cues[selected],
});

const profiles = customerProfiles({
  element: $, post, download, active: () => qualityProfile,
  onUse: (id) => {
    qualityProfile = id;
    invalidateQuality();
    save();
    profiles.refresh();
  },
  onReturn: (source) => {
    $(source + "-profile").value = qualityProfile;
    $(source + "-dialog").showModal();
    if (source === "quality") updateQualityDialog();
    else updateExportCheck();
  },
});

async function openPortableProject(payload) {
  const useVideo = $("review-use-video").checked;
  const next = {
    ...payload,
    storageSlot: payload.id + ":" + crypto.randomUUID(),
    media: useVideo ? launchMedia.media : "",
    mediaName: useVideo ? launchMedia.mediaName : "",
    hasAlignment: useVideo && launchMedia.hasAlignment,
  };
  try {
    await writeProjectRecord("opened:" + next.storageSlot, next);
    sessionStorage.setItem(launchKey, JSON.stringify({ openedCopy: next.storageSlot }));
  } catch {
    throw Error("Could not save this project copy in browser storage.");
  }
  openProject(next);
  save();
}

reviewPanel({
  element: $, post, download, formatTime, openProject: openPortableProject, notify: toast,
  mayOpen: () => cues.length > 0 && ensureDraft(),
  selectedCue: () => cues[selected],
  jump: (at) => {
    const containing = cueAt(at);
    const index = containing >= 0 ? containing : cues.findIndex((cue) => cue.start >= at);
    if (index >= 0) revealCue(index);
    seek(at);
  },
  getDraft: () => ({
    id: project.id, title: project.title, cues, glossary, reviewed: [...reviewed],
    profile: profiles.value(qualityProfile), comments: reviewState.comments.map((comment) => ({ ...comment })),
    revisions: reviewState.revisions, duration: mediaDuration(),
  }),
  setReview: async (data) => {
    const next = { comments: data.comments, revisions: data.revisions };
    try {
      await writeProjectRecord(storageKey(), next);
    } catch {
      throw Error("Could not save review history in browser storage.");
    }
    reviewState = next;
    save();
  },
});

fetch("/api/project").then((response) => {
  if (!response.ok) throw Error("Unable to open the local project.");
  return response.json();
}).then(async (initial) => {
  launchMedia = initial;
  $("review-use-video-label").hidden = !initial.media;
  launchKey = "subtitle-studio:open:" + initial.id;
  let imported;
  try {
    const saved = JSON.parse(sessionStorage.getItem(launchKey));
    imported = saved?.openedCopy ? await readProjectRecord("opened:" + saved.openedCopy) : saved;
  } catch { toast("The imported project could not be restored."); }
  openProject(imported || initial);
}).catch((error) => toast(error.message));

document.querySelector(".brand").addEventListener("click", (event) => {
  if (!ensureDraft()) { event.preventDefault(); return; }
  if (launchKey) {
    try { sessionStorage.removeItem(launchKey); }
    catch { /* Storage may be disabled. The link still opens the workspace. */ }
  }
});
