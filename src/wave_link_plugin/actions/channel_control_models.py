"""Stream Dock settings and Property Inspector codecs for Channel Level."""

from __future__ import annotations

from dataclasses import dataclass, field

from mirabox_sdk import Controller, JsonObject

from ..domain.models import ALL_MIX_ID as ALL_MIX_ID
from ..domain.models import LevelControlType
from ..presentation.feedback import LevelControlStyle
from ..presentation.inspector import ChannelOption, ChannelsMessage
from ..presentation.inspector import MixOption as MixOption
from .level_control_models import (
    decode_controller_request,
    decode_level_control_settings,
    decode_mix_options,
    encode_controller_request,
    encode_level_control_settings,
    encode_mix_options,
    option_objects,
    optional_string,
    require_event,
    required_string,
)

ChannelControlType = LevelControlType
ChannelControlStyle = LevelControlStyle


@dataclass(frozen=True, slots=True)
class ChannelControlSettings:
    channel_id: str | None = None
    mix_id: str | None = None
    control_type: ChannelControlType = ChannelControlType.MUTE
    set_level: float = 1.0
    fade_seconds: float = 0.0
    adjustment: float = 0.01
    style: ChannelControlStyle = ChannelControlStyle.STATIC
    extra: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ChannelControlSettingsCodec:
    def decode(self, value: JsonObject) -> ChannelControlSettings:
        common = decode_level_control_settings(value, target_keys=("channelId", "mixId"))
        return ChannelControlSettings(
            channel_id=optional_string(value, "channelId"),
            mix_id=optional_string(value, "mixId"),
            **common,
        )

    def encode(self, value: ChannelControlSettings) -> JsonObject:
        return encode_level_control_settings(value, channelId=value.channel_id, mixId=value.mix_id)


@dataclass(frozen=True, slots=True)
class GetChannelsRequest:
    controller: Controller | None = None


@dataclass(frozen=True, slots=True)
class GetChannelsRequestCodec:
    def decode(self, value: JsonObject) -> GetChannelsRequest:
        return GetChannelsRequest(decode_controller_request(value, "getChannels"))

    def encode(self, value: GetChannelsRequest) -> JsonObject:
        return encode_controller_request("getChannels", value.controller)


@dataclass(frozen=True, slots=True)
class ChannelsMessageCodec:
    def decode(self, value: JsonObject) -> ChannelsMessage:
        require_event(value, "channels")
        channels = []
        for channel, path in option_objects(value, "channels"):
            mixes = decode_mix_options(channel, path)
            channels.append(
                ChannelOption(
                    id=required_string(channel, "id", path),
                    name=required_string(channel, "name", path),
                    mixes=mixes,
                )
            )
        return ChannelsMessage(
            channels=tuple(channels),
            selected_channel_id=required_string(value, "selectedChannelId"),
            selected_mix_id=required_string(value, "selectedMixId"),
        )

    def encode(self, value: ChannelsMessage) -> JsonObject:
        return {
            "event": "channels",
            "channels": [
                {
                    "id": channel.id,
                    "name": channel.name,
                    "mixes": encode_mix_options(channel.mixes),
                }
                for channel in value.channels
            ],
            "selectedChannelId": value.selected_channel_id,
            "selectedMixId": value.selected_mix_id,
        }


CHANNEL_CONTROL_SETTINGS_CODEC = ChannelControlSettingsCodec()
GET_CHANNELS_REQUEST_CODEC = GetChannelsRequestCodec()
CHANNELS_MESSAGE_CODEC = ChannelsMessageCodec()
