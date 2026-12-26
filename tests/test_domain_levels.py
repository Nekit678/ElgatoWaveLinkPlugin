from __future__ import annotations

import unittest

from wave_link_plugin_next.domain.levels import (
    adjust_level,
    fade_steps,
    validate_adjustment,
    validate_fade_seconds,
    validate_level,
)


class LevelValidationTests(unittest.TestCase):
    def test_accepts_inclusive_bounds(self) -> None:
        self.assertEqual(validate_level(0), 0.0)
        self.assertEqual(validate_level(1), 1.0)
        self.assertEqual(validate_adjustment(-1), -1.0)
        self.assertEqual(validate_adjustment(1), 1.0)
        self.assertEqual(validate_fade_seconds(0), 0.0)
        self.assertEqual(validate_fade_seconds(5), 5.0)

    def test_rejects_out_of_range_values(self) -> None:
        for level in (-0.01, 1.01):
            self.assertRaises(ValueError, validate_level, level)
        for duration in (-0.01, 5.01):
            self.assertRaises(ValueError, validate_fade_seconds, duration)

    def test_rejects_non_numbers_and_non_finite_numbers(self) -> None:
        for validate in (validate_level, validate_adjustment, validate_fade_seconds):
            for value in (True, False, "0.5", None):
                with self.subTest(validate=validate.__name__, value=value):
                    self.assertRaises(TypeError, validate, value)
            for number in (float("nan"), float("inf"), -float("inf")):
                with self.subTest(validate=validate.__name__, value=number):
                    self.assertRaises(ValueError, validate, number)


class AdjustLevelTests(unittest.TestCase):
    def test_adjustment_adds_percentage_points(self) -> None:
        self.assertAlmostEqual(adjust_level(0.7, 0.05), 0.75)
        self.assertAlmostEqual(adjust_level(0.7, -0.05), 0.65)
        self.assertEqual(adjust_level(0.7, 0), 0.7)

    def test_clamps_the_result_at_both_ends(self) -> None:
        self.assertEqual(adjust_level(0.02, -0.05), 0.0)
        self.assertEqual(adjust_level(0.98, 0.05), 1.0)
        self.assertEqual(adjust_level(0.5, -1), 0.0)
        self.assertEqual(adjust_level(0.5, 1), 1.0)

    def test_rejects_invalid_inputs_before_clamping(self) -> None:
        self.assertRaises(ValueError, adjust_level, 1.1, -0.5)
        self.assertRaises(TypeError, adjust_level, 0.5, True)
        for adjustment in (-1.01, 1.01, float("nan"), float("inf")):
            self.assertRaises(ValueError, adjust_level, 0.5, adjustment)


class FadeStepsTests(unittest.TestCase):
    def test_zero_duration_or_same_level_requires_one_immediate_write(self) -> None:
        self.assertEqual(fade_steps(0.8, 0.2, 0), ((0.0, 0.2),))
        self.assertEqual(fade_steps(0.8, 0.8, 5), ((0.0, 0.8),))

    def test_short_fade_waits_for_the_requested_duration(self) -> None:
        self.assertEqual(fade_steps(0.8, 0.2, 0.05), ((0.05, 0.2),))

    def test_decreasing_fade_has_even_steps(self) -> None:
        self.assertEqual(fade_steps(0.8, 0.6, 0.2), ((0.1, 0.7), (0.1, 0.6)))

    def test_partial_interval_is_distributed_across_steps(self) -> None:
        steps = fade_steps(0.0, 0.75, 0.25)
        self.assertEqual(steps, ((0.25 / 3, 0.25), (0.25 / 3, 0.5), (0.25 / 3, 0.75)))

    def test_longest_fade_has_fifty_steps(self) -> None:
        steps = fade_steps(0.0, 1.0, 5.0)
        self.assertEqual(len(steps), 50)
        for index, (delay, level) in enumerate(steps, start=1):
            self.assertEqual(delay, 0.1)
            self.assertAlmostEqual(level, index / 50)

    def test_last_step_uses_exact_target_despite_rounding(self) -> None:
        self.assertEqual(fade_steps(0.4, 0.0, 0.3)[-1][1], 0.0)
        self.assertEqual(fade_steps(0.8, 0.1, 0.2)[-1][1], 0.1)

    def test_immediate_writes_still_validate_every_argument(self) -> None:
        self.assertRaises(ValueError, fade_steps, -0.1, 0.5, 0)
        self.assertRaises(ValueError, fade_steps, 0.5, 1.1, 0)
        self.assertRaises(ValueError, fade_steps, 0.5, 0.5, 5.1)
        self.assertRaises(TypeError, fade_steps, 0.5, 0.5, False)
