# QQQ / QLD Dynamic Allocation — Backtest and Reporting Pipeline

A strategy that uses technical indicators (MACD / RSI / Supertrend + a 250-day trend gate) to switch dynamically between **cash → a small QQQ allocation → all QQQ → QQQ+QLD (maximum target 1.5x)**, with a full historical backtest and an interactive HTML report.

**V1.9.0 candidate** temporarily adds up to 15 percentage points of QQQ in a bearish regime when RSI(14) ≤ 35. The V1.8.0 staged price stop takes priority. The six decision tiers and base confirmation rules stay unchanged.

---

## 1. Files

| File | Purpose | Output |
|---|---|---|
| `1_prepare_data.py` | Download ^NDX/QQQ/QLD/^IRX/^VIX, warm up indicators with NDX and synthesize pre-2006 QLD | `prices.csv` |
| `indicators.py` | Shared indicators (MACD/RSI/Supertrend/regime gate), decision tiers, warm-up, panic observation and both QQQ additions | — |
| `execution.py` | Shared T+1 opening execution engine, reused by backtesting, optimization and ablation | — |
| `2_backtest.py` | Calculate indicators, run the V1.9.0 backtest and export results | `results.json` |
| `3_generate_report.py` | Generate data for the fixed interactive HTML shell | `report_data.js` |
| `_headers` | Cloudflare static-asset cache rules to keep the HTML shell and daily data in sync | — |
| `daily_check.py` | Calculate the post-close target exposure and suggest holding or rebalancing | Terminal output |
| `ablation.py` | Compare V1.9.0, V1.8.0, V1.7.0 and individual indicator removals | Terminal output |
| `README.md` | This guide | — |

> `opt.py` is an optional parameter-robustness and training/validation script; see Section 5.

Historical research reports are indexed in [`research/`](./research/README.md), covering strategy reassessment, cross-asset allocation, market breadth, momentum and QLD exposure windows. Each report retains its own data cutoff. The final V1.7.0 choice on 2026-10-16 is SMA250 15%/10% hysteresis with fast overheat cuts and confirmed restoration; other research candidates remain unadopted.

## 2. Running the pipeline

```bash
# Install dependencies once
pip install -r requirements.txt

# Run in order; all three scripts write beside their source files
python 1_prepare_data.py      # Download market data; approximately 10 seconds
python 2_backtest.py          # Backtest; approximately 5 seconds; print metrics
python 3_generate_report.py   # Generate report_data.js (daily data; not committed)

# Open the report
open qqq_qld_report.html      # macOS; double-click the file on Windows
```

Rerun these three steps to refresh the latest trading day. `qqq_qld_report.html` is a fixed page shell; daily data lives in the gitignored `report_data.js`, alongside the ignored `prices.csv` and `results.json`. Deploy `_headers` with the HTML so browsers and Cloudflare revalidate daily data. The page generates an hourly Shanghai-time cache key, `report_data.js?v=1.9.0-YYYY-MM-DD-HH`. The HTML does not need an hourly update; keep the `1.9.0` cache version synchronized when the report version changes.

The report defaults to English. On a first visit, a browser whose first preferred language is Traditional Chinese (`zh-TW`, `zh-HK`, `zh-MO`, `zh-Hant*`) sees Traditional Chinese (`zh-TW`), while other Chinese variants (`zh`, `zh-CN`, `zh-SG`, `zh-Hans*`) see Simplified Chinese (`zh-CN`). The **EN / 简中 / 繁中 switch at the top right** changes the whole report, including charts, tooltips, live indicators and explanatory text. A manual choice is remembered in local storage and takes priority on later visits. Switching languages preserves the selected periods and chart ranges. When storage is unavailable, the switch still works for the current page.

See [`CLOUDFLARE_DEPLOY.md`](./CLOUDFLARE_DEPLOY.md) for daily updates. [GitHub Actions](./.github/workflows/update-report.yml) POSTs a Workers Builds Deploy Hook at 06:30 Beijing time Tuesday–Saturday (`30 22 * * 1-5` UTC), with a manual Run workflow option. Add one repository Actions Secret, `DEPLOY_HOOK_URL`, targeting this Worker's `main` branch. Cloudflare downloads prices, builds and deploys; inspect its Builds logs for the final result. Actions success only confirms the build request was accepted. After a successful manual request and Cloudflare deployment, remove the old Worker Cron and runtime Hook variable, keeping the Deploy Hook itself. Cloudflare push deployments, PR previews, `bash build_cloudflare.sh`, `npm run deploy` and `wrangler.jsonc` stay in place. Scheduled starts may be delayed by GitHub; strategy rules are unchanged.

### Next session scenarios

Below the current allocation, the report groups hypothetical QQQ adjusted closes by decision tier and final target. Each row compares the following open's target with the already scheduled next-open target. A tier change alone can leave the allocation unchanged. Weights show target allocations. Actual holdings drift between trades.

The scan covers ±15% from the latest close in 0.1 percentage point steps and refines visible transitions to the nearest cent. Very narrow bands may be missed. Each scenario assumes a flat open and uses the open and close as the bar extremes. A different first fill can change the staged stop. Scenarios are independent and excluded from historical results.

## 3. Strategy logic (V1.9.0)

**Signals are generated at the close of T and executed at the T+1 open, without look-ahead.** Existing holdings first absorb overnight returns; the portfolio rebalances at the open, then new holdings earn intraday returns.

The report separately marks **RSI(14)≤25 and VIX≥30** as extreme panic. This observes current and historical sentiment only; it never enters allocation, confirmation, deadband or rebalancing calculations.

1. **Macro gate with hysteresis**: exit the bullish regime below the **250-day moving average**. Once bearish, require a move **1%** above the average to turn bullish again, filtering false breakouts near the average.
2. **Bearish regime**:
   - **Deep bear**: price **4%** below the 250-day average, MACD line < 0 and bearish Supertrend → default **100% cash**, earning short-term Treasury interest.
   - **RSI(14)≤25** activates an oversold-floor latch in the bearish macro regime. Thereafter retain at least **0.15x QQQ** until the macro regime turns bullish. The floor is unleveraged; it is labeled F in a deep-bear state.
   - Without deep-bear conditions, **bullish Supertrend and MACD histogram > 0** → **reversal-recovery R: base 0.75x, then volatility scaling**. Deep-bear conditions have priority, so R cannot override E/F.
   - Otherwise use **mild-pullback D: base 0.5x (QQQ+cash), then volatility scaling**. Since V1.3, greater turbulence reduces exposure toward cash; actual exposure is approximately 0.15–0.5x.
3. **Bullish regime**: momentum score (0–4) = `bullish Supertrend + positive MACD histogram + positive MACD line + RSI>50`.
   - 0–2 points → **all QQQ (1.0x)**; 3–4 → **QQQ+QLD (1.5x)**.
   - **The highest base tier is 1.5x** (`MAX_EXPOSURE=1.5`). The former all-QLD 2x tier was removed after tests found no useful risk premium and no material return cost from removal.
   - 1.5x also requires **leverage eligibility**: a rising 250-day average **and** 20-day annualized volatility < 40%.
4. **Volatility targeting (core risk control)**: raw net exposure = tier exposure × `min(1.0, 20% / 20-day realized annualized volatility)`. The default target range is 0–1.5x; scaling only reduces exposure. Volatility spikes automatically cut leverage, which is central to reducing drawdowns.
5. **Overextension cap (V1.7.0):** a close strictly above `SMA250 × 1.15` activates a restriction latch; release only at or below `SMA250 × 1.10`. Keep the previous state in between. Cap the volatility-scaled raw target at 1x without raising lower targets. The overheat reduction to at most 1x bypasses three-day confirmation by updating confirmation state itself. Restoring leverage and making other base changes require three identical rounded signatures. The base filters precede staged entry. Release permits leverage under the original rules; it never forces 1.5x. B/C tiers and leverage eligibility are unchanged.
6. **Base filters** round exposure to 0.05x steps. Except for the fast overheat cut, require three consecutive identical rounded targets. Keep the previous base target until the new confirmed value differs by at least 0.15x.
7. **Staged QQQ entry (V1.8.0)** uses cash after the base filters. It can only raise a target and it never buys QLD.
   - In a bearish regime, start watching at the first close at least 20% below the highest of the last 252 closes, including today. From that day onward, SMA250 must stay strictly above its level 20 sessions earlier. A rebound inside the 20% threshold leaves the watch active.
   - When the filtered base target first falls below 0.25x, raise it to 0.25x for the next open. Starting at the close of the fill day, a close strictly above the previous ten closes raises the floor to 0.50x. Higher base targets still apply.
   - A failed slope test, even on the alert day, or a close at or below 92% of the **first adjusted entry open** disables the floor for the rest of the bearish regime. Exit takes priority over a breakout. A bullish regime clears all staged state. The original RSI ≤ 25 latch can still hold QQQ.
   - Apply no second confirmation or deadband. All target changes trade at the next open. An overnight gap can turn the 8% closing trigger into a larger loss.
8. **Temporary QQQ addition (V1.9.0)** uses the daily target after the staged floor. In a bearish regime with full-precision RSI(14) ≤ 35 and a target below 0.50x, use cash to raise it by 0.15x, capped at 0.50x. Examples include 0 → 0.15x, 0.25x → 0.40x and 0.45x → 0.50x. Leave higher targets unchanged.
   - Recalculate at each close, including when the base strategy is in cash. The addition expires when the condition ends. It never compounds, buys QLD, changes the RSI ≤ 25 latch or feeds back into confirmation. Apply changes at the next open with no second deadband.
   - A staged **price stop** blocks the addition from that close until the macro regime turns bullish, even if the slope fails on the same close. A slope failure alone disables only the staged floor. A standalone RSI addition has no separate stop.
9. **Opening execution** charges 5 bp per side on actual trades. Cash earns ^IRX interest. Weights drift while the final target stays unchanged.

Volatility scaling makes actual net exposure **continuous from 0 (cash) to a 1.5x target**. The six B/C/R/D/F/E decision tiers alone do not describe the actual holdings.

## 4. Backtest results (1999-03 onward, including costs)

### Temporary RSI addition compared with V1.8.0

The same 6,992 trading sessions from **1999-03-11 through 2026-12-24** use next-open execution, 5 bp per side, daily ^IRX and drifting weights between target changes. QLD is synthetic before its listing. Subperiods rebase at the first close. Run `python ablation.py` on the same `prices.csv` to compare V1.9, V1.8 and V1.7 for the full period, actual QLD and 2020 onward. Refreshing prices can change these figures.

| Period | V1.8 CAGR | V1.9 CAGR | V1.8 max drawdown | V1.9 max drawdown |
|---|---:|---:|---:|---:|
| Full history | 15.52% | 15.96% | −22.66% | −22.44% |
| Actual QLD from 2006-06-22 | 18.19% | 18.70% | −22.50% | −22.44% |
| From 2010 | 19.02% | 19.32% | −22.44% | −22.44% |
| From 2020 | 19.57% | 20.21% | −22.44% | −22.44% |
| Last five years | 16.23% | 17.10% | −18.19% | −18.83% |

The addition raised 116 opening targets across 45 runs, including 63 days when the strategy would have stayed fully in cash. Rebalances increased from 330 to 407 and annual one-way turnover rose from 6.98x to 7.35x. Full-period Sharpe rose from 0.9025 to 0.9206. The table counts trading sessions from a common portfolio peak to the first close back at that level.

| Peak date | V1.8 drawdown | V1.9 drawdown | V1.8 recovery | V1.9 recovery |
|---|---:|---:|---:|---:|
| 2000-03-27 | −22.66% | −21.51% | 865 | 861 |
| 2007-10-31 | −22.50% | −20.10% | 510 | 468 |
| 2020-02-19 | −22.44% | −22.44% | 99 | 99 |
| 2021-11-19 | −15.96% | −13.57% | 379 | 373 |
| 2025-02-19 | −18.19% | −18.83% | 102 | 102 |

**Selection risk.** We compared several ways to re-enter the market and added the price-stop guard after examining the historical episodes. Only October 2000 triggered that guard. About 88% of the incremental log return since 2019 came from 2022. The 2025 decline deepened, and the extra trades increase sensitivity to execution costs. This analysis has no untouched validation period.

### Staged entry compared with V1.7.0

Run `python ablation.py` after preparing prices to compare both versions on the same history. The snapshot below uses 6,988 trading sessions through **2026-12-18**. Both versions use the project's daily ^IRX series, 5 bp per side and the same next-open execution. Subperiods rebase at the first close. A separate research replay included the first session's return and lagged ^IRX by one session, giving 17.68% and 19.89% since 2020.

| Period | V1.7 CAGR | V1.8 CAGR | V1.7 max drawdown | V1.8 max drawdown |
|---|---:|---:|---:|---:|
| From 1999-03-11 | 15.00% | 15.53% | −22.44% | −22.66% |
| From 2006-06-22 | 17.32% | 18.20% | −22.44% | −22.50% |
| From 2010 | 17.95% | 19.04% | −22.44% | −22.44% |
| From 2020 | 17.40% | 19.61% | −22.44% | −22.44% |
| Last five years | 15.50% | 17.35% | −18.81% | −18.19% |

Recovery counts trading sessions from the portfolio peak to the first close back at that level. The two prolonged bear markets took longer to recover under V1.8.

| Peak date | V1.7 drawdown | V1.8 drawdown | V1.7 recovery | V1.8 recovery |
|---|---:|---:|---:|---:|
| 2000-03-27 | −21.04% | −22.66% | 860 | 865 |
| 2007-10-31 | −22.36% | −22.50% | 498 | 510 |
| 2020-02-19 | −22.44% | −22.44% | 126 | 99 |

Only seven of 15 bearish drawdown alerts raised the target, four reached the second stage and 76 opening targets changed relative to V1.7. The gain depends heavily on rebounds in 2020, 2022 and 2025. These episodes helped shape the rule, so the historical improvement has no independent out-of-sample confirmation.

### Historical V1.7.0 snapshot

Dated snapshot through **2026-10-15** using the final fast-cut rule; the live report recalculates metrics from its latest downloaded prices. Existing production metric definitions are preserved (subperiods rebase at their first close).

| Portfolio | CAGR | Total return | Maximum drawdown | Calmar | Sharpe |
|---|---:|---:|---:|---:|---:|
| **V1.7.0 strategy** | **15.47%** | **5159%** | **−22.44%** | **0.69** | **0.90** |
| QQQ buy and hold | 10.82% | 1594% | −82.96% | 0.13 | 0.52 |
| QLD buy and hold | 10.41% | 1430% | −98.85% | 0.11 | 0.45 |

Since June 2006 (actual QLD), production CAGR is **17.99%**, maximum drawdown **−22.44%**, Calmar **0.80**. Recent-five-year production metrics are **18.78% / −19.60% / 0.96**. Annualized allocation switching is **11.4 times**, one-way turnover **6.89x** and average exposure **0.89x**.

The research convention includes a subperiod's first daily return against prior closing capital, giving recent CAGR **18.93%** rather than production **18.78%** on the same cache. Performance methodology is unchanged. The fully confirmed 15%/10% comparator has **19.60%** research recent CAGR, the same **−19.60%** drawdown and **55** rebalances. The user selected the fast overheat cut after reviewing this return tradeoff. See [hysteresis and confirmation research](./research/SMA_HYSTERESIS_REVIEW_2026-10-16.md).

> **Warm-up methodology:** QQQ listed on 1999-03-10 and lacks 250 pre-listing trading days. ^NDX (Nasdaq-100 Index) OHLC from 1997-01 until listing is scaled to QQQ’s first closing price and used only to warm up SMA/MACD/RSI/Supertrend/volatility. All returns start with actual QQQ opening data on 1999-03-11. Waiting for QQQ’s own SMA250 to mature on 2000-03-03, without NDX, gave a historical V1.6.1 reference of CAGR 13.2%, drawdown −26.9% and Calmar 0.49. Consider both; differences in warm-up are not strategy improvements.

V1.4 added asymmetric hysteresis for the sideways period from 2015-06 to 2016-07. Its local maximum drawdown fell from approximately −25.3% to −17.3%. The full-period parameter plateau was roughly a 3.5%–4.75% deep-bear threshold and a 0.5%–1.5% bullish re-entry threshold; the chosen **4% / 1%** is easier to explain. Local drawdowns in 2018 and the 2020 pandemic became slightly worse, so the change does not dominate in every market regime.

V1.5 added R reversal recovery to address underexposure during V-shaped rebounds in 2011, 2016 and 2025. With a bearish macro regime but bullish Supertrend and MACD histogram, base exposure rises from 0.5x to 0.75x before volatility scaling. The 0.70–0.80x range produces similar results. It reduces, but does not eliminate, underperformance versus QQQ during sharp rebounds.

V1.6 added an oversold RSI floor in bearish macro regimes: RSI(14)≤25 latches a minimum 0.15x until the macro regime turns bullish. It retains unleveraged QQQ and does not replace the R tier. Structural comparisons improved with either R alone or the floor alone; together they reached 14.9% CAGR and −24.7% drawdown under the earlier execution model, indicating complementary roles. Results are stable around RSI thresholds 23–25 and a 0.15x floor; higher thresholds or floors above 0.30x substantially increase drawdowns.

V1.6.1 changes no signal or allocation parameters. It corrects execution: multiplying a T+1 target by the previous-close-to-current-close return wrongly assigns an untradeable overnight gap to new holdings. The corrected order is existing holdings overnight → rebalance at the T+1 open → new holdings intraday. Full-period CAGR is largely unchanged, but maximum drawdown is honestly corrected from −24.7% to −26.9%.

V1.7.0 adds SMA250 15% activation / 10% release hysteresis after volatility scaling. Overheat cuts skip three-day confirmation; leverage restoration and all other signals retain it. On the 2026-10-15 cache, actual opening rebalances fall from 359 without the cap to 314; recent five years fall from 69 to 55. For September–October 2026, opening target changes are September 1 (1.15x→1.50x), September 17 (1.50x→1.00x), September 23 (1.00x→1.50x), and October 6 (1.50x→1.00x). There is no October 13 leverage restoration through the cutoff. Thresholds and timing alternatives were compared on already-researched history.

> **Rebalancing:** QQQ/QLD weights drift freely while the target allocation is unchanged. Rebalance only when the strategy changes its allocation, charging 5bp on actual trades. This matches the intended live process and minimizes turnover. Tests found a long-term difference of <0.03pp versus daily rebalancing to target weights, which is negligible.

## 5. Parameter research and overfitting

The backtest exposes parameters in `CONFIG` at the top of `2_backtest.py`. All four entrypoints share the defaults in `indicators.StagedEntryConfig` and the `RSI_ADD_*` constants in `indicators.py`.

- **Train in-sample and validate out-of-sample:** `opt.py` reports each parameter set separately for training (≤2012) and validation (2013+). Both must perform reasonably.
- **Find plateaus, not peaks:** neighboring values should work similarly. `SMA_LEN` performs well at 250/300, so 250 was chosen. `VOL_TARGET` from 0.14–0.25 produces similar results.
- **Change little, with a reason:** stacking individually optimal parameters often performs worse than changing one; this is overfitting.
- **Recognize limits:** maintaining leverage through both the 2000/2008 crashes while demanding high returns is unrealistic. The current drawdown control relies on the trend gate, volatility scaling and exposure caps working together; its historical maximum is not a risk limit.

Run `python opt.py` after generating `prices.csv`. It prints the volt×VOL_CAP grid under V1.9.0 opening execution, one-dimensional sensitivities, hysteresis scans around 4%/1%, R-tier exposure sensitivity and a grid for the persistent RSI floor. The temporary addition stays fixed in that grid.

### Daily post-close execution (`daily_check.py`)

```bash
python daily_check.py                 # Target exposure and QQQ/QLD/cash allocation
python daily_check.py --current 0.66  # Supply current net exposure for hold/rebalance guidance
```

The daily check replays the full signal history to reconstruct the first fill and any lockout. It shows the filtered base target, 252-session drawdown, stage, closing stop, target after the floor and temporary addition or price-stop suspension.

- **Rebalance at key boundaries:** invested ↔ cash, or unleveraged ↔ QLD leverage (the 1.0 boundary).
- **Follow staged or temporary target changes** at the next open, including a 0.05x increase or exit.
- **Other changes within the same region** use a 0.15x current-exposure tolerance for the optional CLI guidance.
- Daily checks are acceptable and produced the shallowest backtest drawdowns. The V1.9.0 snapshot averages 14.7 target changes a year.

## 6. Data and methodology

- **Sources:** yfinance QQQ / QLD / ^NDX / ^IRX / ^VIX. Backtests use adjusted QQQ/QLD opening and closing prices; QQQ highs/lows feed Supertrend. ^NDX supplies only pre-listing indicator warm-up, never returns; ^VIX supplies only panic observation markers.
- **Synthetic QLD:** QLD listed in 2006-06. Earlier returns use `2×QQQ daily return − (0.95% fee + short-term interest rate)/252`; overnight uses `2×QQQ overnight return`, with intraday inferred to reconstruct the synthetic daily return exactly. Overlapping daily returns correlate **0.996** with actual QLD; CAGR is optimistically biased by about **0.8%/year**. Post-2006 data uses actual opening and closing prices.
- **Risk-free rate:** ^IRX (13-week US Treasury yield) proxies QLD financing costs and cash income.
- **Sharpe** uses rf=0; Calmar = CAGR / |maximum drawdown|.

## 7. Disclaimer

This project is for research and education only, **not investment advice**. Historical backtests do not guarantee future returns. Leveraged ETFs such as QLD carry volatility-drag and daily-rebalancing risks; prolonged holding or sideways markets may substantially underperform the underlying index. Live trading also involves opening slippage, taxes, fees and liquidity costs that the backtest does not fully capture. You bear the risks of acting on this material.
