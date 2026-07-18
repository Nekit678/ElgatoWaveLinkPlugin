from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class ChannelState:
    """Channel data shared between the Wave Link adapter and actions."""

    id: str
    name: str
    is_muted: bool


ChannelListener = Callable[[tuple[ChannelState, ...]], None]


class StreamDockSender(Protocol):
    """Outbound Stream Dock messages available to actions."""

    def send(self, message: dict[str, Any]) -> None: ...


class StreamDockListener(Protocol):
    """Events emitted by a Stream Dock connection."""

    def on_stream_dock_connected(self) -> None: ...

    def on_stream_dock_event(self, data: dict[str, Any]) -> None: ...


class StreamDockConnection(StreamDockSender, Protocol):
    """Lifecycle and messaging boundary for a Stream Dock connection."""

    def set_listener(self, listener: StreamDockListener) -> None: ...

    def run_forever(self) -> None: ...

    def close(self) -> None: ...


class WaveLinkPort(Protocol):
    """Wave Link operations used by the plugin and its actions."""

    @property
    def channels(self) -> tuple[ChannelState, ...]: ...

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def add_channel_listener(self, listener: ChannelListener) -> None: ...

    def remove_channel_listener(self, listener: ChannelListener) -> None: ...

    def refresh_channels(self) -> Future[tuple[ChannelState, ...]]: ...

    def toggle_channel_mute(self, channel_id: str) -> Future[ChannelState]: ...


@dataclass(frozen=True, slots=True)
class ActionDependencies:
    """Explicit dependencies available when an action instance is created."""

    stream_dock: StreamDockSender
    wave_link: WaveLinkPort
