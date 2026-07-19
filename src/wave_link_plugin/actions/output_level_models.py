"""Typed settings and Property Inspector messages for output-level control."""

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

OutputLevelStyle = LevelControlStyle
OutputLevelType = LevelControlType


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


@dataclass(frozen=True, slots=True)
class OutputLevelSettingsCodec:
    def decode(self, value: JsonObject) -> OutputLevelSettings:
        common = decode_level_control_settings(
            value,
            target_keys=("channelId", "mixId", "outputDeviceId", "outputId"),
        )
        return OutputLevelSettings(
            device_id=optional_string(value, "outputDeviceId"),
            output_id=optional_string(value, "outputId"),
            control_type=common.control_type,
            set_level=common.set_level,
            fade_seconds=common.fade_seconds,
            adjustment=common.adjustment,
            style=common.style,
            extra=common.extra,
        )

    def encode(self, value: OutputLevelSettings) -> JsonObject:
        result = encode_level_control_settings(value)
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
        return GetOutputsRequest(decode_controller_request(value, "getOutputs"))

    def encode(self, value: GetOutputsRequest) -> JsonObject:
        return encode_controller_request("getOutputs", value.controller)


@dataclass(frozen=True, slots=True)
class OutputsMessageCodec:
    def decode(self, value: JsonObject) -> OutputsMessage:
        event = required_string(value, "event")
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
                    device_id=required_string(raw_output, "deviceId", output_path),
                    output_id=required_string(raw_output, "outputId", output_path),
                    name=required_string(raw_output, "name", output_path),
                )
            )
        return OutputsMessage(
            outputs=tuple(outputs),
            selected_device_id=required_string(value, "selectedDeviceId"),
            selected_output_id=required_string(value, "selectedOutputId"),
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
