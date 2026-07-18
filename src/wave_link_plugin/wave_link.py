from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any, TypeVar

from wavelink_adapter import Channel, ConnectionState, WaveLinkClient, WaveLinkEvent

logger = logging.getLogger(__name__)

_T = TypeVar("_T")


@dataclass(frozen=True, slots=True)
class ChannelState:
    """Channel data needed by Stream Dock actions."""

    id: str
    name: str
    is_muted: bool


ChannelListener = Callable[[tuple[ChannelState, ...]], None]


class WaveLinkService:
    """Runs one asynchronous Wave Link client for the plugin lifetime."""

    def __init__(
        self,
        *,
        client_factory: Callable[[], WaveLinkClient] = WaveLinkClient,
        retry_delay: float = 2.0,
    ) -> None:
        self._client_factory = client_factory
        self._retry_delay = retry_delay
        self._client: WaveLinkClient | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._connection_task: asyncio.Task[None] | None = None
        self._operation_tasks: set[asyncio.Task[Any]] = set()
        self._toggle_lock: asyncio.Lock | None = None
        self._loop_ready = threading.Event()
        self._stop_requested = threading.Event()
        self._state_lock = threading.RLock()
        self._channels: dict[str, ChannelState] = {}
        self._listeners: set[ChannelListener] = set()

    @property
    def channels(self) -> tuple[ChannelState, ...]:
        """Return the latest thread-safe channel snapshot."""
        with self._state_lock:
            return tuple(self._channels.values())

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

    def refresh_channels(self) -> Future[tuple[ChannelState, ...]]:
        """Fetch the current Wave Link channel list."""
        return self._submit(self._refresh_channels())

    def toggle_channel_mute(self, channel_id: str) -> Future[ChannelState]:
        """Invert a channel's global mute state."""
        return self._submit(self._toggle_channel_mute(channel_id))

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

        with self._state_lock:
            self._loop = loop
            self._client = client
            self._toggle_lock = asyncio.Lock()
        self._connection_task = loop.create_task(
            self._connect_until_ready(),
            name="WaveLinkInitialConnection",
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

    async def _connect_until_ready(self) -> None:
        while not self._stop_requested.is_set():
            try:
                await self._ensure_connected()
                await self._refresh_channels()
                logger.info("Connected to Elgato Wave Link")
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "Cannot connect to Elgato Wave Link: %s; retrying in %.1fs",
                    exc,
                    self._retry_delay,
                )
                await asyncio.sleep(self._retry_delay)

    async def _ensure_connected(self) -> WaveLinkClient:
        client = self._client
        if client is None:
            raise RuntimeError("Wave Link client is not initialized")
        if client.state is not ConnectionState.CONNECTED:
            await client.connect()
        return client

    async def _refresh_channels(self) -> tuple[ChannelState, ...]:
        client = await self._ensure_connected()
        channels = await client.get_channels()
        return self._replace_channels(channels)

    async def _toggle_channel_mute(self, channel_id: str) -> ChannelState:
        toggle_lock = self._toggle_lock
        if toggle_lock is None:
            raise RuntimeError("Wave Link service is not initialized")

        async with toggle_lock:
            client = await self._ensure_connected()
            channels = await client.get_channels()
            self._replace_channels(channels)
            channel = next((item for item in channels if item.id == channel_id), None)
            if channel is None:
                raise LookupError(f"Wave Link channel not found: {channel_id}")

            is_muted = not bool(channel.is_muted)
            await client.set_channel_mute(channel.id, is_muted)
            state = ChannelState(
                id=channel.id,
                name=channel.name or channel.id,
                is_muted=is_muted,
            )
            self._update_channel(state)
            return state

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
            await client.close()

    def _on_channels_changed(self, event: WaveLinkEvent) -> None:
        if isinstance(event, list) and all(isinstance(item, Channel) for item in event):
            self._replace_channels(event)

    def _on_channel_changed(self, event: WaveLinkEvent) -> None:
        if not isinstance(event, Channel):
            return
        self._update_channel(self._channel_state(event))

    def _replace_channels(self, channels: list[Channel]) -> tuple[ChannelState, ...]:
        states = tuple(self._channel_state(channel) for channel in channels)
        with self._state_lock:
            self._channels = {channel.id: channel for channel in states}
        self._notify_listeners(states)
        return states

    def _update_channel(self, channel: ChannelState) -> None:
        with self._state_lock:
            self._channels[channel.id] = channel
            channels = tuple(self._channels.values())
        self._notify_listeners(channels)

    @staticmethod
    def _channel_state(channel: Channel) -> ChannelState:
        return ChannelState(
            id=channel.id,
            name=channel.name or channel.id,
            is_muted=bool(channel.is_muted),
        )

    def _notify_listeners(self, channels: tuple[ChannelState, ...]) -> None:
        with self._state_lock:
            listeners = tuple(self._listeners)
        for listener in listeners:
            try:
                listener(channels)
            except Exception:
                logger.exception("Wave Link channel listener failed")
