from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .plugin import Plugin


class Action:
    """Base class for one action instance placed on a Stream Dock device."""

    def __init__(
        self,
        action: str,
        context: str,
        settings: dict[str, Any],
        plugin: Plugin,
    ) -> None:
        self.action = action
        self.context = context
        self.settings = settings
        self.plugin = plugin

    def _send(self, message: dict[str, Any]) -> None:
        self.plugin.ws.send(json.dumps(message, ensure_ascii=False))

    def send_to_property_inspector(self, payload: Any) -> None:
        self._send(
            {
                "event": "sendToPropertyInspector",
                "action": self.action,
                "context": self.context,
                "payload": payload,
            }
        )

    def set_state(self, state: int) -> None:
        self._send(
            {
                "event": "setState",
                "context": self.context,
                "payload": {"state": state},
            }
        )

    def set_title(self, title: str, *, target: int = 0) -> None:
        self._send(
            {
                "event": "setTitle",
                "context": self.context,
                "payload": {"title": title, "target": target},
            }
        )

    def set_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings
        self._send(
            {
                "event": "setSettings",
                "context": self.context,
                "payload": settings,
            }
        )

    def set_image(self, image: str, *, target: int = 0) -> None:
        self._send(
            {
                "event": "setImage",
                "context": self.context,
                "payload": {"image": image, "target": target},
            }
        )

    def show_ok(self) -> None:
        self._send({"event": "showOk", "context": self.context})

    def show_alert(self) -> None:
        self._send({"event": "showAlert", "context": self.context})

    def open_url(self, url: str) -> None:
        self._send({"event": "openUrl", "payload": {"url": url}})
