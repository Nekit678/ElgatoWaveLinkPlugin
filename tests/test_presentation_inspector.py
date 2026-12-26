from __future__ import annotations

import unittest
from dataclasses import replace

from wave_link_plugin_next.domain.models import ChannelMixState, ChannelState, MixState, OutputState
from wave_link_plugin_next.presentation.inspector import (
    ChannelOption,
    ChannelsMessage,
    MixesMessage,
    MixOption,
    OutputOption,
    OutputsMessage,
    channels_message,
    mixes_message,
    outputs_message,
)


class InspectorTests(unittest.TestCase):
    stream = ChannelMixState("stream", "Stream", 0.3, True)
    monitor = ChannelMixState("monitor", "Monitor", 0.7, False)
    music = ChannelState("music", "Music", False, mixes=(stream, monitor))
    mic = ChannelState("mic", "Microphone", True)
    master = MixState("stream", "Stream", 0.6, False)
    phones = OutputState("usb", "phones", "USB Headphones", 0.8, False)

    def test_channels_preserve_order_and_offer_all_even_without_mixes(self) -> None:
        message = channels_message((self.music, self.mic), "mic", "all")
        all_mixes = MixOption("all", "All")
        self.assertEqual(
            message,
            ChannelsMessage(
                channels=(
                    ChannelOption(
                        "music",
                        "Music",
                        (all_mixes, MixOption("stream", "Stream"), MixOption("monitor", "Monitor")),
                    ),
                    ChannelOption("mic", "Microphone", (all_mixes,)),
                ),
                selected_channel_id="mic",
                selected_mix_id="all",
            ),
        )

    def test_master_mixes_exclude_all_and_preserve_unavailable_selection(self) -> None:
        monitor = MixState("monitor", "Monitor", 0.5, True)
        self.assertEqual(
            mixes_message((self.master, monitor), "missing"),
            MixesMessage(
                (MixOption("stream", "Stream"), MixOption("monitor", "Monitor")), "missing"
            ),
        )

    def test_outputs_distinguish_same_id_on_different_devices(self) -> None:
        dock = replace(self.phones, device_id="dock", name="Dock Headphones")
        self.assertEqual(
            outputs_message((self.phones, dock), "dock", "phones"),
            OutputsMessage(
                outputs=(
                    OutputOption("usb", "phones", "USB Headphones"),
                    OutputOption("dock", "phones", "Dock Headphones"),
                ),
                selected_device_id="dock",
                selected_output_id="phones",
            ),
        )

    def test_empty_lists_keep_saved_ids_and_use_empty_strings_for_missing_ids(self) -> None:
        self.assertEqual(
            channels_message((), "music", "stream"), ChannelsMessage((), "music", "stream")
        )
        self.assertEqual(channels_message(()), ChannelsMessage((), "", ""))
        self.assertEqual(mixes_message(()), MixesMessage((), ""))
        self.assertEqual(outputs_message((), "usb", "phones"), OutputsMessage((), "usb", "phones"))
        self.assertEqual(
            outputs_message((), selected_output_id="phones"), OutputsMessage((), "", "phones")
        )

    def test_only_visible_choices_and_selected_ids_affect_message_equality(self) -> None:
        updated_mix = replace(self.stream, level=0.1, is_muted=False, image_name="mic")
        updated_music = replace(
            self.music, level=0.9, image="icon", mixes=(updated_mix, self.monitor)
        )
        original = channels_message((self.music,))
        self.assertEqual(original, channels_message((updated_music,)))
        self.assertNotEqual(original, channels_message((self.music,), "music", "stream"))
        self.assertNotEqual(original, channels_message((replace(self.music, name="Player"),)))
        self.assertEqual(
            mixes_message((self.master,)),
            mixes_message((replace(self.master, level=0.4, image="icon"),)),
        )
        self.assertEqual(
            outputs_message((self.phones,)),
            outputs_message((replace(self.phones, level=0.4, is_muted=True),)),
        )
