"""Closing decisions, first-open anchoring and bear-regime lockouts."""
import unittest

import numpy as np
import pandas as pd

import indicators as ta


class StagedEntryTests(unittest.TestCase):
    config = ta.StagedEntryConfig(lookback=3, slope_days=1, breakout_days=2)

    def apply(self, closes, *, opens=None, sma=None, bull=None, base=None, rsi=None):
        n = len(closes)
        return ta.staged_entry(
            pd.Series(closes, dtype=float),
            pd.Series(opens if opens is not None else closes, dtype=float),
            pd.Series(sma if sma is not None else range(n), dtype=float),
            pd.Series(bull if bull is not None else [False] * n),
            base if base is not None else [.15] * n, self.config,
            rsi=None if rsi is None else pd.Series(rsi, dtype=float))

    def test_daily_add_uses_unrounded_rsi_and_never_stacks_or_cuts(self):
        base = [0, 0, .15, .15, .40, .45, .50, .75, 1.50, .15, .15]
        rsi = [35, 34, 35, 35.001, 34, 34, 34, 34, 34, np.nan, 20]
        result = self.apply([100] * len(base), base=base, rsi=rsi,
                            bull=[False] * (len(base) - 1) + [True])
        self.assertEqual(result.staged_target.tolist(), base)
        self.assertEqual(result.target.tolist(), [.15, .15, .30, .15, .50, .50,
                                                   .50, .75, 1.50, .15, .15])
        self.assertEqual(result.rsi_add.tolist(), [.15, .15, .15, 0, .10, .05, 0, 0, 0, 0, 0])
        self.assertTrue(result.stop.isna().all())

    def test_no_add_before_qqq_listing_or_sma_or_with_misaligned_rsi(self):
        result = self.apply([100] * 3, opens=[np.nan, 100, 100], sma=[98, np.nan, 99],
                            rsi=[30] * 3)
        self.assertEqual(result.rsi_add.tolist(), [0, 0, .15])
        with self.assertRaisesRegex(ValueError, 'RSI'):
            self.apply([100, 100], rsi=pd.Series([30, 30], index=[1, 0]))

    def test_price_stop_alone_or_with_slope_failure_blocks_both_until_reset(self):
        for slope in (4, 2):
            with self.subTest(slope=slope):
                result = self.apply([100, 100, 80, 92, 88, 100, 99],
                                    opens=[100, 100, 80, 100, 90, 89, 100],
                                    sma=[1, 2, 3, slope, 5, 6, 7], rsi=[30] * 7,
                                    bull=[False] * 5 + [True, False])
                self.assertEqual(result.staged_target.iloc[2], .25)
                self.assertEqual(result.price_stopped.tolist(), [False] * 3 + [True] * 2 + [False] * 2)
                self.assertEqual(result.target.tolist()[2:], [.40, .15, .15, .15, .30])

    def test_slope_only_blocks_staged_floor_but_allows_temporary_add(self):
        result = self.apply([100, 100, 80, 79, 75], sma=[1, 2, 3, 2, 4], rsi=[30] * 5)
        self.assertEqual(result.state.tolist()[2:], ['first', 'blocked', 'blocked'])
        self.assertFalse(result.price_stopped.any())
        self.assertEqual(result.target.tolist()[2:], [.40, .30, .30])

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
