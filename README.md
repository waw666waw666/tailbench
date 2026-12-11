# TailBench

**Survivorship-Bias-Free Solana Long-Tail DEX Strategy Backtester & Live Jupiter Slippage Execution Lab**

[Data provided by CoinGecko](https://www.coingecko.com/en/api) | [On-chain data provided by GeckoTerminal](https://www.geckoterminal.com) | License: [MIT](LICENSE)

---

## Executive Summary

Most Solana DEX backtests suffer from two structural distortions: they test only tokens that survived long enough to remain on top-volume leaderboards, and they assume flat, zero-impact execution (`0 bps` or `30 bps`). On Solana's long tail, those two shortcuts turn catastrophic strategies into persuasive paper returns.

**TailBench** is built around a single quantitative discipline: **"The numbers must be right and the risk visible. You don't need to show profits."**

TailBench evaluates systematic trading rules over a **real 30-pool, 3-stratum Solana Mainnet cohort** verified on-chain at **Slot `#476,993,654`**, including established deep-liquidity survivors, volatile mid-cap pairs and tokenized RWAs, and **10 genuinely dead or collapsed pools** (`-88.51%` to `-92.86%` peak-to-trough OHLCV drawdowns with drained reserves down to `$1,481.65`). Every strategy run executes under a strict **no-lookahead event loop** (`signal at close[t] -> fill at open[t+1]`) and decomposes performance into an additive **3-stage attribution waterfall**:

1. **Naive Survivor-Only (`0 bps`)**: What standard DEX backtesters report on active survivors with zero friction.
2. **Bias-Free Zero-Friction (All 30 Pools)**: Adds volatile long-tail and dead/collapsed pools to isolate **Survivorship Bias (`Delta_SB`)**.
3. **Bias-Free Net Solana Execution**: Applies venue-specific LP fees, live multi-size Jupiter Lite v1 empirical slippage curves, live Solana Mainnet 150-slot priority fees, and illiquid dead-pool exit haircuts to isolate **Execution Drag (`Delta_EX`)**.

An explicit **Assumptions Ledger** (`22` auditable parameters covering universe counts, ticket sizing, LP fee schedule, slippage model, live priority fee tier, Solana slot, SOL spot price, no-lookahead fill rule, and dead-pool exit haircut) is printed beside every UI view, attached to every REST API response, and embedded in the header of every exported audit CSV.

---

## Verified 30-Pool Solana Mainnet Benchmark Scorecard

**Cohort Snapshot (`data/solana_longtail_cohort.json`, captured `2026-12-03T13:49:40Z`)**

- **On-Chain Verification**: `30/30` pools verified live on Solana Mainnet via batched `getMultipleAccounts` at **Slot `#476,993,654`**.
- **3-Stratum Universe (`N = 30`)**:
  - **10 Active Survivors** (reserve `>= $250K`): `SOL/USDC` (`$16.36M`), `WETH/SOL` (`$3.61M`), `TRUMP/USDC` (`$3.51M`), `cbBTC/USDC` (`$3.22M`), `CARDS/USDC` (`$2.75M`), `QTC/USDC` (`$1.82M`), tokenized equity `SPCXx/USDC` (`$1.28M`), `STONK/SOL`, `CLAUDIA/SOL`, `ANT/USDC`.
  - **10 Volatile Long-Tail** (`$5K-$250K` reserve): `mihao/SOL`, `CRIME/SOL`, `Buffett/SOL`, `NIO/SOL`, `EMBER/MET`, `MUSK/USDC`, `SPCX/SOL`, tokenized RWAs `GLDx/USDC` (`$125.2K`) and `BRK.Bx/USDC` (`$61.4K`), plus the live **`ZOTH/SOL` honeypot** (`$127.8K` headline reserve yet `100.0%` live Jupiter price impact across every quote size).
  - **10 Dead or Collapsed** (`-88.51%` to `-92.86%` peak-to-trough collapse; reserves `$1,481.65` to `$2,658.98`): `Pixel/SOL` (`-89.03%`), `2027/SOL` (`-90.09%`), `motion/PUMP` (`-90.30%`), `wINU/SOL` (`-89.68%`), `MINECRAFT2/MSFTx` (`-90.46%`), `jelq/SOL` (`-90.31%`), `CI/BABA` (`-91.78%`), `perp/SOL` (`-92.86%`), `Stacy/SOL` (`-92.16%`), `BALTHAZAR/SOL` (`-88.51%`).
- **Execution Assumptions**: `$1,000` fixed ticket (`4%` of `$25,000` 25-slot initial capital), `jupiter_empirical` slippage model, live **`p95` Solana priority fee** (`1,301,310 uLamports/CU` = `$0.021124/swap`, `$0.042248` round-trip at `250,000 CU` + `5,000` lamports base fee), CoinGecko SOL spot **`$63.95`** (24h volume `$5.45B`, 24h `-11.30%`), CoinGecko **SOL Buy-and-Hold `-9.88%`** (`-9.8828%`) across the cohort window.

### 5-Strategy x 3-Stage Attribution Waterfall (`$1,000` Ticket, `p95` Solana Priority Fee)

| Strategy | Naive Survivor-Only | Bias-Free Zero-Friction | Bias-Free Net Solana | `Delta_SB` | `Delta_EX` | Total Illusion Gap | Net Sharpe | Max DD | Dead Hits / Trapped Exits | Avg Slippage (bps) | `$25K` Capacity Return |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `momentum_breakout` (Momentum Breakout) | `+3.21%` | `+1.09%` | `-5.19%` | `-2.12 pp` | `-6.29 pp` | `-8.40 pp` | `-8.79` | `-6.29%` | `0 / 0` | `84.97` | `-33.51%` |
| `mean_reversion_dip` (Mean Reversion Dip) | `+2.13%` | `+2.42%` | `-21.27%` | `+0.29 pp` | `-23.69 pp` | `-23.40 pp` | `-16.08` | `-23.14%` | `9 / 8` | `565.64` | `-77.81%` |
| `new_pool_sniper` (New Pool Sniper) | `+4.81%` | `-5.72%` | `-37.16%` | `-10.53 pp` | `-31.45 pp` | `-41.98 pp` | `-17.20` | `-40.26%` | `14 / 12` | `1,069.09` | `-88.58%` |
| `liquidity_gated_quality` (Liquidity-Gated Quality) | `+4.30%` | `+2.66%` | `-0.75%` | `-1.64 pp` | `-3.41 pp` | `-5.05 pp` | `-1.20` | `-4.61%` | `0 / 0` | `35.95` | `-0.47%` |
| `sol_relative_rotation` (SOL Relative Rotation) | `+2.88%` | `+8.78%` | `-15.47%` | `+5.90 pp` | `-24.25 pp` | `-18.34 pp` | `-17.35` | `-19.24%` | `2 / 1` | `346.07` | `-80.19%` |

*Exact 4-decimal figures and full friction breakdowns are stored in [docs/evidence/tailbench-benchmark.json](docs/evidence/tailbench-benchmark.json) and [docs/evidence/tailbench-strategy-matrix.csv](docs/evidence/tailbench-strategy-matrix.csv).*

### Key Quantitative Findings

- **The New-Pool Sniper Illusion (`+4.81% -> -37.16%`, `-41.98 pp` gap)**: On surviving pools alone, `new_pool_sniper` posts the highest paper return (`+4.81%`, Sharpe `9.65`, Max DD `-1.65%`). Restoring the full bias-free universe drops it to `-5.72%` (`Delta_SB = -10.53 pp`), and realistic Solana execution crushes it to **`-37.16%`** (`Delta_EX = -31.45 pp`, `14` dead-pool trades, `12` trapped exits, `1,069.09 bps` average slippage, `$7,454.82` slippage cost vs `$404.82` LP fees vs `$2.24` p95 Solana network fees).
- **Risk Management Preserves Capital (`liquidity_gated_quality`: `-0.75%` net, `+9.13 pp` vs SOL B&H)**: Enforcing three zero-lookahead pre-trade risk gates (`reserve >= $50K`, `order <= 2%` of pool TVL, and pre-trade Jupiter empirical price impact `<= 2.5%` — which rejects all `10` dead pools plus the `ZOTH` `100%` honeypot, leaving `17/30` eligible pools) yields **`-0.75%`** net return during a `-9.88%` SOL drawdown (**beating SOL Buy-and-Hold by `+9.13 pp`**), with **`0` dead-pool hits**, **`0` trapped exits**, an **`8.3x` smaller Total Illusion Gap** (`-5.05 pp` vs `-41.98 pp`), and a **`-0.47%` (`-0.5%`) return even at a `$25,000` ticket** while every ungated strategy collapses `-33.51%` to `-88.58%`.
- **Zero-Friction Paper Illusions on Volatile Tails**: Both `mean_reversion_dip` (`Delta_SB = +0.29 pp`, `Delta_EX = -23.69 pp`) and `sol_relative_rotation` (`Delta_SB = +5.90 pp`, `Delta_EX = -24.25 pp`) look artificially better before friction when volatile long-tail spikes enter the universe, only to turn deeply negative (`-21.27%` and `-15.47%`) once empirical Jupiter slippage and trapped-exit haircuts are applied.
- **Slippage Dominates Gas Under Normal Conditions**: At `p95` priority fees (`$0.042248` round-trip), Solana network fees total just `$2.24-$4.31` across `53-102` trades, whereas slippage costs `$477.29-$7,454.82`. During congestion spikes (`max` tier `508.5M uLamports/CU`), however, round-trip network fees jump to `$16.26`, which TailBench explicitly quantifies via the `Peak` fee tier toggle.

---

## How CoinGecko API is Used

TailBench relies on CoinGecko v3 and GeckoTerminal v2 as the primary market-data and historical OHLCV engine (`src/tailbench/market_data.py`):

1. **3-Tier Zero-Leak Adapter (`resolve_api_tier`)**:
   - **Tier 1 (Pro)**: If `COINGECKO_PRO_API_KEY` is set, routes spot/benchmark endpoints to `https://pro-api.coingecko.com/api/v3` and on-chain DEX endpoints to `https://pro-api.coingecko.com/api/v3/onchain` with the `x-cg-pro-api-key` header.
   - **Tier 2 (Demo)**: If `COINGECKO_DEMO_API_KEY` is set, authenticates `https://api.coingecko.com/api/v3` with `x-cg-demo-api-key` and queries GeckoTerminal v2 for on-chain DEX pools.
   - **Tier 3 (Public Zero-Key)**: Works immediately out of the box with zero API keys against public CoinGecko v3 and GeckoTerminal v2 endpoints. Raw keys are stored outside `ApiTierConfig` and are never exposed in `repr()` or `/api/health`.
2. **CoinGecko v3 Spot & Benchmark Alignment**:
   - `GET /simple/price?ids=solana,usd-coin,raydium,jupiter-exchange-solana,orca&vs_currencies=usd&include_24hr_vol=true&include_24hr_change=true` supplies the live SOL/USD rate (`$63.95`) used to convert Solana lamport priority fees into USD and contextualize Solana DEX majors.
   - `GET /coins/solana/market_chart?vs_currency=usd&days=7` fetches `169` hourly SOL/USD reference points used both for the **SOL Buy-and-Hold (`-9.88%`)** baseline curve and for `sol_relative_rotation`'s strict no-lookahead relative-strength signal (`bisect_right <= ts`).
3. **GeckoTerminal v2 Multi-Stratum Solana DEX Discovery & Preserved Dead-Pool OHLCV**:
   - Discovers pools across `GET /networks/solana/pools`, `/trending_pools`, `/new_pools`, `/dexes/{pumpswap|pump-fun}/pools`, and `/search/pools`, capturing deep survivors, volatile long-tail pairs, tokenized stocks/RWAs (`SPCXx/USDC`, `BRK.Bx/USDC`, `GLDx/USDC`), and collapsed/drained pools.
   - Fetches chronological candles via `GET /networks/solana/pools/{pool}/ohlcv/hour` (`aggregate=1`, `limit=168`) with automatic `minute` (`aggregate=15`, `limit=200`) fallback when a young or recently rugged pool has fewer than `12` hourly bars, plus recent swap prints via `/trades`.
   - Because GeckoTerminal preserves OHLCV candles for pools that have already collapsed `-88.51%` to `-92.86%`, TailBench can measure survivorship bias (`Delta_SB`) directly on empirical Solana history rather than synthetic decay curves.
4. **Rate Pacing, HTTP 429 Backoff & Snapshot Resilience**:
   - Enforces a minimum `2.35s` interval between GeckoTerminal requests (`gt_min_interval_sec=2.35`) to stay safely within public 30 RPM limits, paired with bounded `(5s, 10s, 20s)` exponential backoff honoring `Retry-After` on `429`/`502`/`503`/`504`.
   - Persists the verified live Mainnet capture to `data/solana_longtail_cohort.json`, enabling instant, deterministic offline backtesting and API startup without waiting on rate-limited recaptures.

---

## How Solana is Used

TailBench calibrates every simulated trade against real Solana Mainnet execution mechanics (`src/tailbench/solana_execution.py`), not textbook approximations:

1. **Zero-Key Live Jupiter Lite v1 Multi-Size Slippage Probing**:
   - Queries `https://lite-api.jup.ag/swap/v1/quote` for live `USDC -> SPL mint` swaps at **`$100`**, **`$1,000`**, **`$5,000`**, and **`$10,000`** across all `30` cohort mints, capturing real `priceImpactPct`, `outAmount`, and full multi-hop `routePlan` labels (`Raydium CLMM`, `Meteora DLMM`, `Meteora DAMM v2`, `Orca Whirlpool`, `Pump.fun`, `Pump.fun Amm`, `BisonFi`, `Deriverse`, `GoonFi V2`, `Scorch`, `Quantum`, `Manifest`, `Byreal`, `Hadron`, `Archer`, `PancakeSwap`).
   - Exposes severe divergence between textbook constant-product AMM math (`order / (2 * reserve + order)`) and real Solana liquidity:
     - **`Pixel/SOL`** (collapsed `pump-fun` pool, `$1,727.96` reserve): Jupiter impact scales **`4.49% -> 31.91% -> 70.10% -> 82.71%`** (`Quantum -> Pump.fun`, `BisonFi -> Deriverse -> Pump.fun`) vs `x*y=k` `2.81% -> 22.44% -> 59.13% -> 74.32%` (`1.329x` avg ratio).
     - **`EMBER/MET`** (`meteora-damm-v2`, `$84,759.19` reserve): Jupiter impact hits **`1.49% -> 3.73% -> 11.18% -> 20.40%`** vs `x*y=k` `0.06% -> 0.59% -> 2.87% -> 5.57%` (`9.784x` avg ratio).
     - **Live Honeypot Catch (`ZOTH/SOL`)**: Despite `$127,821.42` headline reserve (`0.39%` `x*y=k` estimate at `$1K`), live Jupiter quotes return **`100.0%` price impact at every size** (`$100` through `$10,000` via `BisonFi -> Meteora DAMM v2`), catching a toxic pool that OHLCV-only backtesters completely miss.
   - Users can trigger fresh live Jupiter probes on any mint directly from the UI (`Live Re-Probe Jupiter` -> `GET /api/slippage/{mint}?live=true`).
2. **Live Solana Mainnet RPC Telemetry & On-Chain Account Verification**:
   - Calls `getSlot` and `getRecentPrioritizationFees` on `https://api.mainnet-beta.solana.com`, sampling **`150` confirmed slots** (`476,993,507` to `476,993,656` at **Slot `#476,993,654`**, `132` non-zero samples) scoped to Jupiter v6 (`JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4`) plus `15` hot cohort pool accounts:
     - `p50`: `16,641.5 uLamports/CU` -> `$0.000586` / swap (`$0.001172` round-trip)
     - `p75`: `139,699.25 uLamports/CU` -> `$0.002553` / swap (`$0.005106` round-trip)
     - `p95`: `1,301,310.0 uLamports/CU` -> `$0.021124` / swap (`$0.042248` round-trip)
     - `max` (peak): `508,477,993.0 uLamports/CU` -> `$8.129612` / swap (`$16.259224` round-trip)
   - Calls batched `getMultipleAccounts` (`commitment="confirmed"`, `dataSlice={"offset": 0, "length": 0}`) to verify on-chain account existence, owner program ID, and lamport balance for **`30/30` pools** at Slot `#476,993,654`.
3. **Venue-Specific LP Fee Schedule & Dead-Pool Exit Haircut Model**:
   - Applies per-venue Solana DEX LP fees: `Raydium 25 bps`, `PumpSwap 25 bps`, `Orca 30 bps`, `Meteora 30 bps`, `Pump.fun 100 bps` (default `30 bps`).
   - Whenever `reserve_usd < max(2 * order_size_usd, $2,500)` or Jupiter returns `illiquid_no_route`, TailBench enforces a deterministic exit slippage floor of `min(85%, (order_usd / max(reserve_usd, 100)) * 50%)` and tags the trade `dead_pool_exit_trapped = True`.

---

## Visual Walkthrough

### 1. Survivorship Backtest Studio (Dark Quant Desk)
![TailBench Survivorship Backtest Studio](demo/screenshots/01-survivorship-studio-dark.png)
*Interactive 3-stage attribution studio (`Naive Survivor Fantasy`, `Delta_SB`, `Delta_EX`, `Net Solana Reality`) with custom segmented parameter controls, synchronized equity & underwater drawdown SVGs, CoinGecko SOL Buy-and-Hold overlay, and the mandatory `Explicit Assumptions Ledger` printed directly beside results.*

### 2. Dead-Pool Graveyard & Cohort Explorer
![TailBench Dead-Pool Graveyard and Cohort Explorer](demo/screenshots/02-dead-pool-cohort-dark.png)
*30-pool Solana Mainnet cohort filtered across `Active Survivors`, `Volatile Long-Tail`, and `Dead & Collapsed`, paired with a live pool OHLCV collapse autopsy chart, RPC slot verification badge, venue LP fee readout, and executed trade log.*

### 3. Jupiter Slippage & Solana Priority Fee Lab
![TailBench Jupiter Slippage and Solana Fee Lab](demo/screenshots/03-jupiter-slippage-lab-dark.png)
*Empirical Jupiter Lite v1 price impact vs constant-product AMM (`x*y=k`) curve across `$100/$1K/$5K/$10K`, multi-hop route-plan breakdown, live re-probe trigger, 150-slot Solana Mainnet `getRecentPrioritizationFees` distribution, and deterministic venue LP fee / dead-pool exit haircut table.*

### 4. Strategy Matrix & Order-Size Capacity Cliff
![TailBench Strategy Matrix and Capacity Cliff](demo/screenshots/04-strategy-matrix-capacity-dark.png)
*All 5 strategies x 3 execution stages side-by-side (`Naive`, `Bias-Free`, `Net Reality`, `Delta_SB`, `Delta_EX`, Sharpe, Max DD, Avg Slippage, Dead-Pool Hits) above the `$100 -> $25,000` order-size capacity cliff curve and 1-click CSV audit export.*

### 5. Publication Benchmark Charts (`1600x900`)
![TailBench Survivorship Bias and Execution Friction Waterfall](docs/evidence/survivorship_and_slippage_waterfall.png)
*Benchmark Chart A/B: 3-stage return reality check against CoinGecko SOL Buy-and-Hold (`-9.88%`) and additive `Delta_SB` vs `Delta_EX` attribution gap across all 5 strategies at `$1,000` ticket size.*

![TailBench Live Jupiter Slippage Curves and Capacity Cliff](docs/evidence/jupiter_slippage_and_capacity_cliff.png)
*Benchmark Chart C/D: Graduated live Jupiter Lite v1 slippage curves (`$100 -> $10,000`) compared to `x*y=k` and the 7-point order-size capacity cliff (`$100 -> $25,000`) proving how `liquidity_gated_quality` avoids the long-tail collapse.*

### 6. Narrated Demo Walkthrough (`02:42`, `1920x1080`)
- Master video: [demo/demo-video.mp4](demo/demo-video.mp4) (`161.97s`, `1920x1080 @ 30fps`, H.264/AAC `-14.03 LUFS`, strictly under the 3-minute hackathon limit)
- Synchronized captions & storyboard: [demo/demo-video.srt](demo/demo-video.srt) | [demo/demo-script.md](demo/demo-script.md)

---

## Quickstart

TailBench requires **Python `>= 3.10`** and runs out of the box with **zero paid API keys**.

### 1. Clone and Install

```bash
git clone <YOUR_REPO_URL>
cd long-tail-trading-solana
pip install -e ".[dev]"
```

### 2. Optional Environment Configuration

Copy `.env.example` to `.env` only if you want to upgrade from zero-key public endpoints to a CoinGecko Demo/Pro key or custom Solana RPC. **Never commit `.env` or real API keys.**

```bash
cp .env.example .env
```

All default settings in [`.env.example`](.env.example) work with zero keys:
- `COINGECKO_PRO_API_KEY=` (optional Tier 1, 500 RPM + `/onchain`)
- `COINGECKO_DEMO_API_KEY=` (optional Tier 2, 30 RPM)
- `SOLANA_RPC_URL=https://api.mainnet-beta.solana.com`
- `JUPITER_QUOTE_URL=https://lite-api.jup.ag/swap/v1/quote`
- `TAILBENCH_HOST=127.0.0.1`
- `TAILBENCH_PORT=8085`

### 3. Launch the Quant Desk Web UI & FastAPI Server

```bash
tailbench-api
# or equivalently:
uvicorn tailbench.api:app --host 127.0.0.1 --port 8085
```

Open `http://127.0.0.1:8085` in your browser (dark and light themes supported).

### 4. Run Tests & Reproduce Benchmarks

```bash
# Run offline deterministic unit & API test suite (18/18 tests)
pytest tests/test_tailbench.py -q

# Fast deterministic benchmark & chart regeneration from verified cohort
python benchmarks/build_solana_cohort_and_benchmark.py --reuse-cohort

# Full live Solana Mainnet recapture (CoinGecko + GeckoTerminal + Jupiter + Solana RPC)
python benchmarks/build_solana_cohort_and_benchmark.py
```

---

## REST API & Audit CSV Export

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Serves the TailBench Quant Desk web application (`web/index.html`, `/styles.css`, `/app.js`). |
| `GET` | `/api/health` | Service status, resolved CoinGecko API tier (no secrets), RPC/Jupiter URLs, cohort count, slot, and attribution. |
| `GET` | `/api/cohort` | 30-pool multi-stratum summary with 48-point sparklines, SOL spot snapshot, 150-slot priority fees, and strategy catalog. |
| `GET` | `/api/pool/{pool_address}` | Full pool OHLCV candles, underwater drawdown series, Jupiter vs `x*y=k` slippage curve, and net-friction pool trades. |
| `POST` | `/api/backtest` | Interactive parameter re-run returning 3-stage waterfall, equity/drawdown curves, SOL benchmark, trades, and `assumptions_ledger`. |
| `GET` | `/api/matrix` | Full 5-strategy x 3-stage comparison matrix plus 7-point (`$100 -> $25,000`) order-size capacity cliff sweep. |
| `GET` | `/api/slippage/{mint}` | Calibrated Jupiter slippage curve (`live=false`) or fresh live 4-size Jupiter Lite v1 quote probe (`live=true`). |
| `GET` | `/api/export/csv` | Downloadable `tailbench-audit-report.csv` with `#` Assumptions Ledger + attribution header, `[STRATEGY_MATRIX]`, and `[EXECUTED_TRADES:{strategy}]`. |
| `GET` | `/api/benchmark` | Returns verified `docs/evidence/tailbench-benchmark.json` (or computes dynamically). |
| `GET` | `/api/evidence/{filename}` | Serves benchmark charts/JSON/CSV from `docs/evidence/` with strict path-traversal rejection (`400`/`404`). |

---

## Verification & Quality Gates

- **Unit & API Test Suite (`pytest tests/test_tailbench.py -q`)**: **`18/18` PASS** offline and deterministically, covering:
  - Strict mathematical no-lookahead invariance across all 5 strategies under violent perturbation of future bars `bars[K+1:]`.
  - Exact `signal close[t] -> fill open[t+1]` execution timing.
  - Exact 3-stage waterfall additivity (`Delta_SB + Delta_EX == Total Illusion Gap`) and non-positive execution drag.
  - Constant-product AMM `x*y=k`, piecewise Jupiter empirical interpolation/extrapolation, `illiquid_no_route` haircut, dead-pool exit haircut cap (`85%`), venue LP fee mapping, and Solana priority-fee USD math.
  - 3-tier CoinGecko routing with secret isolation, `2.35s` GeckoTerminal pacing + HTTP `429` backoff, `15m` OHLCV fallback, and mocked Solana RPC (`getSlot`, `getRecentPrioritizationFees`, `getMultipleAccounts`).
  - Full FastAPI route validation, `/api/matrix` precomputed benchmark fast-path, `/api/slippage/{mint}?live=true` Solana Base58 mint validation, CSV audit export structure, and `/api/evidence/{filename}` path-traversal protection.
- **Headless Browser UI QA (Playwright `1920x1080`)**: **`0` console errors, `0` page errors, `0` failed network requests** across all 4 dark views and light theme polarity.
- **Packaging Validation (`pip install --dry-run -e .`)**: **PASS**.

---

## Repository Structure

```text
.
├── .env.example                                   # Zero-key safe environment template
├── LICENSE                                        # MIT License
├── pyproject.toml                                 # Package metadata & tailbench-api entrypoint
├── README.md                                      # Project overview, benchmark scorecard & setup
├── src/tailbench/
│   ├── __init__.py                                # Version & CoinGecko/GeckoTerminal attribution constants
│   ├── market_data.py                             # 3-tier CoinGecko v3 + paced GeckoTerminal v2 client
│   ├── solana_execution.py                        # Jupiter Lite v1 prober, AMM x*y=k, Solana RPC calibrator
│   ├── backtester.py                              # Strict no-lookahead engine, 5 strategies, waterfall, ledger
│   └── api.py                                     # FastAPI server, live re-probe, CSV audit export
├── web/
│   ├── index.html                                 # 4-view Institutional Quant Desk SPA
│   ├── styles.css                                 # Deep Navy-Slate dark theme + full light polarity
│   └── app.js                                     # Interactive SVG charts, custom controls, live API client
├── benchmarks/
│   └── build_solana_cohort_and_benchmark.py       # Live 30-pool Mainnet capture & 1600x900 chart renderer
├── data/
│   └── solana_longtail_cohort.json                # Verified 30-pool Mainnet cohort (Slot #476,993,654)
├── tests/
│   └── test_tailbench.py                          # 18 deterministic offline quantitative & API tests
├── docs/
│   ├── architecture.md                            # Mermaid diagrams, exact math specs & API contracts
│   ├── superteam-submission-draft.md              # Pre-filled Superteam Earn form copy & rubric mapping
│   └── evidence/
│       ├── tailbench-benchmark.json               # Full verified 5-strategy & 7-size capacity JSON
│       ├── tailbench-strategy-matrix.csv          # Auditable benchmark CSV with assumptions header
│       ├── survivorship_and_slippage_waterfall.png
│       └── jupiter_slippage_and_capacity_cliff.png
└── demo/
    ├── demo-video.mp4                             # 02:42 narrated 1080p walkthrough (< 3:00 limit)
    ├── demo-video.srt                             # Synchronized subtitle track (17 cues)
    ├── demo-script.md                             # Scene-by-scene storyboard & verified metrics
    └── screenshots/
        ├── 01-survivorship-studio-dark.png
        ├── 02-dead-pool-cohort-dark.png
        ├── 03-jupiter-slippage-lab-dark.png
        ├── 04-strategy-matrix-capacity-dark.png
        └── 05-survivorship-studio-light.png
```

For full mathematical equations, strategy definitions, `AssumptionsLedger` schema, and Mermaid architecture diagrams, see [docs/architecture.md](docs/architecture.md).

---

## License & Attribution

Released under the [MIT License](LICENSE).

- [Data provided by CoinGecko](https://www.coingecko.com/en/api)
- [On-chain data provided by GeckoTerminal](https://www.geckoterminal.com)
