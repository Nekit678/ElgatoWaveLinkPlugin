"""In-memory Wave Link adapter for service and integration tests."""

from __future__ import annotations

import asyncio
import inspect
import threading
from typing import Any

from wavelink_adapter import (
    ApplicationInfo,
    Channel,
    ChannelMix,
    ImageInfo,
    MainOutput,
    Mix,
    Output,
    OutputDevice,
    OutputDevices,
    SessionStatus,
    Sound,
    SoundCategory,
    StateSnapshot,
)

MICROPHONE_IMAGE = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
MONITOR_IMAGE = "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="


class FakeWaveLinkAPI:
    def __init__(self) -> None:
        self.is_ready = False
        self.application_info = ApplicationInfo("EWL", 3)
        self.sounds: list[Sound] = []
        self.sound_categories: list[SoundCategory] = []
        self.channels = [
            Channel(
                id="microphone",
                name="Microphone",
                level=0.8,
                is_muted=False,
                image=ImageInfo(img_data=MICROPHONE_IMAGE),
                mixes=[
                    ChannelMix(id="monitor", level=0.75, is_muted=False),
                    ChannelMix(mix_id="stream", level=0.5, is_muted=True),
                ],
            ),
            Channel(
                id="music",
                name="Music",
                level=0.6,
                is_muted=True,
                mixes=[ChannelMix(id="stream", level=0.9, is_muted=False)],
            ),
        ]
        self.mixes = [
            Mix(
                id="monitor",
                name="Monitor Mix",
                level=0.7,
                is_muted=False,
                image=ImageInfo(img_data=MONITOR_IMAGE, name="headphones"),
            ),
            Mix(
                id="stream",
                name="Stream Mix",
                level=0.55,
                is_muted=True,
                image=ImageInfo(name="stream"),
            ),
        ]
        self.output_devices = [
            OutputDevice(
                id="nvidia",
                name="HDMI (NVIDIA High Definition Audio)",
                outputs=[
                    Output(
                        id="hdmi",
                        name="HDMI",
                        level=0.65,
                        is_muted=False,
                    )
                ],
            ),
            OutputDevice(
                id="interface",
                name="Audio Interface",
                outputs=[
                    Output(id="headphones", name="Headphones", level=0.4, is_muted=True),
                    Output(id="line-out", name="Line Out", level=0.8, is_muted=False),
                    Output(id="routing-only", name="Routing", level=None, is_muted=False),
                ],
            ),
        ]
        self.handlers: dict[str, list[Any]] = {}
        self.mute_calls: list[tuple[str, bool]] = []
        self.level_calls: list[tuple[str, float]] = []
        self.mix_mute_calls: list[tuple[str, str, bool]] = []
        self.mix_level_calls: list[tuple[str, str, float]] = []
        self.master_mix_mute_calls: list[tuple[str, bool]] = []
        self.master_mix_level_calls: list[tuple[str, float]] = []
        self.output_mute_calls: list[tuple[str, str, bool]] = []
        self.output_level_calls: list[tuple[str, str, float]] = []
        self.meter_subscription_calls: list[tuple[str, str, bool, str | None]] = []
        self.meter_subscription_condition = threading.Condition()
        self.get_channels_calls = 0
        self.get_mixes_calls = 0
        self.get_output_devices_calls = 0
        self.get_output_devices_failures = 0

    @property
    def snapshot(self) -> StateSnapshot:
        return StateSnapshot(
            application_info=self.application_info,
            output_devices=tuple(self.output_devices),
            sounds=tuple(self.sounds),
            sound_categories=tuple(self.sound_categories),
        )

    async def get_sounds(self) -> list[Sound]:
        return self.sounds

    async def get_sound_categories(self) -> list[SoundCategory]:
        return self.sound_categories

    def on_typed(self, method: str, handler: Any) -> None:
        self.handlers.setdefault(method, []).append(handler)

    async def wait_until_ready(self) -> SessionStatus:
        self.is_ready = True
        return SessionStatus("ready", connection_id=1)

    async def get_channels(self) -> list[Channel]:
        self.get_channels_calls += 1
        return self.channels

    async def get_mixes(self) -> list[Mix]:
        self.get_mixes_calls += 1
        return self.mixes

    async def get_output_devices(self) -> OutputDevices:
        self.get_output_devices_calls += 1
        if self.get_output_devices_failures:
            self.get_output_devices_failures -= 1
            raise RuntimeError("outputs unavailable")
        return OutputDevices(
            main_output=MainOutput(output_device_id="nvidia", output_id="hdmi"),
            output_devices=self.output_devices,
        )

    async def set_channel_mute(self, channel_id: str, muted: bool) -> None:
        self.mute_calls.append((channel_id, muted))
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        channel.is_muted = muted

    async def set_channel_level(self, channel_id: str, level: float) -> None:
        self.level_calls.append((channel_id, level))
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        channel.level = level

    async def set_channel_mix_mute(
        self,
        channel_id: str,
        mix_id: str,
        muted: bool,
    ) -> None:
        self.mix_mute_calls.append((channel_id, mix_id, muted))
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        channel_mix = next(item for item in channel.mixes or () if item.identifier == mix_id)
        channel_mix.is_muted = muted

    async def set_channel_mix_level(
        self,
        channel_id: str,
        mix_id: str,
        level: float,
    ) -> None:
        self.mix_level_calls.append((channel_id, mix_id, level))
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        channel_mix = next(item for item in channel.mixes or () if item.identifier == mix_id)
        channel_mix.level = level

    async def set_mix_mute(self, mix_id: str, muted: bool) -> None:
        self.master_mix_mute_calls.append((mix_id, muted))
        mix = next(mix for mix in self.mixes if mix.id == mix_id)
        mix.is_muted = muted

    async def set_mix_level(self, mix_id: str, level: float) -> None:
        self.master_mix_level_calls.append((mix_id, level))
        mix = next(mix for mix in self.mixes if mix.id == mix_id)
        mix.level = level

    async def set_output_mute(
        self,
        device_id: str,
        output_id: str,
        muted: bool,
    ) -> None:
        self.output_mute_calls.append((device_id, output_id, muted))
        device = next(device for device in self.output_devices if device.id == device_id)
        output = next(output for output in device.outputs or () if output.id == output_id)
        output.is_muted = muted

    async def set_output_level(
        self,
        device_id: str,
        output_id: str,
        level: float,
    ) -> None:
        self.output_level_calls.append((device_id, output_id, level))
        device = next(device for device in self.output_devices if device.id == device_id)
        output = next(output for output in device.outputs or () if output.id == output_id)
        output.level = level

    async def subscribe_level_meter(
        self,
        meter_type: str,
        target_id: str,
        enabled: bool = True,
        *,
        sub_id: str | None = None,
    ) -> None:
        with self.meter_subscription_condition:
            self.meter_subscription_calls.append((meter_type, target_id, enabled, sub_id))
            self.meter_subscription_condition.notify_all()

    def wait_for_meter_subscription_count(self, count: int, timeout: float = 1.0) -> bool:
        with self.meter_subscription_condition:
            return self.meter_subscription_condition.wait_for(
                lambda: len(self.meter_subscription_calls) >= count,
                timeout=timeout,
            )


class FakeWaveLinkAdapter:
    def __init__(self) -> None:
        self.api = FakeWaveLinkAPI()
        self.start_calls = 0
        self.stop_calls = 0

    async def start(self) -> FakeWaveLinkAPI:
        self._loop = asyncio.get_running_loop()
        self.start_calls += 1
        return self.api

    def emit(self, method: str, event: object) -> None:
        """Deliver an event on the adapter loop from a synchronous test."""

        async def dispatch() -> None:
            for handler in self.api.handlers[method]:
                result = handler(event)
                if inspect.isawaitable(result):
                    await result

        asyncio.run_coroutine_threadsafe(dispatch(), self._loop).result(timeout=1)

    async def stop(self) -> None:
        self.stop_calls += 1
        self.api.is_ready = False
        self.api.handlers.clear()
