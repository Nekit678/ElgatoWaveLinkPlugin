"""Shared settings primitives for Wave Link level-control actions."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from enum import StrEnum
from math import isfinite
from typing import Protocol

from mirabox_sdk import Controller, JsonCodecDecodeError, JsonObject


class LevelControlType(StrEnum):
    MUTE = "mute"
    SET = "set"
    ADJUST = "adjust"


class LevelControlStyle(StrEnum):
    STATIC = "static"
    DYNAMIC = "dynamic"
    LEVEL_METER_AND_VOLUME_SLIDER = "level-meter-and-volume-slider"
    LEVEL_METER = "level-meter"
    VOLUME_SLIDER = "volume-slider"


class LevelControlSettings(Protocol):
    """Common settings consumed by every level-control action."""

    @property
    def control_type(self) -> LevelControlType: ...

    @property
    def set_level(self) -> float: ...

    @property
    def fade_seconds(self) -> float: ...

    @property
    def adjustment(self) -> float: ...

    @property
    def style(self) -> LevelControlStyle: ...

    @property
    def extra(self) -> JsonObject: ...


@dataclass(frozen=True, slots=True)
class DecodedLevelControlSettings:
    control_type: LevelControlType
    set_level: float
    fade_seconds: float
    adjustment: float
    style: LevelControlStyle
    extra: JsonObject


def optional_string(value: JsonObject, key: str) -> str | None:
    if key not in value:
        return None
    field = value[key]
    if not isinstance(field, str):
        raise JsonCodecDecodeError("expected string", path=(key,))
    return field


def required_string(
    value: JsonObject,
    key: str,
    path: tuple[str | int, ...] = (),
) -> str:
    if key not in value:
        raise JsonCodecDecodeError("required field is missing", path=(*path, key))
    field = value[key]
    if not isinstance(field, str):
        raise JsonCodecDecodeError("expected string", path=(*path, key))
    return field


def decode_level_control_settings(
    value: JsonObject,
    *,
    target_keys: tuple[str, ...],
) -> DecodedLevelControlSettings:
    extra = deepcopy(value)
    for key in (*target_keys, "type", "set", "fading", "adjust", "style"):
        extra.pop(key, None)
    return DecodedLevelControlSettings(
        control_type=_control_type(value),
        set_level=_number(value, "set", 1.0, 0.0, 1.0),
        fade_seconds=_number(value, "fading", 0.0, 0.0, 5.0),
        adjustment=_number(value, "adjust", 0.01, -0.1, 0.1),
        style=_style(value),
        extra=extra,
    )


def encode_level_control_settings(value: LevelControlSettings) -> JsonObject:
    result = deepcopy(value.extra)
    result["type"] = value.control_type.value
    result["set"] = value.set_level
    result["fading"] = value.fade_seconds
    result["adjust"] = value.adjustment
    result["style"] = value.style.value
    return result


def decode_controller_request(value: JsonObject, event_name: str) -> Controller | None:
    event = required_string(value, "event")
    if event != event_name:
        raise JsonCodecDecodeError(f"expected {event_name!r}", path=("event",))
    raw_controller = optional_string(value, "controller")
    if raw_controller is None:
        return None
    try:
        return Controller(raw_controller)
    except ValueError as exc:
        supported = ", ".join(repr(item.value) for item in Controller)
        raise JsonCodecDecodeError(
            f"unsupported controller {raw_controller!r}; expected one of {supported}",
            path=("controller",),
        ) from exc


def encode_controller_request(event_name: str, controller: Controller | None) -> JsonObject:
    result: JsonObject = {"event": event_name}
    if controller is not None:
        result["controller"] = controller.value
    return result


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


def _control_type(value: JsonObject) -> LevelControlType:
    raw_type = optional_string(value, "type")
    if raw_type is None:
        return LevelControlType.MUTE
    try:
        return LevelControlType(raw_type)
    except ValueError as exc:
        raise JsonCodecDecodeError(
            "expected 'mute', 'set', or 'adjust'",
            path=("type",),
        ) from exc


def _style(value: JsonObject) -> LevelControlStyle:
    raw_style = optional_string(value, "style")
    if raw_style is None:
        return LevelControlStyle.STATIC
    try:
        return LevelControlStyle(raw_style)
    except ValueError as exc:
        raise JsonCodecDecodeError(
            "expected a supported button or encoder style",
            path=("style",),
        ) from exc
