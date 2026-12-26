"""Non-blocking Wave Link operations shared by all action contexts."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Awaitable, Callable, Coroutine
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from typing import Any, Generic, TypeVar

from wavelink_adapter import WaveLinkAdapter, WaveLinkAPI

from ...application.controls import ControlTarget, LevelControls
from ...application.ports import (
    ChannelListener,
    ChannelMeterListener,
    MixListener,
    MixMeterListener,
    OutputListener,
    OutputMeterListener,
    SoundboardListener,
    WaveLinkPort,
)
from ...domain.levels import validate_adjustment, validate_fade_seconds, validate_level
from ...domain.models import (
    ALL_SOUNDS,
    UNCATEGORIZED,
    ChannelMixState,
    ChannelState,
    MixState,
    OutputState,
    SoundboardState,
)
from .connection import WaveLinkConnection, WaveLinkSession, create_adapter
from .mapping import WriteResult, confirmed_update
from .meter_subscriptions import MeterKind
from .state import WaveLinkState

logger = logging.getLogger(__name__)

_T = TypeVar("_T")
_State = TypeVar("_State", bound=ChannelState | ChannelMixState | MixState | OutputState)


@dataclass(slots=True)
class _Control(Generic[_State]):
    """Bind one command to the session used for its fresh read."""

    key: ControlTarget
    refresh: Callable[[WaveLinkSession], Awaitable[object]]
    current: Callable[[], _State]
    publish: Callable[[_State], None]
    set_level: Callable[[WaveLinkAPI, float], Awaitable[WriteResult]]
    set_mute: Callable[[WaveLinkAPI, bool], Awaitable[WriteResult]]
    _session: WaveLinkSession = field(init=False)

    async def read(self, connection: WaveLinkConnection) -> _State:
        self._session = await connection.ensure_session()
        await self.refresh(self._session)
        return self.current()

    async def write_level(self, value: float) -> _State:
        self._session.check_ready()
        response = await self.set_level(self._session.api, value)
        self._session.check_ready()
        update = confirmed_update(self.key, response)
        if update is not None and update.level is not None:
            value = update.level
        # A concurrent event or another target may have changed other fields.
        state = replace(self.current(), level=value)
        self.publish(state)
        return state

    async def write_mute(self, value: bool) -> _State:
        self._session.check_ready()
        response = await self.set_mute(self._session.api, value)
        self._session.check_ready()
        update = confirmed_update(self.key, response)
        if update is not None and update.is_muted is not None:
            value = update.is_muted
        state = replace(self.current(), is_muted=value)
        self.publish(state)
        return state


class WaveLinkService(WaveLinkPort):
    """Run one connection and one command coordinator per background event loop."""

    def __init__(
        self,
        *,
        client_factory: Callable[[], WaveLinkAdapter] = create_adapter,
        retry_delay: float = 2.0,
    ) -> None:
        self._client_factory = client_factory
        self._retry_delay = retry_delay
        self._state = WaveLinkState()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._shutdown: asyncio.Event
        self._connection: WaveLinkConnection
        self._controls: LevelControls
        self._operations: set[asyncio.Task[Any]] = set()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            ready = threading.Event()
            self._thread = threading.Thread(
                target=self._run, args=(ready,), name="WaveLinkService", daemon=True
            )
            self._thread.start()
            ready.wait()

    def stop(self) -> None:
        with self._lock:
            thread = self._thread
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self._shutdown.set)
                self._loop = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
            if thread.is_alive():
                logger.warning("Wave Link service thread did not stop in time")

    def _run(self, ready: threading.Event) -> None:
        try:
            asyncio.run(self._serve(ready))
        finally:
            ready.set()

    async def _serve(self, ready: threading.Event) -> None:
        self._connection = WaveLinkConnection(self._state, self._client_factory, self._retry_delay)
        self._controls = LevelControls()
        self._shutdown = asyncio.Event()
        self._loop = asyncio.get_running_loop()
        monitor = asyncio.create_task(self._connection.maintain(), name="WaveLinkConnection")
        ready.set()
        try:
            await self._shutdown.wait()
        finally:
            tasks = [monitor, *self._operations]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self._connection.close()

    def _submit(self, operation: Callable[[], Coroutine[Any, Any, _T]]) -> Future[_T]:
        with self._lock:
            if self._loop is None:
                future: Future[_T] = Future()
                future.set_exception(RuntimeError("Wave Link service is not running"))
                return future
            return asyncio.run_coroutine_threadsafe(self._execute(operation), self._loop)

    async def _execute(self, operation: Callable[[], Coroutine[Any, Any, _T]]) -> _T:
        task = asyncio.current_task()
        assert task is not None
        self._operations.add(task)
        try:
            return await operation()
        finally:
            self._operations.discard(task)

    @property
    def channels(self) -> tuple[ChannelState, ...]:
        return self._state.channels.current

    @property
    def mixes(self) -> tuple[MixState, ...]:
        return self._state.mixes.current

    @property
    def outputs(self) -> tuple[OutputState, ...]:
        return self._state.outputs.current

    @property
    def soundboard(self) -> SoundboardState:
        return self._state.soundboard

    def add_soundboard_listener(self, listener: SoundboardListener) -> None:
        if self._state.soundboard_listeners.add(listener):
            self.refresh_soundboard()

    def remove_soundboard_listener(self, listener: SoundboardListener) -> None:
        self._state.soundboard_listeners.remove(listener)

    def refresh_soundboard(self) -> Future[SoundboardState]:
        return self._submit(lambda: self._refresh(WaveLinkSession.refresh_soundboard))

    async def _soundboard_session(self) -> WaveLinkSession:
        session = await self._connection.ensure_session()
        if self.soundboard.status != "ready":
            raise RuntimeError("Wave Link Soundboard is unavailable")
        return session

    def trigger_sound(self, sound_id: str) -> Future[str]:
        async def trigger() -> str:
            session = await self._soundboard_session()
            await session.api.trigger_sound(sound_id)
            session.check_ready()
            return sound_id

        return self._submit(trigger)

    def trigger_random_sound(self, category_id: str) -> Future[str]:
        async def trigger() -> str:
            session = await self._soundboard_session()
            if category_id == ALL_SOUNDS:
                result = await session.api.trigger_random_sound("all")
            elif category_id == UNCATEGORIZED:
                result = await session.api.trigger_random_sound("uncategorized")
            else:
                result = await session.api.trigger_random_sound("category", category_id=category_id)
            session.check_ready()
            return result.id

        return self._submit(trigger)

    def add_channel_listener(self, listener: ChannelListener) -> None:
        self._state.channels.add(listener)

    def remove_channel_listener(self, listener: ChannelListener) -> None:
        self._state.channels.remove(listener)

    def add_mix_listener(self, listener: MixListener) -> None:
        self._state.mixes.add(listener)

    def remove_mix_listener(self, listener: MixListener) -> None:
        self._state.mixes.remove(listener)

    def add_output_listener(self, listener: OutputListener) -> None:
        self._state.outputs.add(listener)

    def remove_output_listener(self, listener: OutputListener) -> None:
        self._state.outputs.remove(listener)

    def add_channel_meter_listener(self, listener: ChannelMeterListener) -> None:
        if self._state.channel_meters.add(listener):
            self._sync_meters("channel")

    def remove_channel_meter_listener(self, listener: ChannelMeterListener) -> None:
        if self._state.channel_meters.remove(listener):
            self._sync_meters("channel")

    def add_mix_meter_listener(self, listener: MixMeterListener) -> None:
        if self._state.mix_meters.add(listener):
            self._sync_meters("mix")

    def remove_mix_meter_listener(self, listener: MixMeterListener) -> None:
        if self._state.mix_meters.remove(listener):
            self._sync_meters("mix")

    def add_output_meter_listener(self, listener: OutputMeterListener) -> None:
        if self._state.output_meters.add(listener):
            self._sync_meters("output")

    def remove_output_meter_listener(self, listener: OutputMeterListener) -> None:
        if self._state.output_meters.remove(listener):
            self._sync_meters("output")

    def _sync_meters(self, kind: MeterKind) -> None:
        self._submit(lambda: self._connection.sync_meters(kind))

    def refresh_channels(self) -> Future[tuple[ChannelState, ...]]:
        return self._submit(lambda: self._refresh(WaveLinkSession.refresh_channels))

    def refresh_mixes(self) -> Future[tuple[MixState, ...]]:
        return self._submit(lambda: self._refresh(WaveLinkSession.refresh_mixes))

    def refresh_outputs(self) -> Future[tuple[OutputState, ...]]:
        return self._submit(lambda: self._refresh(WaveLinkSession.refresh_outputs))

    async def _refresh(self, refresh: Callable[[WaveLinkSession], Awaitable[_T]]) -> _T:
        return await refresh(await self._connection.ensure_session())

    def _toggle(self, control: _Control[_State]) -> Future[_State]:
        return self._submit(
            lambda: self._controls.toggle_mute(
                control.key, read=lambda: control.read(self._connection), write=control.write_mute
            )
        )

    def _set(self, control: _Control[_State], level: float, fade_seconds: float) -> Future[_State]:
        level = validate_level(level)
        fade_seconds = validate_fade_seconds(fade_seconds)
        return self._submit(
            lambda: self._controls.set_level(
                control.key,
                level,
                fade_seconds,
                read=lambda: control.read(self._connection),
                write=control.write_level,
            )
        )

    def _adjust(self, control: _Control[_State], adjustment: float) -> Future[_State]:
        adjustment = validate_adjustment(adjustment)
        return self._submit(
            lambda: self._controls.adjust_level(
                control.key,
                adjustment,
                read=lambda: control.read(self._connection),
                write=control.write_level,
            )
        )

    def _channel(self, channel_id: str) -> _Control[ChannelState]:
        return _Control(
            key=("channel", channel_id),
            refresh=WaveLinkSession.refresh_channels,
            current=lambda: self._state.channel(channel_id),
            publish=self._state.update_channel,
            set_level=lambda api, value: api.set_channel_level(channel_id, value),
            set_mute=lambda api, value: api.set_channel_mute(channel_id, value),
        )

    def toggle_channel_mute(self, channel_id: str) -> Future[ChannelState]:
        return self._toggle(self._channel(channel_id))

    def set_channel_level(
        self, channel_id: str, level: float, fade_seconds: float = 0.0
    ) -> Future[ChannelState]:
        return self._set(self._channel(channel_id), level, fade_seconds)

    def adjust_channel_level(self, channel_id: str, adjustment: float) -> Future[ChannelState]:
        return self._adjust(self._channel(channel_id), adjustment)

    def _channel_mix(self, channel_id: str, mix_id: str) -> _Control[ChannelMixState]:
        return _Control(
            key=("channel_mix", channel_id, mix_id),
            refresh=WaveLinkSession.refresh_channels,
            current=lambda: self._state.channel_mix(channel_id, mix_id),
            publish=lambda state: self._state.update_channel_mix(channel_id, state),
            set_level=lambda api, value: api.set_channel_mix_level(channel_id, mix_id, value),
            set_mute=lambda api, value: api.set_channel_mix_mute(channel_id, mix_id, value),
        )

    def toggle_channel_mix_mute(self, channel_id: str, mix_id: str) -> Future[ChannelMixState]:
        return self._toggle(self._channel_mix(channel_id, mix_id))

    def set_channel_mix_level(
        self, channel_id: str, mix_id: str, level: float, fade_seconds: float = 0.0
    ) -> Future[ChannelMixState]:
        return self._set(self._channel_mix(channel_id, mix_id), level, fade_seconds)

    def adjust_channel_mix_level(
        self, channel_id: str, mix_id: str, adjustment: float
    ) -> Future[ChannelMixState]:
        return self._adjust(self._channel_mix(channel_id, mix_id), adjustment)

    def _mix(self, mix_id: str) -> _Control[MixState]:
        return _Control(
            key=("mix", mix_id),
            refresh=WaveLinkSession.refresh_mixes,
            current=lambda: self._state.mix(mix_id),
            publish=self._state.update_mix,
            set_level=lambda api, value: api.set_mix_level(mix_id, value),
            set_mute=lambda api, value: api.set_mix_mute(mix_id, value),
        )

    def toggle_mix_mute(self, mix_id: str) -> Future[MixState]:
        return self._toggle(self._mix(mix_id))

    def set_mix_level(
        self, mix_id: str, level: float, fade_seconds: float = 0.0
    ) -> Future[MixState]:
        return self._set(self._mix(mix_id), level, fade_seconds)

    def adjust_mix_level(self, mix_id: str, adjustment: float) -> Future[MixState]:
        return self._adjust(self._mix(mix_id), adjustment)

    def _output(self, device_id: str, output_id: str) -> _Control[OutputState]:
        return _Control(
            key=("output", device_id, output_id),
            refresh=WaveLinkSession.refresh_outputs,
            current=lambda: self._state.output(device_id, output_id),
            publish=self._state.update_output,
            set_level=lambda api, value: api.set_output_level(device_id, output_id, value),
            set_mute=lambda api, value: api.set_output_mute(device_id, output_id, value),
        )

    def toggle_output_mute(self, device_id: str, output_id: str) -> Future[OutputState]:
        return self._toggle(self._output(device_id, output_id))

    def set_output_level(
        self, device_id: str, output_id: str, level: float, fade_seconds: float = 0.0
    ) -> Future[OutputState]:
        return self._set(self._output(device_id, output_id), level, fade_seconds)

    def adjust_output_level(
        self, device_id: str, output_id: str, adjustment: float
    ) -> Future[OutputState]:
        return self._adjust(self._output(device_id, output_id), adjustment)
