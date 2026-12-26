(() => {
  "use strict";

  const client = window.MiraBoxPropertyInspector;
  const fields = document.querySelectorAll(".field");
  const status = document.getElementById("status");

  function setConnected(connected) {
    for (const field of fields) {
      field.inert = !connected;
    }
  }

  setConnected(false);
  client.on("connected", () => setConnected(true));
  client.on("disconnected", () => {
    setConnected(false);
    status.textContent = "Disconnected from Stream Dock. Reopen the settings to reconnect.";
  });
  client.on("sendError", () => {
    status.textContent = "Could not send changes to Stream Dock. Reopen the settings to refresh.";
  });
})();
