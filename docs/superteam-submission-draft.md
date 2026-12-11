# TailBench — Superteam Earn Submission Draft

**Track**: Long Tail: Trading & Financial Markets with CoinGecko Data  
**Official Judging Lens**: *"The numbers must be right and the risk visible. You don't need to show profits."*  
[Data provided by CoinGecko](https://www.coingecko.com/en/api) | [On-chain data provided by GeckoTerminal](https://www.geckoterminal.com)

---

## Ready-to-Paste Superteam Earn Submission Fields

### 1. Public GitHub repository

```text
https://github.com/waw666waw666/tailbench
```

### 2. Demo video, up to 3 minutes (YouTube, Loom or X), viewable by anyone with the link

```text
[DEMO_VIDEO_URL]
```

*(Note: Local master video `demo/demo-video.mp4` — `02:42` / `161.97s`, `1920x1080 @ 30fps`, `-14.03 LUFS`, `9.90 MB`, strictly under 3 minutes — is prepared for public upload before submitting.)*

### 3. Project name and one-line pitch

```text
TailBench — Survivorship-bias-free Solana long-tail DEX strategy backtester with real dead-pool OHLCV history, live Jupiter v1 multi-size slippage calibration, Solana priority fees, and explicit assumptions printed beside every metric.
```

### 4. What role does Coingecko API play in your project?

```text
CoinGecko v3 and GeckoTerminal v2 form the entire market-data, multi-stratum universe, and historical OHLCV backbone of TailBench (Data provided by CoinGecko: https://www.coingecko.com/en/api; On-chain data provided by GeckoTerminal: https://www.geckoterminal.com).

1. Multi-Stratum Solana DEX Universe & Preserved Dead-Pool History (GeckoTerminal v2): Using /networks/solana/pools, /trending_pools, /new_pools, /dexes/{pumpswap|pump-fun}/pools, /search/pools, /pools/{pool}/ohlcv/{hour|minute}, and /trades, TailBench builds a verified 30-pool Solana Mainnet cohort spanning 10 Active Survivors (reserve >= $250K, including tokenized equity SPCXx/USDC), 10 Volatile Long-Tail pools (including tokenized RWAs BRK.Bx/USDC and GLDx/USDC plus the live ZOTH/SOL honeypot), and 10 genuinely Dead or Collapsed pools (-88.51% to -92.86% peak-to-trough OHLCV collapse with drained reserves down to $1,481.65). Preserving OHLCV history for dead/collapsed pools (with automatic 15-minute candle fallback for short-lived pools) is what makes honest survivorship-bias attribution (Delta_SB) possible.

2. SOL Spot & Benchmark Alignment (CoinGecko v3): /simple/price feeds live SOL/USD ($63.95) and Solana DEX ecosystem spot prices (USDC, RAY, JUP, ORCA) to convert Solana priority fees from lamports into exact USD drag. /coins/solana/market_chart (169 hourly points) powers both the SOL Buy-and-Hold baseline (-9.88%) across every chart and the strict no-lookahead relative-strength signal in our SOL Relative Rotation strategy.

3. Production 3-Tier Resilience: TailBench ships with a 3-tier adapter (Pro -> Demo -> zero-key Public), strict >= 2.35s GeckoTerminal pacing, bounded HTTP 429 exponential backoff honoring Retry-After, zero raw secret exposure, and a persisted Mainnet snapshot (data/solana_longtail_cohort.json) so judges can run the full engine offline or recapture live data with zero paid keys.
```

### 5. How does your project use Solana?

```text
TailBench calibrates every simulated fill against live Solana Mainnet routing liquidity, on-chain validator priority fees, account verification, and venue-specific DEX fee mechanics:

1. Live Zero-Key Jupiter Lite v1 Multi-Size Slippage Probing (lite-api.jup.ag/swap/v1/quote): TailBench queries real USDC -> SPL mint quotes at $100, $1,000, $5,000, and $10,000 across all 30 cohort mints, recording actual multi-hop route plans (Raydium CLMM, Meteora DLMM, Meteora DAMM v2, Orca Whirlpool, Pump.fun, Pump.fun Amm, BisonFi, Deriverse, GoonFi V2, Scorch, Quantum) and exposing how badly textbook constant-product AMM (x*y=k) underestimates long-tail impact. For example, collapsed Pixel/SOL ($1,728 reserve) climbs from 4.49% impact at $100 to 31.91% at $1K and 82.71% at $10K; EMBER/MET ($84.8K reserve) hits 1.49% -> 20.40% (9.78x above x*y=k); and live Jupiter probing immediately flags ZOTH/SOL ($127.8K headline reserve) as a 100.0% price-impact honeypot across every ticket size. Users can also trigger fresh live Jupiter quotes on any mint from the UI (/api/slippage/{mint}?live=true).

2. Live Solana Mainnet RPC Telemetry & Account Verification (api.mainnet-beta.solana.com): TailBench calls getSlot and getRecentPrioritizationFees over 150 confirmed slots (476,993,507 to 476,993,656 at Slot #476,993,654, scoped to Jupiter v6 JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4 + 15 hot cohort pools) to price exact per-swap USD priority fees across p50 ($0.000586), p75 ($0.002553), p95 ($0.021124), and peak ($8.129612) tiers using 250,000 CU + 5,000 lamports base fee. Batched getMultipleAccounts confirms 30/30 cohort pools exist on-chain with real owner programs at Slot #476,993,654.

3. Solana Venue LP Fees & Dead-Pool Exit Haircuts: Every simulated swap applies venue-specific LP fees (Raydium 25 bps, PumpSwap 25 bps, Orca 30 bps, Meteora 30 bps, Pump.fun 100 bps) plus a deterministic illiquidity exit haircut floor up to 85% whenever pool reserves fall below max(2 * order_size, $2,500) or Jupiter returns no route.
```

### 6. Team members' X handles

```text
[X_HANDLE]
```

*(Team / Author: BA Clark / BAClark)*

### 7. Any feedback on building with Coingecko API?

```text
Building a survivorship-bias-free Solana backtester directly on CoinGecko v3 and GeckoTerminal v2 highlighted how valuable CoinGecko's retained historical OHLCV for collapsed pools already is, along with four concrete API improvements that would unlock even stronger institutional quant workflows:

1. Historical Dead / Inactive Pool Discovery Filter: GeckoTerminal retains OHLCV candles for collapsed pools, which made our 10-pool dead/collapsed stratum possible, but discovering those pools currently requires scanning /new_pools, /dexes/pump-fun/pools, and /search/pools and filtering client-side. An explicit include_inactive=true parameter or a drawdown / drained-reserve filter on /networks/solana/pools would make survivorship-bias-free sampling first-class.

2. Batched Multi-Pool OHLCV Endpoint: Pool metadata supports multi-address lookup, whereas /networks/solana/pools/{address}/ohlcv/{timeframe} is single-pool per request. Under the 30 RPM public rate limit (with 2.35s pacing and 15m fallbacks for young pools), ingesting a 30-pool OHLCV cohort takes 40+ paced HTTP calls. Supporting even 5-10 pool addresses per OHLCV batch call would reduce cohort capture latency by an order of magnitude.

3. Historical Liquidity Reserve Time-Series Alongside OHLCV: /ohlcv returns [timestamp, open, high, low, close, volume_usd], while reserve_in_usd is point-in-time current liquidity. Exposing bar-aligned historical reserve_usd (or TVL snapshots) alongside OHLCV would let backtesters model time-varying AMM depth and exact liquidity-drain timing without approximating past reserves from current state.

4. Consistent Rate-Limit Headers on GeckoTerminal v2: Returning standardized X-RateLimit-Remaining and Retry-After headers consistently across all on-chain endpoints would allow clients to dynamically tune pacing rather than relying on conservative fixed inter-request intervals.
```

---

## Judge Evaluation Rubric Mapping

*"This track's lens: are the numbers right, and is the risk handled?"*

| Judging Criterion | How TailBench Proves It (Verified Evidence) |
| --- | --- |
| **1. Usefulness** | Directly solves the #1 failure mode for Solana DEX traders, quants, and treasuries: hidden survivorship bias and long-tail slippage illusions. Proves on live Mainnet data that `new_pool_sniper` collapses from `+4.81%` naive to `-37.16%` net (`-41.98 pp` illusion gap, `14` dead hits, `12` trapped exits), while pre-trade risk gating (`liquidity_gated_quality`) finishes `-0.75%` net (`+9.13 pp` above SOL B&H `-9.88%`, `0` dead hits, `8.3x` smaller illusion gap, `-0.47%` even at `$25K` ticket). |
| **2. CoinGecko Data at Work** | CoinGecko v3 + GeckoTerminal v2 drive all 30 pools across 3 strata (including preserved `-88.51%` to `-92.86%` dead-pool OHLCV and tokenized RWAs `SPCXx`, `BRK.Bx`, `GLDx`), live SOL spot fee conversion (`$63.95`), 169-point SOL Buy-and-Hold baseline (`-9.88%`), and `sol_relative_rotation` signals, via a 3-tier Pro/Demo/Public adapter with `>= 2.35s` pacing and HTTP `429` backoff. Prominent attribution appears in UI, README, architecture doc, benchmark charts, API payloads, and CSV exports. |
| **3. Execution** | Zero-key out-of-the-box install (`pip install -e ".[dev]"` -> `tailbench-api` on `:8085`). Verified `18/18` offline deterministic `pytest` pass — including strict mathematical no-lookahead invariance across all 5 strategies under future-bar perturbation, exact `close[t] -> open[t+1]` fill test, waterfall additivity, CSV audit export, and path-traversal hardening — plus `pip install --dry-run -e .` pass and `1920x1080` Playwright `0`-error QA. |
| **4. Solana Integration** | Real Solana Mainnet execution calibration: zero-key live Jupiter Lite v1 4-size (`$100/$1K/$5K/$10K`) slippage curves + multi-hop route breakdown (catching `Pixel` `4.49% -> 82.71%` and `ZOTH` `100.0%` honeypot), live RPC `getRecentPrioritizationFees` (`150` slots at Slot `#476,993,654` across `p50/p75/p95/max`), batched `getMultipleAccounts` verifying `30/30` pools on-chain, venue-specific LP fees (`25-100 bps`), and deterministic dead-pool exit haircuts up to `85%`. |
| **5. Design & Demo** | Institutional 4-view Quant Desk (`Survivorship Studio`, `Dead-Pool Cohort`, `Jupiter Slippage Lab`, `Strategy Matrix`) with custom segmented controls, synchronized SVG equity/drawdown/slippage/capacity charts, dark & light themes, 22-field `Explicit Assumptions Ledger` printed beside every result, `1600x900` publication benchmark charts, `1920x1080` screenshots, and a focused `< 3:00` demo video (`demo/demo-video.mp4`). |

---

[Data provided by CoinGecko](https://www.coingecko.com/en/api) | [On-chain data provided by GeckoTerminal](https://www.geckoterminal.com)
