from __future__ import annotations

import asyncio
import threading
import unittest
from typing import Any
from unittest.mock import AsyncMock, Mock, call, patch

from wavelink_adapter import (
    Channel,
    ChannelMix,
    ImageInfo,
    LevelMeterChanged,
    MainOutput,
    MeterEntry,
    Mix,
    Output,
    OutputDevice,
    OutputDevices,
    SessionStatus,
    StateSnapshot,
    WaveLinkAdapter,
)

from wave_link_plugin.contracts import (
    ChannelMixState,
    ChannelState,
    MixState,
    OutputState,
    WaveLinkPort,
)
from wave_link_plugin.wave_link import WaveLinkService

MICROPHONE_IMAGE = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
MONITOR_IMAGE = "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="


class FakeWaveLinkAPI:
    def __init__(self) -> None:
        self.is_ready = False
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
        return StateSnapshot(output_devices=tuple(self.output_devices))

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
        self.start_calls += 1
        return self.api

    async def stop(self) -> None:
        self.stop_calls += 1
        self.api.is_ready = False
        self.api.handlers.clear()


class WaveLinkServiceAsyncTests(unittest.IsolatedAsyncioTestCase):
    def test_declares_wave_link_contract(self) -> None:
        self.assertIn(WaveLinkPort, WaveLinkService.__mro__)

    async def asyncSetUp(self) -> None:
        adapter = FakeWaveLinkAdapter()
        self.client = adapter.api
        self.service = WaveLinkService(client_factory=Mock(return_value=adapter))
        self.service._connection_lock = asyncio.Lock()
        await self.service._start_adapter()
        self.addAsyncCleanup(self.service._shutdown)
        self.service._connection_snapshot_ready = True
        self.service._output_snapshot_ready = True
        self.service._control_locks = {}
        self.service._fade_tasks = {}

    async def test_toggle_uses_fresh_state_and_publishes_result(self) -> None:
        snapshots: list[tuple[ChannelState, ...]] = []
        self.service.add_channel_listener(snapshots.append)

        first = await self.service._toggle_channel_mute("microphone")
        second = await self.service._toggle_channel_mute("microphone")

        self.assertTrue(first.is_muted)
        self.assertFalse(second.is_muted)
        self.assertEqual(first.image, MICROPHONE_IMAGE)
        self.assertEqual(second.image, MICROPHONE_IMAGE)
        self.assertEqual(first.level, 0.8)
        self.assertEqual(second.level, 0.8)
        self.assertEqual(
            self.client.mute_calls,
            [("microphone", True), ("microphone", False)],
        )
        self.assertEqual(snapshots[-1][0], second)

    async def test_set_channel_level_fades_and_publishes_global_level(self) -> None:
        snapshots: list[tuple[ChannelState, ...]] = []
        self.service.add_channel_listener(snapshots.append)
        sleep = AsyncMock()

        with patch("wave_link_plugin.wave_link.asyncio.sleep", sleep):
            state = await self.service._set_channel_level("microphone", 0.6, 0.2)

        self.assertEqual(
            self.client.level_calls,
            [("microphone", 0.7), ("microphone", 0.6)],
        )
        self.assertEqual(sleep.await_args_list, [call(0.1), call(0.1)])
        self.assertEqual(state.level, 0.6)
        self.assertEqual(snapshots[-1][0], state)

    async def test_adjust_channel_level_uses_fresh_state_and_clamps_result(self) -> None:
        self.client.channels[0].level = 0.98

        state = await self.service._adjust_channel_level("microphone", 0.1)

        self.assertEqual(state.level, 1.0)
        self.assertEqual(self.client.level_calls, [("microphone", 1.0)])

    async def test_toggle_channel_mix_uses_pair_state_and_publishes_result(self) -> None:
        snapshots: list[tuple[ChannelState, ...]] = []
        self.service.add_channel_listener(snapshots.append)

        first = await self.service._toggle_channel_mix_mute("microphone", "monitor")
        second = await self.service._toggle_channel_mix_mute("microphone", "monitor")

        self.assertTrue(first.is_muted)
        self.assertFalse(second.is_muted)
        self.assertEqual(first.name, "Monitor Mix")
        self.assertEqual(first.level, 0.75)
        self.assertEqual(first.image, MONITOR_IMAGE)
        self.assertEqual(first.image_name, "headphones")
        self.assertEqual(
            self.client.mix_mute_calls,
            [
                ("microphone", "monitor", True),
                ("microphone", "monitor", False),
            ],
        )
        self.assertEqual(snapshots[-1][0].mixes[0], second)

    async def test_toggle_mix_mute_uses_fresh_master_state_and_publishes_result(self) -> None:
        snapshots: list[tuple[MixState, ...]] = []
        self.service.add_mix_listener(snapshots.append)

        first = await self.service._toggle_mix_mute("monitor")
        second = await self.service._toggle_mix_mute("monitor")

        self.assertTrue(first.is_muted)
        self.assertFalse(second.is_muted)
        self.assertEqual(first.name, "Monitor Mix")
        self.assertEqual(first.level, 0.7)
        self.assertEqual(first.image, MONITOR_IMAGE)
        self.assertEqual(first.image_name, "headphones")
        self.assertEqual(
            self.client.master_mix_mute_calls,
            [("monitor", True), ("monitor", False)],
        )
        self.assertEqual(snapshots[-1][0], second)

    async def test_set_mix_level_fades_and_publishes_master_level(self) -> None:
        snapshots: list[tuple[MixState, ...]] = []
        self.service.add_mix_listener(snapshots.append)
        sleep = AsyncMock()

        with patch("wave_link_plugin.wave_link.asyncio.sleep", sleep):
            state = await self.service._set_mix_level("monitor", 0.5, 0.2)

        self.assertEqual(
            self.client.master_mix_level_calls,
            [("monitor", 0.6), ("monitor", 0.5)],
        )
        self.assertEqual(sleep.await_args_list, [call(0.1), call(0.1)])
        self.assertEqual(state.level, 0.5)
        self.assertEqual(snapshots[-1][0], state)

    async def test_mix_fade_does_not_block_channel_mute(self) -> None:
        fade_started = asyncio.Event()
        finish_fade = asyncio.Event()

        async def wait_during_fade(_interval: float) -> None:
            fade_started.set()
            await finish_fade.wait()

        with patch("wave_link_plugin.wave_link.asyncio.sleep", side_effect=wait_during_fade):
            fade_task = asyncio.create_task(self.service._set_mix_level("monitor", 0.5, 0.2))
            await fade_started.wait()
            try:
                state = await asyncio.wait_for(
                    self.service._toggle_channel_mute("microphone"),
                    timeout=1.0,
                )
            finally:
                finish_fade.set()
                await fade_task

        self.assertTrue(state.is_muted)
        self.assertEqual(self.client.mute_calls, [("microphone", True)])

    async def test_new_mix_command_cancels_previous_fade(self) -> None:
        fade_started = asyncio.Event()
        finish_fade = asyncio.Event()

        async def wait_during_fade(_interval: float) -> None:
            fade_started.set()
            await finish_fade.wait()

        with patch("wave_link_plugin.wave_link.asyncio.sleep", side_effect=wait_during_fade):
            fade_task = asyncio.create_task(self.service._set_mix_level("monitor", 0.0, 1.0))
            await fade_started.wait()
            fade_was_cancelled = False
            try:
                state = await asyncio.wait_for(
                    self.service._adjust_mix_level("monitor", 0.1),
                    timeout=1.0,
                )
                fade_was_cancelled = fade_task.cancelled()
            finally:
                finish_fade.set()
                if not fade_task.done():
                    fade_task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await fade_task

        self.assertTrue(fade_was_cancelled)
        self.assertAlmostEqual(state.level, 0.8)
        self.assertEqual(len(self.client.master_mix_level_calls), 1)
        self.assertEqual(self.client.master_mix_level_calls[0][0], "monitor")
        self.assertAlmostEqual(self.client.master_mix_level_calls[0][1], 0.8)

    async def test_adjust_mix_level_uses_fresh_state_and_clamps_result(self) -> None:
        self.client.mixes[0].level = 0.98

        state = await self.service._adjust_mix_level("monitor", 0.1)

        self.assertEqual(state.level, 1.0)
        self.assertEqual(self.client.master_mix_level_calls, [("monitor", 1.0)])

    async def test_toggle_output_mute_uses_fresh_physical_output_state(self) -> None:
        snapshots: list[tuple[OutputState, ...]] = []
        self.service.add_output_listener(snapshots.append)

        first = await self.service._toggle_output_mute("nvidia", "hdmi")
        second = await self.service._toggle_output_mute("nvidia", "hdmi")

        self.assertTrue(first.is_muted)
        self.assertFalse(second.is_muted)
        self.assertEqual(first.name, "HDMI (NVIDIA High Definition Audio)")
        self.assertEqual(first.level, 0.65)
        self.assertEqual(
            self.client.output_mute_calls,
            [("nvidia", "hdmi", True), ("nvidia", "hdmi", False)],
        )
        self.assertEqual(snapshots[-1][0], second)

    async def test_set_output_level_fades_and_publishes_result(self) -> None:
        sleep = AsyncMock()

        with patch("wave_link_plugin.wave_link.asyncio.sleep", sleep):
            state = await self.service._set_output_level("nvidia", "hdmi", 0.45, 0.2)

        self.assertEqual(
            self.client.output_level_calls,
            [("nvidia", "hdmi", 0.55), ("nvidia", "hdmi", 0.45)],
        )
        self.assertEqual(sleep.await_args_list, [call(0.1), call(0.1)])
        self.assertEqual(state.level, 0.45)

    async def test_adjust_output_level_uses_fresh_state_and_clamps_result(self) -> None:
        self.client.output_devices[0].outputs[0].level = 0.98  # type: ignore[index]

        state = await self.service._adjust_output_level("nvidia", "hdmi", 0.1)

        self.assertEqual(state.level, 1.0)
        self.assertEqual(self.client.output_level_calls, [("nvidia", "hdmi", 1.0)])

    async def test_unknown_output_is_rejected_without_setter_call(self) -> None:
        with self.assertRaisesRegex(LookupError, "missing"):
            await self.service._toggle_output_mute("nvidia", "missing")

        self.assertEqual(self.client.output_mute_calls, [])

    async def test_output_refresh_failure_does_not_block_channel_connection(self) -> None:
        refresh_channels = AsyncMock()
        refresh_outputs = AsyncMock(side_effect=RuntimeError("outputs unavailable"))
        self.service._output_snapshot_ready = False

        with (
            patch.object(self.service, "_refresh_channels_from", refresh_channels),
            patch.object(self.service, "_refresh_outputs_from", refresh_outputs),
            self.assertLogs("wave_link_plugin.wave_link", level="WARNING") as logs,
        ):
            await self.service._refresh_connection_snapshot(self.client)  # type: ignore[arg-type]

        refresh_channels.assert_awaited_once_with(self.client)
        refresh_outputs.assert_awaited_once_with(self.client)
        self.assertFalse(self.service._output_snapshot_ready)
        self.assertTrue(any("outputs unavailable" in message for message in logs.output))

    async def test_set_channel_mix_level_publishes_exact_level(self) -> None:
        snapshots: list[tuple[ChannelState, ...]] = []
        self.service.add_channel_listener(snapshots.append)

        state = await self.service._set_channel_mix_level("microphone", "monitor", 0.25, 0.0)

        self.assertEqual(state.level, 0.25)
        self.assertEqual(
            self.client.mix_level_calls,
            [("microphone", "monitor", 0.25)],
        )
        self.assertEqual(snapshots[-1][0].mixes[0], state)

    async def test_set_channel_mix_level_fades_through_intermediate_levels(self) -> None:
        sleep = AsyncMock()

        with patch("wave_link_plugin.wave_link.asyncio.sleep", sleep):
            state = await self.service._set_channel_mix_level(
                "microphone",
                "monitor",
                0.45,
                0.2,
            )

        self.assertEqual(
            self.client.mix_level_calls,
            [
                ("microphone", "monitor", 0.6),
                ("microphone", "monitor", 0.45),
            ],
        )
        self.assertEqual(sleep.await_args_list, [call(0.1), call(0.1)])
        self.assertEqual(state.level, 0.45)

    async def test_adjust_channel_mix_level_uses_fresh_state_and_clamps_result(self) -> None:
        mixes = self.client.channels[0].mixes
        assert mixes is not None
        channel_mix = mixes[0]
        channel_mix.level = 0.98

        state = await self.service._adjust_channel_mix_level("microphone", "monitor", 0.1)

        self.assertEqual(state.level, 1.0)
        self.assertEqual(
            self.client.mix_level_calls,
            [("microphone", "monitor", 1.0)],
        )

    async def test_unknown_channel_is_rejected_without_setter_call(self) -> None:
        with self.assertRaisesRegex(LookupError, "missing"):
            await self.service._toggle_channel_mute("missing")

        self.assertEqual(self.client.mute_calls, [])

    async def test_mix_not_available_for_channel_is_rejected(self) -> None:
        with self.assertRaisesRegex(LookupError, "monitor.*music"):
            await self.service._toggle_channel_mix_mute("music", "monitor")

        self.assertEqual(self.client.mix_mute_calls, [])

    async def test_unknown_mix_is_rejected_without_setter_call(self) -> None:
        with self.assertRaisesRegex(LookupError, "missing"):
            await self.service._toggle_mix_mute("missing")

        self.assertEqual(self.client.master_mix_mute_calls, [])

    def test_mix_metadata_event_updates_nested_channel_state(self) -> None:
        self.service._replace_snapshot(self.client.channels, self.client.mixes)

        self.service._on_mix_changed(Mix(id="monitor", name="Headphones"))

        self.assertEqual(self.service.channels[0].mixes[0].name, "Headphones")

    def test_wave_cast_events_do_not_add_remote_targets_to_local_snapshots(self) -> None:
        self.service._replace_snapshot(self.client.channels, self.client.mixes)
        channels, mixes = self.service.channels, self.service.mixes

        self.client.handlers["channelChanged"][0](Channel(id="remote:mic"))
        self.client.handlers["mixChanged"][0](Mix(id="remote:monitor"))

        self.assertEqual(self.service.channels, channels)
        self.assertEqual(self.service.mixes, mixes)

    async def test_typed_collection_events_replace_channel_and_mix_state(self) -> None:
        await self.service._on_channels_changed(self.client.channels)
        await self.service._on_mixes_changed(self.client.mixes)

        self.assertEqual([channel.id for channel in self.service.channels], ["microphone", "music"])
        self.assertEqual(self.service.channels[0].mixes[0].name, "Monitor Mix")
        self.assertEqual(
            self.service.mixes[0],
            MixState(
                id="monitor",
                name="Monitor Mix",
                level=0.7,
                is_muted=False,
                image=MONITOR_IMAGE,
                image_name="headphones",
            ),
        )

    async def test_output_events_replace_and_merge_physical_output_state(self) -> None:
        snapshots: list[tuple[OutputState, ...]] = []
        self.service.add_output_listener(snapshots.append)
        self.service.add_output_meter_listener(lambda _output_id, _level: None)

        await self.service._on_output_devices_changed(
            OutputDevices(
                main_output=MainOutput(output_device_id="nvidia", output_id="hdmi"),
                output_devices=self.client.output_devices,
            )
        )

        self.assertEqual(
            self.service.outputs,
            (
                OutputState(
                    device_id="nvidia",
                    output_id="hdmi",
                    name="HDMI (NVIDIA High Definition Audio)",
                    level=0.65,
                    is_muted=False,
                ),
                OutputState(
                    device_id="interface",
                    output_id="headphones",
                    name="Audio Interface — Headphones",
                    level=0.4,
                    is_muted=True,
                ),
                OutputState(
                    device_id="interface",
                    output_id="line-out",
                    name="Audio Interface — Line Out",
                    level=0.8,
                    is_muted=False,
                ),
            ),
        )
        self.client.output_devices[0].outputs[0].level = 0.25  # type: ignore[index]
        self.client.handlers["outputDeviceChanged"][0](OutputDevice(id="nvidia"))

        self.assertEqual(self.service.outputs[0].level, 0.25)
        self.assertEqual(len(self.service.outputs), 3)
        self.assertEqual(snapshots[-1][0].level, 0.25)
        self.assertEqual(
            self.client.meter_subscription_calls,
            [
                ("output", "hdmi", True, None),
                ("output", "headphones", True, None),
                ("output", "line-out", True, None),
            ],
        )

    def test_single_output_event_does_not_replace_pending_full_refresh(self) -> None:
        self.service._output_snapshot_ready = False
        self.client.output_devices = self.client.output_devices[:1]

        self.service._on_output_device_changed(self.client.output_devices[0])

        self.assertFalse(self.service._output_snapshot_ready)

    async def test_refresh_subscribes_to_each_channel_and_mix_meter_once(self) -> None:
        self.service.add_channel_meter_listener(lambda _channel_id, _mix_id, _level: None)
        self.service.add_mix_meter_listener(lambda _mix_id, _level: None)

        await self.service._refresh_channels()
        await self.service._refresh_channels()

        self.assertEqual(
            self.client.meter_subscription_calls,
            [
                ("channel", "microphone", True, None),
                ("channel", "microphone", True, "monitor"),
                ("channel", "microphone", True, "stream"),
                ("channel", "music", True, None),
                ("channel", "music", True, "stream"),
                ("mix", "monitor", True, None),
                ("mix", "stream", True, None),
            ],
        )

    async def test_collection_events_subscribe_new_channel_and_mix_meters(self) -> None:
        self.service.add_channel_meter_listener(lambda _channel_id, _mix_id, _level: None)
        self.service.add_mix_meter_listener(lambda _mix_id, _level: None)

        await self.service._refresh_channels()
        self.client.meter_subscription_calls.clear()
        channels = [
            *self.client.channels,
            Channel(
                id="voice-chat",
                name="Voice Chat",
                level=0.5,
                is_muted=False,
                mixes=[ChannelMix(id="stream", level=0.4, is_muted=False)],
            ),
        ]
        mixes = [
            *self.client.mixes,
            Mix(id="recording", name="Recording", level=0.6, is_muted=False),
        ]

        await self.service._on_channels_changed(channels)
        await self.service._on_mixes_changed(mixes)

        self.assertEqual(
            self.client.meter_subscription_calls,
            [
                ("channel", "voice-chat", True, None),
                ("channel", "voice-chat", True, "stream"),
                ("mix", "recording", True, None),
            ],
        )

    async def test_refresh_outputs_filters_uncontrolled_items_and_subscribes_once(self) -> None:
        self.service.add_output_meter_listener(lambda _output_id, _level: None)

        first = await self.service._refresh_outputs()
        second = await self.service._refresh_outputs()

        self.assertEqual(first, second)
        self.assertEqual(
            [output.output_id for output in first],
            ["hdmi", "headphones", "line-out"],
        )
        self.assertEqual(
            self.client.meter_subscription_calls,
            [
                ("output", "hdmi", True, None),
                ("output", "headphones", True, None),
                ("output", "line-out", True, None),
            ],
        )

    async def test_refresh_does_not_subscribe_to_meters_without_listeners(self) -> None:
        await self.service._refresh_channels()
        await self.service._refresh_outputs()

        self.assertEqual(self.client.meter_subscription_calls, [])

    async def test_last_meter_listener_removal_unsubscribes_from_all_meters(self) -> None:
        def channel_listener(_channel_id: str, _mix_id: str | None, _level: float) -> None:
            pass

        def mix_listener(_mix_id: str, _level: float) -> None:
            pass

        def output_listener(_output_id: str, _level: float) -> None:
            pass

        self.service.add_channel_meter_listener(channel_listener)
        self.service.add_mix_meter_listener(mix_listener)
        self.service.add_output_meter_listener(output_listener)
        await self.service._refresh_channels()
        await self.service._refresh_outputs()
        self.client.meter_subscription_calls.clear()

        self.service.remove_channel_meter_listener(channel_listener)
        self.service.remove_mix_meter_listener(mix_listener)
        self.service.remove_output_meter_listener(output_listener)
        await self.service._sync_current_meter_subscriptions("channel")
        await self.service._sync_current_meter_subscriptions("mix")
        await self.service._sync_current_meter_subscriptions("output")

        self.assertEqual(
            self.client.meter_subscription_calls,
            [
                ("channel", "microphone", False, None),
                ("channel", "microphone", False, "monitor"),
                ("channel", "microphone", False, "stream"),
                ("channel", "music", False, None),
                ("channel", "music", False, "stream"),
                ("mix", "monitor", False, None),
                ("mix", "stream", False, None),
                ("output", "hdmi", False, None),
                ("output", "headphones", False, None),
                ("output", "line-out", False, None),
            ],
        )

    def test_level_meter_event_publishes_loudest_normalized_channel_sample(self) -> None:
        samples: list[tuple[str, str | None, float]] = []
        self.service.add_channel_meter_listener(
            lambda channel_id, mix_id, level: samples.append((channel_id, mix_id, level))
        )

        self.service._on_level_meter_changed(
            LevelMeterChanged(
                channels=[
                    MeterEntry(
                        id="microphone",
                        sub_id="monitor",
                        level_left_percentage=0.25,
                        level_right_percentage=0.64,
                    ),
                    MeterEntry(
                        id="music",
                        level_left_percentage=1.5,
                    ),
                ]
            )
        )

        self.assertEqual(
            samples,
            [("microphone", "monitor", 0.64), ("music", None, 1.0)],
        )

    def test_level_meter_event_publishes_loudest_normalized_mix_sample(self) -> None:
        samples: list[tuple[str, float]] = []
        self.service.add_mix_meter_listener(lambda mix_id, level: samples.append((mix_id, level)))

        self.service._on_level_meter_changed(
            LevelMeterChanged(
                mixes=[
                    MeterEntry(
                        id="monitor",
                        level_left_percentage=0.42,
                        level_right_percentage=0.73,
                    ),
                    MeterEntry(id="stream", level_left_percentage=-0.5),
                ]
            )
        )

        self.assertEqual(samples, [("monitor", 0.73), ("stream", 0.0)])

    def test_level_meter_event_publishes_loudest_normalized_output_sample(self) -> None:
        samples: list[tuple[str, float]] = []
        self.service.add_output_meter_listener(
            lambda output_id, level: samples.append((output_id, level))
        )

        self.service._on_level_meter_changed(
            LevelMeterChanged(
                output_devices=[
                    MeterEntry(
                        id="hdmi",
                        level_left_percentage=0.35,
                        level_right_percentage=0.81,
                    )
                ]
            )
        )

        self.assertEqual(samples, [("hdmi", 0.81)])


class WaveLinkServiceLifecycleTests(unittest.TestCase):
    def test_default_adapter_delegates_reconnect_to_service(self) -> None:
        with patch("wave_link_plugin.wave_link.WaveLinkAdapter") as adapter:
            WaveLinkService()._client_factory()

        adapter.assert_called_once_with(auto_reconnect=False)

    def test_failed_initial_connection_is_stopped_and_retried_with_a_new_adapter(self) -> None:
        failed = WaveLinkAdapter(addresses=lambda: [], auto_reconnect=False)
        replacement = FakeWaveLinkAdapter()
        factory = Mock(side_effect=[failed, replacement])
        service = WaveLinkService(client_factory=factory, retry_delay=0.01)
        ready = threading.Event()
        service.add_channel_listener(lambda channels: ready.set() if channels else None)

        with (
            patch.object(failed, "stop", wraps=failed.stop) as stop,
            self.assertLogs("wave_link_plugin.wave_link", level="WARNING"),
        ):
            service.start()
            try:
                self.assertTrue(ready.wait(timeout=2.0))
                stop.assert_awaited_once()
            finally:
                service.stop()

        self.assertEqual(factory.call_count, 2)
        self.assertEqual(replacement.stop_calls, 1)

    def test_shutdown_cancels_readiness_wait_before_any_rpc(self) -> None:
        adapter = FakeWaveLinkAdapter()
        service = WaveLinkService(client_factory=Mock(return_value=adapter))
        waiting = threading.Event()

        async def wait_until_ready() -> None:
            waiting.set()
            await asyncio.Event().wait()

        with patch.object(adapter.api, "wait_until_ready", wait_until_ready):
            service.start()
            try:
                self.assertTrue(waiting.wait(timeout=1.0))
            finally:
                service.stop()

        self.assertEqual(adapter.start_calls, 1)
        self.assertEqual(adapter.stop_calls, 1)
        self.assertEqual(adapter.api.get_mixes_calls, 0)
        self.assertEqual(adapter.api.get_channels_calls, 0)
        self.assertEqual(adapter.api.get_output_devices_calls, 0)

    def test_background_service_refreshes_all_snapshots_after_reconnect(self) -> None:
        first = FakeWaveLinkAdapter()
        second = FakeWaveLinkAdapter()
        second.api.channels[0].level = 0.25
        second.api.mixes[0].level = 0.2
        second.api.output_devices[0].outputs[0].level = 0.3  # type: ignore[index]
        service = WaveLinkService(
            client_factory=Mock(side_effect=[first, second]),
            retry_delay=0.01,
        )
        initial_snapshot_ready = threading.Event()
        channel_snapshot_updated = threading.Event()
        mix_snapshot_updated = threading.Event()
        output_snapshot_updated = threading.Event()

        def observe_channels(channels: tuple[ChannelState, ...]) -> None:
            if channels and channels[0].level == 0.25:
                channel_snapshot_updated.set()

        def observe_mixes(mixes: tuple[MixState, ...]) -> None:
            if mixes and mixes[0].level == 0.2:
                mix_snapshot_updated.set()

        def observe_outputs(outputs: tuple[OutputState, ...]) -> None:
            if outputs and outputs[0].level == 0.65:
                initial_snapshot_ready.set()
            if outputs and outputs[0].level == 0.3:
                output_snapshot_updated.set()

        service.add_channel_listener(observe_channels)
        service.add_mix_listener(observe_mixes)
        service.add_output_listener(observe_outputs)
        service.add_channel_meter_listener(lambda _channel_id, _mix_id, _level: None)
        service.add_mix_meter_listener(lambda _mix_id, _level: None)
        service.add_output_meter_listener(lambda _output_id, _level: None)

        service.start()
        try:
            self.assertTrue(initial_snapshot_ready.wait(timeout=1.0))
            self.assertTrue(first.api.wait_for_meter_subscription_count(10))
            first.api.is_ready = False

            self.assertTrue(channel_snapshot_updated.wait(timeout=1.0))
            self.assertTrue(mix_snapshot_updated.wait(timeout=1.0))
            self.assertTrue(output_snapshot_updated.wait(timeout=1.0))
            self.assertTrue(second.api.wait_for_meter_subscription_count(10))
        finally:
            service.stop()

        for adapter in (first, second):
            self.assertEqual(adapter.start_calls, 1)
            self.assertEqual(adapter.stop_calls, 1)
            self.assertEqual(adapter.api.get_channels_calls, 1)
            self.assertEqual(adapter.api.get_mixes_calls, 1)
            self.assertEqual(adapter.api.get_output_devices_calls, 1)
            self.assertEqual(len(adapter.api.meter_subscription_calls), 10)
        self.assertEqual(first.api.meter_subscription_calls, second.api.meter_subscription_calls)

    def test_background_service_retries_transient_output_refresh_failure(self) -> None:
        adapter = FakeWaveLinkAdapter()
        client = adapter.api
        client.get_output_devices_failures = 1
        service = WaveLinkService(
            client_factory=Mock(return_value=adapter),
            retry_delay=0.01,
        )
        output_snapshot_ready = threading.Event()
        service.add_output_listener(
            lambda outputs: output_snapshot_ready.set() if outputs else None
        )

        service.start()
        try:
            self.assertTrue(output_snapshot_ready.wait(timeout=1.0))
        finally:
            service.stop()

        self.assertEqual(adapter.start_calls, 1)
        self.assertGreaterEqual(client.get_output_devices_calls, 2)

    def test_background_service_connects_refreshes_and_closes(self) -> None:
        adapter = FakeWaveLinkAdapter()
        service = WaveLinkService(
            client_factory=Mock(return_value=adapter),
            retry_delay=0.01,
        )

        service.start()
        try:
            channels = service.refresh_channels().result(timeout=1.0)
        finally:
            service.stop()

        self.assertEqual(channels[0].id, "microphone")
        self.assertEqual(
            channels[0].mixes[0],
            ChannelMixState(
                id="monitor",
                name="Monitor Mix",
                level=0.75,
                is_muted=False,
                image=MONITOR_IMAGE,
                image_name="headphones",
            ),
        )
        self.assertEqual(channels[0].level, 0.8)
        self.assertEqual(adapter.api.meter_subscription_calls, [])
        self.assertEqual(adapter.stop_calls, 1)

    def test_meter_listener_lifecycle_controls_background_subscriptions(self) -> None:
        adapter = FakeWaveLinkAdapter()
        client = adapter.api
        service = WaveLinkService(
            client_factory=Mock(return_value=adapter),
            retry_delay=0.01,
        )

        def channel_listener(_channel_id: str, _mix_id: str | None, _level: float) -> None:
            pass

        def mix_listener(_mix_id: str, _level: float) -> None:
            pass

        def output_listener(_output_id: str, _level: float) -> None:
            pass

        service.start()
        try:
            service.refresh_outputs().result(timeout=1.0)
            self.assertEqual(client.meter_subscription_calls, [])

            service.add_channel_meter_listener(channel_listener)
            service.add_mix_meter_listener(mix_listener)
            service.add_output_meter_listener(output_listener)
            self.assertTrue(client.wait_for_meter_subscription_count(10))

            service.remove_channel_meter_listener(channel_listener)
            service.remove_mix_meter_listener(mix_listener)
            service.remove_output_meter_listener(output_listener)
            self.assertTrue(client.wait_for_meter_subscription_count(20))
        finally:
            service.stop()

        enabled_calls = [call for call in client.meter_subscription_calls if call[2]]
        disabled_calls = [call for call in client.meter_subscription_calls if not call[2]]
        self.assertEqual(len(enabled_calls), 10)
        self.assertEqual(len(disabled_calls), 10)


if __name__ == "__main__":
    unittest.main()
