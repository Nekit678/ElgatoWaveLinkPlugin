"""Typed settings and Property Inspector messages for channel control."""

from __future__ import annotations

from dataclasses import dataclass, field

from mirabox_sdk import Controller, JsonCodecDecodeError, JsonObject

from .level_control_models import (
    LevelControlStyle,
    LevelControlType,
    decode_controller_request,
    decode_level_control_settings,
    encode_controller_request,
    encode_level_control_settings,
    optional_string,
    required_string,
)

ALL_MIX_ID = "all"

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
class GetChannelsRequest:
    controller: Controller | None = None


@dataclass(frozen=True, slots=True)
class MixOption:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class ChannelOption:
    id: str
    name: str
    mixes: tuple[MixOption, ...]


@dataclass(frozen=True, slots=True)
class ChannelsMessage:
    channels: tuple[ChannelOption, ...]
    selected_channel_id: str
    selected_mix_id: str


@dataclass(frozen=True, slots=True)
class ChannelControlSettingsCodec:
    def decode(self, value: JsonObject) -> ChannelControlSettings:
        common = decode_level_control_settings(
            value,
            target_keys=("channelId", "mixId"),
        )
        return ChannelControlSettings(
            channel_id=optional_string(value, "channelId"),
            mix_id=optional_string(value, "mixId"),
            control_type=common.control_type,
            set_level=common.set_level,
            fade_seconds=common.fade_seconds,
            adjustment=common.adjustment,
            style=common.style,
            extra=common.extra,
        )

    def encode(self, value: ChannelControlSettings) -> JsonObject:
        result = encode_level_control_settings(value)
        if value.channel_id is None:
            result.pop("channelId", None)
        else:
            result["channelId"] = value.channel_id
        if value.mix_id is None:
            result.pop("mixId", None)
        else:
            result["mixId"] = value.mix_id
        return result


@dataclass(frozen=True, slots=True)
class GetChannelsRequestCodec:
    def decode(self, value: JsonObject) -> GetChannelsRequest:
        return GetChannelsRequest(decode_controller_request(value, "getChannels"))

    def encode(self, value: GetChannelsRequest) -> JsonObject:
        return encode_controller_request("getChannels", value.controller)


@dataclass(frozen=True, slots=True)
class ChannelsMessageCodec:
    def decode(self, value: JsonObject) -> ChannelsMessage:
        event = required_string(value, "event")
        if event != "channels":
            raise JsonCodecDecodeError("expected 'channels'", path=("event",))
        raw_channels = value.get("channels")
        if not isinstance(raw_channels, list):
            raise JsonCodecDecodeError("expected array", path=("channels",))
        channels: list[ChannelOption] = []
        for channel_index, raw_channel in enumerate(raw_channels):
            channel_path = ("channels", channel_index)
            if not isinstance(raw_channel, dict):
                raise JsonCodecDecodeError("expected object", path=channel_path)
            raw_mixes = raw_channel.get("mixes")
            if not isinstance(raw_mixes, list):
                raise JsonCodecDecodeError("expected array", path=(*channel_path, "mixes"))
            mixes: list[MixOption] = []
            for mix_index, raw_mix in enumerate(raw_mixes):
                mix_path = (*channel_path, "mixes", mix_index)
                if not isinstance(raw_mix, dict):
                    raise JsonCodecDecodeError("expected object", path=mix_path)
                mixes.append(
                    MixOption(
                        id=required_string(raw_mix, "id", mix_path),
                        name=required_string(raw_mix, "name", mix_path),
                    )
                )
            channels.append(
                ChannelOption(
                    id=required_string(raw_channel, "id", channel_path),
                    name=required_string(raw_channel, "name", channel_path),
                    mixes=tuple(mixes),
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
                    "mixes": [
                        {"id": channel_mix.id, "name": channel_mix.name}
                        for channel_mix in channel.mixes
                    ],
                }
                for channel in value.channels
            ],
            "selectedChannelId": value.selected_channel_id,
            "selectedMixId": value.selected_mix_id,
        }


CHANNEL_CONTROL_SETTINGS_CODEC = ChannelControlSettingsCodec()
GET_CHANNELS_REQUEST_CODEC = GetChannelsRequestCodec()
CHANNELS_MESSAGE_CODEC = ChannelsMessageCodec()
