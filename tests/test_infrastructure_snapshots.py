from __future__ import annotations

import asyncio
import threading
import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import Mock, patch

from wavelink_adapter import Channel, Mix, OutputDevice, OutputDevices

from tests.wave_link_fakes import FakeWaveLinkAdapter
from wave_link_plugin.infrastructure.wave_link.connection import WaveLinkConnection
from wave_link_plugin.infrastructure.wave_link.service import WaveLinkService
from wave_link_plugin.infrastructure.wave_link.state import WaveLinkState


class ConcurrentCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        adapter = FakeWaveLinkAdapter()
        self.api = adapter.api
        self.service = WaveLinkService(client_factory=Mock(return_value=adapter))
        self.addCleanup(self.service.stop)
        self.service.start()
        self.service.refresh_mixes().result(timeout=2)

    def test_adjust_uses_newer_notification_instead_of_late_read(self) -> None:
        async def late_read() -> list[Mix]:
            await self.api.handlers["mixesChanged"][0]([Mix(id="stream", level=0.85)])
            return [Mix(id="stream", level=0.25)]

        with patch.object(self.api, "get_mixes", late_read):
            result = self.service.adjust_mix_level("stream", 0.05).result(timeout=2)
        self.assertEqual(self.api.master_mix_level_calls, [("stream", 0.9)])
        self.assertEqual(result.level, 0.9)
        self.assertEqual(self.service.mixes, (result,))

    def test_pending_refresh_cannot_undo_a_confirmed_write(self) -> None:
        started = threading.Event()
        release = threading.Event()
        levels: list[float] = []
        self.service.add_mix_listener(lambda items: levels.append(items[0].level))

        async def delayed_read() -> list[Mix]:
            response = deepcopy(self.api.mixes)
            if not started.is_set():
                started.set()
                await asyncio.to_thread(release.wait, 2)
            return response

        with patch.object(self.api, "get_mixes", delayed_read):
            pending = self.service.refresh_mixes()
            try:
                self.assertTrue(started.wait(timeout=2))
                self.service.set_mix_level("monitor", 0.25).result(timeout=2)
            finally:
                release.set()
            result = pending.result(timeout=2)

        self.assertEqual(result[0].level, 0.25)
        self.assertEqual(levels[-1], 0.25)
        self.assertEqual(self.service.mixes, result)


class SnapshotOrderingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        adapter = FakeWaveLinkAdapter()
        self.api = adapter.api
        self.state = WaveLinkState()
        connection = WaveLinkConnection(self.state, Mock(return_value=adapter), 0.01)
        self.addAsyncCleanup(connection.close)
        self.session = await connection.connect()

    async def test_partial_channel_event_and_other_channels_survive_initial_read(self) -> None:
        await self.api.handlers["channelsChanged"][0]([])

        async def read_channels() -> list[Channel]:
            await self.api.handlers["channelChanged"][0](Channel(id="music", level=0.12))
            return self.api.channels

        with patch.object(self.api, "get_channels", read_channels):
            result = await self.session.refresh_channels()

        self.assertEqual(
            [(item.id, item.level) for item in result],
            [
                ("microphone", 0.8),
                ("music", 0.12),
            ],
        )

    async def test_full_output_event_can_remove_a_device_during_refresh(self) -> None:
        previous = await self.api.get_output_devices()

        async def read_devices() -> OutputDevices:
            await self.api.handlers["outputDevicesChanged"][0](
                replace(previous, output_devices=previous.output_devices[1:])
            )
            return previous

        with patch.object(self.api, "get_output_devices", read_devices):
            result = await self.session.refresh_outputs()
        self.assertEqual([item.output_id for item in result], ["headphones", "line-out"])

    async def test_output_event_keeps_confirmed_sibling_until_its_own_event(self) -> None:
        hdmi, phones, line = self.state.outputs.current
        confirmed = replace(line, level=0.25)
        self.state.update_output(confirmed)
        # Typed events include the entire device merged into the adapter cache.
        # Its line-out value still predates the confirmed write.
        device = self.api.output_devices[1]
        assert device.outputs
        device.outputs[0].level = 0.2
        await self.api.handlers["outputDeviceChanged"][0](device)
        self.assertEqual(self.state.outputs.current, (hdmi, replace(phones, level=0.2), confirmed))

        device.outputs[1].level = 0.6
        await self.api.handlers["outputDeviceChanged"][0](device)
        self.assertEqual(self.state.output("interface", "line-out").level, 0.6)

    async def test_output_mute_event_keeps_recent_level_confirmation(self) -> None:
        line = self.state.output("interface", "line-out")
        self.state.update_output(replace(line, level=0.25))
        device = self.api.output_devices[1]
        assert device.outputs
        device.outputs[1].is_muted = True
        await self.api.handlers["outputDeviceChanged"][0](device)
        self.assertEqual(
            self.state.output("interface", "line-out"), replace(line, level=0.25, is_muted=True)
        )

    async def test_late_device_read_keeps_the_newer_event_as_cache_baseline(self) -> None:
        old = deepcopy(await self.api.get_output_devices())
        device = self.api.output_devices[1]
        assert device.outputs

        async def late_read() -> OutputDevices:
            assert device.outputs
            device.outputs[0].level = 0.3
            await self.api.handlers["outputDeviceChanged"][0](device)
            return old

        with patch.object(self.api, "get_output_devices", late_read):
            await self.session.refresh_outputs()
        phones = self.state.output("interface", "headphones")
        self.assertEqual(phones.level, 0.3)
        self.state.update_output(replace(phones, level=0.25))
        device.outputs[1].level = 0.45
        await self.api.handlers["outputDeviceChanged"][0](device)
        self.assertEqual(self.state.output("interface", "headphones").level, 0.25)
        self.assertEqual(self.state.output("interface", "line-out").level, 0.45)

    async def test_output_confirmation_and_other_changes_survive_read(self) -> None:
        hdmi, phones, line = self.state.outputs.current
        confirmed = replace(line, level=0.25)
        devices = await self.api.get_output_devices()
        device: OutputDevice = devices.output_devices[1]
        assert device.outputs
        device.outputs[0].level = 0.5

        async def read_devices() -> OutputDevices:
            self.state.update_output(confirmed)
            return devices

        with patch.object(self.api, "get_output_devices", read_devices):
            result = await self.session.refresh_outputs()
        self.assertEqual(result, (hdmi, replace(phones, level=0.5), confirmed))
