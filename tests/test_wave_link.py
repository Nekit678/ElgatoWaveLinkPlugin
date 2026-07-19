from __future__ import annotations

import asyncio
import unittest
from typing import Any
from unittest.mock import AsyncMock, call, patch

from wavelink_adapter import (
    Channel,
    ChannelMix,
    ConnectionState,
    ImageInfo,
    LevelMeterChanged,
    MeterEntry,
    Mix,
)

from wave_link_plugin.contracts import ChannelMixState, ChannelState, MixState, WaveLinkPort
from wave_link_plugin.wave_link import WaveLinkService

MICROPHONE_IMAGE = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
MONITOR_IMAGE = "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="


class FakeWaveLinkClient:
    def __init__(self) -> None:
        self.state = ConnectionState.DISCONNECTED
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
        self.handlers: dict[str, list[Any]] = {}
        self.mute_calls: list[tuple[str, bool]] = []
        self.level_calls: list[tuple[str, float]] = []
        self.mix_mute_calls: list[tuple[str, str, bool]] = []
        self.mix_level_calls: list[tuple[str, str, float]] = []
        self.master_mix_mute_calls: list[tuple[str, bool]] = []
        self.master_mix_level_calls: list[tuple[str, float]] = []
        self.meter_subscription_calls: list[tuple[str, str, bool, str | None]] = []
        self.close_calls = 0

    def on_typed(self, method: str, handler: Any) -> None:
        self.handlers.setdefault(method, []).append(handler)

    def off_typed(self, method: str, handler: Any) -> bool:
        handlers = self.handlers.get(method, [])
        if handler not in handlers:
            return False
        handlers.remove(handler)
        return True

    async def connect(self) -> None:
        self.state = ConnectionState.CONNECTED

    async def close(self) -> None:
        self.close_calls += 1
        self.state = ConnectionState.DISCONNECTED

    async def get_channels(self) -> list[Channel]:
        return self.channels

    async def get_mixes(self) -> list[Mix]:
        return self.mixes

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

    async def subscribe_level_meter(
        self,
        meter_type: str,
        target_id: str,
        enabled: bool = True,
        *,
        sub_id: str | None = None,
    ) -> None:
        self.meter_subscription_calls.append((meter_type, target_id, enabled, sub_id))


class WaveLinkServiceAsyncTests(unittest.IsolatedAsyncioTestCase):
    def test_declares_wave_link_contract(self) -> None:
        self.assertIn(WaveLinkPort, WaveLinkService.__mro__)

    async def asyncSetUp(self) -> None:
        self.client = FakeWaveLinkClient()
        self.service = WaveLinkService(
            client_factory=lambda: self.client,  # type: ignore[arg-type]
        )
        self.service._client = self.client  # type: ignore[assignment]
        self.service._toggle_lock = asyncio.Lock()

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

    async def test_adjust_mix_level_uses_fresh_state_and_clamps_result(self) -> None:
        self.client.mixes[0].level = 0.98

        state = await self.service._adjust_mix_level("monitor", 0.1)

        self.assertEqual(state.level, 1.0)
        self.assertEqual(self.client.master_mix_level_calls, [("monitor", 1.0)])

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
        channel_mix = self.client.channels[0].mixes[0]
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

    def test_typed_collection_events_replace_channel_and_mix_state(self) -> None:
        self.service._on_channels_changed(self.client.channels)
        self.service._on_mixes_changed(self.client.mixes)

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

    async def test_refresh_subscribes_to_each_channel_and_mix_meter_once(self) -> None:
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


class WaveLinkServiceLifecycleTests(unittest.TestCase):
    def test_background_service_connects_refreshes_and_closes(self) -> None:
        client = FakeWaveLinkClient()
        service = WaveLinkService(
            client_factory=lambda: client,  # type: ignore[arg-type]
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
        self.assertEqual(
            client.meter_subscription_calls,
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
        self.assertEqual(client.close_calls, 1)


if __name__ == "__main__":
    unittest.main()
