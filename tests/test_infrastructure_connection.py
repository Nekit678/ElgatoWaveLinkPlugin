from __future__ import annotations

import asyncio
import threading
import unittest
from dataclasses import replace
from unittest.mock import Mock, call, patch

from wavelink_adapter import (
    Channel,
    ChannelMix,
    ImageInfo,
    LevelMeterChanged,
    MeterEntry,
    Mix,
    OutputDevice,
    WaveLinkAdapter,
)

from tests.wave_link_fakes import FakeWaveLinkAdapter
from wave_link_plugin.domain.models import ChannelState, MixState
from wave_link_plugin.infrastructure.wave_link.connection import WaveLinkConnection
from wave_link_plugin.infrastructure.wave_link.service import WaveLinkService
from wave_link_plugin.infrastructure.wave_link.state import WaveLinkState

LOGGER = "wave_link_plugin.infrastructure.wave_link"


class WaveLinkEventsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        adapter = FakeWaveLinkAdapter()
        self.api = adapter.api
        self.state = WaveLinkState()
        self.connection = WaveLinkConnection(self.state, Mock(return_value=adapter), 0.01)
        self.addAsyncCleanup(self.connection.close)
        self.session = await self.connection.connect()
        self.handlers = self.api.handlers

    async def test_mix_metadata_reaches_channels_before_listeners_run(self) -> None:
        original = self.state.channels.current
        observed: list[tuple[ChannelState, ...]] = []
        self.state.mixes.add(lambda mixes: observed.append(self.state.channels.current))
        mix = Mix(id="stream", name="Live", image=ImageInfo(name="broadcast"), level=0.1)
        await self.handlers["mixChanged"][0](mix)

        self.assertEqual(observed, [original, self.state.channels.current])
        for before, after in zip(original, observed[-1], strict=True):
            self.assertEqual(
                after.mixes[-1], replace(before.mixes[-1], name="Live", image_name="broadcast")
            )
        self.assertEqual(self.state.mix("stream").level, 0.1)

    async def test_collection_replacement_and_local_changes_reconcile_meters(self) -> None:
        self.state.channel_meters.add(Mock())
        self.state.mix_meters.add(Mock())
        await self.handlers["channelsChanged"][0](
            [Channel(id="mic", mixes=[ChannelMix(id="stream")])]
        )
        await self.handlers["mixesChanged"][0]([Mix(id="stream", name="Live")])
        self.assertEqual(self.state.channel("mic").mixes[0].name, "Live")
        self.assertTrue(await asyncio.to_thread(self.api.wait_for_meter_subscription_count, 3))
        await self.handlers["channelChanged"][0](Channel(id="mic", name="Voice", level=0.5))
        await self.handlers["channelChanged"][0](Channel(id="remote:mic"))
        await self.handlers["mixChanged"][0](Mix(id="remote:stream"))
        self.assertTrue(await asyncio.to_thread(self.api.wait_for_meter_subscription_count, 4))

        self.assertEqual(
            self.state.channels.current, (ChannelState("mic", "Voice", False, level=0.5),)
        )
        self.assertEqual([mix.id for mix in self.state.mixes.current], ["stream"])
        self.assertEqual(
            self.api.meter_subscription_calls,
            [
                ("channel", "mic", True, None),
                ("channel", "mic", True, "stream"),
                ("mix", "stream", True, None),
                ("channel", "mic", False, "stream"),
            ],
        )

    async def test_single_output_event_keeps_all_other_outputs(self) -> None:
        hdmi, phones, line = self.state.outputs.current
        # A confirmed write is visible locally before the corresponding adapter event.
        hdmi = replace(hdmi, level=0.1)
        self.state.update_output(hdmi)
        device = self.api.output_devices[1]
        assert device.outputs
        device.outputs[0].level = 0.2
        await self.handlers["outputDeviceChanged"][0](OutputDevice(id=device.id))
        self.assertEqual(self.state.outputs.current, (hdmi, replace(phones, level=0.2), line))

        self.api.output_devices = [device]
        await self.handlers["outputDevicesChanged"][0](await self.api.get_output_devices())
        self.assertEqual(self.state.outputs.current, (replace(phones, level=0.2), line))

    async def test_mix_notification_during_channel_refresh_wins_over_earlier_read(self) -> None:
        await self.handlers["mixesChanged"][0]([])

        async def read_channels() -> list[Channel]:
            await self.handlers["mixChanged"][0](Mix(id="monitor", name="Live", level=0.1))
            return self.api.channels

        with patch.object(self.api, "get_channels", read_channels):
            channels = await self.session.refresh_channels()

        self.assertEqual(channels[0].mixes[0].name, "Live")
        self.assertEqual(self.state.mix("monitor").level, 0.1)
        self.assertEqual(self.state.mix("stream").name, "Stream Mix")

    async def test_partial_output_after_reconnect_preserves_last_snapshot_until_full_read(
        self,
    ) -> None:
        hdmi, phones, line = self.state.outputs.current
        await self.connection.close()
        adapter = FakeWaveLinkAdapter()
        adapter.api.get_output_devices_failures = 1
        adapter.api.output_devices = adapter.api.output_devices[:1]
        device = adapter.api.output_devices[0]
        assert device.outputs
        device.outputs[0].level = 0.3
        connection = WaveLinkConnection(self.state, Mock(return_value=adapter), 0.01)
        self.addAsyncCleanup(connection.close)
        with self.assertLogs(LOGGER, "WARNING"):
            session = await connection.connect()
        await adapter.api.handlers["outputDeviceChanged"][0](device)
        self.assertEqual(self.state.outputs.current, (replace(hdmi, level=0.3), phones, line))
        self.assertFalse(session.outputs_ready)
        await session.refresh_outputs()
        self.assertEqual(self.state.outputs.current, (replace(hdmi, level=0.3),))

    async def test_meter_events_are_separate_from_snapshots_and_isolate_listener_errors(
        self,
    ) -> None:
        snapshots = Mock()
        self.state.channels.add(snapshots)
        channel, mix, output = Mock(), Mock(), Mock()
        self.state.channel_meters.add(Mock(side_effect=RuntimeError("listener failed")))
        self.state.channel_meters.add(channel)
        self.state.mix_meters.add(mix)
        self.state.output_meters.add(output)
        with self.assertLogs(LOGGER, "ERROR"):
            self.handlers["levelMeterChanged"][0](
                LevelMeterChanged(
                    channels=[MeterEntry(id="mic", sub_id="stream", level_right_percentage=1.2)],
                    mixes=[MeterEntry(id="stream", level_left_percentage=0.5)],
                    output_devices=[MeterEntry(id="hdmi", level_left_percentage=0.3)],
                )
            )
        channel.assert_called_once_with("mic", "stream", 1.0)
        mix.assert_called_once_with("stream", 0.5)
        output.assert_called_once_with("hdmi", 0.3)
        snapshots.assert_called_once_with(self.state.channels.current)


class WaveLinkLifecycleTests(unittest.TestCase):
    def test_stopped_service_rejects_work_and_can_restart(self) -> None:
        first, second = FakeWaveLinkAdapter(), FakeWaveLinkAdapter()
        service = WaveLinkService(client_factory=Mock(side_effect=[first, second]))
        self.addCleanup(service.stop)
        for adapter in (first, second):
            with self.assertRaisesRegex(RuntimeError, "not running"):
                service.refresh_channels().result(timeout=1)
            service.start()
            service.start()
            service.refresh_mixes().result(timeout=1)
            service.stop()
            service.stop()
            self.assertEqual((adapter.start_calls, adapter.stop_calls), (1, 1))

    def test_stop_interrupts_readiness_and_pending_commands(self) -> None:
        adapter = FakeWaveLinkAdapter()
        waiting = threading.Event()

        async def wait_until_ready() -> None:
            waiting.set()
            await asyncio.Event().wait()

        with patch.object(adapter.api, "wait_until_ready", wait_until_ready):
            service = WaveLinkService(client_factory=Mock(return_value=adapter))
            service.start()
            try:
                self.assertTrue(waiting.wait(timeout=1))
                pending = service.toggle_channel_mute("music")
            finally:
                service.stop()

        self.assertTrue(pending.cancelled())
        self.assertEqual(adapter.stop_calls, 1)
        self.assertEqual(adapter.api.get_mixes_calls, 0)
        self.assertEqual(adapter.api.get_channels_calls, 0)
        self.assertEqual(adapter.api.get_output_devices_calls, 0)

    def test_failed_connection_is_closed_before_retrying(self) -> None:
        failed = WaveLinkAdapter(addresses=lambda: [], auto_reconnect=False)
        replacement = FakeWaveLinkAdapter()
        service = WaveLinkService(
            client_factory=Mock(side_effect=[failed, replacement]), retry_delay=0.01
        )
        ready = threading.Event()
        service.add_output_listener(lambda outputs: ready.set())
        with (
            patch.object(failed, "stop", wraps=failed.stop) as stop,
            self.assertLogs(LOGGER, "WARNING"),
        ):
            service.start()
            try:
                self.assertTrue(ready.wait(timeout=2))
                stop.assert_awaited_once()
            finally:
                service.stop()
        self.assertEqual(replacement.stop_calls, 1)

    def test_reconnect_refreshes_all_snapshots_and_only_active_meter_kinds(self) -> None:
        first, second = FakeWaveLinkAdapter(), FakeWaveLinkAdapter()
        second.api.channels[0].level = 0.25
        second.api.mixes[0].level = 0.15
        second.api.output_devices = second.api.output_devices[1:]
        service = WaveLinkService(
            client_factory=Mock(side_effect=[first, second]), retry_delay=0.01
        )
        self.addCleanup(service.stop)
        service.add_channel_meter_listener(Mock())
        mix_listener = Mock()
        service.add_mix_meter_listener(mix_listener)
        service.add_output_meter_listener(Mock())
        service.start()
        self.assertTrue(first.api.wait_for_meter_subscription_count(10))
        service.remove_mix_meter_listener(mix_listener)
        self.assertTrue(first.api.wait_for_meter_subscription_count(12))
        first.api.is_ready = False

        self.assertTrue(second.api.wait_for_meter_subscription_count(7))
        self.assertEqual(first.stop_calls, 1)
        self.assertEqual(service.channels[0].level, 0.25)
        self.assertEqual(service.mixes[0].level, 0.15)
        self.assertEqual([item.output_id for item in service.outputs], ["headphones", "line-out"])
        self.assertEqual(
            second.api.meter_subscription_calls,
            [
                entry
                for entry in first.api.meter_subscription_calls
                if entry[0] != "mix" and entry[1] != "hdmi"
            ],
        )

    def test_output_failure_retries_without_restarting_or_blocking_channels(self) -> None:
        adapter = FakeWaveLinkAdapter()
        adapter.api.get_output_devices_failures = 1
        service = WaveLinkService(client_factory=Mock(return_value=adapter), retry_delay=0.01)
        self.addCleanup(service.stop)
        ready = threading.Event()
        service.add_output_listener(lambda outputs: ready.set())
        with self.assertLogs(LOGGER, "WARNING"):
            service.start()
            result = service.toggle_channel_mute("microphone").result(timeout=1)
            self.assertTrue(ready.wait(timeout=1))
        self.assertTrue(result.is_muted)
        self.assertEqual(adapter.start_calls, 1)
        self.assertEqual(adapter.api.get_output_devices_calls, 2)
        self.assertEqual(adapter.api.get_channels_calls, 2)

    def test_slow_initial_outputs_do_not_block_channel_and_mix_controls(self) -> None:
        adapter = FakeWaveLinkAdapter()
        service = WaveLinkService(client_factory=Mock(return_value=adapter))
        pending = threading.Event()
        stopped = threading.Event()

        async def hold_outputs() -> None:
            pending.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        with patch.object(adapter.api, "get_output_devices", hold_outputs):
            service.start()
            try:
                self.assertTrue(pending.wait(timeout=1))
                service.toggle_channel_mute("microphone").result(timeout=1)
                service.set_mix_level("stream", 0.1).result(timeout=1)
            finally:
                service.stop()
        self.assertTrue(stopped.is_set())
        self.assertEqual(adapter.api.mute_calls, [("microphone", True)])
        self.assertEqual(adapter.api.master_mix_level_calls, [("stream", 0.1)])

    def test_pending_meter_subscription_never_blocks_audio_commands(self) -> None:
        adapter = FakeWaveLinkAdapter()
        service = WaveLinkService(client_factory=Mock(return_value=adapter))
        started = threading.Event()
        cancelled = threading.Event()
        subscribe = adapter.api.subscribe_level_meter

        async def hold_hdmi(kind: str, target: str, enabled: bool, *, sub_id: str | None) -> None:
            if target == "hdmi":
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            await subscribe(kind, target, enabled, sub_id=sub_id)

        with patch.object(adapter.api, "subscribe_level_meter", hold_hdmi):
            service.start()
            try:
                service.refresh_outputs().result(timeout=1)
                service.add_output_meter_listener(Mock())
                self.assertTrue(started.wait(timeout=1))
                service.toggle_channel_mute("microphone").result(timeout=1)
                service.set_output_level("nvidia", "hdmi", 0.2).result(timeout=1)
                self.assertFalse(cancelled.is_set())
            finally:
                service.stop()
        self.assertTrue(cancelled.is_set())
        self.assertEqual(adapter.api.mute_calls, [("microphone", True)])
        self.assertEqual(adapter.api.output_level_calls, [("nvidia", "hdmi", 0.2)])

    def test_failed_subscribe_and_unsubscribe_retry_without_a_snapshot_change(self) -> None:
        adapter = FakeWaveLinkAdapter()
        service = WaveLinkService(client_factory=Mock(return_value=adapter), retry_delay=0.01)
        listener = Mock()
        subscribe = adapter.api.subscribe_level_meter
        failures = {True, False}

        async def fail_once(kind: str, target: str, enabled: bool, *, sub_id: str | None) -> None:
            if target == "monitor" and enabled in failures:
                failures.remove(enabled)
                raise TimeoutError("temporary subscription failure")
            await subscribe(kind, target, enabled, sub_id=sub_id)

        with (
            patch.object(adapter.api, "subscribe_level_meter", fail_once),
            self.assertLogs(LOGGER, "WARNING") as logs,
        ):
            service.start()
            try:
                service.refresh_outputs().result(timeout=1)
                service.add_mix_meter_listener(listener)
                self.assertTrue(adapter.api.wait_for_meter_subscription_count(2))
                service.remove_mix_meter_listener(listener)
                self.assertTrue(adapter.api.wait_for_meter_subscription_count(4))
            finally:
                service.stop()
        self.assertEqual(len(logs.records), 2)
        self.assertEqual(
            adapter.api.meter_subscription_calls,
            [
                ("mix", "stream", True, None),
                ("mix", "monitor", True, None),
                ("mix", "stream", False, None),
                ("mix", "monitor", False, None),
            ],
        )

    def test_disconnect_during_a_fade_does_not_replay_it_on_a_new_session(self) -> None:
        first, second = FakeWaveLinkAdapter(), FakeWaveLinkAdapter()
        service = WaveLinkService(client_factory=Mock(side_effect=[first, second]))
        self.addCleanup(service.stop)
        first_step = threading.Event()

        def disconnect_on_first_step(mixes: tuple[MixState, ...]) -> None:
            if mixes[0].level == 0.6:
                first.api.is_ready = False
                first_step.set()

        service.add_mix_listener(disconnect_on_first_step)
        service.start()
        fade = service.set_mix_level("monitor", 0.5, fade_seconds=0.2)
        self.assertTrue(first_step.wait(timeout=1))
        restored = service.refresh_mixes().result(timeout=1)
        with self.assertRaises(ConnectionError):
            fade.result(timeout=1)
        self.assertEqual(first.api.master_mix_level_calls, [("monitor", 0.6)])
        self.assertEqual(second.api.master_mix_level_calls, [])
        self.assertEqual(service.mixes, restored)

    def test_first_and_last_meter_listener_control_subscriptions(self) -> None:
        adapter = FakeWaveLinkAdapter()
        service = WaveLinkService(client_factory=Mock(return_value=adapter))
        self.addCleanup(service.stop)
        service.start()
        service.refresh_mixes().result(timeout=1)
        self.assertEqual(adapter.api.meter_subscription_calls, [])
        first, second = Mock(), Mock()
        service.add_mix_meter_listener(first)
        service.add_mix_meter_listener(second)
        self.assertTrue(adapter.api.wait_for_meter_subscription_count(2))
        service.remove_mix_meter_listener(first)
        service.refresh_mixes().result(timeout=1)
        self.assertEqual(len(adapter.api.meter_subscription_calls), 2)
        service.remove_mix_meter_listener(second)
        self.assertTrue(adapter.api.wait_for_meter_subscription_count(4))
        self.assertEqual(
            adapter.api.meter_subscription_calls[-2:],
            [
                ("mix", "monitor", False, None),
                ("mix", "stream", False, None),
            ],
        )

    def test_snapshot_replay_and_subsequent_updates_isolate_failed_listeners(self) -> None:
        adapter = FakeWaveLinkAdapter()
        service = WaveLinkService(client_factory=Mock(return_value=adapter))
        self.addCleanup(service.stop)
        service.start()
        initial = service.refresh_mixes().result(timeout=1)
        listener = Mock()
        broken = Mock(side_effect=RuntimeError("listener failed"))
        with self.assertLogs(LOGGER, "ERROR"):
            service.add_mix_listener(broken)
            service.add_mix_listener(listener)
            adapter.api.mixes[0].level = 0.05
            updated = service.refresh_mixes().result(timeout=1)
        service.remove_mix_listener(broken)
        service.remove_mix_listener(listener)
        service.refresh_mixes().result(timeout=1)
        self.assertEqual(listener.call_args_list, [call(initial), call(updated)])
        self.assertEqual(broken.call_args_list, listener.call_args_list)
