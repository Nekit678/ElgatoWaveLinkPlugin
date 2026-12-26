from __future__ import annotations

import asyncio
import threading
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, Mock, call, patch

from wavelink_adapter import Sound, SoundCategory, SoundImage, TriggerRandomSoundResult

from tests.wave_link_fakes import MICROPHONE_IMAGE, FakeWaveLinkAdapter
from wave_link_plugin.domain.models import SoundboardState, SoundCategoryState, SoundState
from wave_link_plugin.infrastructure.wave_link.service import WaveLinkService

CATEGORY = "dffedd51-02de-4d83-b497-21ae9c5e70cb"


class SoundboardServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.adapter = FakeWaveLinkAdapter()
        self.api = self.adapter.api
        self.api.sound_categories = [SoundCategory(CATEGORY, "FX")]
        self.api.sounds = [
            Sound("bell", "Bell", CATEGORY, SoundImage(MICROPHONE_IMAGE, False), False)
        ]
        self.replacement = FakeWaveLinkAdapter()
        self.service = WaveLinkService(
            client_factory=Mock(side_effect=[self.adapter, self.replacement]),
            retry_delay=0.01,
        )
        self.addCleanup(self.service.stop)

    def test_lazy_shared_read_and_live_snapshot_with_artwork(self) -> None:
        with patch.object(self.api, "get_sounds", wraps=self.api.get_sounds) as read:
            self.service.start()
            self.service.refresh_outputs().result(timeout=1)
            read.assert_not_awaited()
            ready = threading.Event()
            listener = Mock(side_effect=lambda board: ready.set())
            self.service.add_soundboard_listener(listener)
            self.assertTrue(ready.wait(1))
            self.service.add_soundboard_listener(Mock())
            self.service.refresh_channels().result(timeout=1)
            read.assert_awaited_once()

        bell = SoundState("bell", "Bell", CATEGORY, MICROPHONE_IMAGE)
        board = SoundboardState("ready", (bell,), (SoundCategoryState(CATEGORY, "FX"),))
        self.assertEqual(self.service.soundboard, board)
        listener.assert_called_once_with(board)
        self.api.sounds[0].image = SoundImage(MICROPHONE_IMAGE, True)
        self.adapter.emit("soundChanged", self.api.sounds[0])
        bell = replace(bell, is_user_image=True)
        self.assertEqual(self.service.soundboard.sounds, (bell,))
        self.api.sounds[0] = self.api.sounds[0].merged_with(
            Sound("bell", is_playing=True, progress=0.25)
        )
        self.adapter.emit("soundChanged", self.api.sounds[0])
        self.assertEqual(
            self.service.soundboard.sounds, (replace(bell, is_playing=True, progress=0.25),)
        )
        patch_sound = Sound.from_dict({"id": "bell", "categoryId": None, "isPlaying": False})
        self.api.sounds[0] = self.api.sounds[0].merged_with(patch_sound)
        self.adapter.emit("soundChanged", self.api.sounds[0])
        self.assertEqual(self.service.soundboard.sounds, (replace(bell, category_id=None),))

        self.service.remove_soundboard_listener(listener)
        self.api.sound_categories = []
        self.adapter.emit("soundCategoriesChanged", [])
        self.api.sounds = []
        self.adapter.emit("soundsChanged", [])
        self.assertEqual(self.service.soundboard, SoundboardState("ready"))
        self.assertEqual(listener.call_count, 4)

    def test_commands_forward_exact_scopes_and_leave_playback_to_events(self) -> None:
        self.service.start()
        self.service.refresh_soundboard().result(timeout=1)
        play = AsyncMock()
        shuffle = AsyncMock(return_value=TriggerRandomSoundResult("bell"))
        with (
            patch.object(self.api, "trigger_sound", play, create=True),
            patch.object(self.api, "trigger_random_sound", shuffle, create=True),
        ):
            self.assertEqual(self.service.trigger_sound("bell").result(timeout=1), "bell")
            for category in ("all", "uncategorized", CATEGORY):
                self.assertEqual(
                    self.service.trigger_random_sound(category).result(timeout=1), "bell"
                )
            play.assert_awaited_once_with("bell")
            self.assertEqual(
                shuffle.await_args_list,
                [call("all"), call("uncategorized"), call("category", category_id=CATEGORY)],
            )
            self.assertFalse(self.service.soundboard.sounds[0].is_playing)
            play.side_effect = RuntimeError("rejected")
            with self.assertRaisesRegex(RuntimeError, "rejected"):
                self.service.trigger_sound("bell").result(timeout=1)
            self.assertEqual(play.await_count, 2)

    def test_historical_event_cannot_roll_back_a_newer_adapter_snapshot(self) -> None:
        self.service.start()
        board = self.service.refresh_soundboard().result(timeout=1)
        old = replace(self.api.sounds[0], friendly_name="Old", is_playing=True)
        # The adapter dispatches historical events without applying them to its cache.
        self.adapter.emit("soundChanged", old)
        self.assertEqual(self.service.soundboard, board)

    def test_old_interface_skips_library_and_keeps_mixer_available(self) -> None:
        self.api.application_info.interface_revision = "2"
        with (
            patch.object(self.api, "get_sound_categories") as categories,
            patch.object(self.api, "get_sounds") as sounds,
        ):
            self.service.start()
            board = self.service.refresh_soundboard().result(timeout=1)
            self.assertEqual(board, SoundboardState("unsupported"))
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                self.service.trigger_sound("bell").result(timeout=1)
            self.assertTrue(
                self.service.toggle_channel_mute("microphone").result(timeout=1).is_muted
            )
            categories.assert_not_awaited()
            sounds.assert_not_awaited()

    def test_refresh_failure_retries_and_reconnect_restores_visible_keys(self) -> None:
        snapshots: list[SoundboardState] = []
        ready = threading.Event()

        def report(board: SoundboardState) -> None:
            snapshots.append(board)
            if board.status == "ready":
                ready.set()

        self.service.add_soundboard_listener(report)
        with (
            patch.object(self.api, "get_sounds", side_effect=[TimeoutError(), self.api.sounds]),
            self.assertLogs("wave_link_plugin.infrastructure", "WARNING"),
        ):
            self.service.start()
            self.assertTrue(ready.wait(1))
        self.assertEqual([board.status for board in snapshots], ["error", "ready"])
        self.assertEqual(self.adapter.start_calls, 1)
        ready.clear()
        self.api.is_ready = False
        self.assertTrue(ready.wait(1))
        self.assertEqual(snapshots[-2:], [SoundboardState(), SoundboardState("ready")])
        self.assertEqual(self.replacement.start_calls, 1)

    def test_slow_download_does_not_block_mixer_and_is_cancelled_on_stop(self) -> None:
        started, stopped = threading.Event(), threading.Event()

        async def hold_read() -> None:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        with patch.object(self.api, "get_sounds", hold_read):
            self.service.start()
            self.service.add_soundboard_listener(Mock())
            self.assertTrue(started.wait(1))
            pending = self.service.refresh_soundboard()
            self.service.set_mix_level("monitor", 0.1).result(timeout=1)
            self.service.stop()
        self.assertEqual(self.api.master_mix_level_calls, [("monitor", 0.1)])
        self.assertTrue(stopped.is_set())
        self.assertTrue(pending.cancelled())
