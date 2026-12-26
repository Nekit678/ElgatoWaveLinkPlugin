from __future__ import annotations

import unittest
from dataclasses import replace
from typing import TypeVar

from mirabox_sdk import (
    Controller,
    JsonCodec,
    JsonCodecDecodeError,
    JsonObject,
    JsonValue,
    PropertyInspectorMessage,
    SendToPluginEvent,
)

from wave_link_plugin_next.actions.channel_control_models import (
    CHANNEL_CONTROL_SETTINGS_CODEC,
    CHANNELS_MESSAGE_CODEC,
    GET_CHANNELS_REQUEST_CODEC,
    ChannelControlSettings,
    GetChannelsRequest,
)
from wave_link_plugin_next.actions.mix_level_models import (
    GET_MIXES_REQUEST_CODEC,
    MIX_LEVEL_SETTINGS_CODEC,
    MIXES_MESSAGE_CODEC,
    GetMixesRequest,
    MixLevelSettings,
)
from wave_link_plugin_next.actions.output_level_models import (
    GET_OUTPUTS_REQUEST_CODEC,
    OUTPUT_LEVEL_SETTINGS_CODEC,
    OUTPUTS_MESSAGE_CODEC,
    GetOutputsRequest,
    OutputLevelSettings,
)
from wave_link_plugin_next.domain.models import (
    ChannelMixState,
    ChannelState,
    LevelControlType,
    MixState,
    OutputState,
)
from wave_link_plugin_next.presentation.feedback import LevelControlStyle
from wave_link_plugin_next.presentation.inspector import (
    channels_message,
    mixes_message,
    outputs_message,
)

_T = TypeVar("_T")


class ActionCodecTests(unittest.TestCase):
    def assert_round_trip(self, codec: JsonCodec[_T], value: _T, wire: JsonObject) -> None:
        self.assertEqual(codec.encode(value), wire)
        self.assertEqual(codec.decode(wire), value)

    def test_legacy_defaults_and_optional_target_ids(self) -> None:
        defaults: JsonObject = {
            "type": "mute",
            "set": 1.0,
            "fading": 0.0,
            "adjust": 0.01,
            "style": "static",
        }
        channel = CHANNEL_CONTROL_SETTINGS_CODEC.decode({"channelId": "music", "mixId": "all"})
        self.assertEqual(channel, ChannelControlSettings("music", "all"))
        cleared = replace(channel, channel_id=None, mix_id=None)
        self.assertEqual(CHANNEL_CONTROL_SETTINGS_CODEC.encode(cleared), defaults)
        self.assert_round_trip(MIX_LEVEL_SETTINGS_CODEC, MixLevelSettings(), defaults)
        self.assert_round_trip(
            OUTPUT_LEVEL_SETTINGS_CODEC,
            OutputLevelSettings(output_id="line"),
            {**defaults, "outputId": "line"},
        )

    def test_settings_share_control_types_and_preserve_unknown_fields(self) -> None:
        self.assert_round_trip(
            MIX_LEVEL_SETTINGS_CODEC,
            MixLevelSettings(
                "monitor",
                control_type=LevelControlType.ADJUST,
                set_level=0.4,
                fade_seconds=5.0,
                adjustment=-0.1,
                style=LevelControlStyle.LEVEL_METER_AND_VOLUME_SLIDER,
                extra={"future": [True]},
            ),
            {
                "mixId": "monitor",
                "type": "adjust",
                "set": 0.4,
                "fading": 5,
                "adjust": -0.1,
                "style": "level-meter-and-volume-slider",
                "future": [True],
            },
        )

    def test_unknown_settings_are_isolated_on_decode_and_encode(self) -> None:
        extra: JsonObject = {"flag": True}
        settings = OUTPUT_LEVEL_SETTINGS_CODEC.decode(
            {"outputDeviceId": "dock", "outputId": "phones", "future": extra}
        )
        extra["flag"] = False
        self.assertEqual(
            settings, OutputLevelSettings("dock", "phones", extra={"future": {"flag": True}})
        )
        encoded = OUTPUT_LEVEL_SETTINGS_CODEC.encode(settings)
        self.assertEqual(encoded["outputDeviceId"], "dock")
        self.assertEqual(encoded["outputId"], "phones")
        self.assertIsNot(encoded["future"], settings.extra["future"])
        self.assertEqual(encoded["future"], {"flag": True})

    def test_invalid_settings_report_the_offending_field(self) -> None:
        cases: tuple[tuple[str, JsonValue], ...] = (
            ("channelId", 1),
            ("mixId", None),
            ("type", "volume"),
            ("style", "meter"),
            ("set", False),
            ("set", 1.1),
            ("set", 10**400),
            ("fading", -0.1),
            ("adjust", 0.11),
            ("adjust", float("nan")),
        )
        for field, raw in cases:
            with self.subTest(field=field, raw=raw):
                with self.assertRaises(JsonCodecDecodeError) as error:
                    CHANNEL_CONTROL_SETTINGS_CODEC.decode({field: raw})
                self.assertEqual(error.exception.path, (field,))
        for key in ("outputDeviceId", "outputId"):
            with self.assertRaises(JsonCodecDecodeError) as error:
                OUTPUT_LEVEL_SETTINGS_CODEC.decode({key: 1})
            self.assertEqual(error.exception.path, (key,))

    def test_controller_requests_decode_through_the_sdk(self) -> None:
        self.assert_round_trip(
            GET_CHANNELS_REQUEST_CODEC, GetChannelsRequest(), {"event": "getChannels"}
        )
        self.assert_round_trip(
            GET_MIXES_REQUEST_CODEC,
            GetMixesRequest(Controller.KNOB),
            {"event": "getMixes", "controller": "Knob"},
        )
        payload: JsonObject = {"event": "getOutputs", "controller": "SecondaryScreen"}
        self.assert_round_trip(
            GET_OUTPUTS_REQUEST_CODEC, GetOutputsRequest(Controller.SECONDARY_SCREEN), payload
        )
        event = SendToPluginEvent(
            action="output",
            context="context",
            message=PropertyInspectorMessage("getOutputs", payload),
        )
        self.assertIs(
            event.decode_message(GET_OUTPUTS_REQUEST_CODEC).controller, Controller.SECONDARY_SCREEN
        )

    def test_request_errors_keep_sdk_payload_path(self) -> None:
        event = SendToPluginEvent(
            action="mix",
            context="context",
            message=PropertyInspectorMessage(
                "getMixes", {"event": "getMixes", "controller": "Other"}
            ),
        )
        with self.assertRaises(JsonCodecDecodeError) as error:
            event.decode_message(GET_MIXES_REQUEST_CODEC)
        self.assertEqual(error.exception.path, ("payload", "controller"))
        with self.assertRaises(JsonCodecDecodeError) as error:
            event.decode_message(GET_CHANNELS_REQUEST_CODEC)
        self.assertEqual(error.exception.path, ("payload", "event"))

    def test_inspector_responses_match_the_wire_format(self) -> None:
        stream = ChannelMixState("stream", "Stream", 0.6, False)
        mic = ChannelState("mic", "Mic", False, mixes=(stream,))
        self.assert_round_trip(
            CHANNELS_MESSAGE_CODEC,
            channels_message((mic,), "mic", "unavailable"),
            {
                "event": "channels",
                "channels": [
                    {
                        "id": "mic",
                        "name": "Mic",
                        "mixes": [{"id": "all", "name": "All"}, {"id": "stream", "name": "Stream"}],
                    }
                ],
                "selectedChannelId": "mic",
                "selectedMixId": "unavailable",
            },
        )
        self.assert_round_trip(
            MIXES_MESSAGE_CODEC,
            mixes_message((MixState("stream", "Stream", 0.3, True),)),
            {"event": "mixes", "mixes": [{"id": "stream", "name": "Stream"}], "selectedMixId": ""},
        )
        self.assert_round_trip(
            OUTPUTS_MESSAGE_CODEC,
            outputs_message((OutputState("usb", "line", "USB", 0.5, True),), "usb", "line"),
            {
                "event": "outputs",
                "outputs": [{"deviceId": "usb", "outputId": "line", "name": "USB"}],
                "selectedDeviceId": "usb",
                "selectedOutputId": "line",
            },
        )

    def test_response_errors_identify_nested_options(self) -> None:
        with self.assertRaises(JsonCodecDecodeError) as error:
            CHANNELS_MESSAGE_CODEC.decode(
                {"event": "channels", "channels": [{"mixes": [{"id": "mix"}]}]}
            )
        self.assertEqual(error.exception.path, ("channels", 0, "mixes", 0, "name"))
        with self.assertRaises(JsonCodecDecodeError) as error:
            MIXES_MESSAGE_CODEC.decode({"event": "mixes", "mixes": {}})
        self.assertEqual(error.exception.path, ("mixes",))
        with self.assertRaises(JsonCodecDecodeError) as error:
            OUTPUTS_MESSAGE_CODEC.decode({"event": "outputs", "outputs": [None]})
        self.assertEqual(error.exception.path, ("outputs", 0))
