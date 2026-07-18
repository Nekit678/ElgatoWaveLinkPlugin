"""Typed settings and Property Inspector messages for channel control."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field

from ..mirabox_sdk import JsonCodecDecodeError, JsonObject


@dataclass(frozen=True, slots=True)
class ChannelControlSettings:
    channel_id: str | None = None
    mix_id: str | None = None
    extra: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class GetChannelsRequest:
    pass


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


def _optional_string(value: JsonObject, key: str) -> str | None:
    if key not in value:
        return None
    field = value[key]
    if not isinstance(field, str):
        raise JsonCodecDecodeError("expected string", path=(key,))
    return field


def _required_string(value: JsonObject, key: str, path: tuple[str | int, ...] = ()) -> str:
    if key not in value:
        raise JsonCodecDecodeError("required field is missing", path=(*path, key))
    field = value[key]
    if not isinstance(field, str):
        raise JsonCodecDecodeError("expected string", path=(*path, key))
    return field


@dataclass(frozen=True, slots=True)
class ChannelControlSettingsCodec:
    def decode(self, value: JsonObject) -> ChannelControlSettings:
        extra = deepcopy(value)
        extra.pop("channelId", None)
        extra.pop("mixId", None)
        return ChannelControlSettings(
            channel_id=_optional_string(value, "channelId"),
            mix_id=_optional_string(value, "mixId"),
            extra=extra,
        )

    def encode(self, value: ChannelControlSettings) -> JsonObject:
        result = deepcopy(value.extra)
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
        event = _required_string(value, "event")
        if event != "getChannels":
            raise JsonCodecDecodeError("expected 'getChannels'", path=("event",))
        return GetChannelsRequest()

    def encode(self, _value: GetChannelsRequest) -> JsonObject:
        return {"event": "getChannels"}


@dataclass(frozen=True, slots=True)
class ChannelsMessageCodec:
    def decode(self, value: JsonObject) -> ChannelsMessage:
        event = _required_string(value, "event")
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
                        id=_required_string(raw_mix, "id", mix_path),
                        name=_required_string(raw_mix, "name", mix_path),
                    )
                )
            channels.append(
                ChannelOption(
                    id=_required_string(raw_channel, "id", channel_path),
                    name=_required_string(raw_channel, "name", channel_path),
                    mixes=tuple(mixes),
                )
            )
        return ChannelsMessage(
            channels=tuple(channels),
            selected_channel_id=_required_string(value, "selectedChannelId"),
            selected_mix_id=_required_string(value, "selectedMixId"),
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
