"""Share immutable snapshots and meter samples with action threads."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import replace
from typing import Generic, ParamSpec, TypeVar

from ...domain.models import ChannelMixState, ChannelState, MixState, OutputState
from .mapping import with_mix_metadata

logger = logging.getLogger(__name__)

_P = ParamSpec("_P")
_T = TypeVar("_T")


def _notify(listeners: tuple[Callable[_P, None], ...], *args: _P.args, **kwargs: _P.kwargs) -> None:
    for listener in listeners:
        try:
            listener(*args, **kwargs)
        except Exception:
            logger.exception("Wave Link listener failed")


class MeterListeners(Generic[_P]):
    """Report the first registration and last removal to the session owner."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._listeners: set[Callable[_P, None]] = set()

    @property
    def active(self) -> bool:
        with self._lock:
            return bool(self._listeners)

    def add(self, listener: Callable[_P, None]) -> bool:
        with self._lock:
            first = not self._listeners
            self._listeners.add(listener)
            return first

    def remove(self, listener: Callable[_P, None]) -> bool:
        with self._lock:
            if listener not in self._listeners:
                return False
            self._listeners.remove(listener)
            return not self._listeners

    def notify(self, *args: _P.args, **kwargs: _P.kwargs) -> None:
        with self._lock:
            listeners = tuple(self._listeners)
        _notify(listeners, *args, **kwargs)


class Snapshot(Generic[_T]):
    """Keep the current collection and its subscribers under the same lock."""

    def __init__(self, lock: threading.RLock) -> None:
        self._lock = lock
        self._items: tuple[_T, ...] = ()
        self._listeners: set[Callable[[tuple[_T, ...]], None]] = set()

    @property
    def current(self) -> tuple[_T, ...]:
        with self._lock:
            return self._items

    def add(self, listener: Callable[[tuple[_T, ...]], None]) -> None:
        with self._lock:
            self._listeners.add(listener)
            items = self._items
        if items:
            _notify((listener,), items)

    def remove(self, listener: Callable[[tuple[_T, ...]], None]) -> None:
        with self._lock:
            self._listeners.discard(listener)

    def store(self, items: tuple[_T, ...]) -> Callable[[], None]:
        """Defer delivery until all related collections have been committed."""
        with self._lock:
            self._items = items
            listeners = tuple(self._listeners)
        return lambda: _notify(listeners, items)

    def publish(self, items: tuple[_T, ...]) -> None:
        deliver = self.store(items)
        deliver()


class WaveLinkState:
    """The service loop is the only writer. Listeners can read from any thread."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.channels = Snapshot[ChannelState](self._lock)
        self.mixes = Snapshot[MixState](self._lock)
        self.outputs = Snapshot[OutputState](self._lock)
        self.channel_meters = MeterListeners[[str, str | None, float]]()
        self.mix_meters = MeterListeners[[str, float]]()
        self.output_meters = MeterListeners[[str, float]]()

    def replace_mixes(self, mixes: tuple[MixState, ...]) -> None:
        metadata = {mix.id: mix for mix in mixes}
        current = self.channels.current
        channels = tuple(
            replace(
                channel,
                mixes=tuple(with_mix_metadata(item, metadata) for item in channel.mixes),
            )
            for channel in current
        )
        with self._lock:
            send_mixes = self.mixes.store(mixes)
            send_channels = self.channels.store(channels) if channels != current else None
        send_mixes()
        if send_channels is not None:
            send_channels()

    def update_channel(self, channel: ChannelState) -> None:
        channels = {item.id: item for item in self.channels.current}
        channels[channel.id] = channel
        self.channels.publish(tuple(channels.values()))

    def update_mix(self, mix: MixState) -> None:
        mixes = {item.id: item for item in self.mixes.current}
        previous = mixes.get(mix.id)
        mixes[mix.id] = mix
        if previous is not None and (previous.name, previous.image, previous.image_name) == (
            mix.name,
            mix.image,
            mix.image_name,
        ):
            self.mixes.publish(tuple(mixes.values()))
        else:
            self.replace_mixes(tuple(mixes.values()))

    def update_channel_mix(self, channel_id: str, mix: ChannelMixState) -> None:
        channel = self.channel(channel_id)
        mixes = tuple(mix if item.id == mix.id else item for item in channel.mixes)
        self.update_channel(replace(channel, mixes=mixes))

    def update_output(self, output: OutputState) -> None:
        self.merge_outputs((output,))

    def merge_outputs(self, updated: tuple[OutputState, ...]) -> None:
        outputs = {(item.device_id, item.output_id): item for item in self.outputs.current}
        for item in updated:
            outputs[item.device_id, item.output_id] = item
        self.outputs.publish(tuple(outputs.values()))

    def channel(self, channel_id: str) -> ChannelState:
        for channel in self.channels.current:
            if channel.id == channel_id:
                return channel
        raise LookupError(f"Wave Link channel not found: {channel_id}")

    def channel_mix(self, channel_id: str, mix_id: str) -> ChannelMixState:
        for mix in self.channel(channel_id).mixes:
            if mix.id == mix_id:
                return mix
        raise LookupError(f"Wave Link mix {mix_id} is not available for channel {channel_id}")

    def mix(self, mix_id: str) -> MixState:
        for mix in self.mixes.current:
            if mix.id == mix_id:
                return mix
        raise LookupError(f"Wave Link mix not found: {mix_id}")

    def output(self, device_id: str, output_id: str) -> OutputState:
        for output in self.outputs.current:
            if output.device_id == device_id and output.output_id == output_id:
                return output
        raise LookupError(f"Wave Link output not found: {device_id}/{output_id}")
