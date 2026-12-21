"""Closing decisions, first-open anchoring and bear-regime lockouts."""
import unittest

import numpy as np
import pandas as pd

import indicators as ta


class StagedEntryTests(unittest.TestCase):
    config = ta.StagedEntryConfig(lookback=3, slope_days=1, breakout_days=2)

    def apply(self, closes, *, opens=None, sma=None, bull=None, base=None):
        n = len(closes)
        return ta.staged_entry(
            pd.Series(closes, dtype=float),
            pd.Series(opens if opens is not None else closes, dtype=float),
            pd.Series(sma if sma is not None else range(n), dtype=float),
            pd.Series(bull if bull is not None else [False] * n),
            base if base is not None else [.15] * n, self.config)

    def test_wait_for_binding_floor_and_fill_before_breakout(self):
        closes = [100, 100, 80, 81, 81, 82, 83, 84]
        inputs = dict(opens=[100, 100, 80, 81, 85, 86, 87, 88],
                      base=[1., 1., .25, .15, .15, .15, .75, .15])
        result = self.apply(closes, **inputs)
        # The alert persists even after the drawdown shrinks. A tie is no breakout.
        self.assertEqual(result.state.tolist(), ['off', 'off', 'watch', 'first',
                                                 'first', 'second', 'second', 'second'])
        self.assertEqual(result.target.tolist(), [1., 1., .25, .25, .25, .50, .75, .50])
        self.assertTrue(result.stop.iloc[:4].isna().all())
        np.testing.assert_allclose(result.stop.iloc[4:], 85 * .92)
        for end in range(1, len(closes)):
            prefix = self.apply(closes[:end], **{k: v[:end] for k, v in inputs.items()})
            pd.testing.assert_frame_equal(prefix, result.iloc[:end])

    def test_stop_beats_breakout_at_exact_bound_and_locks_until_bull(self):
        result = self.apply([100, 100, 80, 79, 92, 70, 100, 80],
                            opens=[100, 100, 80, 85, 100, 70, 100, 80],
                            base=[.15, .15, .25, .15, .15, 0, 1.30, 0],
                            bull=[False] * 6 + [True, False])
        self.assertEqual(result.state.tolist()[3:], ['first', 'blocked', 'blocked', 'off', 'first'])
        self.assertEqual(result.target.tolist()[3:], [.25, .15, 0, 1.30, .25])

    def test_second_stage_keeps_first_stop_and_original_floor(self):
        result = self.apply([100, 100, 80, 80, 81, 77, 73, 71],
                            opens=[100, 100, 80, 80, 80, 90, 77, 73])
        self.assertEqual(result.state.tolist()[4:], ['second', 'second', 'blocked', 'blocked'])
        self.assertEqual(result.target.tolist()[4:], [.50, .50, .15, .15])

    def test_slope_veto_and_exit_even_if_slope_recovers(self):
        for sma, expected in [([1, 2, 2, 3, 4], 'blocked'), ([1, 2, 3, 2, 4], 'first')]:
            result = self.apply([100, 100, 80, 79, 75], sma=sma)
            self.assertEqual(result.state.tolist()[2:], [expected, 'blocked', 'blocked'])

    def test_no_synthetic_fills_or_missing_entry_open(self):
        result = self.apply([100, 100, 80, 80], opens=[np.nan] * 3 + [81])
        self.assertEqual(result.state.tolist(), ['off', 'off', 'off', 'first'])
        with self.assertRaisesRegex(ValueError, 'entry open'):
            self.apply([100, 100, 80, 81], opens=[100, 100, 80, np.nan])


if __name__ == '__main__':
    unittest.main()
