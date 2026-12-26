(() => {
  "use strict";

  const action = location.pathname.split("/").pop().replace(".html", "");
  const event = {
    "channel-control": "channels",
    "mix-level": "mixes",
    "output-level": "outputs",
  }[action];
  const saved = [];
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
