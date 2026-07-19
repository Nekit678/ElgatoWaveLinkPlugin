from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import AsyncIterator, Callable, Coroutine
from concurrent.futures import Future
from contextlib import asynccontextmanager
from dataclasses import replace
from math import ceil, isfinite
from typing import Any, TypeGuard, TypeVar

from wavelink_adapter import (
    Channel,
    ChannelMix,
    ConnectionState,
    LevelMeterChanged,
    Mix,
    Output,
    OutputDevice,
    OutputDevices,
    WaveLinkClient,
    WaveLinkEvent,
)

from .contracts import (
    ChannelListener,
    ChannelMeterListener,
    ChannelMixState,
    ChannelState,
    MixListener,
    MixMeterListener,
    MixState,
    OutputListener,
    OutputMeterListener,
    OutputState,
    WaveLinkPort,
)

logger = logging.getLogger(__name__)

_T = TypeVar("_T")
_ControlTarget = tuple[str, ...]
_FADE_INTERVAL_SECONDS = 0.1


def _create_wave_link_client() -> WaveLinkClient:
    # The service owns reconnects so every new session is followed by a full refresh.
    return WaveLinkClient(auto_reconnect=False)


def _is_list_of(value: object, item_type: type[_T]) -> TypeGuard[list[_T]]:
    return isinstance(value, list) and all(isinstance(item, item_type) for item in value)


def _number_in_range(value: float, name: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    number = float(value)
    if not isfinite(number):
        raise ValueError(f"{name} must be finite")
    if number < minimum or number > maximum:
        raise ValueError(f"{name} must be from {minimum:g} to {maximum:g}")
    return number


class WaveLinkService(WaveLinkPort):
    """Runs one asynchronous Wave Link client for the plugin lifetime."""

    def __init__(
        self,
        *,
        client_factory: Callable[[], WaveLinkClient] = _create_wave_link_client,
        retry_delay: float = 2.0,
    ) -> None:
        self._client_factory = client_factory
        self._retry_delay = retry_delay
        self._client: WaveLinkClient | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._connection_task: asyncio.Task[None] | None = None
        self._connection_lock: asyncio.Lock | None = None
        self._connection_snapshot_ready = False
        self._operation_tasks: set[asyncio.Task[Any]] = set()
        self._control_locks: dict[_ControlTarget, asyncio.Lock] | None = None
        self._fade_tasks: dict[_ControlTarget, asyncio.Task[Any]] | None = None
        self._loop_ready = threading.Event()
        self._stop_requested = threading.Event()
        self._state_lock = threading.RLock()
        self._channels: dict[str, ChannelState] = {}
        self._mixes: dict[str, Mix] = {}
        self._outputs: dict[tuple[str, str], OutputState] = {}
        self._listeners: set[ChannelListener] = set()
        self._meter_listeners: set[ChannelMeterListener] = set()
        self._mix_listeners: set[MixListener] = set()
        self._mix_meter_listeners: set[MixMeterListener] = set()
        self._output_listeners: set[OutputListener] = set()
        self._output_meter_listeners: set[OutputMeterListener] = set()
        self._subscribed_channel_meters: set[tuple[str, str | None]] = set()
        self._subscribed_mix_meters: set[str] = set()
        self._subscribed_output_meters: set[str] = set()

    @property
    def channels(self) -> tuple[ChannelState, ...]:
        """Return the latest thread-safe channel snapshot."""
        with self._state_lock:
            return tuple(self._channels.values())

    @property
    def mixes(self) -> tuple[MixState, ...]:
        """Return the latest thread-safe mix snapshot."""
        with self._state_lock:
            return tuple(self._mix_state(mix) for mix in self._mixes.values())

    @property
    def outputs(self) -> tuple[OutputState, ...]:
        """Return the latest thread-safe physical-output snapshot."""
        with self._state_lock:
            return tuple(self._outputs.values())

    def start(self) -> None:
        """Start the Wave Link event loop without blocking Stream Dock."""
        with self._state_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_requested.clear()
            self._loop_ready.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="WaveLinkService",
                daemon=True,
            )
            self._thread.start()
        self._loop_ready.wait(timeout=1.0)

    def stop(self) -> None:
        """Close Wave Link and stop the background event loop."""
        self._stop_requested.set()
        with self._state_lock:
            if self._thread is None:
                return
        self._loop_ready.wait(timeout=1.0)
        with self._state_lock:
            loop = self._loop
            thread = self._thread

        if loop is not None and loop.is_running():
            future = asyncio.run_coroutine_threadsafe(self._shutdown(), loop)
            try:
                future.result(timeout=5.0)
            except Exception:
                logger.exception("Failed to close the Wave Link service cleanly")
            loop.call_soon_threadsafe(loop.stop)

        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
            if thread.is_alive():
                logger.warning("Wave Link service thread did not stop in time")

        with self._state_lock:
            self._thread = None
            self._loop = None
            self._client = None
            self._connection_lock = None
            self._connection_snapshot_ready = False
            self._control_locks = None
            self._fade_tasks = None
        self._loop_ready.clear()

    def add_channel_listener(self, listener: ChannelListener) -> None:
        """Subscribe to complete channel snapshots."""
        with self._state_lock:
            self._listeners.add(listener)
            channels = tuple(self._channels.values())
        if channels:
            listener(channels)

    def remove_channel_listener(self, listener: ChannelListener) -> None:
        """Remove a previously registered channel listener."""
        with self._state_lock:
            self._listeners.discard(listener)

    def add_channel_meter_listener(self, listener: ChannelMeterListener) -> None:
        """Subscribe to normalized real-time channel level-meter samples."""
        with self._state_lock:
            self._meter_listeners.add(listener)

    def remove_channel_meter_listener(self, listener: ChannelMeterListener) -> None:
        """Remove a previously registered level-meter listener."""
        with self._state_lock:
            self._meter_listeners.discard(listener)

    def add_mix_listener(self, listener: MixListener) -> None:
        """Subscribe to complete mix snapshots."""
        with self._state_lock:
            self._mix_listeners.add(listener)
            mixes = tuple(self._mix_state(mix) for mix in self._mixes.values())
        if mixes:
            listener(mixes)

    def remove_mix_listener(self, listener: MixListener) -> None:
        """Remove a previously registered mix listener."""
        with self._state_lock:
            self._mix_listeners.discard(listener)

    def add_mix_meter_listener(self, listener: MixMeterListener) -> None:
        """Subscribe to normalized real-time mix level-meter samples."""
        with self._state_lock:
            self._mix_meter_listeners.add(listener)

    def remove_mix_meter_listener(self, listener: MixMeterListener) -> None:
        """Remove a previously registered mix level-meter listener."""
        with self._state_lock:
            self._mix_meter_listeners.discard(listener)

    def add_output_listener(self, listener: OutputListener) -> None:
        """Subscribe to complete physical-output snapshots."""
        with self._state_lock:
            self._output_listeners.add(listener)
            outputs = tuple(self._outputs.values())
        if outputs:
            listener(outputs)

    def remove_output_listener(self, listener: OutputListener) -> None:
        """Remove a previously registered physical-output listener."""
        with self._state_lock:
            self._output_listeners.discard(listener)

    def add_output_meter_listener(self, listener: OutputMeterListener) -> None:
        """Subscribe to normalized real-time physical-output meter samples."""
        with self._state_lock:
            self._output_meter_listeners.add(listener)

    def remove_output_meter_listener(self, listener: OutputMeterListener) -> None:
        """Remove a previously registered physical-output meter listener."""
        with self._state_lock:
            self._output_meter_listeners.discard(listener)

    def refresh_channels(self) -> Future[tuple[ChannelState, ...]]:
        """Fetch the current Wave Link channel list."""
        return self._submit(self._refresh_channels())

    def refresh_mixes(self) -> Future[tuple[MixState, ...]]:
        """Fetch the current Wave Link mix list."""
        return self._submit(self._refresh_mixes())

    def refresh_outputs(self) -> Future[tuple[OutputState, ...]]:
        """Fetch the physical outputs exposed by Wave Link."""
        return self._submit(self._refresh_outputs())

    def toggle_mix_mute(self, mix_id: str) -> Future[MixState]:
        """Invert a mix's master mute state."""
        return self._submit(self._toggle_mix_mute(mix_id))

    def set_mix_level(
        self,
        mix_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[MixState]:
        """Set a mix's master level, optionally fading to it."""
        target_level = _number_in_range(level, "level", 0.0, 1.0)
        fade_duration = _number_in_range(fade_seconds, "fade_seconds", 0.0, 5.0)
        return self._submit(self._set_mix_level(mix_id, target_level, fade_duration))

    def adjust_mix_level(
        self,
        mix_id: str,
        adjustment: float,
    ) -> Future[MixState]:
        """Adjust a mix's master level by a relative amount."""
        amount = _number_in_range(adjustment, "adjustment", -1.0, 1.0)
        return self._submit(self._adjust_mix_level(mix_id, amount))

    def toggle_output_mute(
        self,
        device_id: str,
        output_id: str,
    ) -> Future[OutputState]:
        """Invert one physical output's mute state."""
        return self._submit(self._toggle_output_mute(device_id, output_id))

    def set_output_level(
        self,
        device_id: str,
        output_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[OutputState]:
        """Set a physical output level, optionally fading to it."""
        target_level = _number_in_range(level, "level", 0.0, 1.0)
        fade_duration = _number_in_range(fade_seconds, "fade_seconds", 0.0, 5.0)
        return self._submit(
            self._set_output_level(device_id, output_id, target_level, fade_duration)
        )

    def adjust_output_level(
        self,
        device_id: str,
        output_id: str,
        adjustment: float,
    ) -> Future[OutputState]:
        """Adjust a physical output level by a relative amount."""
        amount = _number_in_range(adjustment, "adjustment", -1.0, 1.0)
        return self._submit(self._adjust_output_level(device_id, output_id, amount))

    def toggle_channel_mute(self, channel_id: str) -> Future[ChannelState]:
        """Invert a channel's global mute state."""
        return self._submit(self._toggle_channel_mute(channel_id))

    def set_channel_level(
        self,
        channel_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[ChannelState]:
        """Set a channel's global level, optionally fading to it."""
        target_level = _number_in_range(level, "level", 0.0, 1.0)
        fade_duration = _number_in_range(fade_seconds, "fade_seconds", 0.0, 5.0)
        return self._submit(self._set_channel_level(channel_id, target_level, fade_duration))

    def adjust_channel_level(
        self,
        channel_id: str,
        adjustment: float,
    ) -> Future[ChannelState]:
        """Adjust a channel's global level by a relative amount."""
        amount = _number_in_range(adjustment, "adjustment", -1.0, 1.0)
        return self._submit(self._adjust_channel_level(channel_id, amount))

    def toggle_channel_mix_mute(
        self,
        channel_id: str,
        mix_id: str,
    ) -> Future[ChannelMixState]:
        """Invert a channel's mute state within one mix."""
        return self._submit(self._toggle_channel_mix_mute(channel_id, mix_id))

    def set_channel_mix_level(
        self,
        channel_id: str,
        mix_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[ChannelMixState]:
        """Set a channel's level within one mix, optionally fading to it."""
        target_level = _number_in_range(level, "level", 0.0, 1.0)
        fade_duration = _number_in_range(fade_seconds, "fade_seconds", 0.0, 5.0)
        return self._submit(
            self._set_channel_mix_level(channel_id, mix_id, target_level, fade_duration)
        )

    def adjust_channel_mix_level(
        self,
        channel_id: str,
        mix_id: str,
        adjustment: float,
    ) -> Future[ChannelMixState]:
        """Adjust a channel's level within one mix by a relative amount."""
        amount = _number_in_range(adjustment, "adjustment", -1.0, 1.0)
        return self._submit(self._adjust_channel_mix_level(channel_id, mix_id, amount))

    def _submit(self, operation: Coroutine[Any, Any, _T]) -> Future[_T]:
        with self._state_lock:
            loop = self._loop
        if loop is None or not loop.is_running():
            operation.close()
            future: Future[_T] = Future()
            future.set_exception(RuntimeError("Wave Link service is not running"))
            return future
        return asyncio.run_coroutine_threadsafe(self._track_operation(operation), loop)

    async def _track_operation(self, operation: Coroutine[Any, Any, _T]) -> _T:
        task = asyncio.current_task()
        if task is not None:
            self._operation_tasks.add(task)
        try:
            return await operation
        finally:
            if task is not None:
                self._operation_tasks.discard(task)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        client = self._client_factory()
        client.on_typed("channelsChanged", self._on_channels_changed)
        client.on_typed("channelChanged", self._on_channel_changed)
        client.on_typed("mixesChanged", self._on_mixes_changed)
        client.on_typed("mixChanged", self._on_mix_changed)
        client.on_typed("outputDevicesChanged", self._on_output_devices_changed)
        client.on_typed("outputDeviceChanged", self._on_output_device_changed)
        client.on_typed("levelMeterChanged", self._on_level_meter_changed)

        with self._state_lock:
            self._loop = loop
            self._client = client
            self._connection_lock = asyncio.Lock()
            self._connection_snapshot_ready = False
            self._control_locks = {}
            self._fade_tasks = {}
        self._connection_task = loop.create_task(
            self._maintain_connection(),
            name="WaveLinkConnection",
        )
        loop.call_soon(self._loop_ready.set)

        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    async def _maintain_connection(self) -> None:
        while not self._stop_requested.is_set():
            try:
                client = await self._ensure_connected()
                logger.info("Connected to Elgato Wave Link")
                while (
                    not self._stop_requested.is_set() and client.state is ConnectionState.CONNECTED
                ):
                    await asyncio.sleep(self._retry_delay)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "Cannot connect to or refresh Elgato Wave Link: %s; retrying in %.1fs",
                    exc,
                    self._retry_delay,
                )
                await asyncio.sleep(self._retry_delay)

    async def _ensure_connected(self) -> WaveLinkClient:
        client = self._client
        if client is None:
            raise RuntimeError("Wave Link client is not initialized")

        connection_lock = self._connection_lock
        if connection_lock is None:
            connection_lock = asyncio.Lock()
            self._connection_lock = connection_lock
        async with connection_lock:
            if client.state is not ConnectionState.CONNECTED:
                self._connection_snapshot_ready = False
                await client.connect()
            if not self._connection_snapshot_ready:
                await self._refresh_connection_snapshot(client)
                self._connection_snapshot_ready = True
        return client

    async def _refresh_connection_snapshot(self, client: WaveLinkClient) -> None:
        await self._refresh_channels_from(client)
        try:
            await self._refresh_outputs_from(client)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Cannot refresh Wave Link outputs: %s", exc)

    async def _refresh_channels(self) -> tuple[ChannelState, ...]:
        client = await self._ensure_connected()
        return await self._refresh_channels_from(client)

    async def _refresh_channels_from(
        self,
        client: WaveLinkClient,
    ) -> tuple[ChannelState, ...]:
        mixes = await client.get_mixes()
        channels = await client.get_channels()
        states = self._replace_snapshot(channels, mixes)
        await self._sync_channel_meter_subscriptions(client, states)
        await self._sync_mix_meter_subscriptions(client, self.mixes)
        return states

    async def _refresh_mixes(self) -> tuple[MixState, ...]:
        client = await self._ensure_connected()
        mixes = self._replace_mixes(await client.get_mixes())
        await self._sync_mix_meter_subscriptions(client, mixes)
        return mixes

    async def _refresh_outputs(self) -> tuple[OutputState, ...]:
        client = await self._ensure_connected()
        return await self._refresh_outputs_from(client)

    async def _refresh_outputs_from(
        self,
        client: WaveLinkClient,
    ) -> tuple[OutputState, ...]:
        output_devices = await client.get_output_devices()
        outputs = self._replace_outputs(output_devices.output_devices)
        await self._sync_output_meter_subscriptions(client, outputs)
        return outputs

    @asynccontextmanager
    async def _control_operation(
        self,
        target: _ControlTarget,
        *,
        fade: bool = False,
    ) -> AsyncIterator[None]:
        control_locks = self._control_locks
        fade_tasks = self._fade_tasks
        if control_locks is None or fade_tasks is None:
            raise RuntimeError("Wave Link service is not initialized")

        task = asyncio.current_task()
        if task is None:
            raise RuntimeError("Wave Link control operation is not running in a task")

        lock = control_locks.setdefault(target, asyncio.Lock())
        previous_fade = fade_tasks.get(target)
        # Register the replacement before waiting for the lock so the latest command wins.
        if fade:
            fade_tasks[target] = task
        else:
            fade_tasks.pop(target, None)
        if previous_fade is not None and previous_fade is not task and not previous_fade.done():
            previous_fade.cancel()

        try:
            async with lock:
                yield
        finally:
            if fade_tasks.get(target) is task:
                fade_tasks.pop(target, None)

    async def _toggle_mix_mute(self, mix_id: str) -> MixState:
        async with self._control_operation(("mix", mix_id)):
            client, current = await self._current_mix(mix_id)
            state = replace(current, is_muted=not current.is_muted)
            await client.set_mix_mute(mix_id, state.is_muted)
            self._update_mix(state)
            return state

    async def _set_mix_level(
        self,
        mix_id: str,
        level: float,
        fade_seconds: float,
    ) -> MixState:
        async with self._control_operation(("mix", mix_id), fade=fade_seconds > 0.0):
            client, current = await self._current_mix(mix_id)
            if fade_seconds == 0.0 or current.level == level:
                await client.set_mix_level(mix_id, level)
                state = replace(current, level=level)
                self._update_mix(state)
                return state

            steps = max(1, ceil(fade_seconds / _FADE_INTERVAL_SECONDS))
            interval = fade_seconds / steps
            start_level = current.level
            state = current
            for step in range(1, steps + 1):
                await asyncio.sleep(interval)
                next_level = start_level + (level - start_level) * step / steps
                await client.set_mix_level(mix_id, next_level)
                state = replace(current, level=next_level)
                self._update_mix(state)
            return state

    async def _adjust_mix_level(self, mix_id: str, adjustment: float) -> MixState:
        async with self._control_operation(("mix", mix_id)):
            client, current = await self._current_mix(mix_id)
            level = max(0.0, min(1.0, current.level + adjustment))
            await client.set_mix_level(mix_id, level)
            state = replace(current, level=level)
            self._update_mix(state)
            return state

    async def _current_mix(self, mix_id: str) -> tuple[WaveLinkClient, MixState]:
        client = await self._ensure_connected()
        mixes = self._replace_mixes(await client.get_mixes())
        mix = next((item for item in mixes if item.id == mix_id), None)
        if mix is None:
            raise LookupError(f"Wave Link mix not found: {mix_id}")
        return client, mix

    async def _toggle_output_mute(
        self,
        device_id: str,
        output_id: str,
    ) -> OutputState:
        target = ("output", device_id, output_id)
        async with self._control_operation(target):
            client, current = await self._current_output(device_id, output_id)
            state = replace(current, is_muted=not current.is_muted)
            await client.set_output_mute(device_id, output_id, state.is_muted)
            self._update_output(state)
            return state

    async def _set_output_level(
        self,
        device_id: str,
        output_id: str,
        level: float,
        fade_seconds: float,
    ) -> OutputState:
        target = ("output", device_id, output_id)
        async with self._control_operation(target, fade=fade_seconds > 0.0):
            client, current = await self._current_output(device_id, output_id)
            if fade_seconds == 0.0 or current.level == level:
                await client.set_output_level(device_id, output_id, level)
                state = replace(current, level=level)
                self._update_output(state)
                return state

            steps = max(1, ceil(fade_seconds / _FADE_INTERVAL_SECONDS))
            interval = fade_seconds / steps
            start_level = current.level
            state = current
            for step in range(1, steps + 1):
                await asyncio.sleep(interval)
                next_level = start_level + (level - start_level) * step / steps
                await client.set_output_level(device_id, output_id, next_level)
                state = replace(current, level=next_level)
                self._update_output(state)
            return state

    async def _adjust_output_level(
        self,
        device_id: str,
        output_id: str,
        adjustment: float,
    ) -> OutputState:
        target = ("output", device_id, output_id)
        async with self._control_operation(target):
            client, current = await self._current_output(device_id, output_id)
            level = max(0.0, min(1.0, current.level + adjustment))
            await client.set_output_level(device_id, output_id, level)
            state = replace(current, level=level)
            self._update_output(state)
            return state

    async def _current_output(
        self,
        device_id: str,
        output_id: str,
    ) -> tuple[WaveLinkClient, OutputState]:
        client = await self._ensure_connected()
        output_devices = await client.get_output_devices()
        outputs = self._replace_outputs(output_devices.output_devices)
        output = next(
            (
                item
                for item in outputs
                if item.device_id == device_id and item.output_id == output_id
            ),
            None,
        )
        if output is None:
            raise LookupError(f"Wave Link output not found: {device_id}/{output_id}")
        return client, output

    async def _toggle_channel_mute(self, channel_id: str) -> ChannelState:
        async with self._control_operation(("channel", channel_id)):
            client = await self._ensure_connected()
            mixes = await client.get_mixes()
            channels = await client.get_channels()
            states = self._replace_snapshot(channels, mixes)
            channel = next((item for item in channels if item.id == channel_id), None)
            if channel is None:
                raise LookupError(f"Wave Link channel not found: {channel_id}")

            is_muted = not bool(channel.is_muted)
            await client.set_channel_mute(channel.id, is_muted)
            current = next(item for item in states if item.id == channel.id)
            state = replace(current, is_muted=is_muted)
            self._update_channel(state)
            return state

    async def _set_channel_level(
        self,
        channel_id: str,
        level: float,
        fade_seconds: float,
    ) -> ChannelState:
        async with self._control_operation(("channel", channel_id), fade=fade_seconds > 0.0):
            client, current = await self._current_channel(channel_id)
            if fade_seconds == 0.0 or current.level == level:
                await client.set_channel_level(channel_id, level)
                state = replace(current, level=level)
                self._update_channel(state)
                return state

            steps = max(1, ceil(fade_seconds / _FADE_INTERVAL_SECONDS))
            interval = fade_seconds / steps
            start_level = current.level
            state = current
            for step in range(1, steps + 1):
                await asyncio.sleep(interval)
                next_level = start_level + (level - start_level) * step / steps
                await client.set_channel_level(channel_id, next_level)
                state = replace(current, level=next_level)
                self._update_channel(state)
            return state

    async def _adjust_channel_level(
        self,
        channel_id: str,
        adjustment: float,
    ) -> ChannelState:
        async with self._control_operation(("channel", channel_id)):
            client, current = await self._current_channel(channel_id)
            level = max(0.0, min(1.0, current.level + adjustment))
            await client.set_channel_level(channel_id, level)
            state = replace(current, level=level)
            self._update_channel(state)
            return state

    async def _current_channel(
        self,
        channel_id: str,
    ) -> tuple[WaveLinkClient, ChannelState]:
        client = await self._ensure_connected()
        mixes = await client.get_mixes()
        channels = await client.get_channels()
        states = self._replace_snapshot(channels, mixes)
        channel = next((item for item in states if item.id == channel_id), None)
        if channel is None:
            raise LookupError(f"Wave Link channel not found: {channel_id}")
        return client, channel

    async def _toggle_channel_mix_mute(
        self,
        channel_id: str,
        mix_id: str,
    ) -> ChannelMixState:
        target = ("channel_mix", channel_id, mix_id)
        async with self._control_operation(target):
            client = await self._ensure_connected()
            mixes = await client.get_mixes()
            channels = await client.get_channels()
            states = self._replace_snapshot(channels, mixes)
            channel = next((item for item in channels if item.id == channel_id), None)
            if channel is None:
                raise LookupError(f"Wave Link channel not found: {channel_id}")

            channel_mix = next(
                (item for item in channel.mixes or () if item.identifier == mix_id),
                None,
            )
            if channel_mix is None:
                raise LookupError(
                    f"Wave Link mix {mix_id} is not available for channel {channel_id}"
                )

            is_muted = not bool(channel_mix.is_muted)
            await client.set_channel_mix_mute(channel.id, mix_id, is_muted)
            current_channel = next(item for item in states if item.id == channel.id)
            current_mix = next(item for item in current_channel.mixes if item.id == mix_id)
            state = replace(current_mix, is_muted=is_muted)
            self._update_channel_mix(channel.id, state)
            return state

    async def _set_channel_mix_level(
        self,
        channel_id: str,
        mix_id: str,
        level: float,
        fade_seconds: float,
    ) -> ChannelMixState:
        target = ("channel_mix", channel_id, mix_id)
        async with self._control_operation(target, fade=fade_seconds > 0.0):
            client, current = await self._current_channel_mix(channel_id, mix_id)
            if fade_seconds == 0.0 or current.level == level:
                await client.set_channel_mix_level(channel_id, mix_id, level)
                state = replace(current, level=level)
                self._update_channel_mix(channel_id, state)
                return state

            steps = max(1, ceil(fade_seconds / _FADE_INTERVAL_SECONDS))
            interval = fade_seconds / steps
            start_level = current.level
            state = current
            for step in range(1, steps + 1):
                await asyncio.sleep(interval)
                next_level = start_level + (level - start_level) * step / steps
                await client.set_channel_mix_level(channel_id, mix_id, next_level)
                state = replace(current, level=next_level)
                self._update_channel_mix(channel_id, state)
            return state

    async def _adjust_channel_mix_level(
        self,
        channel_id: str,
        mix_id: str,
        adjustment: float,
    ) -> ChannelMixState:
        target = ("channel_mix", channel_id, mix_id)
        async with self._control_operation(target):
            client, current = await self._current_channel_mix(channel_id, mix_id)
            level = max(0.0, min(1.0, current.level + adjustment))
            await client.set_channel_mix_level(channel_id, mix_id, level)
            state = replace(current, level=level)
            self._update_channel_mix(channel_id, state)
            return state

    async def _current_channel_mix(
        self,
        channel_id: str,
        mix_id: str,
    ) -> tuple[WaveLinkClient, ChannelMixState]:
        client = await self._ensure_connected()
        mixes = await client.get_mixes()
        channels = await client.get_channels()
        states = self._replace_snapshot(channels, mixes)
        channel = next((item for item in states if item.id == channel_id), None)
        if channel is None:
            raise LookupError(f"Wave Link channel not found: {channel_id}")
        channel_mix = next((item for item in channel.mixes if item.id == mix_id), None)
        if channel_mix is None:
            raise LookupError(f"Wave Link mix {mix_id} is not available for channel {channel_id}")
        return client, channel_mix

    async def _shutdown(self) -> None:
        connection_task = self._connection_task
        self._connection_task = None
        tasks = [
            task
            for task in (connection_task, *self._operation_tasks)
            if task is not None and task is not asyncio.current_task()
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        client = self._client
        if client is not None:
            client.off_typed("channelsChanged", self._on_channels_changed)
            client.off_typed("channelChanged", self._on_channel_changed)
            client.off_typed("mixesChanged", self._on_mixes_changed)
            client.off_typed("mixChanged", self._on_mix_changed)
            client.off_typed("outputDevicesChanged", self._on_output_devices_changed)
            client.off_typed("outputDeviceChanged", self._on_output_device_changed)
            client.off_typed("levelMeterChanged", self._on_level_meter_changed)
            await client.close()
        with self._state_lock:
            self._subscribed_channel_meters.clear()
            self._subscribed_mix_meters.clear()
            self._subscribed_output_meters.clear()

    async def _on_channels_changed(self, event: WaveLinkEvent) -> None:
        if _is_list_of(event, Channel):
            channels = self._replace_channels(event)
            client = self._client
            if client is not None:
                await self._sync_channel_meter_subscriptions(client, channels)

    def _on_channel_changed(self, event: WaveLinkEvent) -> None:
        if not isinstance(event, Channel):
            return
        with self._state_lock:
            mixes = dict(self._mixes)
        self._update_channel(self._channel_state(event, mixes))

    async def _on_mixes_changed(self, event: WaveLinkEvent) -> None:
        if _is_list_of(event, Mix):
            mixes = self._replace_mixes(event)
            client = self._client
            if client is not None:
                await self._sync_mix_meter_subscriptions(client, mixes)

    def _on_mix_changed(self, event: WaveLinkEvent) -> None:
        if not isinstance(event, Mix):
            return
        with self._state_lock:
            mixes = dict(self._mixes)
        mixes[event.id] = event
        self._replace_mixes(list(mixes.values()))

    async def _on_output_devices_changed(self, event: WaveLinkEvent) -> None:
        if not isinstance(event, OutputDevices):
            return
        outputs = self._replace_outputs(event.output_devices)
        client = self._client
        if client is not None:
            await self._sync_output_meter_subscriptions(client, outputs)

    def _on_output_device_changed(self, event: WaveLinkEvent) -> None:
        if not isinstance(event, OutputDevice):
            return
        client = self._client
        if client is not None:
            self._replace_outputs(list(client.output_devices))

    def _on_level_meter_changed(self, event: WaveLinkEvent) -> None:
        if not isinstance(event, LevelMeterChanged):
            return
        for meter in event.channels or ():
            self._notify_meter_listeners(
                meter.id,
                meter.sub_id,
                self._normalized_meter_level(meter),
            )
        for meter in event.mixes or ():
            self._notify_mix_meter_listeners(
                meter.id,
                self._normalized_meter_level(meter),
            )
        for meter in event.output_devices or ():
            self._notify_output_meter_listeners(
                meter.id,
                self._normalized_meter_level(meter),
            )

    @staticmethod
    def _normalized_meter_level(meter: Any) -> float:
        samples = (
            sample
            for sample in (
                meter.level_left_percentage,
                meter.level_right_percentage,
            )
            if sample is not None and isfinite(sample)
        )
        return max(0.0, min(1.0, max(samples, default=0.0)))

    async def _sync_channel_meter_subscriptions(
        self,
        client: WaveLinkClient,
        channels: tuple[ChannelState, ...],
    ) -> None:
        desired_meters = {
            (channel.id, mix_id)
            for channel in channels
            for mix_id in (None, *(channel_mix.id for channel_mix in channel.mixes))
        }
        with self._state_lock:
            subscribed_meters = set(self._subscribed_channel_meters)

        def sort_key(meter: tuple[str, str | None]) -> tuple[str, str]:
            return meter[0], meter[1] or ""

        for channel_id, mix_id in sorted(
            desired_meters - subscribed_meters,
            key=sort_key,
        ):
            try:
                await client.subscribe_level_meter(
                    "channel",
                    channel_id,
                    sub_id=mix_id,
                )
            except Exception as exc:
                logger.warning(
                    "Cannot subscribe to Wave Link level meter for %s/%s: %s",
                    channel_id,
                    mix_id or "all",
                    exc,
                )
            else:
                with self._state_lock:
                    self._subscribed_channel_meters.add((channel_id, mix_id))

        for channel_id, mix_id in sorted(
            subscribed_meters - desired_meters,
            key=sort_key,
        ):
            try:
                await client.subscribe_level_meter(
                    "channel",
                    channel_id,
                    False,
                    sub_id=mix_id,
                )
            except Exception as exc:
                logger.warning(
                    "Cannot unsubscribe from Wave Link level meter for %s/%s: %s",
                    channel_id,
                    mix_id or "all",
                    exc,
                )
            else:
                with self._state_lock:
                    self._subscribed_channel_meters.discard((channel_id, mix_id))

    async def _sync_mix_meter_subscriptions(
        self,
        client: WaveLinkClient,
        mixes: tuple[MixState, ...],
    ) -> None:
        desired_meters = {mix.id for mix in mixes}
        with self._state_lock:
            subscribed_meters = set(self._subscribed_mix_meters)

        for mix_id in sorted(desired_meters - subscribed_meters):
            try:
                await client.subscribe_level_meter("mix", mix_id)
            except Exception as exc:
                logger.warning(
                    "Cannot subscribe to Wave Link level meter for mix %s: %s",
                    mix_id,
                    exc,
                )
            else:
                with self._state_lock:
                    self._subscribed_mix_meters.add(mix_id)

        for mix_id in sorted(subscribed_meters - desired_meters):
            try:
                await client.subscribe_level_meter("mix", mix_id, False)
            except Exception as exc:
                logger.warning(
                    "Cannot unsubscribe from Wave Link level meter for mix %s: %s",
                    mix_id,
                    exc,
                )
            else:
                with self._state_lock:
                    self._subscribed_mix_meters.discard(mix_id)

    async def _sync_output_meter_subscriptions(
        self,
        client: WaveLinkClient,
        outputs: tuple[OutputState, ...],
    ) -> None:
        desired_meters = {output.output_id for output in outputs}
        with self._state_lock:
            subscribed_meters = set(self._subscribed_output_meters)

        for output_id in sorted(desired_meters - subscribed_meters):
            try:
                await client.subscribe_level_meter("output", output_id)
            except Exception as exc:
                logger.warning(
                    "Cannot subscribe to Wave Link level meter for output %s: %s",
                    output_id,
                    exc,
                )
            else:
                with self._state_lock:
                    self._subscribed_output_meters.add(output_id)

        for output_id in sorted(subscribed_meters - desired_meters):
            try:
                await client.subscribe_level_meter("output", output_id, False)
            except Exception as exc:
                logger.warning(
                    "Cannot unsubscribe from Wave Link level meter for output %s: %s",
                    output_id,
                    exc,
                )
            else:
                with self._state_lock:
                    self._subscribed_output_meters.discard(output_id)

    def _replace_snapshot(
        self,
        channels: list[Channel],
        mixes: list[Mix],
    ) -> tuple[ChannelState, ...]:
        mix_map = {mix.id: mix for mix in mixes}
        states = tuple(self._channel_state(channel, mix_map) for channel in channels)
        with self._state_lock:
            self._mixes = mix_map
            self._channels = {channel.id: channel for channel in states}
        self._notify_mix_listeners(tuple(self._mix_state(mix) for mix in mixes))
        self._notify_listeners(states)
        return states

    def _replace_channels(self, channels: list[Channel]) -> tuple[ChannelState, ...]:
        with self._state_lock:
            mixes = dict(self._mixes)
        states = tuple(self._channel_state(channel, mixes) for channel in channels)
        with self._state_lock:
            self._channels = {channel.id: channel for channel in states}
        self._notify_listeners(states)
        return states

    def _replace_mixes(self, mixes: list[Mix]) -> tuple[MixState, ...]:
        mix_map = {mix.id: mix for mix in mixes}
        with self._state_lock:
            self._mixes = mix_map
            channels = tuple(
                replace(
                    channel,
                    mixes=tuple(
                        self._with_mix_metadata(channel_mix, mix_map)
                        for channel_mix in channel.mixes
                    ),
                )
                for channel in self._channels.values()
            )
            self._channels = {channel.id: channel for channel in channels}
        states = tuple(self._mix_state(mix) for mix in mixes)
        self._notify_mix_listeners(states)
        self._notify_listeners(channels)
        return states

    def _replace_outputs(
        self,
        output_devices: list[OutputDevice],
    ) -> tuple[OutputState, ...]:
        states: list[OutputState] = []
        for device in output_devices:
            controllable_outputs = [
                output for output in device.outputs or () if output.level is not None
            ]
            states.extend(
                self._output_state(device, output, len(controllable_outputs))
                for output in controllable_outputs
            )
        snapshot = tuple(states)
        with self._state_lock:
            self._outputs = {(output.device_id, output.output_id): output for output in snapshot}
        self._notify_output_listeners(snapshot)
        return snapshot

    def _update_mix(self, mix: MixState) -> None:
        with self._state_lock:
            current = self._mixes.get(mix.id)
            if current is None:
                return
            self._mixes[mix.id] = replace(
                current,
                name=mix.name,
                level=mix.level,
                is_muted=mix.is_muted,
            )
            mixes = tuple(self._mix_state(item) for item in self._mixes.values())
        self._notify_mix_listeners(mixes)

    def _update_channel(self, channel: ChannelState) -> None:
        with self._state_lock:
            self._channels[channel.id] = channel
            channels = tuple(self._channels.values())
        self._notify_listeners(channels)

    def _update_channel_mix(self, channel_id: str, channel_mix: ChannelMixState) -> None:
        with self._state_lock:
            channel = self._channels.get(channel_id)
            if channel is None:
                return
            updated = replace(
                channel,
                mixes=tuple(
                    channel_mix if item.id == channel_mix.id else item for item in channel.mixes
                ),
            )
            self._channels[channel_id] = updated
            channels = tuple(self._channels.values())
        self._notify_listeners(channels)

    def _update_output(self, output: OutputState) -> None:
        with self._state_lock:
            key = (output.device_id, output.output_id)
            if key not in self._outputs:
                return
            self._outputs[key] = output
            outputs = tuple(self._outputs.values())
        self._notify_output_listeners(outputs)

    @staticmethod
    def _channel_state(channel: Channel, mixes: dict[str, Mix]) -> ChannelState:
        return ChannelState(
            id=channel.id,
            name=channel.name or channel.id,
            is_muted=bool(channel.is_muted),
            image=channel.image.img_data if channel.image is not None else None,
            mixes=tuple(
                WaveLinkService._channel_mix_state(channel_mix, mixes)
                for channel_mix in channel.mixes or ()
            ),
            level=max(0.0, min(1.0, float(channel.level or 0.0))),
        )

    @staticmethod
    def _channel_mix_state(channel_mix: ChannelMix, mixes: dict[str, Mix]) -> ChannelMixState:
        mix_id = channel_mix.identifier
        mix = mixes.get(mix_id)
        level = float(channel_mix.level) if channel_mix.level is not None else 0.0
        if mix is None:
            name = mix_id
            image = None
            image_name = None
        else:
            name = mix.name or mix.id
            image = mix.image.img_data if mix.image is not None else None
            image_name = mix.image.name if mix.image is not None else None
        return ChannelMixState(
            id=mix_id,
            name=name,
            level=max(0.0, min(1.0, level)),
            is_muted=bool(channel_mix.is_muted),
            image=image,
            image_name=image_name,
        )

    @staticmethod
    def _mix_state(mix: Mix) -> MixState:
        level = float(mix.level) if mix.level is not None else 0.0
        return MixState(
            id=mix.id,
            name=mix.name or mix.id,
            level=max(0.0, min(1.0, level)),
            is_muted=bool(mix.is_muted),
            image=mix.image.img_data if mix.image is not None else None,
            image_name=mix.image.name if mix.image is not None else None,
        )

    @staticmethod
    def _output_state(
        device: OutputDevice,
        output: Output,
        output_count: int,
    ) -> OutputState:
        device_name = device.name or device.id
        output_name = output.name or output.id
        name = device_name if output_count == 1 else f"{device_name} — {output_name}"
        return OutputState(
            device_id=device.id,
            output_id=output.id,
            name=name,
            level=max(0.0, min(1.0, float(output.level))),
            is_muted=bool(output.is_muted),
        )

    @staticmethod
    def _with_mix_metadata(
        channel_mix: ChannelMixState,
        mixes: dict[str, Mix],
    ) -> ChannelMixState:
        mix = mixes.get(channel_mix.id)
        if mix is None:
            return channel_mix
        return replace(
            channel_mix,
            name=mix.name or mix.id,
            image=mix.image.img_data if mix.image is not None else None,
            image_name=mix.image.name if mix.image is not None else None,
        )

    def _notify_listeners(self, channels: tuple[ChannelState, ...]) -> None:
        with self._state_lock:
            listeners = tuple(self._listeners)
        for listener in listeners:
            try:
                listener(channels)
            except Exception:
                logger.exception("Wave Link channel listener failed")

    def _notify_meter_listeners(
        self,
        channel_id: str,
        mix_id: str | None,
        level: float,
    ) -> None:
        with self._state_lock:
            listeners = tuple(self._meter_listeners)
        for listener in listeners:
            try:
                listener(channel_id, mix_id, level)
            except Exception:
                logger.exception("Wave Link channel meter listener failed")

    def _notify_mix_listeners(self, mixes: tuple[MixState, ...]) -> None:
        with self._state_lock:
            listeners = tuple(self._mix_listeners)
        for listener in listeners:
            try:
                listener(mixes)
            except Exception:
                logger.exception("Wave Link mix listener failed")

    def _notify_mix_meter_listeners(self, mix_id: str, level: float) -> None:
        with self._state_lock:
            listeners = tuple(self._mix_meter_listeners)
        for listener in listeners:
            try:
                listener(mix_id, level)
            except Exception:
                logger.exception("Wave Link mix meter listener failed")

    def _notify_output_listeners(self, outputs: tuple[OutputState, ...]) -> None:
        with self._state_lock:
            listeners = tuple(self._output_listeners)
        for listener in listeners:
            try:
                listener(outputs)
            except Exception:
                logger.exception("Wave Link output listener failed")

    def _notify_output_meter_listeners(self, output_id: str, level: float) -> None:
        with self._state_lock:
            listeners = tuple(self._output_meter_listeners)
        for listener in listeners:
            try:
                listener(output_id, level)
            except Exception:
                logger.exception("Wave Link output meter listener failed")
