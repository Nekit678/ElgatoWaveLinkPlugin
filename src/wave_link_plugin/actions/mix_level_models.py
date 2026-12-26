"""Stream Dock settings and Property Inspector codecs for Mix Level."""

from __future__ import annotations

from dataclasses import dataclass, field

from mirabox_sdk import Controller, JsonObject

from ..domain.models import LevelControlType
from ..presentation.feedback import LevelControlStyle
from ..presentation.inspector import MixesMessage
from ..presentation.inspector import MixOption as MixOption
from .level_control_models import (
    decode_controller_request,
    decode_level_control_settings,
    decode_mix_options,
    encode_controller_request,
    encode_level_control_settings,
    encode_mix_options,
    optional_string,
    require_event,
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
class MixLevelSettingsCodec:
    def decode(self, value: JsonObject) -> MixLevelSettings:
        common = decode_level_control_settings(value, target_keys=("channelId", "mixId"))
        return MixLevelSettings(mix_id=optional_string(value, "mixId"), **common)

    def encode(self, value: MixLevelSettings) -> JsonObject:
        return encode_level_control_settings(value, mixId=value.mix_id)


@dataclass(frozen=True, slots=True)
class GetMixesRequest:
    controller: Controller | None = None


@dataclass(frozen=True, slots=True)
class GetMixesRequestCodec:
    def decode(self, value: JsonObject) -> GetMixesRequest:
        return GetMixesRequest(decode_controller_request(value, "getMixes"))

    def encode(self, value: GetMixesRequest) -> JsonObject:
        return encode_controller_request("getMixes", value.controller)


@dataclass(frozen=True, slots=True)
class MixesMessageCodec:
    def decode(self, value: JsonObject) -> MixesMessage:
        require_event(value, "mixes")
        return MixesMessage(
            mixes=decode_mix_options(value),
            selected_mix_id=required_string(value, "selectedMixId"),
        )

    def encode(self, value: MixesMessage) -> JsonObject:
        return {
            "event": "mixes",
            "mixes": encode_mix_options(value.mixes),
            "selectedMixId": value.selected_mix_id,
        }


MIX_LEVEL_SETTINGS_CODEC = MixLevelSettingsCodec()
GET_MIXES_REQUEST_CODEC = GetMixesRequestCodec()
MIXES_MESSAGE_CODEC = MixesMessageCodec()
