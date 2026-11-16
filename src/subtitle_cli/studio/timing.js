function lowerBound(items, value, key = (item) => item) {
  let start = 0;
  let end = items.length;
  while (start < end) {
    const middle = (start + end) >>> 1;
    if (key(items[middle]) < value) start = middle + 1;
    else end = middle;
  }
  return start;
}

export function timingTools({ element, media, post, position, seek, formatTime, redraw, boundary, selectedCue }) {
  const $ = element;
  const panel = $("timing-tools");
  const toggle = $("timing-toggle");
  const analyze = $("analyze-timing");
  const mode = $("timing-snap");
  const status = $("timing-status");
  let source;
  let hasWords = false;
  let revision = 0;
  let frames = [];
  let cuts = [];
  let words = [];
  let wordWindow;
  let pending;
  let cached;

  function refresh() {
    const at = position();
    const frame = lowerBound(frames, at + 0.01);
    const afterCut = lowerBound(cuts, at + 1);
    $("frame-prev").disabled = lowerBound(frames, at - 1) === 0;
    $("frame-next").disabled = frame >= frames.length;
    $("cut-prev").disabled = lowerBound(cuts, at - 1) === 0;
    $("cut-next").disabled = afterCut >= cuts.length;
    $("timing-in").disabled = $("timing-out").disabled = !selectedCue();
    $("timing-clock").textContent = formatTime(at, true) +
      (frames.length && frame ? " · frame " + frame.toLocaleString() : "");
    mode.querySelector('[value="frame"]').disabled = !frames.length;
    mode.querySelector('[value="shot"]').disabled = !cuts.length;
    mode.querySelector('[value="word"]').disabled = !words.length;
  }

  async function load() {
    const current = revision;
    analyze.disabled = true;
    status.textContent = "Reading frame times and detecting cuts…";
    try {
      // The server keeps one local video per session and caches its analysis.
      pending ??= post("/api/timing", {}).then((response) => response.json());
      cached = await pending;
      if (current !== revision) return;
      useTiming(cached);
    } catch (error) {
      if (current === revision) {
        analyze.disabled = false;
        status.textContent = error.message;
      }
    } finally { pending = undefined; }
  }

  function useTiming(result) {
    frames = result.frames;
    cuts = result.cuts;
    const rate = result.fps ? result.fps.toFixed(3).replace(/\.?0+$/, "") + " fps average · " : "";
    status.textContent = rate + cuts.length.toLocaleString() +
      " candidate cuts · verify against picture and audio";
    analyze.textContent = "Analysis ready";
    analyze.disabled = true;
    refresh();
    redraw();
  }

  function setSource(nextSource, alignment) {
    source = nextSource;
    revision++;
    hasWords = source === "/media" && alignment;
    frames = [];
    cuts = [];
    words = [];
    wordWindow = undefined;
    $("word-timing").replaceChildren();
    $("word-timing").hidden = true;
    mode.value = "off";
    analyze.disabled = source !== "/media";
    analyze.textContent = "Analyze frames & cuts";
    status.textContent = source === "/media"
      ? "Frame positions and candidate cuts come from the video."
      : "Open video with subtitle studio --media for frame and cut analysis.";
    if (source === "/media" && cached) useTiming(cached);
    refresh();
    refreshWords();
  }

  async function refreshWords() {
    if (panel.hidden || !hasWords) return;
    const cue = selectedCue();
    if (!cue) return;
    const start = Math.max(0, cue.start - 1000);
    const end = Math.min(start + 60_000, cue.end + 1000);
    const key = revision + ":" + start + ":" + end;
    if (wordWindow === key) return;
    wordWindow = key;
    try {
      const result = await (await post("/api/words", { start, end })).json();
      if (wordWindow !== key) return;
      words = result.words;
      const wordList = $("word-timing");
      wordList.replaceChildren(...words.map((word) => {
        const button = document.createElement("button");
        button.className = "button subtle";
        button.type = "button";
        button.textContent = word.text;
        button.title = formatTime(word.start, true);
        button.onclick = () => jump(word.start);
        return button;
      }));
      wordList.hidden = !words.length;
      refresh();
      redraw();
    } catch {
      if (wordWindow === key) wordWindow = undefined;
    }
  }

  function jump(at, frame = false) {
    media.pause();
    seek(at + (frame ? 0.6 : 0));
    refresh();
  }

  function step(items, direction, frame = false) {
    const at = position();
    // Millisecond frame times are rounded while the player retains sub-ms fractions.
    const index = direction > 0 ? lowerBound(items, at + 1) : lowerBound(items, at - 1) - 1;
    if (index >= 0 && index < items.length) jump(items[index], frame);
  }

  function snap(value, minimum, maximum, tolerance) {
    const selected = mode.value;
    if (selected === "off") return value;
    const items = selected === "frame" ? frames : selected === "shot" ? cuts : words;
    const key = selected === "word" ? (word) => word.start : (time) => time;
    const next = lowerBound(items, value, key);
    const candidates = [items[next - 1], items[next]]
      .filter((item) => item !== undefined)
      .map(key)
      .filter((at) => at >= minimum && at <= maximum && Math.abs(at - value) <= tolerance);
    candidates.sort((a, b) => Math.abs(a - value) - Math.abs(b - value));
    return candidates[0] ?? value;
  }

  function draw(context, start, end, x) {
    const cutIndex = lowerBound(cuts, start);
    context.fillStyle = "#e8a777";
    for (let index = cutIndex; index < cuts.length && cuts[index] < end; index++) {
      context.fillRect(x(cuts[index]), 21, 1, 53);
    }
    if (panel.hidden) return;
    context.fillStyle = "#9ed9c7";
    for (const word of words) {
      if (word.start >= start && word.start < end) context.fillRect(x(word.start), 72, 1, 4);
    }
  }

  toggle.onclick = () => {
    panel.hidden = !panel.hidden;
    toggle.setAttribute("aria-expanded", String(!panel.hidden));
    if (!panel.hidden) refreshWords();
    refresh();
    redraw();
  };
  analyze.onclick = load;
  $("frame-prev").onclick = () => step(frames, -1, true);
  $("frame-next").onclick = () => step(frames, 1, true);
  $("cut-prev").onclick = () => step(cuts, -1);
  $("cut-next").onclick = () => step(cuts, 1);
  $("timing-in").onclick = () => boundary("start");
  $("timing-out").onclick = () => boundary("end");

  function playheadBoundary() {
    const at = position();
    const frame = frames[lowerBound(frames, at - 1)];
    return frame !== undefined && Math.abs(frame - at) <= 1 ? frame : Math.round(at);
  }

  return { setSource, draw, refresh, refreshWords, snap, playheadBoundary,
    stepFrame: (direction) => step(frames, direction, true) };

}
