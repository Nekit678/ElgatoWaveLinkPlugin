"""Pure calculations for normalized volume levels and linear fades."""

from __future__ import annotations

from math import ceil

_FADE_INTERVAL_SECONDS = 0.1


def _number_in_range(value: float, name: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum:g} and {maximum:g}")
    return float(value)


def validate_level(value: float) -> float:
    """Return a normalized volume level in the inclusive range 0 to 1."""
    return _number_in_range(value, "level", 0.0, 1.0)


def validate_fade_seconds(value: float) -> float:
    """Return a fade duration in the inclusive range 0 to 5 seconds."""
    return _number_in_range(value, "fade_seconds", 0.0, 5.0)


def validate_adjustment(value: float) -> float:
    """Return a signed change of up to one full scale."""
    return _number_in_range(value, "adjustment", -1.0, 1.0)


def adjust_level(current: float, adjustment: float) -> float:
    """Apply a signed change of up to one full scale and clamp the result."""
    current = validate_level(current)
    adjustment = validate_adjustment(adjustment)
    return max(0.0, min(1.0, current + adjustment))


def fade_steps(
    current: float,
    target: float,
    duration: float,
) -> tuple[tuple[float, float], ...]:
    """Return (delay in seconds before the write, level) pairs for a linear fade."""
    current = validate_level(current)
    target = validate_level(target)
    duration = validate_fade_seconds(duration)
    if duration == 0.0 or current == target:
        return ((0.0, target),)

    count = ceil(duration / _FADE_INTERVAL_SECONDS)
    interval = duration / count
    delta = target - current
    steps = [(interval, current + delta * index / count) for index in range(1, count)]
    # Interpolation can round a final target of zero to a negative level.
    steps.append((interval, target))
    return tuple(steps)
