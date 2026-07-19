"""Typed settings and Property Inspector messages for output-level control."""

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

OutputLevelStyle = ChannelControlStyle
OutputLevelType = ChannelControlType


@dataclass(frozen=True, slots=True)
class OutputLevelSettings:
    device_id: str | None = None
    output_id: str | None = None
    control_type: OutputLevelType = OutputLevelType.MUTE
    set_level: float = 1.0
    fade_seconds: float = 0.0
    adjustment: float = 0.01
    style: OutputLevelStyle = OutputLevelStyle.STATIC
    extra: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class GetOutputsRequest:
    controller: Controller | None = None


@dataclass(frozen=True, slots=True)
class OutputOption:
    device_id: str
    output_id: str
    name: str


@dataclass(frozen=True, slots=True)
class OutputsMessage:
    outputs: tuple[OutputOption, ...]
    selected_device_id: str
    selected_output_id: str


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
class OutputLevelSettingsCodec:
    def decode(self, value: JsonObject) -> OutputLevelSettings:
        common = CHANNEL_CONTROL_SETTINGS_CODEC.decode(value)
        extra = deepcopy(common.extra)
        extra.pop("outputDeviceId", None)
        extra.pop("outputId", None)
        return OutputLevelSettings(
            device_id=_optional_string(value, "outputDeviceId"),
            output_id=_optional_string(value, "outputId"),
            control_type=common.control_type,
            set_level=common.set_level,
            fade_seconds=common.fade_seconds,
            adjustment=common.adjustment,
            style=common.style,
            extra=extra,
        )

    def encode(self, value: OutputLevelSettings) -> JsonObject:
        result = CHANNEL_CONTROL_SETTINGS_CODEC.encode(
            ChannelControlSettings(
                control_type=value.control_type,
                set_level=value.set_level,
                fade_seconds=value.fade_seconds,
                adjustment=value.adjustment,
                style=value.style,
                extra=deepcopy(value.extra),
            )
        )
        if value.device_id is None:
            result.pop("outputDeviceId", None)
        else:
            result["outputDeviceId"] = value.device_id
        if value.output_id is None:
            result.pop("outputId", None)
        else:
            result["outputId"] = value.output_id
        return result


@dataclass(frozen=True, slots=True)
class GetOutputsRequestCodec:
    def decode(self, value: JsonObject) -> GetOutputsRequest:
        event = _required_string(value, "event")
        if event != "getOutputs":
            raise JsonCodecDecodeError("expected 'getOutputs'", path=("event",))
        raw_controller = _optional_string(value, "controller")
        if raw_controller is None:
            return GetOutputsRequest()
        try:
            return GetOutputsRequest(Controller(raw_controller))
        except ValueError as exc:
            supported = ", ".join(repr(item.value) for item in Controller)
            raise JsonCodecDecodeError(
                f"unsupported controller {raw_controller!r}; expected one of {supported}",
                path=("controller",),
            ) from exc

    def encode(self, value: GetOutputsRequest) -> JsonObject:
        result: JsonObject = {"event": "getOutputs"}
        if value.controller is not None:
            result["controller"] = value.controller.value
        return result


@dataclass(frozen=True, slots=True)
class OutputsMessageCodec:
    def decode(self, value: JsonObject) -> OutputsMessage:
        event = _required_string(value, "event")
        if event != "outputs":
            raise JsonCodecDecodeError("expected 'outputs'", path=("event",))
        raw_outputs = value.get("outputs")
        if not isinstance(raw_outputs, list):
            raise JsonCodecDecodeError("expected array", path=("outputs",))
        outputs: list[OutputOption] = []
        for output_index, raw_output in enumerate(raw_outputs):
            output_path = ("outputs", output_index)
            if not isinstance(raw_output, dict):
                raise JsonCodecDecodeError("expected object", path=output_path)
            outputs.append(
                OutputOption(
                    device_id=_required_string(raw_output, "deviceId", output_path),
                    output_id=_required_string(raw_output, "outputId", output_path),
                    name=_required_string(raw_output, "name", output_path),
                )
            )
        return OutputsMessage(
            outputs=tuple(outputs),
            selected_device_id=_required_string(value, "selectedDeviceId"),
            selected_output_id=_required_string(value, "selectedOutputId"),
        )

    def encode(self, value: OutputsMessage) -> JsonObject:
        return {
            "event": "outputs",
            "outputs": [
                {
                    "deviceId": output.device_id,
                    "outputId": output.output_id,
                    "name": output.name,
                }
                for output in value.outputs
            ],
            "selectedDeviceId": value.selected_device_id,
            "selectedOutputId": value.selected_output_id,
        }


OUTPUT_LEVEL_SETTINGS_CODEC = OutputLevelSettingsCodec()
GET_OUTPUTS_REQUEST_CODEC = GetOutputsRequestCodec()
OUTPUTS_MESSAGE_CODEC = OutputsMessageCodec()
