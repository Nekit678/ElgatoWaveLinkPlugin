"""Order audio commands and interrupt fades independently for each target."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Literal, TypeAlias, TypeVar
from weakref import WeakValueDictionary

from ..domain.levels import (
    adjust_level,
    fade_steps,
    validate_adjustment,
    validate_fade_seconds,
    validate_level,
)
from ..domain.models import ChannelMixState, ChannelState, MixState, OutputState

ControlTarget: TypeAlias = (
    tuple[Literal["channel", "mix"], str] | tuple[Literal["channel_mix", "output"], str, str]
)
_State = TypeVar("_State", bound=ChannelState | ChannelMixState | MixState | OutputState)


class LevelControls:
    """Share one instance across actions on the service event loop.

    The service supplies a fresh read and a write bound to the same target.
    Each write publishes and returns the confirmed state, or raises on failure.
    """

    def __init__(self, *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._sleep = sleep
        # Only active commands and waiters need to retain a target's lock.
        self._locks: WeakValueDictionary[ControlTarget, asyncio.Lock] = WeakValueDictionary()
        self._fades: dict[ControlTarget, asyncio.Task[object]] = {}

    async def toggle_mute(
        self,
        target: ControlTarget,
        *,
        read: Callable[[], Awaitable[_State]],
        write: Callable[[bool], Awaitable[_State]],
    ) -> _State:
        async with self._operation(target):
            current = await read()
            return await write(not current.is_muted)

    async def adjust_level(
        self,
        target: ControlTarget,
        adjustment: float,
        *,
        read: Callable[[], Awaitable[_State]],
        write: Callable[[float], Awaitable[_State]],
    ) -> _State:
        adjustment = validate_adjustment(adjustment)
        async with self._operation(target):
            current = await read()
            return await write(adjust_level(current.level, adjustment))

    async def set_level(
        self,
        target: ControlTarget,
        level: float,
        fade_seconds: float = 0.0,
        *,
        read: Callable[[], Awaitable[_State]],
        write: Callable[[float], Awaitable[_State]],
    ) -> _State:
        level = validate_level(level)
        fade_seconds = validate_fade_seconds(fade_seconds)
        async with self._operation(target, fade=fade_seconds > 0):
            state = await read()
            for delay, value in fade_steps(state.level, level, fade_seconds):
                if delay:
                    await self._sleep(delay)
                state = await write(value)
            return state

    @asynccontextmanager
    async def _operation(self, target: ControlTarget, *, fade: bool = False) -> AsyncIterator[None]:
        task = asyncio.current_task()
        if task is None:
            raise RuntimeError("Audio commands require an asyncio task")

        lock = self._locks.setdefault(target, asyncio.Lock())
        # A newer command must be able to cancel even a fade waiting for the lock.
        previous = self._fades.pop(target, None)
        if previous is not None and previous is not task:
            previous.cancel()
        if fade:
            self._fades[target] = task
        try:
            async with lock:
                yield
        finally:
            if self._fades.get(target) is task:
                del self._fades[target]
