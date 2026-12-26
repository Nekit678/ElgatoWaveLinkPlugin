"""Service contract for Wave Link actions and the plugin lifecycle."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Callable
from concurrent.futures import Future
from typing import Protocol

from ..domain.models import ChannelMixState, ChannelState, MixState, OutputState, SoundboardState

ChannelListener = Callable[[tuple[ChannelState, ...]], None]
MixListener = Callable[[tuple[MixState, ...]], None]
OutputListener = Callable[[tuple[OutputState, ...]], None]
SoundboardListener = Callable[[SoundboardState], None]

# Meters report signal levels. Channel samples have no mix ID for the global channel.
ChannelMeterListener = Callable[[str, str | None, float], None]
MixMeterListener = Callable[[str, float], None]
OutputMeterListener = Callable[[str, float], None]


class WaveLinkPort(Protocol):
    """Provide immutable snapshots and non-blocking commands to all action contexts.

    Snapshot properties expose the latest known state. Refresh and control methods
    return futures that resolve to a snapshot, confirmed audio state or triggered
    sound ID. A new level command for the same target cancels any pending fade.
    """

    @property
    @abstractmethod
    def channels(self) -> tuple[ChannelState, ...]: ...

    @property
    @abstractmethod
    def mixes(self) -> tuple[MixState, ...]: ...

    @property
    @abstractmethod
    def outputs(self) -> tuple[OutputState, ...]: ...

    @property
    @abstractmethod
    def soundboard(self) -> SoundboardState: ...

    @abstractmethod
    def add_soundboard_listener(self, listener: SoundboardListener) -> None: ...

    @abstractmethod
    def remove_soundboard_listener(self, listener: SoundboardListener) -> None: ...

    @abstractmethod
    def refresh_soundboard(self) -> Future[SoundboardState]: ...

    @abstractmethod
    def trigger_sound(self, sound_id: str) -> Future[str]: ...

    @abstractmethod
    def trigger_random_sound(self, category_id: str) -> Future[str]: ...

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
