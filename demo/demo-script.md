# TailBench Demo Video Script & Production Storyboard

- **Product**: TailBench — Survivorship-Bias-Free Solana Long-Tail DEX Backtester
- **Core Lens**: "Are the numbers right, and is the risk handled?"
- **Exact Runtime**: 161.96s (02:42, strictly under 3:00 / 175.0s limit)
- **Format**: 1920x1080, 30 fps, H.264 (`yuv420p`, CRF 20, `+faststart`), AAC 48kHz 192kbps (-14 LUFS 2-pass loudnorm)
- **Data Snapshot**: 30 real Solana pools (10 Active Survivors / 10 Volatile Long-Tail / 10 Dead or Collapsed), 30/30 on-chain accounts verified at Solana Mainnet Slot `#476,993,654` (`SOL = $63.95`, `public_zero_key`)
- **Attribution**: Data provided by CoinGecko (`https://www.coingecko.com/en/api`) | On-chain data provided by GeckoTerminal (`https://www.geckoterminal.com`)

## Scene-by-Scene Breakdown

### Scene 01 (00:00 - 00:17 | 17.0s) — Title Card — Survivorship-Bias-Free Solana Long-Tail DEX Backtester

- **Visual**: Custom 1080p Quant Desk Title Card (Slot #476,993,654, 30 real pools 10/10/10, 3-stage methodology)
- **Narration**:
  - `[00:00 - 00:06]` TailBench: a survivorship-bias-free Solana DEX backtester. Are the numbers right, and is the risk handled?
  - `[00:06 - 00:17]` Survivor-only backtests look profitable until dead pools, Jupiter slippage, and fees hit 30 real pools at slot 476,993,654.

### Scene 02 (00:17 - 00:40 | 23.0s) — Benchmark Chart 1 — Three-Stage Survivorship & Execution Waterfall

- **Visual**: docs/evidence/survivorship_and_slippage_waterfall.png framed in 1080p broadcast bezel
- **Narration**:
  - `[00:17 - 00:29]` Across five strategies, New Pool Sniper drops from plus 4.81 percent naive, to minus 5.72 bias-free, to minus 37.16 net — a 41.98 point gap.
  - `[00:29 - 00:40]` Liquidity-Gated Quality finishes minus 0.75 percent, beating SOL buy-and-hold by 9.13 points with zero dead hits and an 8.3 times smaller gap.

### Scene 03 (00:40 - 01:01 | 21.2s) — Live UI View 1 — Survivorship & Waterfall Studio (Dark Mode)

- **Visual**: demo/screenshots/01-survivorship-studio-dark.png (Momentum Breakout + pinned Assumptions Ledger)
- **Narration**:
  - `[00:40 - 00:50]` Survivorship Studio pairs live controls with three-stage equity curves and drawdowns. Momentum Breakout drops from plus 3.21 to minus 5.19 percent net.
  - `[00:51 - 01:01]` Every run pins an Assumptions Ledger: 1K tickets, Jupiter slippage, venue LP fees, p 95 Solana fees at 4.22 cents, and strict no-lookahead fills.

### Scene 04 (01:01 - 01:22 | 20.8s) — Live UI View 2 — 30-Pool Real Solana Cohort & Dead-Pool Haircut

- **Visual**: demo/screenshots/02-dead-pool-cohort-dark.png (10/10/10 GeckoTerminal cohort + Pixel/SOL 3,403 bps HAIRCUT)
- **Narration**:
  - `[01:01 - 01:14]` GeckoTerminal preserves 30 pools: 10 survivors like SPCX x, 10 volatile RWAs like BRK B x and GLD x, and 10 dead pools down 88.5 to 92.9 percent.
  - `[01:14 - 01:22]` Pixel over SOL logs a real 3,403 basis-point haircut trade, proving dead pools stay in the backtest rather than vanishing.

### Scene 05 (01:22 - 01:48 | 26.0s) — Live UI View 3 — Jupiter Lite v1 Slippage Lab & Solana RPC Telemetry

- **Visual**: demo/screenshots/03-jupiter-slippage-lab-dark.png (Pixel $100-$10K curve, ZOTH 100% honeypot, 150-slot RPC fees)
- **Narration**:
  - `[01:22 - 01:36]` Zero-key Jupiter Lite quotes from 100 to 10K beat AMM models: Pixel jumps 4.49 to 82.71 percent, while ZOTH flags a live 100 percent honeypot on 128K reserves.
  - `[01:36 - 01:48]` Solana RPC across 150 slots tracks priority fees: 16.6K median, 1.30 million p 95, and a 508.5 million MEV spike.

### Scene 06 (01:48 - 02:04 | 16.4s) — Benchmark Chart 2 — Empirical Jupiter Slippage & Capacity Cliff

- **Visual**: docs/evidence/jupiter_slippage_and_capacity_cliff.png ($100 to $25,000 fixed-ticket sweep)
- **Narration**:
  - `[01:48 - 01:53]` Sweeping tickets from 100 to 25K exposes the Solana long-tail capacity cliff.
  - `[01:53 - 02:04]` At 25K tickets, New Pool Sniper crashes to minus 88.6 percent and SOL Rotation to minus 80.2, while Liquidity-Gated Quality holds minus 0.5.

### Scene 07 (02:04 - 02:16 | 11.6s) — Live UI View 4 — 5-Strategy Risk Matrix & Auditable CSV Export

- **Visual**: demo/screenshots/04-strategy-matrix-capacity-dark.png (Sharpe/Sortino/Max DD/Dead Hits + CSV AssumptionsLedger header)
- **Narration**:
  - `[02:05 - 02:11]` The Strategy Matrix ranks Sharpe, Sortino, max drawdown, dead hits, and trapped exits above the capacity cliff.
  - `[02:12 - 02:16]` One-click CSV export embeds the full Assumptions Ledger header right above every row.

### Scene 08 (02:16 - 02:25 | 8.5s) — Live UI View 5 — Institutional Light Mode Quant Desk

- **Visual**: demo/screenshots/05-survivorship-studio-light.png (New Pool Sniper -37.16% Net in Light Theme)
- **Narration**:
  - `[02:16 - 02:24]` Institutional light mode delivers the same responsive quant ergonomics, shown on New Pool Sniper, keeping pinned assumptions and CoinGecko attribution visible.

### Scene 09 (02:25 - 02:42 | 17.4s) — Closing Card — Zero-Key Reproducibility, MIT Open Source & Attribution

- **Visual**: Custom 1080p Closing Card (pip install, 18/18 pytest, 30/30 Mainnet pools, CoinGecko + GeckoTerminal)
- **Narration**:
  - `[02:25 - 02:35]` Zero-key reproducible and MIT open source: pip install, 18 of 18 passing pytest checks including no-lookahead invariance, and 30 Mainnet pools verified on-chain.
  - `[02:35 - 02:41]` Data provided by CoinGecko, with on-chain data provided by GeckoTerminal. Thank you for watching TailBench.

## Verified Benchmark Claims Referenced

- **Cohort Strata**: 30 real Solana Mainnet pools (10 Active Survivors incl. `SPCXx/USDC`, 10 Volatile Long-Tail incl. `BRK.Bx/USDC` and `GLDx/USDC`, 10 Dead/Collapsed pools with `-88.5%` to `-92.9%` drawdowns and `$1.48K-$2.66K` drained reserves).
- **Waterfall (`$1,000` fixed ticket, Jupiter empirical slippage, Solana `p95` priority fee `$0.0422/RT`, `close[t] -> open[t+1]` strict no-lookahead)**:
  - `new_pool_sniper`: `+4.81%` naive -> `-5.72%` bias-free zero-friction -> `-37.16%` net Solana (`-41.98 pp` total illusion gap, `14` dead-pool entries, `12` exit-trapped, `1,069 bps` avg slippage).
  - `liquidity_gated_quality`: `+4.30%` naive -> `+2.66%` bias-free zero-friction -> `-0.75%` net Solana (`-5.05 pp` illusion gap — `8.3x` smaller than New Pool Sniper; beats CoinGecko SOL buy-and-hold `-9.88%` by `+9.13 pp` with `0` dead hits).
  - `momentum_breakout`: `+3.21%` naive -> `+1.09%` bias-free -> `-5.19%` net Solana (`-8.40 pp` total gap).
- **Live Execution Telemetry**:
  - `Pixel/SOL` (`$1,728` reserve): live Jupiter Lite v1 impact `4.49% -> 31.91% -> 70.10% -> 82.71%` (`$100 -> $1K -> $5K -> $10K`) vs `x*y=k` under-pricing; real executed Pool Sniper `HAIRCUT` trade at `3,403 bps` exit slippage.
  - `ZOTH/SOL`: live `100.00%` Jupiter price-impact honeypot detection despite `$128K` reported reserve.
  - Solana Mainnet RPC `getRecentPrioritizationFees` (`150` slots at Slot `#476,993,654`): `p50` `16,642`, `p95` `1,301,310`, `max` `508,477,993` uLamports/CU MEV spike.
- **Capacity Cliff (`$100` to `$25,000` fixed tickets)**: `new_pool_sniper` crashes to `-88.6%` and `sol_relative_rotation` to `-80.2%` at `$25K`, while `liquidity_gated_quality` holds `-0.5%` across the full curve.
- **Reproducibility**: `pip install -e ".[dev]"`, `18/18` passing pytest checks (including mathematical no-lookahead invariance), `30/30` Mainnet accounts verified at Slot `#476,993,654`, MIT License.
