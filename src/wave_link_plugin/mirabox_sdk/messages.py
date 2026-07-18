"""Typed MiraBox Stream Dock events, commands, and wire conversion."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, TypeAlias, TypeGuard

JsonValue: TypeAlias = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject: TypeAlias = dict[str, JsonValue]


class Controller(StrEnum):
    KEYPAD = "Keypad"
    ENCODER = "Encoder"
    KNOB = "Knob"
    INFORMATION = "Information"
    SECONDARY_SCREEN = "SecondaryScreen"


class TitleAlignment(StrEnum):
    BOTTOM = "bottom"
    MIDDLE = "middle"
    TOP = "top"


class StreamDockEventType(StrEnum):
    WILL_APPEAR = "willAppear"
    WILL_DISAPPEAR = "willDisappear"
    DID_RECEIVE_SETTINGS = "didReceiveSettings"
    TITLE_PARAMETERS_DID_CHANGE = "titleParametersDidChange"
    KEY_DOWN = "keyDown"
    KEY_UP = "keyUp"
    TOUCH_TAP = "touchTap"
    DIAL_DOWN = "dialDown"
    DIAL_UP = "dialUp"
    DIAL_ROTATE = "dialRotate"
    PROPERTY_INSPECTOR_DID_APPEAR = "propertyInspectorDidAppear"
    PROPERTY_INSPECTOR_DID_DISAPPEAR = "propertyInspectorDidDisappear"
    SEND_TO_PLUGIN = "sendToPlugin"
    DID_RECEIVE_GLOBAL_SETTINGS = "didReceiveGlobalSettings"
    DEVICE_DID_CONNECT = "deviceDidConnect"
    DEVICE_DID_DISCONNECT = "deviceDidDisconnect"
    APPLICATION_DID_LAUNCH = "applicationDidLaunch"
    APPLICATION_DID_TERMINATE = "applicationDidTerminate"
    SYSTEM_DID_WAKE_UP = "systemDidWakeUp"


@dataclass(frozen=True, slots=True)
class Coordinates:
    column: int
    row: int


@dataclass(frozen=True, slots=True)
class DeviceSize:
    columns: int
    rows: int


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    name: str
    type: int
    size: DeviceSize


class StreamDockEvent:
    event: ClassVar[StreamDockEventType]


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionEvent(StreamDockEvent):
    action: str
    context: str
    device: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionPayloadEvent(ActionEvent):
    settings: JsonObject = field(default_factory=dict)
    controller: Controller | None = None
    coordinates: Coordinates | None = None
    is_in_multi_action: bool | None = None
    state: int | None = None
    user_desired_state: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class WillAppearEvent(ActionPayloadEvent):
    event = StreamDockEventType.WILL_APPEAR


@dataclass(frozen=True, slots=True, kw_only=True)
class WillDisappearEvent(ActionPayloadEvent):
    event = StreamDockEventType.WILL_DISAPPEAR


@dataclass(frozen=True, slots=True, kw_only=True)
class DidReceiveSettingsEvent(ActionPayloadEvent):
    event = StreamDockEventType.DID_RECEIVE_SETTINGS


@dataclass(frozen=True, slots=True, kw_only=True)
class KeyDownEvent(ActionPayloadEvent):
    event = StreamDockEventType.KEY_DOWN


@dataclass(frozen=True, slots=True, kw_only=True)
class KeyUpEvent(ActionPayloadEvent):
    event = StreamDockEventType.KEY_UP


@dataclass(frozen=True, slots=True, kw_only=True)
class TouchTapEvent(ActionPayloadEvent):
    event = StreamDockEventType.TOUCH_TAP


@dataclass(frozen=True, slots=True, kw_only=True)
class DialDownEvent(ActionPayloadEvent):
    event = StreamDockEventType.DIAL_DOWN


@dataclass(frozen=True, slots=True, kw_only=True)
class DialUpEvent(ActionPayloadEvent):
    event = StreamDockEventType.DIAL_UP


@dataclass(frozen=True, slots=True, kw_only=True)
class DialRotateEvent(ActionPayloadEvent):
    event = StreamDockEventType.DIAL_ROTATE
    ticks: int = 0
    pressed: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class PropertyInspectorDidAppearEvent(ActionEvent):
    event = StreamDockEventType.PROPERTY_INSPECTOR_DID_APPEAR


@dataclass(frozen=True, slots=True, kw_only=True)
class PropertyInspectorDidDisappearEvent(ActionEvent):
    event = StreamDockEventType.PROPERTY_INSPECTOR_DID_DISAPPEAR


@dataclass(frozen=True, slots=True)
class PropertyInspectorMessage:
    name: str | None
    value: JsonObject


@dataclass(frozen=True, slots=True, kw_only=True)
class SendToPluginEvent(ActionEvent):
    event = StreamDockEventType.SEND_TO_PLUGIN
    message: PropertyInspectorMessage


@dataclass(frozen=True, slots=True, kw_only=True)
class DidReceiveGlobalSettingsEvent(StreamDockEvent):
    event = StreamDockEventType.DID_RECEIVE_GLOBAL_SETTINGS
    settings: JsonObject = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TitleParameters:
    font_family: str
    font_size: int
    font_style: str
    font_underline: bool
    show_title: bool
    alignment: TitleAlignment
    color: str


@dataclass(frozen=True, slots=True, kw_only=True)
class TitleParametersDidChangeEvent(ActionPayloadEvent):
    event = StreamDockEventType.TITLE_PARAMETERS_DID_CHANGE
    title: str
    title_parameters: TitleParameters


@dataclass(frozen=True, slots=True, kw_only=True)
class DeviceDidConnectEvent(StreamDockEvent):
    event = StreamDockEventType.DEVICE_DID_CONNECT
    device: str
    info: DeviceInfo | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DeviceDidDisconnectEvent(StreamDockEvent):
    event = StreamDockEventType.DEVICE_DID_DISCONNECT
    device: str
    info: DeviceInfo | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ApplicationDidLaunchEvent(StreamDockEvent):
    event = StreamDockEventType.APPLICATION_DID_LAUNCH
    application: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ApplicationDidTerminateEvent(StreamDockEvent):
    event = StreamDockEventType.APPLICATION_DID_TERMINATE
    application: str


@dataclass(frozen=True, slots=True)
class SystemDidWakeUpEvent(StreamDockEvent):
    event = StreamDockEventType.SYSTEM_DID_WAKE_UP


_ACTION_PAYLOAD_EVENTS: dict[StreamDockEventType, type[ActionPayloadEvent]] = {
    event_type.event: event_type
    for event_type in (
        WillAppearEvent,
        WillDisappearEvent,
        DidReceiveSettingsEvent,
        KeyDownEvent,
        KeyUpEvent,
        TouchTapEvent,
        DialDownEvent,
        DialUpEvent,
    )
}

_ACTION_EVENTS: dict[StreamDockEventType, type[ActionEvent]] = {
    event_type.event: event_type
    for event_type in (
        PropertyInspectorDidAppearEvent,
        PropertyInspectorDidDisappearEvent,
    )
}


def _is_json_value(value: object) -> TypeGuard[JsonValue]:
    if value is None or isinstance(value, (bool, int, float, str)):
        return True
    if isinstance(value, list):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _is_json_value(item) for key, item in value.items())
    return False


def _json_object(value: JsonValue | None) -> JsonObject:
    return value if isinstance(value, dict) else {}


def _optional_string(data: JsonObject, key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) else None


def _optional_int(data: JsonObject, key: str) -> int | None:
    value = data.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _optional_bool(data: JsonObject, key: str) -> bool | None:
    value = data.get(key)
    return value if isinstance(value, bool) else None


def _controller(payload: JsonObject) -> Controller | None:
    value = _optional_string(payload, "controller")
    if value is None:
        return None
    try:
        return Controller(value)
    except ValueError:
        return None


def _coordinates(payload: JsonObject) -> Coordinates | None:
    value = _json_object(payload.get("coordinates"))
    column = _optional_int(value, "column")
    row = _optional_int(value, "row")
    if column is None or row is None:
        return None
    return Coordinates(column, row)


def _device_info(data: JsonObject) -> DeviceInfo | None:
    value = _json_object(data.get("deviceInfo"))
    name = _optional_string(value, "name")
    device_type = _optional_int(value, "type")
    size_value = _json_object(value.get("size"))
    columns = _optional_int(size_value, "columns")
    rows = _optional_int(size_value, "rows")
    if name is None or device_type is None or columns is None or rows is None:
        return None
    return DeviceInfo(name, device_type, DeviceSize(columns, rows))


def _title_parameters(payload: JsonObject) -> TitleParameters | None:
    value = _json_object(payload.get("titleParameters"))
    font_family = _optional_string(value, "fontFamily")
    font_size = _optional_int(value, "fontSize")
    font_style = _optional_string(value, "fontStyle")
    font_underline = _optional_bool(value, "fontUnderline")
    show_title = _optional_bool(value, "showTitle")
    raw_alignment = _optional_string(value, "titleAlignment")
    color = _optional_string(value, "titleColor")
    if (
        font_family is None
        or font_size is None
        or font_style is None
        or font_underline is None
        or show_title is None
        or raw_alignment is None
        or color is None
    ):
        return None
    try:
        alignment = TitleAlignment(raw_alignment)
    except ValueError:
        return None
    return TitleParameters(
        font_family=font_family,
        font_size=font_size,
        font_style=font_style,
        font_underline=font_underline,
        show_title=show_title,
        alignment=alignment,
        color=color,
    )


def _action_fields(data: JsonObject) -> tuple[str, str, str | None] | None:
    action = _optional_string(data, "action")
    context = _optional_string(data, "context")
    if action is None or context is None:
        return None
    return action, context, _optional_string(data, "device")


def _action_payload_event(
    event_type: type[ActionPayloadEvent],
    data: JsonObject,
) -> ActionPayloadEvent | None:
    fields = _action_fields(data)
    if fields is None:
        return None
    action, context, device = fields
    payload = _json_object(data.get("payload"))
    return event_type(
        action=action,
        context=context,
        device=device,
        settings=_json_object(payload.get("settings")),
        controller=_controller(payload),
        coordinates=_coordinates(payload),
        is_in_multi_action=_optional_bool(payload, "isInMultiAction"),
        state=_optional_int(payload, "state"),
        user_desired_state=_optional_int(payload, "userDesiredState"),
    )


def parse_stream_dock_event(value: object) -> StreamDockEvent | None:
    """Validate one decoded WebSocket message and create its domain event."""

    if not _is_json_value(value) or not isinstance(value, dict):
        return None
    data = value
    raw_event = _optional_string(data, "event")
    if raw_event is None:
        return None
    try:
        event_name = StreamDockEventType(raw_event)
    except ValueError:
        return None

    payload_event_type = _ACTION_PAYLOAD_EVENTS.get(event_name)
    if payload_event_type is not None:
        return _action_payload_event(payload_event_type, data)

    action_event_type = _ACTION_EVENTS.get(event_name)
    if action_event_type is not None:
        fields = _action_fields(data)
        if fields is None:
            return None
        action, context, device = fields
        return action_event_type(action=action, context=context, device=device)

    if event_name == DialRotateEvent.event:
        base_event = _action_payload_event(ActionPayloadEvent, data)
        if base_event is None:
            return None
        payload = _json_object(data.get("payload"))
        return DialRotateEvent(
            action=base_event.action,
            context=base_event.context,
            device=base_event.device,
            settings=base_event.settings,
            controller=base_event.controller,
            coordinates=base_event.coordinates,
            is_in_multi_action=base_event.is_in_multi_action,
            state=base_event.state,
            user_desired_state=base_event.user_desired_state,
            ticks=_optional_int(payload, "ticks") or 0,
            pressed=_optional_bool(payload, "pressed") or False,
        )

    if event_name == TitleParametersDidChangeEvent.event:
        base_event = _action_payload_event(ActionPayloadEvent, data)
        if base_event is None:
            return None
        payload = _json_object(data.get("payload"))
        title = _optional_string(payload, "title")
        title_parameters = _title_parameters(payload)
        if title is None or title_parameters is None:
            return None
        return TitleParametersDidChangeEvent(
            action=base_event.action,
            context=base_event.context,
            device=base_event.device,
            settings=base_event.settings,
            controller=base_event.controller,
            coordinates=base_event.coordinates,
            is_in_multi_action=base_event.is_in_multi_action,
            state=base_event.state,
            user_desired_state=base_event.user_desired_state,
            title=title,
            title_parameters=title_parameters,
        )

    if event_name == SendToPluginEvent.event:
        fields = _action_fields(data)
        if fields is None:
            return None
        action, context, device = fields
        message = data.get("payload")
        if not isinstance(message, dict):
            return None
        return SendToPluginEvent(
            action=action,
            context=context,
            device=device,
            message=PropertyInspectorMessage(
                name=_optional_string(message, "event"),
                value=message,
            ),
        )

    if event_name == DidReceiveGlobalSettingsEvent.event:
        payload = _json_object(data.get("payload"))
        return DidReceiveGlobalSettingsEvent(settings=_json_object(payload.get("settings")))

    if event_name == DeviceDidConnectEvent.event:
        device = _optional_string(data, "device")
        if device is None:
            return None
        return DeviceDidConnectEvent(device=device, info=_device_info(data))

    if event_name == DeviceDidDisconnectEvent.event:
        device = _optional_string(data, "device")
        return (
            DeviceDidDisconnectEvent(device=device, info=_device_info(data))
            if device is not None
            else None
        )

    if event_name in {
        ApplicationDidLaunchEvent.event,
        ApplicationDidTerminateEvent.event,
    }:
        payload = _json_object(data.get("payload"))
        application = _optional_string(payload, "application")
        if application is None:
            return None
        if event_name == ApplicationDidLaunchEvent.event:
            return ApplicationDidLaunchEvent(application=application)
        return ApplicationDidTerminateEvent(application=application)

    if event_name == SystemDidWakeUpEvent.event:
        return SystemDidWakeUpEvent()

    return None


class StreamDockCommand(ABC):
    @abstractmethod
    def to_wire(self) -> JsonObject: ...


@dataclass(frozen=True, slots=True)
class RegisterPluginCommand(StreamDockCommand):
    event: str
    uuid: str

    def to_wire(self) -> JsonObject:
        return {"event": self.event, "uuid": self.uuid}


@dataclass(frozen=True, slots=True)
class SendToPropertyInspectorCommand(StreamDockCommand):
    action: str
    context: str
    payload: JsonObject

    def to_wire(self) -> JsonObject:
        return {
            "event": "sendToPropertyInspector",
            "action": self.action,
            "context": self.context,
            "payload": self.payload,
        }


@dataclass(frozen=True, slots=True)
class SetStateCommand(StreamDockCommand):
    context: str
    state: int

    def to_wire(self) -> JsonObject:
        return {"event": "setState", "context": self.context, "payload": {"state": self.state}}


@dataclass(frozen=True, slots=True)
class SetTitleCommand(StreamDockCommand):
    context: str
    title: str
    target: int = 0
    state: int | None = None

    def to_wire(self) -> JsonObject:
        payload: JsonObject = {"title": self.title, "target": self.target}
        if self.state is not None:
            payload["state"] = self.state
        return {
            "event": "setTitle",
            "context": self.context,
            "payload": payload,
        }


@dataclass(frozen=True, slots=True)
class SetSettingsCommand(StreamDockCommand):
    context: str
    settings: JsonObject

    def to_wire(self) -> JsonObject:
        return {"event": "setSettings", "context": self.context, "payload": self.settings}


@dataclass(frozen=True, slots=True)
class GetSettingsCommand(StreamDockCommand):
    context: str

    def to_wire(self) -> JsonObject:
        return {"event": "getSettings", "context": self.context}


@dataclass(frozen=True, slots=True)
class SetImageCommand(StreamDockCommand):
    context: str
    image: str
    target: int = 0
    state: int | None = None

    def to_wire(self) -> JsonObject:
        payload: JsonObject = {"image": self.image, "target": self.target}
        if self.state is not None:
            payload["state"] = self.state
        return {
            "event": "setImage",
            "context": self.context,
            "payload": payload,
        }


@dataclass(frozen=True, slots=True)
class ShowOkCommand(StreamDockCommand):
    context: str

    def to_wire(self) -> JsonObject:
        return {"event": "showOk", "context": self.context}


@dataclass(frozen=True, slots=True)
class ShowAlertCommand(StreamDockCommand):
    context: str

    def to_wire(self) -> JsonObject:
        return {"event": "showAlert", "context": self.context}


@dataclass(frozen=True, slots=True)
class OpenUrlCommand(StreamDockCommand):
    url: str

    def to_wire(self) -> JsonObject:
        return {"event": "openUrl", "payload": {"url": self.url}}


@dataclass(frozen=True, slots=True)
class LogMessageCommand(StreamDockCommand):
    message: str

    def to_wire(self) -> JsonObject:
        return {"event": "logMessage", "payload": {"message": self.message}}


@dataclass(frozen=True, slots=True)
class SetGlobalSettingsCommand(StreamDockCommand):
    context: str
    settings: JsonObject

    def to_wire(self) -> JsonObject:
        return {
            "event": "setGlobalSettings",
            "context": self.context,
            "payload": self.settings,
        }


@dataclass(frozen=True, slots=True)
class GetGlobalSettingsCommand(StreamDockCommand):
    context: str

    def to_wire(self) -> JsonObject:
        return {"event": "getGlobalSettings", "context": self.context}
