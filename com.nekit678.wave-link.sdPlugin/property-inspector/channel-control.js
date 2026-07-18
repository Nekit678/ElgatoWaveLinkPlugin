(() => {
  "use strict";

  const client = window.MiraBoxPropertyInspector;
  const channelSelect = document.getElementById("channel");
  const mixSelect = document.getElementById("mix");
  const typeInputs = [...document.querySelectorAll('input[name="type"]')];
  const setField = document.getElementById("set-field");
  const setLevel = document.getElementById("set-level");
  const setValue = document.getElementById("set-value");
  const fadingField = document.getElementById("fading-field");
  const fading = document.getElementById("fading");
  const fadingValue = document.getElementById("fading-value");
  const adjustField = document.getElementById("adjust-field");
  const adjust = document.getElementById("adjust");
  const styleField = document.getElementById("style-field");
  const style = document.getElementById("style");
  const status = document.getElementById("status");
  let settings = {};
  let availableChannels = [];

  function numberSetting(value, fallback, minimum, maximum) {
    return typeof value === "number" && Number.isFinite(value)
      ? Math.max(minimum, Math.min(maximum, value))
      : fallback;
  }

  function selectedType() {
    return typeInputs.find((input) => input.checked)?.value || "mute";
  }

  function updateRangeLabels() {
    setValue.value = `${setLevel.value}%`;
    const seconds = Number(fading.value);
    fadingValue.value = seconds === 0 ? "Off" : `${seconds}s`;
  }

  function renderSettings() {
    const type = ["mute", "set", "adjust"].includes(settings.type)
      ? settings.type
      : "mute";
    for (const input of typeInputs) {
      input.checked = input.value === type;
    }
    setLevel.value = String(Math.round(numberSetting(settings.set, 1, 0, 1) * 100));
    fading.value = String(numberSetting(settings.fading, 0, 0, 5));
    adjust.value = String(Math.round(numberSetting(settings.adjust, 0.01, -0.1, 0.1) * 100));
    style.value = ["static", "dynamic"].includes(settings.style)
      ? settings.style
      : "static";
    setField.hidden = type !== "set";
    fadingField.hidden = type !== "set";
    adjustField.hidden = type !== "adjust";
    styleField.hidden = type !== "adjust";
    updateRangeLabels();
    updateStatus();
  }

  function saveControlSettings() {
    settings = {
      ...settings,
      type: selectedType(),
      set: Number(setLevel.value) / 100,
      fading: Number(fading.value),
      adjust: Number(adjust.value) / 100,
      style: style.value,
    };
    client.setSettings(settings);
  }

  function updateStatus() {
    if (channelSelect.disabled) {
      status.textContent = "No Wave Link channels are available.";
      return;
    }
    if (mixSelect.disabled) {
      status.textContent = "This channel is not available in any mix.";
      return;
    }
    if (selectedType() === "set") {
      const fadeText = Number(fading.value) === 0 ? "" : ` over ${fading.value}s`;
      status.textContent = `Press the key to set this channel to ${setLevel.value}%${fadeText}.`;
      return;
    }
    if (selectedType() === "adjust") {
      status.textContent = `Press the key to adjust this channel by ${adjust.value}%.`;
      return;
    }
    status.textContent = mixSelect.value === "all"
      ? "Press the key or dial to mute or unmute this channel globally."
      : "Press the key or dial to mute or unmute this channel in the selected mix.";
  }

  function renderMixes(channel, selectedMixId) {
    const mixes = Array.isArray(channel?.mixes) ? channel.mixes : [];
    mixSelect.replaceChildren();

    for (const mix of mixes) {
      if (typeof mix?.id !== "string" || typeof mix?.name !== "string") {
        continue;
      }
      const option = document.createElement("option");
      option.value = mix.id;
      option.textContent = mix.name;
      option.selected = mix.id === selectedMixId;
      mixSelect.append(option);
    }

    mixSelect.disabled = mixSelect.options.length === 0;
  }

  function renderChannels(payload) {
    availableChannels = Array.isArray(payload.channels) ? payload.channels : [];
    const selectedChannelId = payload.selectedChannelId || settings.channelId || "";
    const selectedMixId = payload.selectedMixId || settings.mixId || "";
    channelSelect.replaceChildren();

    for (const channel of availableChannels) {
      if (typeof channel?.id !== "string" || typeof channel?.name !== "string") {
        continue;
      }
      const option = document.createElement("option");
      option.value = channel.id;
      option.textContent = channel.name;
      option.selected = channel.id === selectedChannelId;
      channelSelect.append(option);
    }

    channelSelect.disabled = channelSelect.options.length === 0;
    const channel = availableChannels.find((item) => item.id === channelSelect.value);
    renderMixes(channel, selectedMixId);
    updateStatus();
  }

  for (const input of typeInputs) {
    input.addEventListener("change", () => {
      settings = { ...settings, type: input.value };
      renderSettings();
      saveControlSettings();
    });
  }

  setLevel.addEventListener("input", () => {
    updateRangeLabels();
    updateStatus();
  });
  setLevel.addEventListener("change", saveControlSettings);

  fading.addEventListener("input", () => {
    updateRangeLabels();
    updateStatus();
  });
  fading.addEventListener("change", saveControlSettings);

  adjust.addEventListener("input", updateStatus);
  adjust.addEventListener("change", saveControlSettings);
  style.addEventListener("change", saveControlSettings);

  channelSelect.addEventListener("change", () => {
    const channel = availableChannels.find((item) => item.id === channelSelect.value);
    const firstMixId = Array.isArray(channel?.mixes)
      ? channel.mixes.find((mix) => mix?.id !== "all")?.id || channel.mixes[0]?.id
      : undefined;
    settings = { ...settings, channelId: channelSelect.value };
    if (typeof firstMixId === "string") {
      settings.mixId = firstMixId;
    } else {
      delete settings.mixId;
    }
    renderMixes(channel, settings.mixId || "");
    updateStatus();
    client.setSettings(settings);
  });

  mixSelect.addEventListener("change", () => {
    settings = { ...settings, mixId: mixSelect.value };
    client.setSettings(settings);
  });

  client.on("connected", () => {
    settings = client.settings;
    renderSettings();
    client.sendToPlugin({ event: "getChannels" });
  });

  client.on("didReceiveSettings", () => {
    settings = client.settings;
    renderSettings();
    if (availableChannels.length > 0) {
      renderChannels({
        channels: availableChannels,
        selectedChannelId: settings.channelId,
        selectedMixId: settings.mixId,
      });
    }
  });

  client.on("sendToPropertyInspector", (message) => {
    if (message.payload?.event === "channels") {
      renderChannels(message.payload);
    }
  });
})();
