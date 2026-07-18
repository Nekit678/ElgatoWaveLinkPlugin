(() => {
  "use strict";

  const channelSelect = document.getElementById("channel");
  const status = document.getElementById("status");
  let websocket;
  let context;
  let action;
  let settings = {};

  function send(message) {
    if (websocket?.readyState === WebSocket.OPEN) {
      websocket.send(JSON.stringify(message));
    }
  }

  function renderChannels(payload) {
    const channels = Array.isArray(payload.channels) ? payload.channels : [];
    const selectedChannelId = payload.selectedChannelId || settings.channelId || "";
    channelSelect.replaceChildren();

    for (const channel of channels) {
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
    status.textContent = channelSelect.disabled
      ? "No Wave Link channels are available."
      : "Press the key or dial to mute or unmute this channel.";
  }

  channelSelect.addEventListener("change", () => {
    settings = { ...settings, channelId: channelSelect.value };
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
      }
      if (message.event === "sendToPropertyInspector" && message.payload?.event === "channels") {
        renderChannels(message.payload);
      }
    });
  };
})();
