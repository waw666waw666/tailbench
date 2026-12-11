# TailBench — System Architecture & Mathematical Specification

[Data provided by CoinGecko](https://www.coingecko.com/en/api) | [On-chain data provided by GeckoTerminal](https://www.geckoterminal.com)

This document defines TailBench's end-to-end engineering architecture, exact quantitative formulas verified against `src/tailbench/backtester.py` and `src/tailbench/solana_execution.py`, strategy rule specifications, `AssumptionsLedger` contract, and FastAPI security boundaries. Every design choice serves one verification standard: **"are the numbers right, and is the risk handled?"**

---

## 1. End-to-End System Architecture

```mermaid
flowchart TD
    subgraph INGEST["1. External Market & On-Chain Data Sources"]
        CG["CoinGecko v3 API (/simple/price, /coins/solana/market_chart)"]
        GT["GeckoTerminal v2 API (/networks/solana/pools, /ohlcv, /trades)"]
        JUP["Jupiter Lite v1 API (lite-api.jup.ag/swap/v1/quote)"]
        RPC["Solana Mainnet RPC (getSlot, getRecentPrioritizationFees, getMultipleAccounts)"]
    end

    subgraph CALIB["2. Ingestion, Pacing & Execution Calibration"]
        MD["market_data.py (3-Tier Pro/Demo/Public Adapter, >=2.35s Pacer, 429 Backoff)"]
        SE["solana_execution.py (4-Size Slippage Prober, AMM x*y=k, 150-Slot Fee Calibrator)"]
        COHORT["data/solana_longtail_cohort.json (30 Verified Pools, 3 Strata, Slot #476,993,654)"]
    end

    subgraph ENGINE["3. Strict No-Lookahead Quantitative Engine"]
        GATE["Pre-Trade Risk Gate (Reserve Floor, <=2% TVL Cap, <=2.5% Jupiter Impact)"]
        LOOP["Bar Event Loop (Signal on close[t] -> Fill on open[t+1])"]
        FRIC["Solana Friction Model (Venue LP Fee + Jupiter/AMM Slippage + RPC Fee + Dead-Pool Haircut)"]
        WF["3-Stage Waterfall & Capacity Sweep (Delta_SB, Delta_EX, Sharpe/Sortino/Calmar, AssumptionsLedger)"]
    end

    subgraph DELIVERY["4. API, Quant Desk UI & Audit Artifacts"]
        API["api.py (FastAPI Server, Parameter Cache, Path-Safe Evidence, CSV Exporter)"]
        UI["web/ Quant Desk SPA (4 Dark/Light Views, Inline SVG Charts, Live Re-Probe)"]
        CSV["Audit CSV Export (# Assumptions Header + Matrix + Trade Blotter)"]
        EV["docs/evidence/ (Benchmark JSON, Strategy CSV, 1600x900 Charts)"]
    end

    CG --> MD
    GT --> MD
    JUP --> SE
    RPC --> SE
    MD --> COHORT
    SE --> COHORT
    COHORT --> GATE
    GATE --> LOOP
    LOOP --> FRIC
    FRIC --> WF
    WF --> API
    WF --> EV
    JUP -. "Live Re-Probe (?live=true)" .-> API
    API --> UI
    API --> CSV
```

---

## 2. Live Execution, Backtest & Jupiter Re-Probe Sequence

```mermaid
sequenceDiagram
    actor User as Quant / Trader
    participant UI as Quant Desk SPA (web/app.js)
    participant API as FastAPI Server (tailbench/api.py)
    participant BT as Backtester (tailbench/backtester.py)
    participant JUP as Jupiter Lite v1 (lite-api.jup.ag)

    User->>UI: Open Studio & select strategy / ticket / fee tier
    UI->>API: GET /api/cohort
    API-->>UI: 30-pool 3-stratum metadata + SOL spot + Slot #476,993,654 fees + Attribution

    UI->>API: POST /api/backtest (strategy, order_size_usd, slippage_model, priority_fee_tier, include_dead_pools)
    API->>BT: run_strategy_waterfall(cohort, BacktestConfig)
    BT->>BT: Run Naive Survivor (0 bps), Bias-Free (0 bps), Bias-Free Net Solana
    BT->>BT: Compute Delta_SB, Delta_EX, MTM equity/drawdown, risk metrics & AssumptionsLedger
    BT-->>API: Waterfall payload + SOL benchmark + 22-field AssumptionsLedger
    API-->>UI: JSON response (cached up to 64 unique parameter tuples)
    UI-->>User: Render equity/drawdown SVGs + side-by-side Assumptions Ledger

    User->>UI: Click Live Re-Probe Jupiter on a cohort mint
    UI->>API: GET /api/slippage/{mint}?live=true
    API->>JUP: Probe USDC -> mint at $100, $1,000, $5,000, $10,000 (0.25s pace)
    JUP-->>API: Live priceImpactPct, outAmount & routePlan hops
    API-->>UI: Live curve vs AMM x*y=k (or transparent fallback to calibrated curve)

    User->>UI: Click Export CSV Audit Report
    UI->>API: GET /api/export/csv?strategy=...&order_size_usd=...
    API->>BT: Compute 5-strategy matrix + selected strategy trade blotter
    API-->>User: tailbench-audit-report.csv (# Assumptions Ledger + Matrix + Trades)
```

---

## 3. Exact Quantitative Mathematical Specifications

All equations below are verified directly against `src/tailbench/backtester.py` and `src/tailbench/solana_execution.py`.

### 3.1 Strict No-Lookahead Bar Convention & Position Sizing

- **Signal-to-Fill Timing**: For a pool with chronologically sorted OHLCV bars `bars[0..N-1]`, the event loop iterates `t = 0 .. N-2`. Signal evaluators receive strictly `history = bars[:t+1]`. Any entry or exit triggered at bar `t` executes strictly at `bars[t+1]["open"]` (`fill_bar = bars[t+1]`). Any position still open at the end of the dataset closes cleanly at `bars[-1]["close"]` (`exit_reason = "end_of_window"`).
- **No-Lookahead Benchmark Lookup**: CoinGecko SOL/USD reference prices are aligned via `_lookup_sol_price_at_or_before` using `idx = bisect_right(sol_ts, target_ts) - 1`, guaranteeing zero access to timestamps `> target_ts`.
- **Capital & Position Sizing**:
  ```text
  initial_capital_usd = 25 * order_size_usd
  position_weight     = order_size_usd / initial_capital_usd = 4.0% per trade
  ```
  At the default `$1,000` fixed ticket, initial portfolio capital is `$25,000`.
- **Verification**: `test_strict_no_lookahead_invariance_all_five_strategies` violently perturbs all future bars `bars[K+1:]` (`12x` / `0.02x` price shocks and `50x` volume shocks) and asserts bit-identical entry timestamps/prices and non-`end_of_window` exit timestamps/prices/reasons for every bar `<= K` across all 5 strategies.

### 3.2 Three-Stage Attribution Waterfall Equations

For every strategy and configuration, `run_strategy_waterfall` executes three controlled models over the exact same common hourly timestamp grid:

- `R_naive`: Total return (`%`) on `ACTIVE_SURVIVOR` pools only (`survivors_only=True`, `apply_friction=False`).
- `R_bf0`: Total return (`%`) on all `30` pools (`survivors_only=False`, `apply_friction=False`).
- `R_net`: Total return (`%`) on all `30` pools with full Solana execution friction (`survivors_only=False`, `apply_friction=True`).

The additive attribution deltas are:

```text
Delta_SB           = R_bf0 - R_naive        (Survivorship Bias Delta, percentage points)
Delta_EX           = R_net - R_bf0          (Solana Execution Drag Delta, percentage points)
Total_Illusion_Gap = R_net - R_naive
                   = Delta_SB + Delta_EX
```

Exact additivity (`Delta_SB + Delta_EX == Total_Illusion_Gap`) and non-positive execution drag (`Delta_EX <= 0` whenever `trade_count > 0`) are enforced in `tests/test_tailbench.py`.

### 3.3 Slippage Model: Constant-Product AMM (`x*y=k`) vs. Jupiter Empirical Calibration

**Constant-Product AMM (`compute_amm_slippage_pct`)**:

```text
impact_amm(order_usd, reserve_usd) =
    0.0                                                         if order_usd <= 0
    85.0                                                        if reserve_usd <= 0
    min(99.9, max(0.0, (order_usd / (2 * reserve_usd + order_usd)) * 100.0))
```

**Empirical Jupiter Lite v1 Model (`estimate_slippage_pct`, `slippage_model="jupiter_empirical"`)**:

Each cohort pool carries live Jupiter Lite v1 probes at `($100, $1,000, $5,000, $10,000)` USDC -> base mint. Given `order_usd`, `reserve_usd`, and the sorted quoted points `(s_0, p_0), ..., (s_m, p_m)`:

1. **No-Route Liquidity Cliff (`jupiter_no_route_haircut`)**: If any probe at size `<= order_usd` returned `status == "illiquid_no_route"`:
   ```text
   impact = max(impact_amm, min(85.0, (order_usd / max(reserve_usd, 100.0)) * 50.0))
   ```
2. **Exact Quoted Ticket (`jupiter_direct`)**: If `|s_k - order_usd| < 1e-6`:
   ```text
   impact = min(85.0, max(0.0, p_k))
   ```
3. **Below Smallest Quoted Ticket (`jupiter_scaled_down`, `order_usd < s_0`)**:
   ```text
   impact = min(p_0, max(0.0, p_0 * (impact_amm(order_usd) / max(impact_amm(s_0), 1e-6))))
   ```
4. **Above Largest Quoted Ticket (`jupiter_extrapolated_up`, `order_usd > s_m`)**:
   ```text
   impact = min(85.0, max(p_m, p_m * (impact_amm(order_usd) / max(impact_amm(s_m), 1e-6))))
   ```
5. **Interior Ticket (`jupiter_interpolated`, `s_k <= order_usd <= s_{k+1}`)**: Piecewise linear interpolation between adjacent empirical Jupiter quotes:
   ```text
   w      = (order_usd - s_k) / max(s_{k+1} - s_k, 1e-9)
   impact = min(85.0, max(0.0, p_k + (p_{k+1} - p_k) * w))
   ```
6. **Stratum-Calibrated AMM Fallback (`amm_calibrated_fallback`)**: When a pool has no Jupiter curve, scales `impact_amm` by the empirical per-stratum median Jupiter-to-AMM ratio clamped to `[0.25, 3.5]`:
   ```text
   impact = min(85.0, impact_amm * clamp(stratum_amm_multiplier, 0.25, 3.5))
   ```
   Verified empirical stratum medians from the 30-pool Mainnet cohort (`compute_stratum_amm_multipliers`):
   - `ACTIVE_SURVIVOR`: **`3.698x`**
   - `VOLATILE_LONG_TAIL`: **`5.559x`**
   - `DEAD_OR_COLLAPSED`: **`1.337x`**

Alternative selectable slippage models: `amm_xyk` (pure `impact_amm`) and `flat_30bps` (constant `0.30%`).

### 3.4 Venue LP Fees, Dead-Pool Exit Haircut & Trade PnL Accounting

**Venue LP Fee Schedule (`VENUE_LP_FEE_SCHEDULE_BPS`)**:

| Venue (`dex_id` pattern) | One-Way LP Fee (bps) |
| --- | ---: |
| `raydium` (incl. `raydium-clmm`) | `25.0` |
| `pumpswap` (`pump-fun-amm`) | `25.0` |
| `orca` | `30.0` |
| `meteora` (incl. `meteora-damm-v2`) | `30.0` |
| `pump-fun` (bonding curve) | `100.0` |
| `default` (other DEX venues) | `30.0` |

**Dead-Pool Exit Haircut (`compute_dead_pool_exit_haircut`)**:

Triggered whenever `reserve_usd < max(2 * order_size_usd, $2,500)` OR `exit_slip_source` is `jupiter_no_route_haircut` / `jupiter_all_no_route`:

```text
dead_pool_exit_trapped = True
haircut_pct            = min(85.0, (order_size_usd / max(reserve_usd, 100.0)) * 50.0)
exit_slip_pct          = max(base_exit_slip_pct, haircut_pct)
```

**Round-Trip Trade PnL Accounting (`_finalize_trade`)**:

```text
entry_lp_fee_usd   = order_size_usd * (lp_fee_bps / 10_000)
eff_entry_price    = entry_price * (1 + entry_slip_pct / 100)
qty                = (order_size_usd - entry_lp_fee_usd) / eff_entry_price

gross_exit_usd     = qty * exit_price
eff_exit_price     = exit_price * max(0, 1 - exit_slip_pct / 100)
post_slip_exit_usd = qty * eff_exit_price
exit_lp_fee_usd    = post_slip_exit_usd * (lp_fee_bps / 10_000)

total_lp_fee_usd   = entry_lp_fee_usd + exit_lp_fee_usd
total_sol_fee_usd  = 2 * per_swap_sol_fee_usd
net_exit_usd       = post_slip_exit_usd - exit_lp_fee_usd - total_sol_fee_usd
net_pnl_usd        = max(-order_size_usd - total_sol_fee_usd, net_exit_usd - order_size_usd)
gross_pnl_usd      = order_size_usd * ((exit_price / entry_price) - 1)
slippage_cost_usd  = max(0, (gross_pnl_usd - net_pnl_usd) - total_lp_fee_usd - total_sol_fee_usd)
```

### 3.5 Solana Network Priority-Fee USD Model

Each swap leg consumes `250,000` compute units (`DEFAULT_SWAP_COMPUTE_UNITS`) plus the `5,000`-lamport base signature fee (`SOLANA_BASE_FEE_LAMPORTS`):

```text
priority_lamports = (250_000 * priority_fee_microlamports_cu) / 1_000_000
total_sol         = (5_000 + priority_lamports) / 1_000_000_000
per_swap_fee_usd  = total_sol * sol_spot_usd
round_trip_usd    = 2 * per_swap_fee_usd
```

**Verified Mainnet Calibration (Slot `#476,993,654`, 150 slots `476,993,507-476,993,656`, 132 non-zero samples, SOL `$63.95`)**:

| Tier | Priority Fee (`uLamports/CU`) | Per-Swap Fee (USD) | Round-Trip Fee (USD) |
| --- | ---: | ---: | ---: |
| `p50` | `16,641.50` | `$0.000586` | `$0.001172` |
| `p75` | `139,699.25` | `$0.002553` | `$0.005106` |
| `p95` (benchmark default) | `1,301,310.00` | `$0.021124` | `$0.042248` |
| `max` (peak congestion) | `508,477,993.00` | `$8.129612` | `$16.259224` |

### 3.6 Portfolio Mark-to-Market Grid & Risk Metrics

Portfolio equity is marked to market on an hourly UTC grid spanning `min(bar_ts)` to `max(bar_ts)` (`_aggregate_portfolio`):

```text
E(ts)       = initial_capital_usd
            + sum(net_pnl_usd for trades where exit_ts <= ts)
            + sum(order_size_usd * (mark_close(ts) / eff_entry_price - 1) for trades where entry_ts <= ts < exit_ts)

DD(ts)      = clamp(((E(ts) / running_peak(ts)) - 1) * 100, -100, 0)
r_i         = (E_i - E_{i-1}) / max(E_{i-1}, 0.05 * initial_capital_usd)
```

With `H = 8760` hours/year and `N_hours = max(1, len(r))`:

- **Annualized Volatility (`%`)**: `std(r, ddof=1) * sqrt(8760) * 100`
- **Sharpe Ratio**: `(mean(r) / std(r, ddof=1)) * sqrt(8760)` (`0` when `std <= 1e-12`)
- **Sortino Ratio**: `(mean(r) / sqrt(mean(min(r, 0)^2))) * sqrt(8760)` (`0` when downside deviation `<= 1e-12`)
- **Calmar Ratio**: `(total_return_pct * (8760 / N_hours)) / |max_drawdown_pct|` (`0` when `|max_dd| <= 1e-6`)
- **Profit Factor**: `sum(winning net_pnl_usd) / |sum(losing net_pnl_usd)|` (`99.99` if `gross_loss == 0` and `gross_win > 0`; `0.0` if no wins)

---

## 4. Pool Stratum Classification & Strategy Rule Specifications

### 4.1 Pool Stratum Rules (`classify_pool_stratum`)

1. **`DEAD_OR_COLLAPSED`**: `reserve_usd < $5,000` OR (`peak_to_trough_collapse_pct >= 65%` AND (`reserve_usd < $250,000` OR `close_vs_peak_drawdown_pct >= 65%`)).
2. **`ACTIVE_SURVIVOR`**: Otherwise, `reserve_usd >= $250,000`.
3. **`VOLATILE_LONG_TAIL`**: All remaining pools (`$5,000 <= reserve_usd < $250,000`, collapse `< 65%`).

### 4.2 All 5 Quantitative Strategies (`STRATEGY_CATALOG`)

| Strategy ID | Default SL / TP / Max Hold | Pre-Trade Risk Gate | Entry Signal (Evaluated at `close[t]`) | Strategy-Specific Exit Signal (In Addition to SL / TP / Max Hold) |
| --- | --- | --- | --- | --- |
| `momentum_breakout` | `-12%` / `+28%` / `36` bars | `min_liquidity_usd` (`$0` default) | `n > 8`, `close[t] > max(high[t-8 : t])`, and (`avg_vol == 0` or `vol[t] >= 1.15 * mean(vol[t-8 : t])`) | `trend_breakdown`: `hold_bars >= 2` and `close[t] < SMA_6(close)` |
| `mean_reversion_dip` | `-15%` / `+22%` / `24` bars | `min_liquidity_usd` (`$0` default) | `lb = min(10, n) >= 6`, population z-score `(close[t] - mean) / std <= -1.35`, and `close[t] <= 0.965 * mean` | `mean_reversion_target`: `hold_bars >= 1`, `len >= 10`, and `close[t] >= SMA_10(close)` |
| `new_pool_sniper` | `-18%` / `+40%` / `18` bars | `min_liquidity_usd` (`$0` default) | Early launch (`2 <= n <= 6`): `close/open - 1 >= 2%` OR `close/prev_close - 1 >= 3%` OR `high/open - 1 >= 12%`; OR (`n >= 4`): 2-bar return `>= 6%` and `vol[t] >= 1.25 * avg_vol(min(6, n-1))` | `trailing_stop_10pct`: `hold_bars >= 1` and drawdown from `peak_close_since_entry >= 10%` |
| `liquidity_gated_quality` | `-8%` / `+20%` / `48` bars | Hard floors: `reserve >= max(min_liq, $50K)`, `order <= 2% * reserve`, pre-trade Jupiter impact `<= 2.5%` | `n >= 18`, `EMA_6 > 1.002 * EMA_18`, `close[t] > EMA_6`, `close[t] >= close[t-1]`, and bar range `(high - low) / close < 12%` | `trailing_stop_8pct` (`hold_bars >= 1`, `>= 8%` off peak) OR `ema_cross_exit` (`hold_bars >= 2`, `EMA_6 < EMA_18`) |
| `sol_relative_rotation` | `-12%` / `+25%` / `30` bars | `min_liquidity_usd` (`$0` default) | `n >= 8`, `close[t] > SMA_8(close)`, and 6-bar excess return `(pool_ret_6 - sol_ret_6) >= +3.0%` vs CoinGecko SOL | `sma8_exit` (`hold_bars >= 2`, `close[t] < SMA_8`) OR `relative_strength_fade` (`hold_bars >= 2`, `pool_ret_6 - sol_ret_6 <= -2.0%`) |

---

## 5. Complete `AssumptionsLedger` Contract

Every backtest response, strategy matrix row, and audit CSV header emits all `22` fields built by `build_assumptions_ledger`:

| Field | Type | Benchmark Value (Default) | Description |
| --- | --- | --- | --- |
| `universe_counts` | `object` | `10 / 10 / 10 (total 30, eligible 30 or 17)` | Pool count by stratum plus eligible count after pre-trade gates |
| `order_size_usd` | `float` | `1000.0` | Fixed per-trade ticket in USD |
| `initial_capital_usd` | `float` | `25000.0` | `25 * order_size_usd` portfolio capital base |
| `position_sizing_rule` | `string` | `Fixed ticket $1,000 per trade (4% of 25-slot capital budget)` | Human-readable sizing specification |
| `slippage_model` | `string` | `jupiter_empirical` | One of `jupiter_empirical`, `amm_xyk`, `flat_30bps` |
| `stratum_amm_multipliers` | `object` | `ACTIVE: 3.698, VOLATILE: 5.559, DEAD: 1.337` | Cohort median Jupiter-to-AMM ratios per stratum |
| `venue_lp_fee_schedule_bps` | `object` | `raydium: 25, pumpswap: 25, orca: 30, meteora: 30, pump_fun: 100, default: 30` | One-way DEX LP swap fee map in bps |
| `solana_priority_fee_tier` | `string` | `p95` | Active congestion tier (`zero`, `p50`, `p75`, `p95`, `max`) |
| `solana_priority_fee_microlamports_cu` | `float` | `1301310.0` | Live Mainnet priority fee for the selected tier |
| `compute_units_per_swap` | `int` | `250000` | Compute-unit budget per swap leg |
| `solana_base_fee_lamports` | `int` | `5000` | Base Solana transaction signature fee |
| `per_swap_solana_fee_usd` | `float` | `0.021124` | One-way Solana network fee in USD |
| `round_trip_solana_fee_usd` | `float` | `0.042248` | Round-trip (entry + exit) Solana network fee in USD |
| `sol_spot_usd` | `float` | `63.95` | CoinGecko live SOL/USD spot rate used for fee conversion |
| `solana_slot` | `int` | `476993654` | Confirmed Solana Mainnet slot of RPC telemetry & verification |
| `include_dead_pools` | `bool` | `true` | Whether full bias-free universe is active (`false` = survivors only) |
| `stop_loss_pct` | `float` | Strategy default (`8.0`-`18.0`) | Active hard stop-loss percentage |
| `take_profit_pct` | `float` | Strategy default (`20.0`-`40.0`) | Active take-profit percentage |
| `min_liquidity_usd` | `float` | `0.0` (`50000.0` min for `liquidity_gated_quality`) | Minimum pool reserve threshold in USD |
| `dead_pool_exit_rule` | `string` | `When reserve_usd < max(2 * order_size_usd, $2,500) or Jupiter returns illiquid_no_route...` | Verbatim exit-trap haircut formula |
| `execution_fill_rule` | `string` | `Signal at close[t], fill at open[t+1] (strict no-lookahead)` | Verbatim no-lookahead bar execution contract |
| `annualization_convention` | `string` | `Hourly MTM returns: sqrt(8760) for vol/Sharpe/Sortino, linear 8760/N_hours for Calmar` | Risk metric annualization convention |

---

## 6. FastAPI Endpoint Contract & Security Hardening

### 6.1 Endpoint Reference (`src/tailbench/api.py`)

| Method & Path | Parameters / Body | Behavior & Response Highlights |
| --- | --- | --- |
| `GET /`, `/styles.css`, `/app.js` | None | Serves Quant Desk frontend from resolved `web/` directory (`404` outside directory). |
| `GET /api/health` | None | Returns `status`, `version`, `api_tier` (no raw keys), RPC/Jupiter URLs, `cohort_pool_count`, `solana_slot`, `strategies`, `attribution`. |
| `GET /api/cohort` | None | Returns cohort metadata, `sol_market`, `priority_fees`, `stratum_counts`, 30 pool summaries (with 48-point sparklines), `strategies`, `attribution`. |
| `GET /api/pool/{pool_address}` | Query: `strategy`, `order_size_usd` (`10..250000`), `slippage_model`, `priority_fee_tier` | Returns pool metadata, full `ohlcv`, `drawdown_series`, `jupiter_slippage`, `amm_curve`, `sample_trades`, `attribution` (`404` unknown pool, `422` invalid params). |
| `POST /api/backtest` | JSON `BacktestRequest`: `strategy`, `order_size_usd` (`10..250000`), `slippage_model`, `priority_fee_tier`, `include_dead_pools`, optional `stop_loss_pct` (`1..95`), `take_profit_pct` (`2..500`), `min_liquidity_usd` (`>=0`) | Computes 3-stage waterfall, `active_result`, `sol_benchmark_curve`, `assumptions_ledger`, and `attribution`. Memoizes up to `64` parameter tuples in memory. |
| `GET /api/matrix` | Query: `order_size_usd`, `slippage_model`, `priority_fee_tier` | Runs all 5 strategies x 3 models + 7-size capacity sweep (`$100..$25K`), with an O(1) fast-path from verified `tailbench-benchmark.json` when default parameters and `solana_slot` match. Memoizes up to `16` matrix keys. |
| `GET /api/slippage/{mint}` | Query: `live` (`bool`, default `false`), `reserve_usd` (optional `>=0`) | Matches either `base_mint` or `pool_address`. When `live=true`, validates non-cohort mints against strict Solana Base58 format (`422` on malformed input) before probing Jupiter Lite v1 live across `$100/$1K/$5K/$10K` with transparent fallback to cached curve if upstream fails. |
| `GET /api/export/csv` | Query: `strategy`, `order_size_usd`, `slippage_model`, `priority_fee_tier` | Streams `text/csv; charset=utf-8` (`Content-Disposition: attachment; filename="tailbench-audit-report.csv"`) with three sections: `#` assumptions & attribution header, `[STRATEGY_MATRIX]`, and `[EXECUTED_TRADES:{strategy}]`. |
| `GET /api/benchmark` | None | Returns verified `docs/evidence/tailbench-benchmark.json` with `attribution`, or computes dynamically if absent. |
| `GET /api/evidence/{filename}` | Path: `filename` | Serves `.png`, `.json`, or `.csv` artifacts from `docs/evidence/`. |

### 6.2 Security & Integrity Controls

- **API Key Isolation**: `resolve_api_tier` returns `ApiTierConfig` (metadata only, zero secret fields) separately from the request header dict, preventing accidental credential leaks in logs, `repr()`, or `/api/health`.
- **Path-Traversal Hardening**: `/api/evidence/{filename}` rejects any filename containing `/`, `\`, or `..` with HTTP `400`, then resolves `(resolved_evidence_dir / filename).resolve()` and verifies `target.parent == resolved_evidence_dir and target.is_file()` before returning `FileResponse` (same parent-boundary check is enforced in `_serve_web_file`).
- **Input & Base58 Validation**: All interactive numeric inputs are bounded via Pydantic `Field` and FastAPI `Query` constraints (`order_size_usd` `[10, 250_000]`, `stop_loss_pct` `[1, 95]`, `take_profit_pct` `[2, 500]`, `min_liquidity_usd >= 0`) and validated against `STRATEGY_CATALOG`; live Jupiter probes validate arbitrary non-cohort mints against `^[1-9A-HJ-NP-Za-km-z]{32,44}$` before issuing upstream requests, returning clean HTTP `422` errors on invalid inputs.

---

## 7. Known Limitations & Modeling Boundaries

In line with the track standard (*"are the numbers right, and is the risk handled?"*), TailBench explicitly discloses four structural boundaries rather than hiding them:

1. **Point-in-Time Liquidity Reserves**: GeckoTerminal OHLCV endpoints return `[ts, open, high, low, close, volume_usd]` without bar-aligned historical reserve depth. TailBench therefore calibrates constant-product AMM (`x*y=k`) and Jupiter Lite v1 slippage against live snapshot reserves and empirical quotes at capture slot `#476,993,654`. For dead pools whose reserves collapsed during the window, entry slippage may slightly overstate pre-collapse depth while exit haircuts accurately reflect terminal exit traps.
2. **Non-Compounding Fixed-Ticket Sizing**: Portfolio returns use fixed-dollar position tickets (`4%` of a 25-slot capital base per trade) rather than dynamic compounding or margin leverage. This keeps cross-strategy comparisons and order-size capacity cliffs (`$100 -> $25,000`) directly comparable without path-dependent compounding distortion.
3. **No Sub-Slot MEV / Sandwich Simulation**: Solana network fees accurately price live `150`-slot validator priority fees (`p50/p75/p95/max` up to `$16.26` round-trip) plus empirical Jupiter routing impact, but do not model adversarial Jito sandwich extraction on top of quoted price impact.
4. **7-Day Multi-Stratum Cohort Horizon**: Public zero-key hourly OHLCV captures up to `168` hourly bars (`7` days) per pool. Users with a CoinGecko Pro/Analyst key can extend multi-month history via `COINGECKO_PRO_API_KEY` without changing any engine code.

---

[Data provided by CoinGecko](https://www.coingecko.com/en/api) | [On-chain data provided by GeckoTerminal](https://www.geckoterminal.com)
