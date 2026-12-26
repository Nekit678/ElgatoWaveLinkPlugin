from __future__ import annotations

import asyncio
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, call

from wave_link_plugin_next.application.controls import ControlTarget, LevelControls
from wave_link_plugin_next.application.ports import MixListener
from wave_link_plugin_next.domain.models import (
    ChannelMixState,
    ChannelState,
    MixState,
    OutputState,
)


class LevelControlsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.mix = MixState("monitor", "Monitor", 0.7, False)
        self.target: ControlTarget = ("mix", self.mix.id)
        self.sleep = AsyncMock()
        self.controls = LevelControls(sleep=self.sleep)
        self.writes: list[float] = []
        self.listeners: list[MixListener] = []

    async def read(self) -> MixState:
        return self.mix

    async def write(self, level: float) -> MixState:
        self.mix = replace(self.mix, level=level)
        self.writes.append(level)
        for listener in self.listeners:
            listener((self.mix,))
        return self.mix

    async def test_all_four_targets_follow_the_same_fade(self) -> None:
        targets: tuple[
            tuple[ControlTarget, ChannelState | ChannelMixState | MixState | OutputState], ...
        ] = (
            (("channel", "mic"), ChannelState("mic", "Mic", False, level=0.7)),
            (("channel_mix", "mic", "monitor"), ChannelMixState("monitor", "Monitor", 0.7, False)),
            (self.target, self.mix),
            (("output", "dock", "phones"), OutputState("dock", "phones", "Phones", 0.7, False)),
        )
        for target, initial in targets:
            with self.subTest(target=target):
                read = AsyncMock(return_value=initial)
                final = replace(initial, level=0.5)
                write = AsyncMock(side_effect=[replace(initial, level=0.6), final])
                self.sleep.reset_mock()

                result = await self.controls.set_level(target, 0.5, 0.2, read=read, write=write)

                read.assert_awaited_once_with()
                self.assertEqual(self.sleep.await_args_list, [call(0.1), call(0.1)])
                self.assertEqual(write.await_args_list, [call(0.6), call(0.5)])
                self.assertIs(result, final)

    async def test_immediate_commands_write_once_without_sleeping(self) -> None:
        await self.controls.set_level(self.target, 0.4, read=self.read, write=self.write)
        await self.controls.set_level(self.target, 0.4, 1.5, read=self.read, write=self.write)
        self.assertEqual(self.writes, [0.4, 0.4])
        self.sleep.assert_not_awaited()

    async def test_mute_and_adjust_use_fresh_state(self) -> None:
        async def mute(value: bool) -> MixState:
            self.mix = replace(self.mix, is_muted=value)
            return self.mix

        muted = await self.controls.toggle_mute(self.target, read=self.read, write=mute)
        self.assertTrue(muted.is_muted)
        self.mix = replace(self.mix, level=0.98)
        adjusted = await self.controls.adjust_level(
            self.target, 0.1, read=self.read, write=self.write
        )
        self.assertEqual(adjusted.level, 1.0)
        self.assertTrue(adjusted.is_muted)
        restored = await self.controls.toggle_mute(self.target, read=self.read, write=mute)
        self.assertFalse(restored.is_muted)

    async def test_adjust_replaces_fade_after_first_confirmed_write(self) -> None:
        first: list[tuple[MixState, ...]] = []
        second: list[tuple[MixState, ...]] = []
        self.listeners.extend((first.append, second.append))
        paused = asyncio.Event()

        async def pause_after_first_step(delay: float) -> None:
            if self.writes:
                paused.set()
                await asyncio.Event().wait()

        self.sleep.side_effect = pause_after_first_step
        fade = asyncio.create_task(
            self.controls.set_level(self.target, 0.5, 0.2, read=self.read, write=self.write)
        )
        async with asyncio.timeout(1):
            await paused.wait()
            await self.controls.adjust_level(self.target, 0.05, read=self.read, write=self.write)
            await asyncio.wait({fade})

        self.assertTrue(fade.cancelled())
        self.assertEqual(self.writes, [0.6, 0.65])
        self.assertEqual([items[0].level for items in first], self.writes)
        self.assertEqual(second, first)

    async def test_command_supersedes_even_a_fade_queued_behind_a_write(self) -> None:
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_write(level: float) -> MixState:
            started.set()
            await release.wait()
            return await self.write(level)

        first = asyncio.create_task(
            self.controls.set_level(self.target, 0.4, read=self.read, write=slow_write)
        )
        async with asyncio.timeout(1):
            await started.wait()
            fade = asyncio.create_task(
                self.controls.set_level(self.target, 0.9, 0.2, read=self.read, write=self.write)
            )
            replacement = asyncio.create_task(
                self.controls.adjust_level(self.target, 0.1, read=self.read, write=self.write)
            )
            await asyncio.wait({fade})
            self.assertTrue(fade.cancelled())
            self.assertFalse(replacement.done())
            release.set()
            await first
            await replacement

        self.assertEqual(self.writes, [0.4, 0.5])
        self.sleep.assert_not_awaited()

    async def test_replacement_fade_remains_cancellable_by_mute(self) -> None:
        waiting = asyncio.Event()

        async def pause(delay: float) -> None:
            waiting.set()
            await asyncio.Event().wait()

        self.sleep.side_effect = pause
        mute = AsyncMock(return_value=replace(self.mix, is_muted=True))
        async with asyncio.timeout(1):
            first = asyncio.create_task(
                self.controls.set_level(self.target, 0.2, 1, read=self.read, write=self.write)
            )
            await waiting.wait()
            waiting.clear()
            second = asyncio.create_task(
                self.controls.set_level(self.target, 0.9, 1, read=self.read, write=self.write)
            )
            await waiting.wait()
            self.assertTrue(first.cancelled())
            await self.controls.toggle_mute(self.target, read=self.read, write=mute)
            await asyncio.wait({second})

        self.assertTrue(second.cancelled())
        self.assertEqual(self.writes, [])
        mute.assert_awaited_once_with(True)

    async def test_other_targets_can_run_while_a_mix_fades(self) -> None:
        started = asyncio.Event()
        release = asyncio.Event()

        async def wait_for_release(delay: float) -> None:
            started.set()
            await release.wait()

        self.sleep.side_effect = wait_for_release
        fade = asyncio.create_task(
            self.controls.set_level(self.target, 0.5, 0.2, read=self.read, write=self.write)
        )
        channel = ChannelState("monitor", "Monitor", False)
        write = AsyncMock(return_value=replace(channel, is_muted=True))
        async with asyncio.timeout(1):
            await started.wait()
            await self.controls.toggle_mute(
                ("channel", channel.id), read=AsyncMock(return_value=channel), write=write
            )
            release.set()
            await fade

        write.assert_awaited_once_with(True)
        self.assertEqual(self.writes, [0.6, 0.5])

    async def test_invalid_commands_do_not_read_or_write(self) -> None:
        read = AsyncMock(return_value=self.mix)
        with self.assertRaises(ValueError):
            await self.controls.set_level(self.target, 1.1, read=read, write=self.write)
        with self.assertRaises(ValueError):
            await self.controls.set_level(self.target, 0.5, -1, read=read, write=self.write)
        with self.assertRaises(ValueError):
            await self.controls.adjust_level(self.target, -1.1, read=read, write=self.write)
        read.assert_not_awaited()
        self.assertEqual(self.writes, [])

    async def test_missing_target_prevents_write(self) -> None:
        read = AsyncMock(side_effect=LookupError("mix unavailable"))
        with self.assertRaisesRegex(LookupError, "mix unavailable"):
            await self.controls.adjust_level(self.target, 0.1, read=read, write=self.write)
        self.assertEqual(self.writes, [])

    async def test_failed_write_stops_fade_and_releases_target(self) -> None:
        async def fail_second_step(level: float) -> MixState:
            if self.writes:
                raise ConnectionError("disconnected")
            return await self.write(level)

        with self.assertRaisesRegex(ConnectionError, "disconnected"):
            await self.controls.set_level(
                self.target, 0.1, 0.3, read=self.read, write=fail_second_step
            )
        self.assertEqual(self.writes, [0.5])
        self.assertEqual(self.sleep.await_count, 2)

        async with asyncio.timeout(1):
            await self.controls.adjust_level(self.target, 0.1, read=self.read, write=self.write)
        self.assertEqual(self.writes, [0.5, 0.6])
