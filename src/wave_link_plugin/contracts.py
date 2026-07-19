from __future__ import annotations

from abc import abstractmethod
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Protocol

from .mirabox_sdk import StreamDockSender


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
    """Channel global level, mute state, and per-mix data shared with actions."""

    id: str
    name: str
    is_muted: bool
    image: str | None = None
    mixes: tuple[ChannelMixState, ...] = ()
    level: float = 0.0


@dataclass(frozen=True, slots=True)
class MixState:
    """A Wave Link mix's master level, mute state, and display metadata."""

    id: str
    name: str
    level: float
    is_muted: bool
    image: str | None = None
    image_name: str | None = None


@dataclass(frozen=True, slots=True)
class OutputState:
    """One controllable physical output exposed by Wave Link."""

    device_id: str
    output_id: str
    name: str
    level: float
    is_muted: bool


ChannelListener = Callable[[tuple[ChannelState, ...]], None]
ChannelMeterListener = Callable[[str, str | None, float], None]
MixListener = Callable[[tuple[MixState, ...]], None]
MixMeterListener = Callable[[str, float], None]
OutputListener = Callable[[tuple[OutputState, ...]], None]
OutputMeterListener = Callable[[str, float], None]


class WaveLinkPort(Protocol):
    """Wave Link operations used by the plugin and its actions."""

    @property
    @abstractmethod
    def channels(self) -> tuple[ChannelState, ...]: ...

    @property
    @abstractmethod
    def mixes(self) -> tuple[MixState, ...]: ...

    @property
    @abstractmethod
    def outputs(self) -> tuple[OutputState, ...]: ...

    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    @abstractmethod
    def add_channel_listener(self, listener: ChannelListener) -> None: ...

    @abstractmethod
    def remove_channel_listener(self, listener: ChannelListener) -> None: ...

    @abstractmethod
    def add_channel_meter_listener(self, listener: ChannelMeterListener) -> None: ...

    @abstractmethod
    def remove_channel_meter_listener(self, listener: ChannelMeterListener) -> None: ...

    @abstractmethod
    def add_mix_listener(self, listener: MixListener) -> None: ...

    @abstractmethod
    def remove_mix_listener(self, listener: MixListener) -> None: ...

    @abstractmethod
    def add_mix_meter_listener(self, listener: MixMeterListener) -> None: ...

    @abstractmethod
    def remove_mix_meter_listener(self, listener: MixMeterListener) -> None: ...

    @abstractmethod
    def add_output_listener(self, listener: OutputListener) -> None: ...

    @abstractmethod
    def remove_output_listener(self, listener: OutputListener) -> None: ...

    @abstractmethod
    def add_output_meter_listener(self, listener: OutputMeterListener) -> None: ...

    @abstractmethod
    def remove_output_meter_listener(self, listener: OutputMeterListener) -> None: ...

    @abstractmethod
    def refresh_channels(self) -> Future[tuple[ChannelState, ...]]: ...

    @abstractmethod
    def refresh_mixes(self) -> Future[tuple[MixState, ...]]: ...

    @abstractmethod
    def refresh_outputs(self) -> Future[tuple[OutputState, ...]]: ...

    @abstractmethod
    def toggle_mix_mute(self, mix_id: str) -> Future[MixState]: ...

    @abstractmethod
    def set_mix_level(
        self,
        mix_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[MixState]: ...

    @abstractmethod
    def adjust_mix_level(
        self,
        mix_id: str,
        adjustment: float,
    ) -> Future[MixState]: ...

    @abstractmethod
    def toggle_output_mute(
        self,
        device_id: str,
        output_id: str,
    ) -> Future[OutputState]: ...

    @abstractmethod
    def set_output_level(
        self,
        device_id: str,
        output_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[OutputState]: ...

    @abstractmethod
    def adjust_output_level(
        self,
        device_id: str,
        output_id: str,
        adjustment: float,
    ) -> Future[OutputState]: ...

    @abstractmethod
    def toggle_channel_mute(self, channel_id: str) -> Future[ChannelState]: ...

    @abstractmethod
    def set_channel_level(
        self,
        channel_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[ChannelState]: ...

    @abstractmethod
    def adjust_channel_level(
        self,
        channel_id: str,
        adjustment: float,
    ) -> Future[ChannelState]: ...

    @abstractmethod
    def toggle_channel_mix_mute(
        self,
        channel_id: str,
        mix_id: str,
    ) -> Future[ChannelMixState]: ...

    @abstractmethod
    def set_channel_mix_level(
        self,
        channel_id: str,
        mix_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[ChannelMixState]: ...

    @abstractmethod
    def adjust_channel_mix_level(
        self,
        channel_id: str,
        mix_id: str,
        adjustment: float,
    ) -> Future[ChannelMixState]: ...


@dataclass(frozen=True, slots=True)
class ActionDependencies:
    """Explicit dependencies available when an action instance is created."""

    stream_dock: StreamDockSender
    wave_link: WaveLinkPort
