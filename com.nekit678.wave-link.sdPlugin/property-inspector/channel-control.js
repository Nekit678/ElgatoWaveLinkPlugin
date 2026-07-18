(() => {
  "use strict";

  const channelSelect = document.getElementById("channel");
  const mixSelect = document.getElementById("mix");
  const status = document.getElementById("status");
  let websocket;
  let context;
  let action;
  let settings = {};
  let availableChannels = [];

  function send(message) {
    if (websocket?.readyState === WebSocket.OPEN) {
      websocket.send(JSON.stringify(message));
    }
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
    status.textContent = channelSelect.disabled
      ? "No Wave Link channels are available."
      : mixSelect.disabled
        ? "This channel is not available in any mix."
        : "Press the key or dial to mute or unmute this channel in the selected mix.";
  }

  channelSelect.addEventListener("change", () => {
    const channel = availableChannels.find((item) => item.id === channelSelect.value);
    const firstMixId = Array.isArray(channel?.mixes) ? channel.mixes[0]?.id : undefined;
    settings = { ...settings, channelId: channelSelect.value };
    if (typeof firstMixId === "string") {
      settings.mixId = firstMixId;
    } else {
      delete settings.mixId;
    }
    renderMixes(channel, settings.mixId || "");
    send({ event: "setSettings", context, payload: settings });
  });

  mixSelect.addEventListener("change", () => {
    settings = { ...settings, mixId: mixSelect.value };
    send({ event: "setSettings", context, payload: settings });
  });

  window.connectElgatoStreamDeckSocket = (
    port,
    propertyInspectorUUID,
    registerEvent,
    _info,
    actionInfo,
  ) => {
    context = propertyInspectorUUID;
    const parsedActionInfo = JSON.parse(actionInfo);
    action = parsedActionInfo.action;
    settings = parsedActionInfo.payload?.settings || {};
    websocket = new WebSocket(`ws://127.0.0.1:${port}`);

    websocket.addEventListener("open", () => {
      send({ event: registerEvent, uuid: propertyInspectorUUID });
      send({
        event: "sendToPlugin",
        action,
        context,
        payload: { event: "getChannels" },
      });
    });

    websocket.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (message.event === "didReceiveSettings") {
        settings = message.payload?.settings || {};
        if (availableChannels.length > 0) {
          renderChannels({
            channels: availableChannels,
            selectedChannelId: settings.channelId,
            selectedMixId: settings.mixId,
          });
        }
      }
      if (message.event === "sendToPropertyInspector" && message.payload?.event === "channels") {
        renderChannels(message.payload);
      }
    });
  };
})();
