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
const HISTORY_LIMIT = 40;
let waveform = [];
let waveRate = 8;
let virtualTime = 0;
let tileStart = 0;
let mediaRevision = 0;
let objectUrl = "";
let toastTimer;

const storageKey = () => "subtitle-studio:" + project.id;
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
    localStorage.setItem(storageKey(), JSON.stringify({ cues, reviewed: [...reviewed], undo, glossary }));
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
}
function updateMeters() {
  for (const lang of ["en", "zh"]) {
    const lines = $("edit-" + lang).value.split("\n");
    $("" + lang + "-meter").textContent = Math.max(...lines.map(width)) + "/42 cols";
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
  updateMetadata();
  drawTimeline();
}
function attach(file) {
  if (!file) return;
  updateMedia(URL.createObjectURL(file), file.name, file.type.startsWith("audio/") || /\.(mp3|m4a|aac|wav|flac|ogg)$/i.test(file.name) ? "audio" : "video");
}
function openProject(payload) {
  project = payload;
  cues = payload.cues.slice();
  undo = [];
  glossary = [];
  reviewed = new Set();
  $("save-status").textContent = "";
  try {
    const previous = JSON.parse(localStorage.getItem(storageKey()));
    if (Array.isArray(previous?.cues) && previous.cues.length > 0 && cues.length > 0) {
      cues = previous.cues;
      reviewed = new Set(previous.reviewed);
      undo = Array.isArray(previous.undo) ? previous.undo : [];
      glossary = Array.isArray(previous.glossary) ? previous.glossary : [];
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
  $("caption-en").textContent = english;
  $("caption-zh").textContent = chinese;
  const clipped = [english, chinese].some((text) => {
    const lines = text.split("\n");
    return lines.length > 2 || lines.some((line) => width(line) > 42);
  });
  $("preview-note").hidden = !clipped;
  drawTimeline();
}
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
    await action();
    dialogForm.closest("dialog").close();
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

$("merge-button").onclick = () => {
  if (!ensureDraft() || !cues[selected + 1]) return;
  const first = cues[selected], second = cues[selected + 1];
  const merged = { ...first, end: second.end, en: first.en + "\n" + second.en, zh: first.zh + "\n" + second.zh };
  const numbers = (selected + 1) + " and " + (selected + 2);
  const lineCounts = " The result has " + merged.en.split("\n").length + " English and " + merged.zh.split("\n").length + " Chinese lines.";
  proposeChange("Merge with next cue?", "Cues " + numbers + " will become one cue in both tracks." + lineCounts, "Merge both tracks", () => {
    validateEdit(merged, selected, selected + 1);
    replaceCues(2, [merged]);
    toast("Merged cues " + numbers + ".", true);
  }, [merged]);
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
$("split-button").onclick = () => {
  if (!ensureDraft() || selected < 0) return;
  const cue = cues[selected];
  const at = Math.round(time());
  const split = at > cue.start + 200 && at < cue.end - 200 ? at : Math.floor((cue.start + cue.end) / 2);
  $("split-time").value = formatTime(split, true);
  for (const lang of ["en", "zh"]) {
    const [first, ...rest] = cue[lang].split("\n");
    $("split-" + lang + "-before").value = first;
    $("split-" + lang + "-after").value = rest.join("\n");
  }
  $("split-form").querySelector(".dialog-error").hidden = true;
  $("split-dialog").showModal();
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
  const position = Math.round(point.time);
  if (boundary === "start") {
    cue.start = Math.max(cues[index - 1]?.end || 0, Math.min(cue.end - 1, position));
  } else {
    const latest = Math.min(cues[index + 1]?.start ?? Infinity,
      Number.isFinite(media.duration) ? duration() : Infinity);
    cue.end = Math.max(cue.start + 1, Math.min(latest, position));
  }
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
$("export-button").onclick = () => { if (ensureDraft()) $("export-dialog").showModal(); };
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
  const response = await post("/api/export", { title: project.title, format: $("export-format").value, cues });
  const href = URL.createObjectURL(await response.blob());
  const link = el("a");
  link.href = href;
  link.download = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1] || "subtitles.zip";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(href), 30000);
  toast("Both subtitle tracks exported.");
});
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
    l: () => $("loop").click(), "/": () => $("search").focus(),
  };
  if (actions[event.key]) { event.preventDefault(); actions[event.key](); }
});
window.addEventListener("beforeunload", (event) => {
  if (dirty) { event.preventDefault(); event.returnValue = ""; }
});
fetch("/api/project").then((response) => {
  if (!response.ok) throw Error("Unable to open the local project.");
  return response.json();
}).then((initial) => {
  launchKey = "subtitle-studio:open:" + initial.id;
  let imported;
  try { imported = JSON.parse(sessionStorage.getItem(launchKey)); }
  catch { toast("The imported project could not be restored."); }
  openProject(imported || initial);
}).catch((error) => toast(error.message));

document.querySelector(".brand").addEventListener("click", (event) => {
  if (!ensureDraft()) { event.preventDefault(); return; }
  if (launchKey) {
    try { sessionStorage.removeItem(launchKey); }
    catch { /* Storage may be disabled. The link still opens the workspace. */ }
  }
});
