"""Typed settings and Property Inspector messages for mix-level control."""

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

MixLevelStyle = LevelControlStyle
MixLevelType = LevelControlType


@dataclass(frozen=True, slots=True)
class MixLevelSettings:
    mix_id: str | None = None
    control_type: MixLevelType = MixLevelType.MUTE
    set_level: float = 1.0
    fade_seconds: float = 0.0
    adjustment: float = 0.01
    style: MixLevelStyle = MixLevelStyle.STATIC
    extra: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class GetMixesRequest:
    controller: Controller | None = None


@dataclass(frozen=True, slots=True)
class MixOption:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class MixesMessage:
    mixes: tuple[MixOption, ...]
    selected_mix_id: str


@dataclass(frozen=True, slots=True)
class MixLevelSettingsCodec:
    def decode(self, value: JsonObject) -> MixLevelSettings:
        common = decode_level_control_settings(
            value,
            target_keys=("channelId", "mixId"),
        )
        return MixLevelSettings(
            mix_id=optional_string(value, "mixId"),
            control_type=common.control_type,
            set_level=common.set_level,
            fade_seconds=common.fade_seconds,
            adjustment=common.adjustment,
            style=common.style,
            extra=common.extra,
        )

    def encode(self, value: MixLevelSettings) -> JsonObject:
        result = encode_level_control_settings(value)
        if value.mix_id is None:
            result.pop("mixId", None)
        else:
            result["mixId"] = value.mix_id
        return result


@dataclass(frozen=True, slots=True)
class GetMixesRequestCodec:
    def decode(self, value: JsonObject) -> GetMixesRequest:
        return GetMixesRequest(decode_controller_request(value, "getMixes"))

    def encode(self, value: GetMixesRequest) -> JsonObject:
        return encode_controller_request("getMixes", value.controller)


@dataclass(frozen=True, slots=True)
class MixesMessageCodec:
    def decode(self, value: JsonObject) -> MixesMessage:
        event = required_string(value, "event")
        if event != "mixes":
            raise JsonCodecDecodeError("expected 'mixes'", path=("event",))
        raw_mixes = value.get("mixes")
        if not isinstance(raw_mixes, list):
            raise JsonCodecDecodeError("expected array", path=("mixes",))
        mixes: list[MixOption] = []
        for mix_index, raw_mix in enumerate(raw_mixes):
            mix_path = ("mixes", mix_index)
            if not isinstance(raw_mix, dict):
                raise JsonCodecDecodeError("expected object", path=mix_path)
            mixes.append(
                MixOption(
                    id=required_string(raw_mix, "id", mix_path),
                    name=required_string(raw_mix, "name", mix_path),
                )
            )
        return MixesMessage(
            mixes=tuple(mixes),
            selected_mix_id=required_string(value, "selectedMixId"),
        )

    def encode(self, value: MixesMessage) -> JsonObject:
        return {
            "event": "mixes",
            "mixes": [{"id": mix.id, "name": mix.name} for mix in value.mixes],
            "selectedMixId": value.selected_mix_id,
        }


MIX_LEVEL_SETTINGS_CODEC = MixLevelSettingsCodec()
GET_MIXES_REQUEST_CODEC = GetMixesRequestCodec()
MIXES_MESSAGE_CODEC = MixesMessageCodec()
