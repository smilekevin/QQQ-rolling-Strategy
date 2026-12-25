"""Verify cap semantics and full signal/execution parity across all four entrypoints."""
import ast
from contextlib import ExitStack
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import indicators as ta


ROOT = Path(__file__).resolve().parents[1]


def load_prefix(filename, marker, prices, *, argv=(), **overrides):
    tree = ast.parse((ROOT / filename).read_text().split(marker)[0])
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in overrides:
                    node.value = ast.Constant(overrides[target.id])
    ast.fix_missing_locations(tree)
    namespace = {'__file__': str(ROOT / filename)}
    fake_yf = types.ModuleType('yfinance')

    def download(ticker, **kwargs):
        if ticker == '^VIX':
            return pd.DataFrame({'Close': prices.vix})
        return pd.DataFrame({'Open': prices.qopen, 'Close': prices.signal_close,
                             'High': prices.signal_high, 'Low': prices.signal_low})

    fake_yf.download = download
    with ExitStack() as stack:
        stack.enter_context(patch('pandas.read_csv', return_value=prices.copy()))
        stack.enter_context(patch('os.path.exists', return_value=True))
        stack.enter_context(patch.dict(sys.modules, {'yfinance': fake_yf}))
        stack.enter_context(patch.object(sys, 'argv', [filename, *argv]))
        exec(compile(tree, str(ROOT / filename), 'exec'), namespace)
    return namespace


def fixture_prices():
    # Include sustained extension, brief crossings, bear exits and recovery.
    returns = np.concatenate([
        np.full(300, .0002), np.full(230, .003), np.full(160, -.004),
        np.full(240, .0025), np.full(170, -.002), np.full(300, .0015),
    ])
    returns += .004 * np.sin(np.arange(len(returns)) * .7)
    close = pd.Series(100 * np.cumprod(1 + returns),
                      index=pd.bdate_range('1997-01-02', periods=len(returns)))
    overnight = pd.Series(.0001, index=close.index)
    daily = close.pct_change()
    qld_daily = 2 * daily - .0001
    frame = pd.DataFrame({
        'qopen': close.shift(1)*(1+overnight), 'signal_close': close, 'signal_high': close * 1.01,
        'signal_low': close * .99, 'qqq_ret': daily, 'qld_ret': qld_daily,
        'qqq_overnight_ret': overnight,
        'qqq_intraday_ret': (1 + daily) / (1 + overnight) - 1,
        'qld_overnight_ret': 2 * overnight,
        'qld_intraday_ret': (1 + qld_daily) / (1 + 2 * overnight) - 1,
        'irx': 4., 'vix': 25.,
    })
    frame.loc[frame.index[:252], ['qqq_overnight_ret', 'qqq_intraday_ret',
                                 'qld_overnight_ret', 'qld_intraday_ret']] = np.nan
    frame.loc[frame.index[:252], 'qopen'] = np.nan
    return frame


class ExtensionCapTests(unittest.TestCase):
    def test_scenario_bands_match_next_close_and_skip_holiday(self):
        data = fixture_prices().iloc[:340].copy()
        data.index = pd.bdate_range(end='2025-07-03', periods=len(data))
        bt = load_prefix('2_backtest.py', '# 基准', data)
        result = bt['next_session_scenarios']()
        self.assertEqual(result['signal_date'], '2025-07-07')
        self.assertEqual(result['execution_date'], '2025-07-08')
        self.assertEqual(bt['e_exec'][-1], 1.5)
        bands = result['bands']
        self.assertEqual({b['exp'] for b in bands}, {1.5, 1.0})
        self.assertTrue(bands[-1]['capped'])
        self.assertEqual(bands[-1]['exp'], 1.0)
        for left, right in zip(bands, bands[1:]):
            self.assertAlmostEqual(left['high'] + .01, right['low'])
        opening = data.signal_close.iloc[-1]
        for band in bands:
            for price in (band['low'], band['high']):
                replay = data.copy()
                replay.loc[pd.Timestamp(result['signal_date'])] = replay.iloc[-1]
                replay.loc[replay.index[-1], ['signal_close', 'signal_high', 'signal_low', 'qopen']] = [
                    price, max(price, opening), min(price, opening), opening]
                actual = load_prefix('2_backtest.py', '# 基准', replay)
                self.assertEqual(band['exp'], actual['e_exec'][-1])
                self.assertEqual(band['tier'], actual['DEC'].iloc[-1])
        pd.testing.assert_frame_equal(bt['df'], data)

    def test_strict_thresholds_and_buffer_memory(self):
        px = pd.Series([114., 115., 115.01, 114., 110.01, 110., 114., 116.])
        sma = pd.Series(100., index=px.index)
        state = ta.overextension_latch(px, sma, .15, .10)
        self.assertEqual(state.tolist(), [False, False, True, True, True, False, False, True])
        # The same 14% extension permits leverage before entry and caps it afterward.
        self.assertFalse(state.iloc[0])
        self.assertTrue(state.iloc[3])
        pd.testing.assert_series_equal(
            ta.overextension_latch(px.iloc[:5], sma.iloc[:5], .15, .10), state.iloc[:5])

    def test_warmup_and_rising_average_release(self):
        px = pd.Series([120., 120., 120., 120., 120.])
        sma = pd.Series([np.nan, np.nan, 100., 105., 110.])
        self.assertEqual(ta.overextension_latch(px, sma, .15, .10).tolist(),
                         [False, False, True, True, False])
        with self.assertRaises(ValueError):
            ta.overextension_latch(px, sma, .10, .15)

    def test_cap_after_volatility_scaling_preserves_protective_exits(self):
        self.assertEqual(ta.cap_overextension(1.5, False), 1.5)
        self.assertEqual(ta.cap_overextension(1.5, True), 1.)
        self.assertEqual(ta.cap_overextension(1.2, True), 1.)
        # It must not reduce the base to 1x and then multiply by volatility.
        self.assertEqual(ta.cap_overextension(.8, True), .8)
        self.assertEqual(ta.cap_overextension(.15, True), .15)
        self.assertEqual(ta.cap_overextension(0., True), 0.)
        np.testing.assert_array_equal(
            ta.cap_overextension(np.array([1.5, 1.2, .75]), [False, True, True]),
            [1.5, 1., .75])

    def test_fast_cut_and_confirmed_restoration(self):
        # A single hot close cuts 1.5x to 1x. Even immediate latch release
        # cannot restore the stale 1.5x state before three new signatures.
        values = [30, 30, 20, 30, 30, 30]
        active = [False, False, True, False, False, False]
        self.assertEqual(ta.confirm_exposure(values, 3, active),
                         [30, 30, 20, 20, 20, 30])
        self.assertEqual(ta.confirm_exposure(values[:4], 3, active[:4]),
                         ta.confirm_exposure(values, 3, active)[:4])
        # In the buffer, a separate three-day reduction below 1x still works.
        self.assertEqual(ta.confirm_exposure([30, 30, 10, 10, 10], 3,
                                            [False, False, True, True, True]),
                         [30, 30, 20, 20, 10])
        # The fast cap never increases an already protective allocation.
        self.assertEqual(ta.confirm_exposure([10, 10, 16, 16, 16], 3,
                                            [False, False, True, True, True]),
                         [10, 10, 10, 10, 16])
        self.assertEqual(ta.confirm_exposure([30, 20, 20, 20], 3),
                         [30, 30, 30, 20])
        with self.assertRaises(ValueError):
            ta.confirm_exposure([30, 20], 3, [True])

    def test_full_history_entrypoint_parity_and_confirmation(self):
        data = fixture_prices()
        bt = load_prefix('2_backtest.py', '# 基准', data)
        old = load_prefix('2_backtest.py', '# 基准', data,
                          EXTENSION_THRESHOLD=float('inf'))
        daily = load_prefix('daily_check.py', 'def comp(e)', data)
        opt = load_prefix('opt.py', '\nbase_ind = indicators()', data)
        abl = load_prefix('ablation.py', '\nconfigs = [', data)

        old_raw = old['W'].q + 2 * old['W'].l
        raw = bt['W'].q + 2 * bt['W'].l
        extension = data.signal_close / bt['sma'] - 1
        active = False
        reference = []
        for gap in extension:
            if not np.isfinite(gap) or gap <= .10:
                active = False
            elif gap > .15:
                active = True
            reference.append(active)
        expected = old_raw.mask(reference, old_raw.clip(upper=1.))
        np.testing.assert_allclose(raw, expected)
        self.assertTrue(any(reference[i] and .10 < gap <= .15
                            for i, gap in enumerate(extension)))
        self.assertGreater(int(((extension > .15) & (old_raw > 1.)).sum()), 20)
        np.testing.assert_allclose(daily['exp'], raw)
        np.testing.assert_allclose(daily['ded'] / 20., bt['base_target'])
        pd.testing.assert_frame_equal(daily['staged'], bt['staged'])
        expected_weights = bt['Wc']
        for weights in [opt['build'](opt['indicators']()), abl['build']()]:
            pd.testing.assert_frame_equal(weights.loc[expected_weights.index],
                                          expected_weights, check_dtype=False)
        # Other changes retain the original three-day filter without a hot flag.
        self.assertEqual(bt['confirm']([30, 30, 30, 20, 20, 30], 3),
                         [30, 30, 30, 30, 30, 30])
        self.assertEqual(bt['confirm']([30, 20, 20, 20, 30, 30, 30], 3),
                         [30, 30, 30, 20, 20, 20, 30])
        # Next-open execution keeps the full-history signal, then slices trades.
        confirmed = pd.Series(bt['e_exec'], index=data.index)
        pd.testing.assert_series_equal(
            expected_weights.q + 2 * expected_weights.l,
            confirmed.shift(1).loc[expected_weights.index], check_names=False)
        pd.testing.assert_series_equal(bt['DEC'], old['DEC'])
        for namespace, name in [(daily, 'EXTENSION_THRESHOLD'),
                                (opt, 'BASE_EXTENSION_THRESHOLD'),
                                (abl, 'EXTENSION_THRESHOLD')]:
            self.assertEqual(namespace[name], bt['EXTENSION_THRESHOLD'])
        for namespace, name in [(daily, 'EXTENSION_RELEASE'),
                                (opt, 'BASE_EXTENSION_RELEASE'), (abl, 'EXTENSION_RELEASE')]:
            self.assertEqual(namespace[name], bt['EXTENSION_RELEASE'])

    def test_staged_entry_and_exit_match_across_all_four_entrypoints(self):
        data = fixture_prices().iloc[:395].copy()
        close = 100 * 1.003 ** np.arange(len(data))
        close[350:365] = close[349] * .58
        close[365:375] = close[349] * .60
        close[375:] = close[349] * .51
        data['signal_close'] = close
        data['signal_high'], data['signal_low'] = close * 1.01, close * .99
        data['qopen'] = data.signal_close.shift().where(data.qopen.notna())
        bt = load_prefix('2_backtest.py', '# 基准', data)
        daily = load_prefix('daily_check.py', 'def comp(e)', data)
        opt = load_prefix('opt.py', '\nbase_ind = indicators()', data)
        abl = load_prefix('ablation.py', '\nconfigs = [', data)
        stages = bt['staged']
        self.assertTrue({'first', 'second', 'blocked'} <= set(stages.state))
        pd.testing.assert_frame_equal(stages, daily['staged'])
        weights = bt['Wc']
        prior = abl['build'](use_staged=False).loc[weights.index]
        np.testing.assert_allclose(prior.q + 2 * prior.l,
                                   pd.Series(bt['base_target'], index=data.index).shift().loc[weights.index])
        first = stages.index[stages.state == 'first'][0]
        v18 = abl['build'](use_rsi_add=False).loc[weights.index]
        pd.testing.assert_series_equal(v18.q + 2 * v18.l,
                                       stages.staged_target.shift().loc[weights.index], check_names=False)
        self.assertEqual(v18.loc[first:].q.iloc[1], .25)
        self.assertEqual(weights.loc[first:].q.iloc[1], .40)
        self.assertEqual(weights.loc[first:].l.max(), 0)
        pd.testing.assert_series_equal(weights.q + 2 * weights.l,
                                       stages.target.shift().loc[weights.index], check_names=False)
        for other in [opt['build'](opt['indicators']()), abl['build']()]:
            pd.testing.assert_frame_equal(other.loc[weights.index], weights, check_dtype=False)
        # Track the floor and the additional QQQ purchase separately.
        self.assertEqual(bt['base_target'][data.index.get_loc(first)], .15)
        signal = load_prefix('daily_check.py', 'def comp(e)', data.loc[:first])
        self.assertTrue(signal['stage_change'])
        self.assertTrue(signal['rsi_change'])
        self.assertEqual(signal['target'], .40)

        # At the first fill the projected close can stop both rules or retain both.
        before_fill = load_prefix('2_backtest.py', '# 基准', data.loc[:first])
        bands = before_fill['next_session_scenarios']()['bands']
        self.assertTrue(any(b['price_stopped'] for b in bands))
        self.assertTrue(any(b['staged'] and b['rsi_add'] == .15 for b in bands))
        for band in bands:
            if band['price_stopped']:
                self.assertFalse(band['staged'])
                self.assertEqual(band['rsi_add'], 0)
                self.assertEqual(band['exp'], .15)

    def test_cli_executes_five_point_add_and_exit_but_holds_between_them(self):
        data = fixture_prices().iloc[:320]
        signals = ta.compute(data.signal_close, data.signal_high, data.signal_low)
        # D with 22% volatility rounds to a 0.45x base. No staged floor.
        signals.loc[data.index[-8:], ['macro_bull', 'deep_bear', 'st_bull']] = False
        signals.loc[data.index[-8:], 'rvol'] = .22
        signals.loc[data.index[-8:], 'rsi'] = [40] * 5 + [35, 34, 35.01]
        for end, current, expected, changed in [(318, .45, .50, True), (319, .48, .50, False),
                                                 (320, .50, .45, True)]:
            with self.subTest(end=end), patch.object(ta, 'compute', return_value=signals.iloc[:end]), \
                    patch('builtins.print'):
                daily = load_prefix('daily_check.py', '# end of file', data.iloc[:end],
                                    argv=('--current', str(current)))
                self.assertEqual(daily['target'], expected)
                self.assertFalse(daily['stage_change'])
                self.assertIn('临时超卖仓位调整' if changed else '持有不动', daily['action'])

    def test_equal_thresholds_reproduce_previous_stateless_raw_cap(self):
        data = fixture_prices()
        previous = load_prefix('2_backtest.py', '# 基准', data, EXTENSION_RELEASE=.15)
        old = load_prefix('2_backtest.py', '# 基准', data,
                          EXTENSION_THRESHOLD=float('inf'))
        old_raw = old['W'].q + 2 * old['W'].l
        gap = data.signal_close / previous['sma'] - 1
        expected = old_raw.mask(gap > .15, old_raw.clip(upper=1.))
        np.testing.assert_allclose(previous['W'].q + 2 * previous['W'].l, expected)


if __name__ == '__main__':
    unittest.main()
