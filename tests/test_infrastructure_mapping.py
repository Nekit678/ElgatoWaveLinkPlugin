from __future__ import annotations

import unittest

from wavelink_adapter import Channel, ChannelMix, ImageInfo, MeterEntry, Mix, Output, OutputDevice

from wave_link_plugin_next.domain.models import ChannelMixState, ChannelState, MixState, OutputState
from wave_link_plugin_next.infrastructure.wave_link.mapping import (
    channel_state,
    meter_level,
    mix_state,
    output_states,
    with_mix_metadata,
)


class MappingTests(unittest.TestCase):
    def test_channel_uses_master_metadata_and_its_own_mix_values_in_server_order(self) -> None:
        master = mix_state(
            Mix(
                id="stream",
                name="Stream Mix",
                level=0.8,
                image=ImageInfo(img_data="icon", name="broadcast"),
            )
        )
        channel = Channel(
            id="mic",
            name="Microphone",
            image=ImageInfo(img_data="mic-icon"),
            level=1.2,
            mixes=[
                ChannelMix(mix_id="stream", level=0.3, is_muted=True),
                ChannelMix(id="monitor", level=-0.1),
            ],
        )

        state = channel_state(channel, {master.id: master})

        self.assertEqual(master, MixState("stream", "Stream Mix", 0.8, False, "icon", "broadcast"))
        self.assertEqual(
            state,
            ChannelState(
                "mic",
                "Microphone",
                False,
                image="mic-icon",
                level=1.0,
                mixes=(
                    ChannelMixState("stream", "Stream Mix", 0.3, True, "icon", "broadcast"),
                    ChannelMixState("monitor", "monitor", 0.0, False),
                ),
            ),
        )

    def test_missing_fields_have_defaults_and_missing_mix_keeps_known_metadata(self) -> None:
        self.assertEqual(channel_state(Channel(id="aux"), {}), ChannelState("aux", "aux", False))
        self.assertEqual(mix_state(Mix(id="stream")), MixState("stream", "stream", 0.0, False))
        existing = ChannelMixState("stream", "Stream", 0.1, True, image_name="stream")
        self.assertEqual(with_mix_metadata(existing, {}), existing)

    def test_output_names_count_only_adjustable_outputs(self) -> None:
        devices = [
            OutputDevice(id="empty"),
            OutputDevice(
                id="usb",
                name="USB",
                outputs=[Output(id="routing"), Output(id="out", level=0.0, is_muted=True)],
            ),
            OutputDevice(
                id="dock",
                outputs=[Output(id="out", name="Line", level=1.1), Output(id="phones", level=0.7)],
            ),
        ]
        self.assertEqual(
            output_states(devices),
            (
                OutputState("usb", "out", "USB", 0.0, True),
                OutputState("dock", "out", "dock — Line", 1.0, False),
                OutputState("dock", "phones", "dock — phones", 0.7, False),
            ),
        )

    def test_meter_picks_loudest_finite_sample_and_clamps_to_unit_interval(self) -> None:
        for left, right, expected in (
            (None, None, 0.0),
            (0.25, 0.8, 0.8),
            (0.6, 0.3, 0.6),
            (None, 1.2, 1.0),
            (-0.3, None, 0.0),
            (float("inf"), 0.5, 0.5),
            (float("nan"), None, 0.0),
        ):
            with self.subTest(left=left, right=right):
                meter = MeterEntry(id="channel")
                meter.level_left_percentage = left
                meter.level_right_percentage = right
                self.assertEqual(meter_level(meter), expected)
