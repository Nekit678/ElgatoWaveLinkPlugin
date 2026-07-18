from __future__ import annotations

from typing import Any

from .plugin import Plugin
from .stream_dock import WebSocketStreamDockConnection
from .wave_link import WaveLinkService


def build_application(
    *,
    port: int,
    plugin_uuid: str,
    register_event: str,
    info: dict[str, Any],
) -> Plugin:
    """Build the plugin with its concrete infrastructure adapters."""

    return Plugin(
        plugin_uuid=plugin_uuid,
        register_event=register_event,
        info=info,
        stream_dock=WebSocketStreamDockConnection(port),
        wave_link=WaveLinkService(),
    )
