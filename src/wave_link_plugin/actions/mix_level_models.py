"""Typed settings and Property Inspector messages for mix-level control."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field

from ..mirabox_sdk import Controller, JsonCodecDecodeError, JsonObject
from .channel_control_models import (
    CHANNEL_CONTROL_SETTINGS_CODEC,
    ChannelControlSettings,
    ChannelControlStyle,
    ChannelControlType,
)

MixLevelStyle = ChannelControlStyle
MixLevelType = ChannelControlType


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
class MixLevelSettingsCodec:
    def decode(self, value: JsonObject) -> MixLevelSettings:
        common = CHANNEL_CONTROL_SETTINGS_CODEC.decode(value)
        return MixLevelSettings(
            mix_id=common.mix_id,
            control_type=common.control_type,
            set_level=common.set_level,
            fade_seconds=common.fade_seconds,
            adjustment=common.adjustment,
            style=common.style,
            extra=deepcopy(common.extra),
        )

    def encode(self, value: MixLevelSettings) -> JsonObject:
        return CHANNEL_CONTROL_SETTINGS_CODEC.encode(
            ChannelControlSettings(
                mix_id=value.mix_id,
                control_type=value.control_type,
                set_level=value.set_level,
                fade_seconds=value.fade_seconds,
                adjustment=value.adjustment,
                style=value.style,
                extra=deepcopy(value.extra),
            )
        )


@dataclass(frozen=True, slots=True)
class GetMixesRequestCodec:
    def decode(self, value: JsonObject) -> GetMixesRequest:
        event = _required_string(value, "event")
        if event != "getMixes":
            raise JsonCodecDecodeError("expected 'getMixes'", path=("event",))
        raw_controller = _optional_string(value, "controller")
        if raw_controller is None:
            return GetMixesRequest()
        try:
            return GetMixesRequest(Controller(raw_controller))
        except ValueError as exc:
            supported = ", ".join(repr(item.value) for item in Controller)
            raise JsonCodecDecodeError(
                f"unsupported controller {raw_controller!r}; expected one of {supported}",
                path=("controller",),
            ) from exc

    def encode(self, value: GetMixesRequest) -> JsonObject:
        result: JsonObject = {"event": "getMixes"}
        if value.controller is not None:
            result["controller"] = value.controller.value
        return result


@dataclass(frozen=True, slots=True)
class MixesMessageCodec:
    def decode(self, value: JsonObject) -> MixesMessage:
        event = _required_string(value, "event")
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
                    id=_required_string(raw_mix, "id", mix_path),
                    name=_required_string(raw_mix, "name", mix_path),
                )
            )
        return MixesMessage(
            mixes=tuple(mixes),
            selected_mix_id=_required_string(value, "selectedMixId"),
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
