(() => {
  "use strict";

  const action = location.pathname.split("/").pop().replace(".html", "");
  const event = {
    "channel-control": "channels",
    "mix-level": "mixes",
    "output-level": "outputs",
  }[action];
  const saved = [];
  const requests = [];
  let socket;
  window.WebSocket = class extends EventTarget {
    static OPEN = 1;
    readyState = 1;
    constructor() {
      super();
      socket = this;
    }
    send(data) {
      const message = JSON.parse(data);
      if (message.event === "setSettings") saved.push(message.payload);
      if (message.event === "sendToPlugin") requests.push(message.payload.event);
    }
  };

  function receive(event, payload) {
    const data = JSON.stringify({ event, payload });
    socket.dispatchEvent(new MessageEvent("message", { data }));
  }

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }

  function loadSettings(settings) {
    receive("didReceiveSettings", { settings: { ...settings, style: "static", extra: 42 } });
  }

  function show(items, selected = {}) {
    receive("sendToPropertyInspector", {
      event,
      [event]: items,
      selectedChannelId: selected.channelId,
      selectedMixId: selected.mixId,
      selectedDeviceId: selected.outputDeviceId,
      selectedOutputId: selected.outputId,
    });
  }

  function exercise(field, settings, missing, restored, replacement) {
    const select = document.getElementById(field);
    const status = document.getElementById("status");
    const unavailable = () => /unavailable/i.test(status.textContent);
    saved.length = 0;

    loadSettings({});
    show(missing);
    check(!unavailable() && select.options.length === 1, field + " has no saved selection");
    show(missing, settings);
    check(unavailable(), field + " ignored the selection from the plugin");
    loadSettings(replacement);
    check(!unavailable(), field + " ignored the updated settings");
    loadSettings(settings);
    check(unavailable(), field + " ignored the missing selection in settings");

    show(restored, settings);
    const original = select.value;
    show(missing);
    check(select.value === original, field + " lost the saved value");
    check(select.selectedOptions[0]?.disabled, field + " silently switched to another target");
    check(/unavailable/i.test(select.selectedOptions[0].textContent), field + " needs a label");
    check(unavailable(), field + " needs a warning");
    if (field === "channel") {
      check(document.getElementById("mix").disabled, "Another channel's mixes are selectable");
    }
    show([]);
    check(select.disabled, field + " has no alternatives");
    show(restored);
    check(select.value === original && !unavailable(), field + " did not recover");
    show(missing);
    check(!select.disabled && select.options.length === 2, field + " cannot be replaced");
    check(saved.length === 0, "Refreshing the list changed settings");
    select.selectedIndex = [...select.options].findIndex((option) => !option.disabled);
    select.dispatchEvent(new Event("change"));
    check(!unavailable() && select.options.length === 1, field + " still shows unavailable");
    check(saved.length === 1 && saved[0].extra === 42, "Expected one settings update");
    for (const [key, value] of Object.entries(replacement)) {
      check(saved[0][key] === value, "Incorrect replacement for " + key);
    }
  }

  function exerciseSoundboard() {
    const sound = document.getElementById("sound");
    const category = document.getElementById("category");
    const status = document.getElementById("status");
    const play = document.getElementById("mode-play");
    const shuffle = document.getElementById("mode-shuffle");
    const effects = { id: "cc682cb7-e215-4810-ae84-4bdb2df931da", name: "Effects" };
    const bell = { id: "bell", name: "Bell", categoryId: effects.id };
    const ring = { id: "ring", name: "Bell", categoryId: "" };
    const showBoard = (payload) => receive("sendToPropertyInspector", {
      event: "soundboard", sounds: [ring, bell], categories: [effects], status: "ready", ...payload,
    });

    check(requests[0] === "getSoundboard", "Missing Soundboard request");
    loadSettings({ mode: "play" });
    showBoard({ status: "loading" });
    check(sound.disabled, "Loading sounds should not be selectable");
    showBoard({ status: "unsupported" });
    check(sound.disabled && status.textContent.includes("3.5"), "Missing Wave Link version notice");
    showBoard({ status: "error" });
    check(sound.disabled && /could not/i.test(status.textContent), "Missing Soundboard error");
    showBoard({ sounds: [] });
    check(sound.disabled && /no sounds/i.test(status.textContent), "Empty library not explained");
    showBoard({ mode: "play", selectedSoundId: "bell", selectedCategoryId: "all" });
    check(play.checked && sound.value === "bell", "Sound selection from plugin ignored");
    check(sound.selectedOptions[0].textContent.includes("Effects"), "Missing category label");
    showBoard({ sounds: [ring] });
    check(sound.selectedOptions[0].disabled && /unavailable/i.test(status.textContent),
      "Missing sound replaced with a different one");
    showBoard({});
    check(sound.value === "bell" && !sound.selectedOptions[0].disabled, "Sound did not return");
    check(saved.length === 0, "Library updates should not save settings");
    sound.value = "ring";
    sound.dispatchEvent(new Event("change"));
    check(saved.length === 1 && saved[0].soundId === "ring", "Sound not saved");
    shuffle.click();
    check(sound.parentElement.hidden && !category.parentElement.hidden, "Wrong Shuffle controls");
    check(category.value === "all" && saved[1].mode === "shuffle", "Expected Shuffle all");
    category.value = effects.id;
    category.dispatchEvent(new Event("change"));
    check(saved[2].categoryId === effects.id, "Category not saved");
    showBoard({ categories: [], sounds: [ring] });
    check(category.selectedOptions[0].disabled && /unavailable/i.test(status.textContent),
      "Missing category silently replaced");
    showBoard({ sounds: [ring] });
    check(category.value === effects.id && /no sounds/i.test(status.textContent),
      "Empty category not explained");
    category.value = "uncategorized";
    category.dispatchEvent(new Event("change"));
    check(saved[3].categoryId === "uncategorized", "Uncategorized not saved");
    play.click();
    check(sound.value === "ring" && !sound.parentElement.hidden, "Play lost sound");
    check(saved.length === 5 && saved[4].extra === 42 && saved[4].soundId === "ring",
      "Mode change overwrote existing settings");
    loadSettings({ mode: "shuffle", categoryId: effects.id });
    check(shuffle.checked && category.value === effects.id, "Updated settings ignored");
    check(saved.length === 5, "Receiving settings should not save settings");
  }

  try {
    window.connectElgatoStreamDeckSocket(1234, "test", "registerPropertyInspector", {}, {
      action, payload: { controller: "Keypad", settings: { style: "static" } },
    });
    socket.dispatchEvent(new Event("open"));
    const all = { id: "all", name: "All" };
    const monitor = { id: "monitor", name: "Monitor" };
    const stream = { id: "stream", name: "Stream" };
    if (action === "channel-control") {
      const music = { id: "music", name: "Music", mixes: [all, monitor] };
      const mic = { id: "mic", name: "Mic", mixes: [all, stream] };
      const settings = { channelId: "mic", mixId: "stream" };
      exercise("channel", settings, [music], [music, mic], { channelId: "music", mixId: "monitor" });
      exercise("mix", settings, [{ ...mic, mixes: [all] }], [mic], { channelId: "mic", mixId: "all" });
    } else if (action === "mix-level") {
      exercise("mix", { mixId: "stream" }, [monitor], [monitor, stream], { mixId: "monitor" });
    } else if (action === "soundboard") {
      exerciseSoundboard();
    } else {
      const speakers = { deviceId: "dock", outputId: "speakers", name: "Speakers" };
      const phones = { deviceId: "dock", outputId: "phones", name: "Headphones" };
      exercise(
        "device",
        { outputDeviceId: "dock", outputId: "phones" },
        [speakers],
        [speakers, phones],
        { outputDeviceId: "dock", outputId: "speakers" },
      );
    }
    document.body.textContent = "Passed";
  } catch (error) {
    document.body.textContent = String(error);
  }
})();
