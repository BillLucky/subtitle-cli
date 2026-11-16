const STORAGE_KEY = "subtitle-studio:delivery-profiles";
const DEFAULT_LIMITS = {
  columns: { en: 42, zh: 32 },
  reading_speed: { en: 20, zh: 18 },
  min_duration: 1000,
  max_duration: 6000,
  min_gap: 0,
};
const BUILT_INS = [
  ["general", "Standard"],
  ["studio", "Studio"],
];

export function customerProfiles({ post, download, element, onUse, onReturn, active }) {
  const $ = element;
  const dialog = $("profile-dialog");
  const form = $("profile-form");
  const library = $("profile-library");
  const error = form.querySelector(".dialog-error");
  const submit = form.querySelector("[type=submit]");
  let returnTo;
  let profiles = [];
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (Array.isArray(saved)) profiles = saved;
  } catch {
    // A malformed library does not prevent the built-in profiles from loading.
  }

  function options(select, entries, value) {
    select.replaceChildren(...entries.map(([id, label]) => new Option(label, id)));
    select.value = entries.some(([id]) => id === value) ? value : entries[0][0];
  }
  const clientOptions = () => profiles.map(({ id, spec }) => [id, spec.name]);
  const specFor = (id) => profiles.find((entry) => entry.id === id)?.spec;

  function refresh() {
    const entries = [...BUILT_INS, ...clientOptions()];
    options($("quality-profile"), entries, active());
    options($("export-profile"), [entries[0], ["studio", "Studio · stricter checks"], ...clientOptions()], active());
    options(library, [["new", "New profile"], ...clientOptions()], library.value);
  }

  function register(spec, replaceId) {
    const matching = profiles.find((entry) => JSON.stringify(entry.spec) === JSON.stringify(spec));
    if (matching && !replaceId) return matching.id;
    const existing = profiles.some((entry) => entry.id === replaceId);
    const id = existing ? replaceId : "client-" + crypto.randomUUID();
    const next = existing
      ? profiles.map((entry) => entry.id === id ? { id, spec } : entry)
      : [...profiles, { id, spec }];
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    profiles = next;
    refresh();
    return id;
  }

  function displayFields(spec = DEFAULT_LIMITS) {
    $("profile-name").value = spec.name || "";
    for (const lang of ["en", "zh"]) {
      $("profile-" + lang + "-cols").value = spec.columns[lang];
      $("profile-" + lang + "-speed").value = spec.reading_speed[lang];
    }
    $("profile-min").value = spec.min_duration;
    $("profile-max").value = spec.max_duration;
    $("profile-gap").value = spec.min_gap;
  }

  function readFields() {
    return {
      name: $("profile-name").value,
      columns: { en: $("profile-en-cols").valueAsNumber, zh: $("profile-zh-cols").valueAsNumber },
      reading_speed: { en: $("profile-en-speed").valueAsNumber, zh: $("profile-zh-speed").valueAsNumber },
      min_duration: $("profile-min").valueAsNumber,
      max_duration: $("profile-max").valueAsNumber,
      min_gap: $("profile-gap").valueAsNumber,
    };
  }

  async function validate(spec) {
    const response = await post("/api/profile", { profile: spec });
    const normalized = await response.json();
    if (typeof normalized !== "object") throw Error("Choose a customer profile JSON file.");
    return normalized;
  }

  function report(reason) {
    error.textContent = reason.message;
    error.hidden = false;
  }

  function open(source) {
    returnTo = source;
    $(source + "-dialog").close();
    error.hidden = true;
    refresh();
    library.value = specFor(active()) ? active() : "new";
    displayFields(specFor(library.value));
    dialog.showModal();
  }

  document.querySelectorAll("[data-profile-editor]").forEach((button) => {
    button.onclick = () => open(button.dataset.profileEditor);
  });
  $("profile-back").onclick = () => dialog.close();
  dialog.addEventListener("close", () => {
    if (returnTo) onReturn(returnTo);
    returnTo = undefined;
  });
  library.onchange = () => {
    error.hidden = true;
    displayFields(specFor(library.value));
  };
  $("profile-import").onchange = async () => {
    error.hidden = true;
    const input = $("profile-import");
    const file = input.files[0];
    if (!file) return;
    try {
      if (file.size > 32_000) throw Error("Choose a profile JSON smaller than 32 KB.");
      const normalized = await validate(JSON.parse(await file.text()));
      if (!dialog.open) return;
      library.value = "new";
      displayFields(normalized);
    } catch (reason) { report(reason); }
    finally { input.value = ""; }
  };
  $("profile-download").onclick = async () => {
    error.hidden = true;
    if (!form.reportValidity()) return;
    try {
      const spec = await validate(readFields());
      const name = spec.name.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "") || "client";
      download(new Blob([JSON.stringify(spec, null, 2) + "\n"], { type: "application/json" }), name + "-profile.json");
    } catch (reason) { report(reason); }
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    error.hidden = true;
    submit.disabled = true;
    try {
      const spec = await validate(readFields());
      if (!dialog.open) return;
      const id = register(spec, library.value === "new" ? undefined : library.value);
      onUse(id);
      dialog.close();
    } catch (reason) { report(reason); }
    finally { submit.disabled = false; }
  };

  return {
    refresh,
    value: (id) => specFor(id) || (id === "studio" ? "studio" : "general"),
    register,
    includes: (id) => id === "studio" || id === "general" || Boolean(specFor(id)),
  };
}
