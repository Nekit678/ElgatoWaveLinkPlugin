from __future__ import annotations

import asyncio
import unittest
from unittest.mock import Mock, call

from wavelink_adapter import WaveLinkAPI

from wave_link_plugin_next.domain.models import (
    ChannelMixState,
    ChannelState,
    MixState,
    OutputState,
)
from wave_link_plugin_next.infrastructure.wave_link.meter_subscriptions import (
    MeterSubscriptionManager,
)


class MeterSubscriptionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        client = Mock(spec=WaveLinkAPI)
        self.subscribe = client.subscribe_level_meter
        self.manager = MeterSubscriptionManager(client)

    async def test_only_changed_channel_meters_are_updated(self) -> None:
        stream = ChannelMixState("stream", "Stream", 0.6, False)
        monitor = ChannelMixState("monitor", "Monitor", 0.9, True)
        mic = ChannelState("mic", "Mic", False, mixes=(stream, monitor))
        music = ChannelState("music", "Music", False)

        await self.manager.sync_channels((music, mic))
        await self.manager.sync_channels((mic, music))
        await self.manager.sync_channels((ChannelState("mic", "Mic", True, mixes=(stream,)),))

        self.assertEqual(
            self.subscribe.await_args_list,
            [
                call("channel", "mic", True, sub_id=None),
                call("channel", "mic", True, sub_id="monitor"),
                call("channel", "mic", True, sub_id="stream"),
                call("channel", "music", True, sub_id=None),
                call("channel", "mic", False, sub_id="monitor"),
                call("channel", "music", False, sub_id=None),
            ],
        )

    async def test_output_meters_use_output_id_and_are_independent_of_mixes(self) -> None:
        first = OutputState("dock", "phones", "Dock", 0.6, False)
        second = OutputState("usb", "phones", "USB", 0.8, False)
        await self.manager.sync_outputs((first, second))
        await self.manager.sync_mixes((MixState("phones", "Phones", 0.9, False),))
        await self.manager.sync_outputs((second,))
        await self.manager.sync_mixes(())
        await self.manager.sync_outputs(())

        self.assertEqual(
            self.subscribe.await_args_list,
            [
                call("output", "phones", True, sub_id=None),
                call("mix", "phones", True, sub_id=None),
                call("mix", "phones", False, sub_id=None),
                call("output", "phones", False, sub_id=None),
            ],
        )

    async def test_failed_changes_are_retried_without_repeating_confirmed_changes(self) -> None:
        mixes = (MixState("a", "A", 0.7, False), MixState("b", "B", 0.5, True))
        self.subscribe.side_effect = [TimeoutError(), None, None, TimeoutError(), None, None]
        with self.assertLogs("wave_link_plugin_next.infrastructure", level="WARNING") as logs:
            await self.manager.sync_mixes(mixes)
            await self.manager.sync_mixes(mixes)
            await self.manager.sync_mixes(())
            await self.manager.sync_mixes(())

        self.assertEqual(len(logs.records), 2)
        self.assertEqual(
            self.subscribe.await_args_list,
            [
                call("mix", "a", True, sub_id=None),
                call("mix", "b", True, sub_id=None),
                call("mix", "a", True, sub_id=None),
                call("mix", "a", False, sub_id=None),
                call("mix", "b", False, sub_id=None),
                call("mix", "a", False, sub_id=None),
            ],
        )

    async def test_concurrent_refresh_and_removal_wait_for_pending_subscription(self) -> None:
        async def confirm(*args: object, **kwargs: object) -> None:
            await asyncio.sleep(0)

        self.subscribe.side_effect = confirm
        mixes = (MixState("stream", "Stream", 0.9, False),)
        await asyncio.gather(
            self.manager.sync_mixes(mixes),
            self.manager.sync_mixes(mixes),
            self.manager.sync_mixes(()),
        )

        self.assertEqual(
            self.subscribe.await_args_list,
            [call("mix", "stream", True, sub_id=None), call("mix", "stream", False, sub_id=None)],
        )
