"""Stream Dock settings and Property Inspector codecs for Output Level."""

from __future__ import annotations

from dataclasses import dataclass, field

from mirabox_sdk import Controller, JsonObject

from ..domain.models import LevelControlType
from ..presentation.feedback import LevelControlStyle
from ..presentation.inspector import OutputOption, OutputsMessage
from .level_control_models import (
    decode_controller_request,
    decode_level_control_settings,
    encode_controller_request,
    encode_level_control_settings,
    option_objects,
    optional_string,
    require_event,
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
class OutputLevelSettingsCodec:
    def decode(self, value: JsonObject) -> OutputLevelSettings:
        common = decode_level_control_settings(
            value,
            target_keys=("channelId", "mixId", "outputDeviceId", "outputId"),
        )
        return OutputLevelSettings(
            device_id=optional_string(value, "outputDeviceId"),
            output_id=optional_string(value, "outputId"),
            **common,
        )

    def encode(self, value: OutputLevelSettings) -> JsonObject:
        return encode_level_control_settings(
            value, outputDeviceId=value.device_id, outputId=value.output_id
        )


@dataclass(frozen=True, slots=True)
class GetOutputsRequest:
    controller: Controller | None = None


@dataclass(frozen=True, slots=True)
class GetOutputsRequestCodec:
    def decode(self, value: JsonObject) -> GetOutputsRequest:
        return GetOutputsRequest(decode_controller_request(value, "getOutputs"))

    def encode(self, value: GetOutputsRequest) -> JsonObject:
        return encode_controller_request("getOutputs", value.controller)


@dataclass(frozen=True, slots=True)
class OutputsMessageCodec:
    def decode(self, value: JsonObject) -> OutputsMessage:
        require_event(value, "outputs")
        return OutputsMessage(
            outputs=tuple(
                OutputOption(
                    device_id=required_string(output, "deviceId", path),
                    output_id=required_string(output, "outputId", path),
                    name=required_string(output, "name", path),
                )
                for output, path in option_objects(value, "outputs")
            ),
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
