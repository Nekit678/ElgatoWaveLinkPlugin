from __future__ import annotations

from abc import abstractmethod
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Protocol

from .stream_dock_messages import StreamDockCommand, StreamDockEvent


@dataclass(frozen=True, slots=True)
class ChannelMixState:
    """One channel's level and mute state within a Wave Link mix."""

    id: str
    name: str
    level: float
    is_muted: bool
    image: str | None = None
    image_name: str | None = None


@dataclass(frozen=True, slots=True)
class ChannelState:
    """Channel data shared between the Wave Link adapter and actions."""

    id: str
    name: str
    is_muted: bool
    image: str | None = None
    mixes: tuple[ChannelMixState, ...] = ()


ChannelListener = Callable[[tuple[ChannelState, ...]], None]


class StreamDockSender(Protocol):
    """Outbound Stream Dock messages available to actions."""

    @abstractmethod
    def send(self, command: StreamDockCommand) -> None: ...


class StreamDockListener(Protocol):
    """Events emitted by a Stream Dock connection."""

    @abstractmethod
    def on_stream_dock_connected(self) -> None: ...

    @abstractmethod
    def on_stream_dock_event(self, event: StreamDockEvent) -> None: ...


class StreamDockConnection(StreamDockSender, Protocol):
    """Lifecycle and messaging boundary for a Stream Dock connection."""

    @abstractmethod
    def set_listener(self, listener: StreamDockListener) -> None: ...

    @abstractmethod
    def run_forever(self) -> None: ...

    @abstractmethod
    def close(self) -> None: ...


class WaveLinkPort(Protocol):
    """Wave Link operations used by the plugin and its actions."""

    @property
    @abstractmethod
    def channels(self) -> tuple[ChannelState, ...]: ...

    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def add_channel_listener(self, listener: ChannelListener) -> None: ...

    @abstractmethod
    def remove_channel_listener(self, listener: ChannelListener) -> None: ...

    @abstractmethod
    def refresh_channels(self) -> Future[tuple[ChannelState, ...]]: ...

    @abstractmethod
    def toggle_channel_mute(self, channel_id: str) -> Future[ChannelState]: ...

    @abstractmethod
    def toggle_channel_mix_mute(
        self,
        channel_id: str,
        mix_id: str,
    ) -> Future[ChannelMixState]: ...


@dataclass(frozen=True, slots=True)
class ActionDependencies:
    """Explicit dependencies available when an action instance is created."""

    stream_dock: StreamDockSender
    wave_link: WaveLinkPort
