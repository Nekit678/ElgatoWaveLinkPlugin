"""Typed settings and Property Inspector messages for channel control."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from enum import StrEnum
from math import isfinite

from ..mirabox_sdk import Controller, JsonCodecDecodeError, JsonObject

ALL_MIX_ID = "all"


class ChannelControlType(StrEnum):
    MUTE = "mute"
    SET = "set"
    ADJUST = "adjust"


class ChannelControlStyle(StrEnum):
    STATIC = "static"
    DYNAMIC = "dynamic"
    LEVEL_METER_AND_VOLUME_SLIDER = "level-meter-and-volume-slider"
    LEVEL_METER = "level-meter"
    VOLUME_SLIDER = "volume-slider"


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


def _optional_string(value: JsonObject, key: str) -> str | None:
    if key not in value:
        return None
    field = value[key]
    if not isinstance(field, str):
        raise JsonCodecDecodeError("expected string", path=(key,))
    return field


def _number(
    value: JsonObject,
    key: str,
    default: float,
    minimum: float,
    maximum: float,
) -> float:
    if key not in value:
        return default
    field = value[key]
    if isinstance(field, bool) or not isinstance(field, (int, float)):
        raise JsonCodecDecodeError("expected number", path=(key,))
    number = float(field)
    if not isfinite(number):
        raise JsonCodecDecodeError("expected finite number", path=(key,))
    if number < minimum or number > maximum:
        raise JsonCodecDecodeError(
            f"expected number from {minimum:g} to {maximum:g}",
            path=(key,),
        )
    return number


def _control_type(value: JsonObject) -> ChannelControlType:
    raw_type = _optional_string(value, "type")
    if raw_type is None:
        return ChannelControlType.MUTE
    try:
        return ChannelControlType(raw_type)
    except ValueError as exc:
        raise JsonCodecDecodeError(
            "expected 'mute', 'set', or 'adjust'",
            path=("type",),
        ) from exc


def _style(value: JsonObject) -> ChannelControlStyle:
    raw_style = _optional_string(value, "style")
    if raw_style is None:
        return ChannelControlStyle.STATIC
    try:
        return ChannelControlStyle(raw_style)
    except ValueError as exc:
        raise JsonCodecDecodeError(
            "expected a supported button or encoder style",
            path=("style",),
        ) from exc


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
        for key in ("channelId", "mixId", "type", "set", "fading", "adjust", "style"):
            extra.pop(key, None)
        return ChannelControlSettings(
            channel_id=_optional_string(value, "channelId"),
            mix_id=_optional_string(value, "mixId"),
            control_type=_control_type(value),
            set_level=_number(value, "set", 1.0, 0.0, 1.0),
            fade_seconds=_number(value, "fading", 0.0, 0.0, 5.0),
            adjustment=_number(value, "adjust", 0.01, -0.1, 0.1),
            style=_style(value),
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
        result["type"] = value.control_type.value
        result["set"] = value.set_level
        result["fading"] = value.fade_seconds
        result["adjust"] = value.adjustment
        result["style"] = value.style.value
        return result


@dataclass(frozen=True, slots=True)
class GetChannelsRequestCodec:
    def decode(self, value: JsonObject) -> GetChannelsRequest:
        event = _required_string(value, "event")
        if event != "getChannels":
            raise JsonCodecDecodeError("expected 'getChannels'", path=("event",))
        raw_controller = _optional_string(value, "controller")
        if raw_controller is None:
            return GetChannelsRequest()
        try:
            return GetChannelsRequest(Controller(raw_controller))
        except ValueError as exc:
            supported = ", ".join(repr(item.value) for item in Controller)
            raise JsonCodecDecodeError(
                f"unsupported controller {raw_controller!r}; expected one of {supported}",
                path=("controller",),
            ) from exc

    def encode(self, value: GetChannelsRequest) -> JsonObject:
        result: JsonObject = {"event": "getChannels"}
        if value.controller is not None:
            result["controller"] = value.controller.value
        return result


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
