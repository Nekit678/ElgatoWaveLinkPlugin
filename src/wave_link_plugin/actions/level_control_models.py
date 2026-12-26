"""Common settings and Property Inspector fields at the Stream Dock boundary."""

from __future__ import annotations

from collections.abc import Iterator
from copy import deepcopy
from math import isfinite
from typing import Protocol, TypeAlias, TypedDict

from mirabox_sdk import Controller, JsonCodecDecodeError, JsonObject, JsonValue

from ..domain.models import LevelControlType
from ..presentation.feedback import LevelControlStyle
from ..presentation.inspector import MixOption

_Path: TypeAlias = tuple[str | int, ...]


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


class DecodedLevelControlSettings(TypedDict):
    control_type: LevelControlType
    set_level: float
    fade_seconds: float
    adjustment: float
    style: LevelControlStyle
    extra: JsonObject


def optional_string(value: JsonObject, key: str) -> str | None:
    return required_string(value, key) if key in value else None


def required_string(value: JsonObject, key: str, path: _Path = ()) -> str:
    if key not in value:
        raise JsonCodecDecodeError("required field is missing", path=(*path, key))
    field = value[key]
    if not isinstance(field, str):
        raise JsonCodecDecodeError("expected string", path=(*path, key))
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
    if isinstance(field, float) and not isfinite(field):
        raise JsonCodecDecodeError("expected finite number", path=(key,))
    if not minimum <= field <= maximum:
        raise JsonCodecDecodeError(f"expected number from {minimum:g} to {maximum:g}", path=(key,))
    return float(field)


def _control_type(value: JsonObject) -> LevelControlType:
    raw_type = optional_string(value, "type")
    if raw_type is None:
        return LevelControlType.MUTE
    try:
        return LevelControlType(raw_type)
    except ValueError as exc:
        raise JsonCodecDecodeError("expected 'mute', 'set', or 'adjust'", path=("type",)) from exc


def _style(value: JsonObject) -> LevelControlStyle:
    raw_style = optional_string(value, "style")
    if raw_style is None:
        return LevelControlStyle.STATIC
    try:
        return LevelControlStyle(raw_style)
    except ValueError as exc:
        raise JsonCodecDecodeError(
            "expected a supported button or encoder style", path=("style",)
        ) from exc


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


def encode_level_control_settings(value: LevelControlSettings, **ids: str | None) -> JsonObject:
    result = deepcopy(value.extra)
    result["type"] = value.control_type.value
    result["set"] = value.set_level
    result["fading"] = value.fade_seconds
    result["adjust"] = value.adjustment
    result["style"] = value.style.value
    for key, target_id in ids.items():
        if target_id is None:
            result.pop(key, None)
        else:
            result[key] = target_id
    return result


def require_event(value: JsonObject, event_name: str) -> None:
    if required_string(value, "event") != event_name:
        raise JsonCodecDecodeError(f"expected {event_name!r}", path=("event",))


def decode_controller_request(value: JsonObject, event_name: str) -> Controller | None:
    require_event(value, event_name)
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


def option_objects(
    value: JsonObject, key: str, path: _Path = ()
) -> Iterator[tuple[JsonObject, _Path]]:
    items = value.get(key)
    if not isinstance(items, list):
        raise JsonCodecDecodeError("expected array", path=(*path, key))
    for index, item in enumerate(items):
        item_path = (*path, key, index)
        if not isinstance(item, dict):
            raise JsonCodecDecodeError("expected object", path=item_path)
        yield item, item_path


def decode_mix_options(value: JsonObject, path: _Path = ()) -> tuple[MixOption, ...]:
    return tuple(
        MixOption(
            id=required_string(mix, "id", mix_path),
            name=required_string(mix, "name", mix_path),
        )
        for mix, mix_path in option_objects(value, "mixes", path)
    )


def encode_mix_options(mixes: tuple[MixOption, ...]) -> list[JsonValue]:
    return [{"id": mix.id, "name": mix.name} for mix in mixes]
