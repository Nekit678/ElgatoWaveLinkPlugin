(() => {
  "use strict";

  const client = window.MiraBoxPropertyInspector;
  const deviceSelect = document.getElementById("device");
  const typeField = document.getElementById("type-field");
  const typeInputs = [...document.querySelectorAll('input[name="type"]')];
  const setField = document.getElementById("set-field");
  const setLevel = document.getElementById("set-level");
  const setValue = document.getElementById("set-value");
  const fadingField = document.getElementById("fading-field");
  const fading = document.getElementById("fading");
  const fadingValue = document.getElementById("fading-value");
  const adjustField = document.getElementById("adjust-field");
  const adjust = document.getElementById("adjust");
  const adjustMin = document.getElementById("adjust-min");
  const adjustMax = document.getElementById("adjust-max");
  const styleField = document.getElementById("style-field");
  const style = document.getElementById("style");
  const status = document.getElementById("status");
  let settings = {};
  let availableOutputs = null;
  let isEncoder = false;
  let isTouchBar = false;

  const buttonStyles = [
    ["static", "Static"],
    ["dynamic", "Dynamic"],
  ];
  const encoderStyles = [
    ["level-meter-and-volume-slider", "Level meter + Volume slider"],
    ["level-meter", "Level meter"],
    ["volume-slider", "Volume slider"],
  ];

  function numberSetting(value, fallback, minimum, maximum) {
    return typeof value === "number" && Number.isFinite(value)
      ? Math.max(minimum, Math.min(maximum, value))
      : fallback;
  }

  function selectedType() {
    return typeInputs.find((input) => input.checked)?.value || "mute";
  }

  function outputKey(deviceId, outputId) {
    return JSON.stringify([deviceId, outputId]);
  }

  function updateRangeLabels() {
    setValue.value = `${setLevel.value}%`;
    const seconds = Number(fading.value);
    fadingValue.value = seconds === 0 ? "Off" : `${seconds}s`;
  }

  function renderStyleOptions(selectedStyle) {
    const styles = isEncoder || isTouchBar ? encoderStyles : buttonStyles;
    style.replaceChildren();
    for (const [value, label] of styles) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      style.append(option);
    }
    const fallback = styles[0][0];
    const resolvedStyle = styles.some(([value]) => value === selectedStyle)
      ? selectedStyle
      : fallback;
    style.value = resolvedStyle;
    if (resolvedStyle !== selectedStyle) {
      settings = { ...settings, style: resolvedStyle };
      client.setSettings(settings);
    }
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
    if (isEncoder) {
      const encoderAdjustment = Math.abs(numberSetting(settings.adjust, 0.01, -0.1, 0.1));
      adjust.min = "1";
      adjust.max = "5";
      adjust.value = String(Math.round(Math.max(0.01, Math.min(0.05, encoderAdjustment)) * 100));
      adjustMin.textContent = "1%";
      adjustMax.textContent = "5%";
    } else {
      adjust.min = "-10";
      adjust.max = "10";
      adjust.value = String(Math.round(numberSetting(settings.adjust, 0.01, -0.1, 0.1) * 100));
      adjustMin.textContent = "-10%";
      adjustMax.textContent = "10%";
    }
    renderStyleOptions(settings.style);
    typeField.hidden = isEncoder || isTouchBar;
    setField.hidden = isEncoder || isTouchBar || type !== "set";
    fadingField.hidden = isEncoder || isTouchBar || type !== "set";
    adjustField.hidden = isTouchBar || (!isEncoder && type !== "adjust");
    styleField.hidden = !(isEncoder || isTouchBar) && type !== "adjust";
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
    const warning = targetWarning(deviceSelect, "output", "No controllable output devices are available.");
    if (warning) {
      status.textContent = warning;
      return;
    }
    if (isEncoder) {
      status.textContent = "Turn to adjust output volume; press the dial or screen to mute or unmute.";
      return;
    }
    if (isTouchBar) {
      status.textContent = "Tap the Touch Bar to mute or unmute; the scale shows output level and volume.";
      return;
    }
    if (selectedType() === "set") {
      const fadeText = Number(fading.value) === 0 ? "" : ` over ${fading.value}s`;
      status.textContent = `Press the key to set this output to ${setLevel.value}%${fadeText}.`;
      return;
    }
    if (selectedType() === "adjust") {
      status.textContent = `Press the key to adjust this output by ${adjust.value}%.`;
      return;
    }
    status.textContent = "Press the key or dial to mute or unmute this output.";
  }

  function renderOutputs(payload = {}) {
    const deviceId = payload.selectedDeviceId || settings.outputDeviceId;
    const outputId = payload.selectedOutputId || settings.outputId;
    const selectedKey = deviceId && outputId
      ? outputKey(deviceId, outputId)
      : availableOutputs.find((item) => item.deviceId === deviceId || item.outputId === outputId)?.id;
    renderTargetOptions(deviceSelect, availableOutputs, selectedKey, "Output unavailable");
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

  deviceSelect.addEventListener("change", () => {
    const output = availableOutputs.find((item) => item.id === deviceSelect.value);
    if (!output) {
      return;
    }
    settings = {
      ...settings,
      outputDeviceId: output.deviceId,
      outputId: output.outputId,
    };
    renderOutputs();
    client.setSettings(settings);
  });

  client.on("connected", () => {
    settings = client.settings;
    const controller = client.actionInfo.payload?.controller;
    const coordinates = client.actionInfo.payload?.coordinates;
    isEncoder = controller === "Knob" || controller === "Encoder";
    isTouchBar =
      controller === "SecondaryScreen" ||
      (controller === "Keypad" && coordinates?.column === -1 && coordinates?.row === -1);
    renderSettings();
    client.sendToPlugin({
      event: "getOutputs",
      controller: isTouchBar ? "SecondaryScreen" : controller,
    });
  });

  client.on("didReceiveSettings", () => {
    settings = client.settings;
    renderSettings();
    if (availableOutputs) {
      renderOutputs();
    }
  });

  client.on("sendToPropertyInspector", (message) => {
    if (message.payload?.event === "outputs") {
      const outputs = Array.isArray(message.payload.outputs) ? message.payload.outputs : [];
      availableOutputs = outputs
        .filter((output) =>
          typeof output?.deviceId === "string" &&
          typeof output.outputId === "string" &&
          typeof output.name === "string"
        )
        .map((output) => ({ ...output, id: outputKey(output.deviceId, output.outputId) }));
      renderOutputs(message.payload);
    }
  });
})();
