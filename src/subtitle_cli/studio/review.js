const LABELS = {
  draft: "Draft",
  review: "In review",
  changes_requested: "Changes requested",
  approved: "Approved",
};

export function reviewPanel({ element, post, download, getDraft, setReview, openProject, selectedCue, jump, formatTime, notify, mayOpen }) {
  const $ = element;
  const dialog = $("review-dialog");
  const author = $("review-author");
  const role = $("review-role");
  const note = $("review-note");
  const comment = $("review-comment");
  const banner = $("review-status");
  const failure = $("review-error");
  const actions = ["review-add-comment", "review-submit", "review-changes", "review-approve", "review-download"];
  let busy = false;
  let epoch = 0;
  const identityKey = "subtitle-studio:reviewer-identity";
  try {
    const saved = JSON.parse(sessionStorage.getItem(identityKey));
    if (saved) {
      author.value = saved.author || "";
      role.value = saved.role === "reviewer" ? "reviewer" : "editor";
    }
  } catch {
    // A session can still be reviewed with no stored display name.
  }

  function node(tag, text, className) {
    const item = document.createElement(tag);
    item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function button(label, action) {
    const item = node("button", label, "button subtle");
    item.type = "button";
    item.onclick = action;
    return item;
  }

  async function send(action, draft, extra = {}) {
    const response = await post("/api/review", { action, project: draft, ...extra });
    return response.json();
  }

  function updateRole() {
    $("review-submit").hidden = role.value !== "editor";
    for (const id of ["review-changes", "review-approve"]) $(id).hidden = role.value !== "reviewer";
    for (const id of actions) $(id).disabled = busy;
  }

  function identity() {
    if (!author.value.trim()) {
      author.focus();
      throw Error("Enter your name to record this review action.");
    }
    const identity = { author: author.value.trim(), role: role.value };
    try { sessionStorage.setItem(identityKey, JSON.stringify(identity)); }
    catch { /* The name is still recorded in the review action. */ }
    return identity;
  }

  function renderProject(draft) {
    banner.textContent = LABELS[draft.status] || "Draft";
    banner.dataset.state = draft.status;
    if (draft.revisions.length) {
      const last = draft.revisions.at(-1);
      if (last.content_id !== draft.content_id) banner.textContent += " · Changes since last recorded version";
    }
    const cue = selectedCue();
    $("review-comment-label").textContent = cue
      ? "Comment at " + formatTime(cue.start, true) : "Select a cue before adding a comment";
    const comments = $("review-comments");
    comments.replaceChildren();
    for (const entry of [...draft.comments].reverse()) {
      const row = node("article", "", "review-entry");
      row.append(
        node("span", entry.author + " · " + entry.role + " · " + (entry.resolved ? "Resolved" : "Open"), "review-entry-meta"),
        node("p", entry.text),
        button(formatTime(entry.start, true), () => {
          dialog.close();
          jump(entry.start);
        }),
        button(entry.resolved ? "Reopen" : "Resolve", () => execute(async () => {
          const updated = getDraft();
          const item = updated.comments.find((item) => item.id === entry.id);
          item.resolved = !item.resolved;
          const normalized = await send("normalize", updated);
          await setReview(normalized);
          renderProject(normalized);
        })),
      );
      comments.append(row);
    }
    if (!draft.comments.length) comments.append(node("p", "No comments yet.", "muted"));
    const versions = $("review-revisions");
    versions.replaceChildren();
    for (const entry of [...draft.revisions].reverse()) {
      const row = node("article", "", "review-entry");
      const date = new Date(entry.at);
      row.append(
        node("strong", LABELS[entry.status]),
        node("span", entry.author + " · " + date.toLocaleString(), "review-entry-meta"),
      );
      if (entry.note) row.append(node("p", entry.note));
      row.append(button("Compare to working copy", () => execute(async () => {
        const result = await send("compare", getDraft(), { revision_id: entry.id });
        renderDifference(result);
      })));
      versions.append(row);
    }
    if (!draft.revisions.length) versions.append(node("p", "No versions yet.", "muted"));
  }

  function renderDifference(result) {
    const pane = $("review-compare");
    const changes = result.change_count;
    const info = [];
    if (result.profile_changed) info.push("Delivery profile changed");
    if (result.glossary_changed) info.push("Glossary changed");
    pane.replaceChildren(
      node("h3", "Compare with " + result.before.author + "’s version"),
      node("p", changes
        ? changes + " changed ranges · " + result.changed_before + " previous cues · " + result.changed_after + " current cues"
        : "Caption text and timecodes match."),
    );
    if (info.length) pane.append(node("p", info.join(" · ")));
    for (const range of result.changes) {
      const row = node("div", "", "review-diff");
      for (const [label, items] of [["Previous", range.before], ["Current", range.after]]) {
        const side = node("section", "");
        side.append(node("strong", label));
        for (const cue of items) {
          side.append(
            node("p", formatTime(cue.start, true) + " → " + formatTime(cue.end, true), "review-entry-meta"),
            node("p", cue.en),
            node("p", cue.zh),
          );
        }
        if (!items.length) side.append(node("p", "No cues in this range."));
        row.append(side);
      }
      pane.append(row);
    }
    if (result.truncated) pane.append(node("p", "Showing the first changed ranges."));
    pane.hidden = false;
  }

  async function execute(action) {
    if (busy) return;
    const current = epoch;
    busy = true;
    failure.hidden = true;
    updateRole();
    try { await action(); }
    catch (error) {
      if (current === epoch) {
        failure.textContent = error.message;
        failure.hidden = false;
      }
    } finally {
      busy = false;
      updateRole();
    }
  }

  function record(status) {
    return execute(async () => {
      const revision = { ...identity(), status, note: note.value.trim() };
      const result = await send("record", getDraft(), { revision });
      await setReview(result);
      note.value = "";
      renderProject(result);
    });
  }

  $("review-button").onclick = () => {
    if (!mayOpen()) return;
    epoch++;
    $("review-compare").hidden = true;
    failure.hidden = true;
    banner.textContent = "Checking the working copy…";
    banner.removeAttribute("data-state");
    dialog.showModal();
    execute(async () => {
      const normalized = await send("normalize", getDraft());
      renderProject(normalized);
    });
  };
  dialog.addEventListener("cancel", (event) => {
    if (busy) event.preventDefault();
  });
  dialog.querySelector("[data-close]").addEventListener("click", (event) => {
    if (busy) event.stopImmediatePropagation();
  }, true);
  role.onchange = updateRole;
  $("review-submit").onclick = () => record("review");
  $("review-changes").onclick = () => record("changes_requested");
  $("review-approve").onclick = () => record("approved");
  $("review-add-comment").onclick = () => execute(async () => {
    const by = identity();
    const cue = selectedCue();
    if (!cue || !comment.value.trim()) throw Error("Select a cue and enter a comment.");
    const draft = getDraft();
    draft.comments.push({
      ...by, id: crypto.randomUUID(), text: comment.value.trim(), at: new Date().toISOString(),
      start: cue.start, end: cue.end, resolved: false,
    });
    const normalized = await send("normalize", draft);
    await setReview(normalized);
    comment.value = "";
    renderProject(normalized);
  });
  $("review-download").onclick = () => execute(async () => {
    const { duration, ...portable } = getDraft();
    const data = await send("normalize", portable);
    const name = data.title.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "") || "subtitles";
    download(new Blob([JSON.stringify(data) + "\n"], { type: "application/json" }), name + "-project.json");
    notify("Project file ready to share.");
  });

  $("review-open").onclick = async () => {
    const input = $("review-import");
    const file = input.files[0];
    const status = $("review-import-status");
    status.hidden = false;
    if (!file) {
      status.textContent = "Choose a project JSON file.";
      return;
    }
    const openButton = $("review-open");
    status.textContent = "Checking project file…";
    openButton.disabled = true;
    try {
      if (file.size > 16 * 1024 * 1024) throw Error("Choose a project file smaller than 16 MiB.");
      const normalized = await send("import", JSON.parse(await file.text()));
      if (!$("import-dialog").open) return;
      await openProject(normalized);
      input.value = "";
      $("import-dialog").close();
      status.hidden = true;
      notify("Opened a separate project copy.");
    } catch (error) {
      status.textContent = error.message;
    } finally { openButton.disabled = false; }
  };
}
