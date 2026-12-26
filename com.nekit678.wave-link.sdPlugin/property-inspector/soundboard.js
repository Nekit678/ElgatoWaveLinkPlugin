(() => {
  "use strict";

  const client = window.MiraBoxPropertyInspector;
  const modeInputs = document.querySelectorAll('input[name="mode"]');
  const soundField = document.getElementById("sound-field");
  const categoryField = document.getElementById("category-field");
  const soundSelect = document.getElementById("sound");
  const categorySelect = document.getElementById("category");
  const status = document.getElementById("status");
  let settings = {};
  let sounds = [];
  let categories = [];
  let boardStatus = "loading";

  function render() {
    const shuffle = settings.mode === "shuffle";
    for (const input of modeInputs) {
      input.checked = input.value === (shuffle ? "shuffle" : "play");
    }
    soundField.hidden = shuffle;
    categoryField.hidden = !shuffle;

    if (boardStatus !== "ready") {
      soundSelect.disabled = true;
      categorySelect.disabled = true;
      if (boardStatus === "unsupported") {
        status.textContent = "Soundboard requires Wave Link 3.5 or later.";
      } else if (boardStatus === "error") {
        status.textContent = "Could not load sounds. Check Wave Link and reopen the settings.";
      } else {
        status.textContent = "Waiting for Wave Link to load sounds…";
      }
      return;
    }

    const empty = "No sounds available. Add sounds in Wave Link.";
    if (!shuffle) {
      const names = new Map(categories.map((item) => [item.id, item.name]));
      const options = sounds.map(({ id, name, categoryId }) => ({
        id,
        name: names.has(categoryId) ? `${names.get(categoryId)} · ${name}` : name,
      }));
      renderTargetOptions(soundSelect, options, settings.soundId, "Sound unavailable");
      status.textContent = targetWarning(soundSelect, "sound", empty)
        || "Press the key to play this sound using its settings in Wave Link.";
      return;
    }

    const options = [
      { id: "all", name: "All sounds" },
      { id: "uncategorized", name: "Uncategorized" },
      ...categories,
    ];
    const category = settings.categoryId || "all";
    renderTargetOptions(categorySelect, options, category, "Category unavailable");
    const categoryId = category === "uncategorized" ? "" : category;
    const warning = targetWarning(categorySelect, "category", empty);
    if (warning || !sounds.length) {
      status.textContent = warning || empty;
    } else if (category === "all" || sounds.some((sound) => sound.categoryId === categoryId)) {
      status.textContent = "Press the key to play a random sound.";
    } else {
      status.textContent = "No sounds in this category. Choose another or add sounds in Wave Link.";
    }
  }

  function save(changes) {
    settings = { mode: "play", categoryId: "all", ...settings, ...changes };
    render();
    client.setSettings(settings);
  }

  for (const input of modeInputs) {
    input.addEventListener("change", () => save({ mode: input.value }));
  }
  soundSelect.addEventListener("change", () => save({ soundId: soundSelect.value }));
  categorySelect.addEventListener("change", () => save({ categoryId: categorySelect.value }));

  client.on("connected", () => {
    settings = client.settings;
    boardStatus = "loading";
    render();
    client.sendToPlugin({ event: "getSoundboard" });
  });

  client.on("didReceiveSettings", () => {
    settings = client.settings;
    render();
  });

  client.on("sendToPropertyInspector", ({ payload }) => {
    if (payload?.event !== "soundboard") return;
    boardStatus = payload.status;
    sounds = validTargetOptions(payload.sounds);
    categories = validTargetOptions(payload.categories);
    if (["play", "shuffle"].includes(payload.mode)) settings.mode = payload.mode;
    if (typeof payload.selectedSoundId === "string" && payload.selectedSoundId) {
      settings.soundId = payload.selectedSoundId;
    }
    if (typeof payload.selectedCategoryId === "string" && payload.selectedCategoryId) {
      settings.categoryId = payload.selectedCategoryId;
    }
    render();
  });
})();
