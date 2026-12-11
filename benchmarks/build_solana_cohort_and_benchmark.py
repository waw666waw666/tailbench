"""Capture real 3-stratum Solana Mainnet cohort, calibrate Jupiter/RPC fees, run TailBench & render charts."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from tailbench import ATTRIBUTION  # noqa: E402
from tailbench.backtester import (  # noqa: E402
    CAPACITY_SWEEP_SIZES_USD,
    STRATEGY_ORDER,
    BacktestConfig,
    run_strategy_matrix_and_capacity_sweep,
    run_strategy_waterfall,
)
from tailbench.market_data import (  # noqa: E402
    DEFAULT_COHORT_PATH,
    STRATUM_ACTIVE_SURVIVOR,
    STRATUM_DEAD_OR_COLLAPSED,
    STRATUM_VOLATILE_LONG_TAIL,
    CoinGeckoMarketClient,
    classify_pool_stratum,
    compute_ohlcv_stats,
    load_cohort_dataset,
    save_cohort_dataset,
)
from tailbench.solana_execution import (  # noqa: E402
    DEFAULT_PROBE_SIZES_USD,
    USDC_MINT,
    WSOL_MINT,
    JupiterSlippageProber,
    SolanaRpcCalibrator,
)

EVIDENCE_DIR = PROJECT_ROOT / "docs" / "evidence"
BENCHMARK_JSON_PATH = EVIDENCE_DIR / "tailbench-benchmark.json"
MATRIX_CSV_PATH = EVIDENCE_DIR / "tailbench-strategy-matrix.csv"
WATERFALL_CHART_PATH = EVIDENCE_DIR / "survivorship_and_slippage_waterfall.png"
CAPACITY_CHART_PATH = EVIDENCE_DIR / "jupiter_slippage_and_capacity_cliff.png"

STABLECOIN_SYMBOLS = {"USDC", "USDT", "USDS", "PYUSD", "DAI", "USDG", "EURC", "FDUSD", "USDE", "CASH"}
WRAPPED_STABLE_MINTS = {
    USDC_MINT,
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
    "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo",  # PYUSD
    "USDSwr9ApdHk5bvJKMjzff41FfuX8bSxdKcR81vTwcA",  # USDS
}
ESTABLISHED_SEARCH_TOKENS = ("BONK", "WIF", "JUP", "RAY", "POPCAT", "FARTCOIN", "PENGU", "TRUMP", "RENDER", "PYTH")

TARGET_PER_STRATUM = {
    STRATUM_ACTIVE_SURVIVOR: 10,
    STRATUM_VOLATILE_LONG_TAIL: 10,
    STRATUM_DEAD_OR_COLLAPSED: 10,
}


def _is_stable_only_pair(pool: dict[str, Any]) -> bool:
    base_sym = (pool.get("base_symbol") or "").upper()
    quote_sym = (pool.get("quote_symbol") or "").upper()
    base_mint = pool.get("base_mint") or ""
    if base_mint in WRAPPED_STABLE_MINTS:
        return True
    if base_sym in STABLECOIN_SYMBOLS and quote_sym in STABLECOIN_SYMBOLS:
        return True
    if base_sym in STABLECOIN_SYMBOLS:
        return True
    return False


def _pool_age_hours(pool: dict[str, Any]) -> float:
    raw = pool.get("pool_created_at")
    if not raw:
        return 48.0
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0)
    except Exception:
        return 48.0


def _collect_candidate_pools(client: CoinGeckoMarketClient) -> list[dict[str, Any]]:
    """Discover real Solana DEX candidate pools across deep, trending, new, and pump/raydium venues."""
    discovered: dict[str, dict[str, Any]] = {}

    def ingest(pools: list[dict[str, Any]], tag: str) -> None:
        for p in pools:
            addr = p.get("pool_address")
            if not addr or _is_stable_only_pair(p):
                continue
            if addr not in discovered:
                p["discovery_source"] = tag
                discovered[addr] = p

    print("[1/5] Discovering live Solana pools from GeckoTerminal v2 (paced >= 2.35s)...", flush=True)
    sources: list[tuple[str, Any]] = [
        ("pools_vol_p1", lambda: client.fetch_solana_pools("pools", page=1, sort="h24_volume_usd_desc")),
        ("pools_vol_p2", lambda: client.fetch_solana_pools("pools", page=2, sort="h24_volume_usd_desc")),
        ("trending_p1", lambda: client.fetch_solana_pools("trending_pools", page=1)),
        ("trending_p2", lambda: client.fetch_solana_pools("trending_pools", page=2)),
        ("pumpswap_p1", lambda: client.fetch_dex_pools("pumpswap", page=1, sort="h24_volume_usd_desc")),
        ("pumpswap_p2", lambda: client.fetch_dex_pools("pumpswap", page=2, sort="h24_volume_usd_desc")),
        ("pumpfun_p1", lambda: client.fetch_dex_pools("pump-fun", page=1)),
        ("new_pools_p3", lambda: client.fetch_solana_pools("new_pools", page=3)),
        ("new_pools_p5", lambda: client.fetch_solana_pools("new_pools", page=5)),
    ]

    for tag, fn in sources:
        try:
            batch = fn()
            ingest(batch, tag)
            print(f"  + {tag}: fetched {len(batch)} pools (unique non-stable total: {len(discovered)})", flush=True)
        except Exception as exc:
            print(f"  ! {tag} skipped due to {type(exc).__name__}: {exc}", flush=True)

    # Ensure well-known Solana survivors are represented if < 12 deep candidates discovered
    deep_count = sum(1 for p in discovered.values() if float(p.get("reserve_usd") or 0) >= 250_000)
    if deep_count < 12:
        seen_syms = {
            (p.get("base_symbol") or "").upper()
            for p in discovered.values()
            if float(p.get("reserve_usd") or 0) >= 250_000
        }
        missing_known = [sym for sym in ESTABLISHED_SEARCH_TOKENS if sym not in seen_syms][:3]
        for sym in missing_known:
            try:
                batch = client.search_solana_pools(sym, page=1)
                ingest(batch[:4], f"search_{sym.lower()}")
                print(f"  + search {sym}: total unique {len(discovered)}", flush=True)
            except Exception as exc:
                print(f"  ! search {sym} skipped: {exc}", flush=True)

    return list(discovered.values())


def _select_prioritized_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build a balanced prioritized queue of candidates for OHLCV fetching."""
    # Bucket 1: Likely ACTIVE_SURVIVOR (reserve >= $250K, distinct base_mint, top volume)
    survivors_q = sorted(
        [p for p in candidates if float(p.get("reserve_usd") or 0) >= 250_000.0],
        key=lambda x: float(x.get("volume_24h_usd") or 0),
        reverse=True,
    )

    # Bucket 2: Likely DEAD_OR_COLLAPSED (deep red 24h/1h crash OR drained reserve < $5K with real activity/age)
    dead_q = sorted(
        [
            p
            for p in candidates
            if (
                (0.0 < float(p.get("reserve_usd") or 0) < 5_000.0 and int(p.get("transactions_24h") or 0) >= 8)
                or float(p.get("price_change_24h_pct") or 0) <= -35.0
                or float(p.get("price_change_1h_pct") or 0) <= -30.0
                or (
                    float(p.get("reserve_usd") or 0) < 30_000.0
                    and float(p.get("price_change_24h_pct") or 0) <= -20.0
                )
            )
        ],
        key=lambda x: (
            1 if 0 < float(x.get("reserve_usd") or 0) < 5_000.0 else 0,
            -float(x.get("price_change_24h_pct") or 0),
            float(x.get("volume_24h_usd") or 0),
        ),
        reverse=True,
    )

    # Bucket 3: Likely VOLATILE_LONG_TAIL ($15K <= reserve < $250K)
    longtail_q = sorted(
        [
            p
            for p in candidates
            if 15_000.0 <= float(p.get("reserve_usd") or 0) < 250_000.0
            and float(p.get("price_change_24h_pct") or 0) > -45.0
        ],
        key=lambda x: float(x.get("volume_24h_usd") or 0),
        reverse=True,
    )

    # Secondary dead/long-tail pool reserve (< $15K or any remaining)
    remaining_q = sorted(
        [
            p
            for p in candidates
            if float(p.get("reserve_usd") or 0) < 250_000.0
            and _pool_age_hours(p) >= 2.0
        ],
        key=lambda x: (
            -float(x.get("price_change_24h_pct") or 0),
            float(x.get("volume_24h_usd") or 0),
        ),
        reverse=True,
    )

    ordered: list[dict[str, Any]] = []
    seen_addrs: set[str] = set()
    for bucket in (survivors_q[:18], dead_q[:32], longtail_q[:22], remaining_q[:20]):
        for p in bucket:
            addr = p["pool_address"]
            if addr not in seen_addrs:
                seen_addrs.add(addr)
                ordered.append(p)
    return ordered


def capture_live_solana_cohort() -> dict[str, Any]:
    """Execute full live capture: CoinGecko + GeckoTerminal + Jupiter Lite v1 + Solana Mainnet RPC."""
    with CoinGeckoMarketClient(gt_min_interval_sec=2.35) as cg:
        print("[0/5] Fetching live CoinGecko v3 SOL spot & 7-day market_chart...")
        sol_market = cg.fetch_sol_market_snapshot()
        try:
            sol_chart = cg.fetch_sol_market_chart(days=7)
        except Exception as exc:
            print(f"  ! CoinGecko market_chart warning ({exc}); will align from SOL/USDC GeckoTerminal OHLCV")
            sol_chart = []
        print(
            f"  + SOL spot = ${sol_market['sol_usd']:.2f} "
            f"(24h {sol_market['sol_24h_change_pct']:+.2f}%, {len(sol_chart)} chart points)"
        )

        candidates = _collect_candidate_pools(cg)
        prioritized = _select_prioritized_candidates(candidates)

        print(f"[2/5] Fetching live GeckoTerminal OHLCV across {len(prioritized)} prioritized candidates...")
        selected_by_stratum: dict[str, list[dict[str, Any]]] = {
            STRATUM_ACTIVE_SURVIVOR: [],
            STRATUM_VOLATILE_LONG_TAIL: [],
            STRATUM_DEAD_OR_COLLAPSED: [],
        }
        used_base_mints: set[str] = set()
        sol_pool_ohlcv_backup: list[dict[str, Any]] = []

        def all_targets_met() -> bool:
            return all(len(selected_by_stratum[s]) >= TARGET_PER_STRATUM[s] for s in TARGET_PER_STRATUM)

        ohlcv_probes = 0
        max_ohlcv_probes = 48
        for cand in prioritized:
            if all_targets_met() or ohlcv_probes >= max_ohlcv_probes:
                break

            base_mint = cand.get("base_mint") or ""
            reserve = float(cand.get("reserve_usd") or 0.0)
            if base_mint and base_mint in used_base_mints:
                continue

            # Skip buckets that are already full to conserve GeckoTerminal rate budget
            if reserve >= 250_000.0 and len(selected_by_stratum[STRATUM_ACTIVE_SURVIVOR]) >= TARGET_PER_STRATUM[STRATUM_ACTIVE_SURVIVOR]:
                continue
            if (
                15_000.0 <= reserve < 250_000.0
                and float(cand.get("price_change_24h_pct") or 0) > -35.0
                and len(selected_by_stratum[STRATUM_VOLATILE_LONG_TAIL]) >= TARGET_PER_STRATUM[STRATUM_VOLATILE_LONG_TAIL]
                and len(selected_by_stratum[STRATUM_DEAD_OR_COLLAPSED]) < TARGET_PER_STRATUM[STRATUM_DEAD_OR_COLLAPSED]
            ):
                continue

            ohlcv_probes += 1
            age_h = _pool_age_hours(cand)
            use_15m_first = age_h < 12.0
            try:
                if use_15m_first:
                    bars, timeframe_label = cg.fetch_pool_ohlcv(
                        cand["pool_address"],
                        timeframe="minute",
                        aggregate=15,
                        limit=200,
                        fallback_to_15m=False,
                    )
                else:
                    bars, timeframe_label = cg.fetch_pool_ohlcv(
                        cand["pool_address"],
                        timeframe="hour",
                        aggregate=1,
                        limit=168,
                        fallback_to_15m=True,
                        min_hourly_bars=12,
                    )
            except Exception as exc:
                print(f"  ! OHLCV error for {cand['name']} ({cand['pool_address'][:8]}): {exc}", flush=True)
                continue

            if len(bars) < 12:
                continue

            stats = compute_ohlcv_stats(bars)
            stratum, reason = classify_pool_stratum(cand, stats)

            if base_mint == WSOL_MINT and not sol_pool_ohlcv_backup:
                sol_pool_ohlcv_backup = [{"ts": int(b["ts"]), "price_usd": round(float(b["close"]), 4)} for b in bars]

            if len(selected_by_stratum[stratum]) >= TARGET_PER_STRATUM[stratum]:
                continue

            record = dict(cand)
            record["ohlcv_timeframe"] = timeframe_label
            record["ohlcv_stats"] = stats
            record["stratum"] = stratum
            record["stratum_reason"] = reason
            record["ohlcv"] = bars

            selected_by_stratum[stratum].append(record)
            if base_mint:
                used_base_mints.add(base_mint)
            print(
                f"  + [{stratum}] {record['name']:<20} res=${record['reserve_usd']:>11,.0f} "
                f"bars={len(bars):>3} ({timeframe_label}) dd=-{stats['peak_to_trough_collapse_pct']:>5.1f}% "
                f"({len(selected_by_stratum[STRATUM_ACTIVE_SURVIVOR])}/"
                f"{len(selected_by_stratum[STRATUM_VOLATILE_LONG_TAIL])}/"
                f"{len(selected_by_stratum[STRATUM_DEAD_OR_COLLAPSED])})",
                flush=True,
            )

        # Fallback search specifically for low-liquidity/dead pools if DEAD_OR_COLLAPSED < 8
        if len(selected_by_stratum[STRATUM_DEAD_OR_COLLAPSED]) < 8:
            print("  * Expanding search for additional collapsed/drained Solana pools...", flush=True)
            for query in ("pump", "pepe", "doge", "cat"):
                if len(selected_by_stratum[STRATUM_DEAD_OR_COLLAPSED]) >= 9:
                    break
                try:
                    hits = cg.search_solana_pools(query, page=1)
                except Exception:
                    continue
                for h in hits[:6]:
                    if len(selected_by_stratum[STRATUM_DEAD_OR_COLLAPSED]) >= 9:
                        break
                    if _is_stable_only_pair(h):
                        continue
                    bm = h.get("base_mint") or ""
                    if bm in used_base_mints:
                        continue
                    res = float(h.get("reserve_usd") or 0.0)
                    chg = float(h.get("price_change_24h_pct") or 0.0)
                    if not (res < 5_000.0 or chg <= -40.0):
                        continue
                    try:
                        bars, tf = cg.fetch_pool_ohlcv(
                            h["pool_address"],
                            timeframe="hour",
                            aggregate=1,
                            limit=168,
                            fallback_to_15m=True,
                            min_hourly_bars=12,
                        )
                    except Exception:
                        continue
                    if len(bars) < 12:
                        continue
                    stats = compute_ohlcv_stats(bars)
                    stratum, reason = classify_pool_stratum(h, stats)
                    if stratum != STRATUM_DEAD_OR_COLLAPSED:
                        continue
                    rec = dict(h)
                    rec["discovery_source"] = f"search_{query}"
                    rec["ohlcv_timeframe"] = tf
                    rec["ohlcv_stats"] = stats
                    rec["stratum"] = stratum
                    rec["stratum_reason"] = reason
                    rec["ohlcv"] = bars
                    selected_by_stratum[stratum].append(rec)
                    if bm:
                        used_base_mints.add(bm)
                    print(
                        f"  + [{stratum}] {rec['name']:<20} res=${rec['reserve_usd']:>11,.0f} "
                        f"bars={len(bars):>3} ({tf}) dd=-{stats['peak_to_trough_collapse_pct']:>5.1f}%",
                        flush=True,
                    )

        api_tier = cg.tier_config.tier

    selected_pools = (
        selected_by_stratum[STRATUM_ACTIVE_SURVIVOR]
        + selected_by_stratum[STRATUM_VOLATILE_LONG_TAIL]
        + selected_by_stratum[STRATUM_DEAD_OR_COLLAPSED]
    )

    if not sol_chart and sol_pool_ohlcv_backup:
        sol_chart = sol_pool_ohlcv_backup

    # Step 3: Live Jupiter Lite v1 multi-size slippage probes across ALL selected unique base mints
    print(f"[3/5] Probing live Jupiter Lite v1 slippage ($100/$1K/$5K/$10K) for {len(selected_pools)} real Solana mints...")
    with JupiterSlippageProber(pace_sec=0.22) as jup:
        for pool in selected_pools:
            mint = pool.get("base_mint") or ""
            if mint == USDC_MINT:
                mint = pool.get("quote_mint") or ""
            curve = jup.probe_mint_slippage_curve(
                mint,
                float(pool.get("reserve_usd") or 0.0),
                symbol=str(pool.get("base_symbol") or ""),
                sizes_usd=DEFAULT_PROBE_SIZES_USD,
            )
            pool["jupiter_slippage"] = curve
            p1k = next((p for p in curve["points"] if p["order_usd"] == 1_000), {})
            p10k = next((p for p in curve["points"] if p["order_usd"] == 10_000), {})
            imp1k = f"{p1k['price_impact_pct']:.2f}%" if p1k.get("price_impact_pct") is not None else p1k.get("status")
            imp10k = f"{p10k['price_impact_pct']:.2f}%" if p10k.get("price_impact_pct") is not None else p10k.get("status")
            print(f"  + JUP {pool['base_symbol']:<12} ({pool['stratum']:<18}): $1K={imp1k:<16} $10K={imp10k}")

    # Step 4: Live Solana Mainnet RPC priority fees (150 slots) + batched getMultipleAccounts verification
    print("[4/5] Querying live Solana Mainnet RPC getRecentPrioritizationFees & getMultipleAccounts...")
    hot_pool_addrs = [p["pool_address"] for p in selected_pools[:15]]
    all_pool_addrs = [p["pool_address"] for p in selected_pools]
    with SolanaRpcCalibrator() as rpc:
        priority_fees = rpc.fetch_priority_fee_profile(
            locked_accounts=hot_pool_addrs,
            sol_spot_usd=float(sol_market.get("sol_usd") or 0.0),
        )
        account_checks = rpc.verify_accounts_on_chain(all_pool_addrs)

    for pool in selected_pools:
        pool["on_chain_account"] = account_checks.get(
            pool["pool_address"],
            {"on_chain_exists": False, "owner_program": None, "lamports": 0, "verified_at_slot": priority_fees["current_slot"]},
        )

    verified_count = sum(1 for p in selected_pools if p["on_chain_account"]["on_chain_exists"])
    print(
        f"  + Solana Slot {priority_fees['current_slot']:,} | "
        f"priority fees p50={priority_fees['p50_microlamports_cu']:,.0f} "
        f"p95={priority_fees['p95_microlamports_cu']:,.0f} "
        f"max={priority_fees['max_microlamports_cu']:,.0f} uLamports/CU | "
        f"on-chain pools verified: {verified_count}/{len(selected_pools)}"
    )

    cohort = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "api_tier": api_tier,
        "data_source": "CoinGecko v3 + GeckoTerminal v2 + Jupiter Lite v1 + Solana Mainnet RPC (100% Live Capture)",
        "solana_slot": int(priority_fees["current_slot"]),
        "sol_market": sol_market,
        "sol_benchmark_series": sol_chart,
        "priority_fees": priority_fees,
        "stratum_counts": {
            STRATUM_ACTIVE_SURVIVOR: len(selected_by_stratum[STRATUM_ACTIVE_SURVIVOR]),
            STRATUM_VOLATILE_LONG_TAIL: len(selected_by_stratum[STRATUM_VOLATILE_LONG_TAIL]),
            STRATUM_DEAD_OR_COLLAPSED: len(selected_by_stratum[STRATUM_DEAD_OR_COLLAPSED]),
            "total": len(selected_pools),
        },
        "on_chain_verified_count": verified_count,
        "pools": selected_pools,
        "attribution": ATTRIBUTION,
    }
    save_cohort_dataset(cohort, DEFAULT_COHORT_PATH)
    print(f"  + Saved real cohort dataset -> {DEFAULT_COHORT_PATH}")
    return cohort


def write_strategy_matrix_csv(matrix: dict[str, Any], path: Path = MATRIX_CSV_PATH) -> None:
    """Export strategy matrix + assumptions ledger header to CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ledger = matrix["assumptions_ledger"]
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["# TailBench Benchmark Strategy Matrix"])
        w.writerow(["# Attribution", f"{ATTRIBUTION['coingecko_text']} | {ATTRIBUTION['geckoterminal_text']}"])
        w.writerow(["# Execution Fill Rule", ledger["execution_fill_rule"]])
        w.writerow(["# Dead-Pool Exit Rule", ledger["dead_pool_exit_rule"]])
        w.writerow(["# Order Size USD", ledger["order_size_usd"]])
        w.writerow(["# Slippage Model", ledger["slippage_model"]])
        w.writerow(
            [
                "# Solana Priority Fee",
                f"tier={ledger['solana_priority_fee_tier']} ({ledger['solana_priority_fee_microlamports_cu']} uLamports/CU, "
                f"slot={ledger['solana_slot']}, SOL=${ledger['sol_spot_usd']})",
            ]
        )
        w.writerow(["# Universe Counts", json.dumps(ledger["universe_counts"], separators=(",", ":"))])
        w.writerow([])
        w.writerow(
            [
                "strategy",
                "name",
                "naive_survivor_return_pct",
                "bias_free_zero_friction_return_pct",
                "bias_free_net_solana_return_pct",
                "survivorship_bias_delta_pct",
                "execution_drag_delta_pct",
                "total_illusion_gap_pct",
                "naive_sharpe",
                "net_sharpe",
                "net_sortino",
                "net_calmar",
                "net_max_drawdown_pct",
                "net_win_rate_pct",
                "net_profit_factor",
                "naive_trades",
                "net_trades",
                "dead_pool_trades",
                "dead_pool_exit_trapped_trades",
                "avg_slippage_bps",
                "total_lp_fees_usd",
                "total_solana_fees_usd",
                "sol_buy_hold_return_pct",
            ]
        )
        for row in matrix["strategies"]:
            naive = row["naive_survivor_only"]
            bfz = row["bias_free_zero_friction"]
            bfn = row["bias_free_net_solana"]
            w.writerow(
                [
                    row["strategy"],
                    row["name"],
                    naive["total_return_pct"],
                    bfz["total_return_pct"],
                    bfn["total_return_pct"],
                    row["survivorship_bias_delta_pct"],
                    row["execution_drag_delta_pct"],
                    row["total_illusion_gap_pct"],
                    naive["sharpe_ratio"],
                    bfn["sharpe_ratio"],
                    bfn["sortino_ratio"],
                    bfn["calmar_ratio"],
                    bfn["max_drawdown_pct"],
                    bfn["win_rate_pct"],
                    bfn["profit_factor"],
                    naive["trade_count"],
                    bfn["trade_count"],
                    bfn["dead_pool_trades"],
                    bfn["dead_pool_exit_trapped_trades"],
                    bfn["avg_slippage_bps"],
                    bfn["total_lp_fees_usd"],
                    bfn["total_solana_fees_usd"],
                    bfn["sol_buy_hold_return_pct"],
                ]
            )


def _deconflict_y_positions(targets: list[float], min_gap: float, y_min: float, y_max: float) -> list[float]:
    """Adjust label y-positions gently so right-edge endpoint labels never overlap."""
    if not targets:
        return []
    indexed = sorted(enumerate(targets), key=lambda x: x[1])
    placed = [val for _, val in indexed]
    for i in range(1, len(placed)):
        if placed[i] - placed[i - 1] < min_gap:
            placed[i] = placed[i - 1] + min_gap
    # Push back inside top bound if needed
    if placed[-1] > y_max:
        shift = placed[-1] - y_max
        placed = [p - shift for p in placed]
    for i in range(len(placed) - 2, -1, -1):
        if placed[i + 1] - placed[i] < min_gap:
            placed[i] = placed[i + 1] - min_gap
    placed = [max(y_min, min(y_max, p)) for p in placed]
    out = [0.0] * len(targets)
    for (orig_idx, _), y_val in zip(indexed, placed):
        out[orig_idx] = y_val
    return out


def render_waterfall_chart(cohort: dict[str, Any], matrix: dict[str, Any], path: Path = WATERFALL_CHART_PATH) -> None:
    """Render 1600x900 dark quant chart: 3-stage survivorship & Solana execution waterfall."""
    path.parent.mkdir(parents=True, exist_ok=True)
    bg = "#0A0F1A"
    panel = "#111827"
    grid = "#1E293B"
    text_hi = "#F1F5F9"
    text_mid = "#94A3B8"
    cyan = "#38BDF8"
    amber = "#F59E0B"
    rose = "#F43F5E"
    emerald = "#10B981"

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.edgecolor": grid,
            "axes.labelcolor": text_hi,
            "xtick.color": text_mid,
            "ytick.color": text_hi,
        }
    )

    fig = plt.figure(figsize=(16, 9), dpi=100, facecolor=bg)
    gs = fig.add_gridspec(1, 2, width_ratios=[1.22, 1.0], left=0.135, right=0.965, top=0.80, bottom=0.125, wspace=0.22)
    ax1 = fig.add_subplot(gs[0, 0], facecolor=panel)
    ax2 = fig.add_subplot(gs[0, 1], facecolor=panel)

    rows = matrix["strategies"]
    short_names = [
        r["name"].replace("Liquidity-Gated Quality", "Liquidity-Gated\nQuality").replace("SOL Relative Rotation", "SOL Relative\nRotation").replace("Mean Reversion Dip", "Mean Reversion\nDip").replace("Momentum Breakout", "Momentum\nBreakout").replace("New Pool Sniper", "New Pool\nSniper")
        for r in rows
    ]
    y = np.arange(len(rows))
    bar_h = 0.25

    naive_vals = [float(r["naive_survivor_only"]["total_return_pct"]) for r in rows]
    bfz_vals = [float(r["bias_free_zero_friction"]["total_return_pct"]) for r in rows]
    bfn_vals = [float(r["bias_free_net_solana"]["total_return_pct"]) for r in rows]
    sb_vals = [float(r["survivorship_bias_delta_pct"]) for r in rows]
    ex_vals = [float(r["execution_drag_delta_pct"]) for r in rows]
    gap_vals = [float(r["total_illusion_gap_pct"]) for r in rows]

    # Left panel: 3 execution models side-by-side (horizontal bars for crisp readability)
    b1 = ax1.barh(y - bar_h, naive_vals, height=bar_h, color=cyan, label="Naive Survivor-Only (0 bps)", zorder=3)
    b2 = ax1.barh(y, bfz_vals, height=bar_h, color=amber, label="Bias-Free Zero-Friction (All Pools)", zorder=3)
    b3 = ax1.barh(y + bar_h, bfn_vals, height=bar_h, color=rose, label="Bias-Free Net Solana (LP + JUP + RPC)", zorder=3)

    sol_bh = float(matrix.get("sol_buy_hold_return_pct") or 0.0)
    ax1.axvline(0.0, color="#475569", linewidth=1.1, zorder=2)
    ax1.axvline(sol_bh, color=emerald, linewidth=1.4, linestyle="--", zorder=2, label=f"CoinGecko SOL B&H ({sol_bh:+.1f}%)")

    all_left = naive_vals + bfz_vals + bfn_vals + [sol_bh, 0.0]
    xmin1 = min(all_left)
    xmax1 = max(all_left)
    span1 = max(xmax1 - xmin1, 10.0)
    ax1.set_xlim(xmin1 - span1 * 0.22, xmax1 + span1 * 0.22)

    for bars_group, color in ((b1, cyan), (b2, amber), (b3, rose)):
        for rect in bars_group:
            w = rect.get_width()
            yc = rect.get_y() + rect.get_height() / 2.0
            pad = span1 * 0.018
            if w >= 0:
                ax1.text(w + pad, yc, f"{w:+.2f}%", va="center", ha="left", fontsize=8.8, color=text_hi, fontweight="bold")
            else:
                ax1.text(w - pad, yc, f"{w:+.2f}%", va="center", ha="right", fontsize=8.8, color=text_hi, fontweight="bold")

    ax1.set_yticks(y)
    ax1.set_yticklabels(short_names, fontsize=10, fontweight="bold", color=text_hi)
    ax1.invert_yaxis()
    ax1.set_xlabel("Portfolio Total Return Over Real Cohort Window (%)", fontsize=10, color=text_mid, labelpad=8)
    ax1.set_title("A. Three-Stage Return Reality Check ($1,000 Ticket)", fontsize=12.5, fontweight="bold", color=text_hi, pad=44, loc="left", parse_math=False)
    ax1.grid(axis="x", color=grid, linestyle="-", linewidth=0.7, zorder=0)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(
        loc="upper left",
        bbox_to_anchor=(0.0, 1.08),
        ncol=2,
        frameon=False,
        fontsize=8.7,
        labelcolor=text_hi,
        handlelength=1.4,
        columnspacing=1.2,
    )

    # Right panel: Survivorship Bias Delta vs Execution Drag Delta decomposition
    d_h = 0.30
    r1 = ax2.barh(y - d_h / 2.0, sb_vals, height=d_h, color=amber, label="Survivorship Bias Delta (Delta_SB)", zorder=3)
    r2 = ax2.barh(y + d_h / 2.0, ex_vals, height=d_h, color=rose, label="Solana Execution Drag (Delta_EX)", zorder=3)
    ax2.axvline(0.0, color="#475569", linewidth=1.1, zorder=2)

    all_right = sb_vals + ex_vals + [0.0]
    xmin2 = min(all_right)
    xmax2 = max(all_right)
    span2 = max(xmax2 - xmin2, 8.0)
    ax2.set_xlim(xmin2 - span2 * 0.28, xmax2 + span2 * 0.48)

    for rect in r1:
        w = rect.get_width()
        yc = rect.get_y() + rect.get_height() / 2.0
        pad = span2 * 0.022
        ha = "left" if w >= 0 else "right"
        x_pos = w + pad if w >= 0 else w - pad
        ax2.text(x_pos, yc, f"{w:+.2f}%", va="center", ha=ha, fontsize=8.8, color=amber, fontweight="bold")
    for idx, rect in enumerate(r2):
        w = rect.get_width()
        yc = rect.get_y() + rect.get_height() / 2.0
        pad = span2 * 0.022
        ha = "left" if w >= 0 else "right"
        x_pos = w + pad if w >= 0 else w - pad
        ax2.text(x_pos, yc, f"{w:+.2f}%", va="center", ha=ha, fontsize=8.8, color=rose, fontweight="bold")
        # Place total illusion gap badge neatly at right edge of ax2
        ax2.text(
            xmax2 + span2 * 0.45,
            y[idx],
            f"Gap\n{gap_vals[idx]:+.2f}%",
            va="center",
            ha="right",
            fontsize=8.6,
            color=text_hi,
            fontweight="bold",
            bbox={"boxstyle": "round,pad=0.25", "facecolor": "#1E293B", "edgecolor": "#334155", "linewidth": 0.8},
        )

    ax2.set_yticks(y)
    ax2.set_yticklabels(["" for _ in rows])
    ax2.invert_yaxis()
    ax2.set_xlabel("Return Attribution Drag (Percentage Points)", fontsize=10, color=text_mid, labelpad=8)
    ax2.set_title("B. Illusion Decomposition: Delta_SB vs. Delta_EX", fontsize=12.5, fontweight="bold", color=text_hi, pad=44, loc="left", parse_math=False)
    ax2.grid(axis="x", color=grid, linestyle="-", linewidth=0.7, zorder=0)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(
        loc="upper left",
        bbox_to_anchor=(0.0, 1.068),
        ncol=2,
        frameon=False,
        fontsize=8.7,
        labelcolor=text_hi,
        handlelength=1.4,
    )

    counts = cohort.get("stratum_counts") or {}
    slot = int(cohort.get("solana_slot") or 0)
    sol_usd = float((cohort.get("sol_market") or {}).get("sol_usd") or 0.0)
    p95_ul = float((cohort.get("priority_fees") or {}).get("p95_microlamports_cu") or 0.0)

    fig.text(
        0.03,
        0.945,
        "TailBench: Survivorship Bias & Solana Execution Friction Waterfall",
        fontsize=18,
        fontweight="bold",
        color=text_hi,
    )
    fig.text(
        0.03,
        0.905,
        f"Real Solana Cohort N={counts.get('total', 0)} pools "
        f"({counts.get(STRATUM_ACTIVE_SURVIVOR, 0)} Survivors | "
        f"{counts.get(STRATUM_VOLATILE_LONG_TAIL, 0)} Volatile Long-Tail | "
        f"{counts.get(STRATUM_DEAD_OR_COLLAPSED, 0)} Dead/Collapsed)  |  "
        f"Solana Slot #{slot:,}  |  SOL ${sol_usd:.2f}  |  p95 Priority Fee {p95_ul:,.0f} uLamports/CU",
        fontsize=10.5,
        color=text_mid,
    )
    fig.text(
        0.03,
        0.025,
        "Strict No-Lookahead: Signal close[t] -> Fill open[t+1]  |  "
        "Data provided by CoinGecko (coingecko.com/en/api)  |  "
        "On-chain data provided by GeckoTerminal (geckoterminal.com)",
        fontsize=9.2,
        color=text_mid,
    )

    fig.savefig(path, dpi=100, facecolor=bg)
    plt.close(fig)


def render_jupiter_and_capacity_chart(
    cohort: dict[str, Any],
    matrix: dict[str, Any],
    path: Path = CAPACITY_CHART_PATH,
) -> None:
    """Render 1600x900 dark quant chart: Live Jupiter v1 vs AMM slippage + 7-point order-size capacity cliff."""
    path.parent.mkdir(parents=True, exist_ok=True)
    bg = "#0A0F1A"
    panel = "#111827"
    grid = "#1E293B"
    text_hi = "#F1F5F9"
    text_mid = "#94A3B8"
    palette = ["#38BDF8", "#10B981", "#F59E0B", "#FB7185", "#A78BFA"]

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.edgecolor": grid,
            "axes.labelcolor": text_hi,
            "xtick.color": text_mid,
            "ytick.color": text_hi,
        }
    )

    fig = plt.figure(figsize=(16, 9), dpi=100, facecolor=bg)
    gs = fig.add_gridspec(1, 2, width_ratios=[1.05, 1.12], left=0.06, right=0.965, top=0.77, bottom=0.12, wspace=0.22)
    ax1 = fig.add_subplot(gs[0, 0], facecolor=panel)
    ax2 = fig.add_subplot(gs[0, 1], facecolor=panel)

    # Left panel: select 5 graduated live-quoted mints spanning survivor -> long-tail -> dead
    quoted_pools: list[tuple[float, dict[str, Any]]] = []
    for p in cohort.get("pools") or []:
        jup = p.get("jupiter_slippage") or {}
        pts = [pt for pt in (jup.get("points") or []) if pt.get("status") == "quoted" and pt.get("price_impact_pct") is not None]
        if len(pts) >= 4:
            by_sz = {int(pt["order_usd"]): float(pt["price_impact_pct"]) for pt in pts}
            imp_100 = by_sz.get(100, 0.0)
            imp_10k = by_sz.get(10_000, max(by_sz.values()))
            # Skip degenerate 100%-flat honeypots so graduated curves are clear
            if imp_100 >= 95.0 and imp_10k >= 95.0:
                continue
            quoted_pools.append((imp_10k, p))
    quoted_pools.sort(key=lambda x: x[0])

    # Pick 5 well-spaced real targets across [0.01%, 5%, 10%, 20%, 82%]
    target_bands = (0.05, 5.0, 11.0, 22.0, 82.0)
    chosen: list[dict[str, Any]] = []
    used_addrs: set[str] = set()
    for target in target_bands:
        best_p = None
        best_dist = float("inf")
        for imp10k, p in quoted_pools:
            if p["pool_address"] in used_addrs:
                continue
            dist = abs(imp10k - target)
            if dist < best_dist:
                best_dist = dist
                best_p = p
        if best_p is not None:
            used_addrs.add(best_p["pool_address"])
            chosen.append(best_p)
    if len(chosen) < 5:
        for _, p in quoted_pools:
            if p["pool_address"] not in used_addrs and len(chosen) < 5:
                used_addrs.add(p["pool_address"])
                chosen.append(p)
    chosen.sort(
        key=lambda p: max(
            float(pt["price_impact_pct"])
            for pt in (p.get("jupiter_slippage") or {}).get("points") or []
            if pt.get("price_impact_pct") is not None
        )
    )

    sizes_x = list(DEFAULT_PROBE_SIZES_USD)
    x_pos = np.arange(len(sizes_x))
    x_labels = [f"${s:,}" for s in sizes_x]

    max_y1 = 1.0
    end_labels_1: list[tuple[float, str, str]] = []
    for i, pool in enumerate(chosen):
        color = palette[i % len(palette)]
        pts = (pool.get("jupiter_slippage") or {}).get("points") or []
        by_sz = {int(pt["order_usd"]): pt for pt in pts}
        jup_x, jup_y, amm_x, amm_y = [], [], [], []
        for xi, sz in enumerate(sizes_x):
            pt = by_sz.get(sz)
            if not pt:
                continue
            amm_x.append(xi)
            amm_y.append(float(pt["amm_model_impact_pct"]))
            if pt.get("status") == "quoted" and pt.get("price_impact_pct") is not None:
                jup_x.append(xi)
                jup_y.append(float(pt["price_impact_pct"]))
                max_y1 = max(max_y1, float(pt["price_impact_pct"]))
            max_y1 = max(max_y1, float(pt["amm_model_impact_pct"]))

        sym = str(pool.get("base_symbol") or "TKN")[:10]
        res_k = float(pool.get("reserve_usd") or 0.0)
        res_lbl = f"${res_k / 1e6:.1f}M" if res_k >= 1e6 else f"${res_k / 1e3:.0f}K"
        if jup_x:
            ax1.plot(
                jup_x,
                jup_y,
                color=color,
                linewidth=2.3,
                marker="o",
                markersize=6,
                label=f"{sym} ({res_lbl}) — JUP Live",
                zorder=4,
            )
            end_labels_1.append((jup_y[-1], f"{sym} {jup_y[-1]:.1f}%", color))
        if amm_x:
            ax1.plot(amm_x, amm_y, color=color, linewidth=1.2, linestyle="--", alpha=0.55, zorder=2)

    y1_top = max(10.0, min(95.0, max_y1 * 1.15))
    ax1.axhline(0.30, color="#64748B", linewidth=1.1, linestyle=":", zorder=1)
    ax1.text(0.05, -y1_top * 0.042, "Naive 30 bps flat slippage baseline (0.30%)", fontsize=8.1, color=text_mid, va="center")

    ax1.set_ylim(-y1_top * 0.08, y1_top)
    ax1.set_xlim(-0.15, len(sizes_x) + 0.15)
    ax1.set_xticks(x_pos)
    ax1.set_xticklabels(x_labels, fontsize=9.8, color=text_hi)
    ax1.set_xlabel("Order Size (USDC -> Token Swap)", fontsize=10, color=text_mid, labelpad=8)
    ax1.set_ylabel("One-Way Price Impact (%)", fontsize=10, color=text_mid)
    ax1.set_title("A. Live Jupiter Lite v1 (Solid) vs. AMM x*y=k (Dashed)", fontsize=12.2, fontweight="bold", color=text_hi, pad=46, loc="left", parse_math=False)
    ax1.grid(True, color=grid, linewidth=0.7, zorder=0)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="upper left", frameon=True, facecolor="#0F172A", edgecolor=grid, fontsize=8.5, labelcolor=text_hi)

    if end_labels_1:
        y_adj = _deconflict_y_positions(
            [e[0] for e in end_labels_1],
            min_gap=y1_top * 0.082,
            y_min=y1_top * 0.03,
            y_max=y1_top * 0.94,
        )
        for (raw_y, txt, col), y_lbl in zip(end_labels_1, y_adj):
            ax1.plot([len(sizes_x) - 1, len(sizes_x) - 0.80], [raw_y, y_lbl], color=col, linewidth=0.85, alpha=0.65)
            ax1.text(len(sizes_x) - 0.76, y_lbl, txt, fontsize=8.3, color=col, fontweight="bold", ha="left", va="center")

    # Right panel: 7-point Order-Size Capacity Cliff across all 5 strategies
    sweep = matrix["capacity_sweep"]
    cap_sizes = matrix["capacity_sizes_usd"]
    cx = np.arange(len(cap_sizes))
    cx_labels = [f"${s}" if s < 1000 else f"${s/1000:.1f}K".replace(".0K", "K") for s in cap_sizes]

    strat_colors = {
        "liquidity_gated_quality": "#10B981",
        "sol_relative_rotation": "#38BDF8",
        "momentum_breakout": "#F59E0B",
        "mean_reversion_dip": "#A78BFA",
        "new_pool_sniper": "#F43F5E",
    }
    strat_short_tags = {
        "liquidity_gated_quality": "Quality",
        "sol_relative_rotation": "SOL Rot",
        "momentum_breakout": "Momentum",
        "mean_reversion_dip": "MeanRev",
        "new_pool_sniper": "Sniper",
    }
    strat_names = {r["strategy"]: r["name"] for r in matrix["strategies"]}

    all_y2: list[float] = [0.0]
    end_labels_2: list[tuple[float, str, str]] = []
    for strat in STRATEGY_ORDER:
        pts = sweep.get(strat) or []
        ys = [float(p["net_return_pct"]) for p in pts]
        all_y2.extend(ys)
        col = strat_colors[strat]
        lw = 2.8 if strat == "liquidity_gated_quality" else 2.1
        ax2.plot(cx, ys, color=col, linewidth=lw, marker="o", markersize=5.5, label=strat_names[strat], zorder=4)
        if ys:
            end_labels_2.append((ys[-1], f"{strat_short_tags[strat]} {ys[-1]:+.1f}%", col))

    ax2.axhline(0.0, color="#64748B", linewidth=1.1, linestyle="--", zorder=2)
    y2_min = min(all_y2)
    y2_max = max(all_y2)
    span2 = max(y2_max - y2_min, 10.0)
    ax2.set_ylim(y2_min - span2 * 0.14, y2_max + span2 * 0.16)
    ax2.set_xlim(-0.20, len(cap_sizes) + 1.35)
    ax2.set_xticks(cx)
    ax2.set_xticklabels(cx_labels, fontsize=9.8, color=text_hi)
    ax2.set_xlabel("Fixed Per-Trade Ticket Size (USD)", fontsize=10, color=text_mid, labelpad=8)
    ax2.set_ylabel("Bias-Free Net Solana Return (%)", fontsize=10, color=text_mid)
    ax2.set_title("B. Seven-Point Order-Size Capacity Cliff ($100 to $25K)", fontsize=12.2, fontweight="bold", color=text_hi, pad=46, loc="left", parse_math=False)
    ax2.grid(True, color=grid, linewidth=0.7, zorder=0)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(
        loc="upper left",
        bbox_to_anchor=(0.0, 1.095),
        ncol=3,
        frameon=False,
        fontsize=8.3,
        labelcolor=text_hi,
        handlelength=1.4,
        columnspacing=1.0,
    )

    if end_labels_2:
        yl_lo, yl_hi = ax2.get_ylim()
        y2_adj = _deconflict_y_positions(
            [e[0] for e in end_labels_2],
            min_gap=(yl_hi - yl_lo) * 0.082,
            y_min=yl_lo + (yl_hi - yl_lo) * 0.05,
            y_max=yl_hi - (yl_hi - yl_lo) * 0.05,
        )
        for (raw_y, txt, col), y_lbl in zip(end_labels_2, y2_adj):
            ax2.plot([len(cap_sizes) - 1, len(cap_sizes) - 0.72], [raw_y, y_lbl], color=col, linewidth=0.85, alpha=0.65)
            ax2.text(len(cap_sizes) - 0.66, y_lbl, txt, fontsize=8.4, color=col, fontweight="bold", ha="left", va="center")

    slot = int(cohort.get("solana_slot") or 0)
    sol_usd = float((cohort.get("sol_market") or {}).get("sol_usd") or 0.0)
    pf = cohort.get("priority_fees") or {}
    fig.text(
        0.03,
        0.945,
        "TailBench: Live Jupiter v1 Slippage Calibration & Strategy Capacity Cliff",
        fontsize=18,
        fontweight="bold",
        color=text_hi,
    )
    fig.text(
        0.03,
        0.905,
        f"Empirical Jupiter Lite v1 Routes vs. Constant-Product x*y=k  |  "
        f"Solana Mainnet Slot #{slot:,}  |  SOL ${sol_usd:.2f}  |  "
        f"Priority Fees p50={pf.get('p50_microlamports_cu', 0):,.0f} / "
        f"p95={pf.get('p95_microlamports_cu', 0):,.0f} / "
        f"max={pf.get('max_microlamports_cu', 0):,.0f} uLamports/CU",
        fontsize=10.3,
        color=text_mid,
    )
    fig.text(
        0.03,
        0.025,
        "Solid lines = Live Jupiter Lite v1 quotes; Dashed lines = Constant-product AMM x*y=k  |  "
        "Data provided by CoinGecko (coingecko.com/en/api)  |  "
        "On-chain data provided by GeckoTerminal (geckoterminal.com)",
        fontsize=9.2,
        color=text_mid,
    )

    fig.savefig(path, dpi=100, facecolor=bg)
    plt.close(fig)


def run_benchmark_and_artifacts(cohort: dict[str, Any]) -> dict[str, Any]:
    """Run full strategy matrix + capacity sweep + save JSON, CSV, and two 1600x900 dark charts."""
    print("[5/5] Running 5-strategy x 3-model backtest matrix + 7-point capacity sweep...")
    matrix = run_strategy_matrix_and_capacity_sweep(
        cohort,
        order_size_usd=1_000.0,
        slippage_model="jupiter_empirical",
        priority_fee_tier="p95",
        capacity_sizes=CAPACITY_SWEEP_SIZES_USD,
    )

    # Also store default headline waterfall curves for momentum_breakout & liquidity_gated_quality
    headline_waterfalls = {}
    for strat in STRATEGY_ORDER:
        wf = run_strategy_waterfall(
            cohort,
            BacktestConfig(
                strategy=strat,
                order_size_usd=1_000.0,
                slippage_model="jupiter_empirical",
                priority_fee_tier="p95",
                include_dead_pools=True,
            ),
        )
        headline_waterfalls[strat] = {
            "survivorship_bias_delta_pct": wf["waterfall"]["survivorship_bias_delta_pct"],
            "execution_drag_delta_pct": wf["waterfall"]["execution_drag_delta_pct"],
            "total_illusion_gap_pct": wf["waterfall"]["total_illusion_gap_pct"],
            "naive_total_return_pct": wf["waterfall"]["naive_survivor_only"]["total_return_pct"],
            "bias_free_zero_return_pct": wf["waterfall"]["bias_free_zero_friction"]["total_return_pct"],
            "bias_free_net_return_pct": wf["waterfall"]["bias_free_net_solana"]["total_return_pct"],
        }

    benchmark_payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "cohort_captured_at_utc": cohort.get("captured_at_utc"),
        "solana_slot": cohort.get("solana_slot"),
        "sol_market": cohort.get("sol_market"),
        "stratum_counts": cohort.get("stratum_counts"),
        "on_chain_verified_count": cohort.get("on_chain_verified_count"),
        "priority_fees_summary": {
            k: v for k, v in (cohort.get("priority_fees") or {}).items() if k != "slot_samples"
        },
        "matrix": matrix,
        "headline_waterfalls": headline_waterfalls,
        "attribution": ATTRIBUTION,
    }

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    BENCHMARK_JSON_PATH.write_text(json.dumps(benchmark_payload, indent=2), encoding="utf-8")
    write_strategy_matrix_csv(matrix, MATRIX_CSV_PATH)
    render_waterfall_chart(cohort, matrix, WATERFALL_CHART_PATH)
    render_jupiter_and_capacity_chart(cohort, matrix, CAPACITY_CHART_PATH)

    print("\n=== TailBench Verified Strategy Matrix ($1,000 Ticket, Jupiter Empirical, p95 Priority Fee) ===")
    for row in matrix["strategies"]:
        n = row["naive_survivor_only"]
        z = row["bias_free_zero_friction"]
        r = row["bias_free_net_solana"]
        print(
            f"  {row['strategy']:<24} | Naive={n['total_return_pct']:+7.2f}% | "
            f"BF-Zero={z['total_return_pct']:+7.2f}% (dSB={row['survivorship_bias_delta_pct']:+7.2f}%) | "
            f"Net={r['total_return_pct']:+7.2f}% (dEX={row['execution_drag_delta_pct']:+7.2f}%) | "
            f"Trades={r['trade_count']:>3} (Dead={r['dead_pool_trades']:>2}, Trap={r['dead_pool_exit_trapped_trades']:>2}) | "
            f"AvgSlip={r['avg_slippage_bps']:>7.1f} bps"
        )

    print(f"\nArtifacts generated:")
    print(f"  - {DEFAULT_COHORT_PATH}")
    print(f"  - {BENCHMARK_JSON_PATH}")
    print(f"  - {MATRIX_CSV_PATH}")
    print(f"  - {WATERFALL_CHART_PATH}")
    print(f"  - {CAPACITY_CHART_PATH}")
    return benchmark_payload


def top_up_missing_strata(path: Path = DEFAULT_COHORT_PATH) -> dict[str, Any]:
    """Load existing verified cohort and politely top up any stratum below target (10/10/10)."""
    cohort = load_cohort_dataset(path)
    existing_pools = list(cohort.get("pools") or [])
    by_stratum: dict[str, list[dict[str, Any]]] = {
        STRATUM_ACTIVE_SURVIVOR: [p for p in existing_pools if p.get("stratum") == STRATUM_ACTIVE_SURVIVOR],
        STRATUM_VOLATILE_LONG_TAIL: [p for p in existing_pools if p.get("stratum") == STRATUM_VOLATILE_LONG_TAIL],
        STRATUM_DEAD_OR_COLLAPSED: [p for p in existing_pools if p.get("stratum") == STRATUM_DEAD_OR_COLLAPSED],
    }
    used_addrs = {p["pool_address"] for p in existing_pools}
    used_mints = {p.get("base_mint") for p in existing_pools if p.get("base_mint")}

    need_lt = max(0, TARGET_PER_STRATUM[STRATUM_VOLATILE_LONG_TAIL] - len(by_stratum[STRATUM_VOLATILE_LONG_TAIL]))
    print(
        f"[Top-Up] Existing counts: SURV={len(by_stratum[STRATUM_ACTIVE_SURVIVOR])}, "
        f"LONG_TAIL={len(by_stratum[STRATUM_VOLATILE_LONG_TAIL])}, "
        f"DEAD={len(by_stratum[STRATUM_DEAD_OR_COLLAPSED])} (need {need_lt} VOLATILE_LONG_TAIL)",
        flush=True,
    )
    if need_lt == 0:
        return cohort

    newly_added: list[dict[str, Any]] = []
    with CoinGeckoMarketClient(gt_min_interval_sec=3.2) as cg:
        candidates: list[dict[str, Any]] = []
        seen_cands: set[str] = set()
        sources: list[tuple[str, Any]] = [
            ("pools_vol_p3", lambda: cg.fetch_solana_pools("pools", page=3, sort="h24_volume_usd_desc")),
            ("pools_vol_p4", lambda: cg.fetch_solana_pools("pools", page=4, sort="h24_volume_usd_desc")),
            ("orca_p2", lambda: cg.fetch_dex_pools("orca", page=2, sort="h24_volume_usd_desc")),
            ("raydium_p3", lambda: cg.fetch_dex_pools("raydium", page=3, sort="h24_volume_usd_desc")),
            ("meteora_p2", lambda: cg.fetch_dex_pools("meteora", page=2, sort="h24_volume_usd_desc")),
            ("trending_p3", lambda: cg.fetch_solana_pools("trending_pools", page=3)),
        ]
        for tag, fn in sources:
            try:
                batch = fn()
                for p in batch:
                    addr = p.get("pool_address")
                    if not addr or addr in used_addrs or addr in seen_cands or _is_stable_only_pair(p):
                        continue
                    bm = p.get("base_mint") or ""
                    if bm in used_mints:
                        continue
                    res = float(p.get("reserve_usd") or 0.0)
                    chg = float(p.get("price_change_24h_pct") or 0.0)
                    if 15_000.0 <= res < 250_000.0 and chg > -45.0:
                        p["discovery_source"] = tag
                        seen_cands.add(addr)
                        candidates.append(p)
                print(f"  + {tag}: {len(candidates)} candidate VOLATILE_LONG_TAIL pools queued", flush=True)
            except Exception as exc:
                print(f"  ! {tag} skipped: {exc}", flush=True)

        candidates.sort(key=lambda x: float(x.get("volume_24h_usd") or 0.0), reverse=True)
        for cand in candidates:
            if len(by_stratum[STRATUM_VOLATILE_LONG_TAIL]) >= TARGET_PER_STRATUM[STRATUM_VOLATILE_LONG_TAIL]:
                break
            bm = cand.get("base_mint") or ""
            if bm and bm in used_mints:
                continue
            age_h = _pool_age_hours(cand)
            try:
                if age_h < 12.0:
                    bars, tf = cg.fetch_pool_ohlcv(
                        cand["pool_address"],
                        timeframe="minute",
                        aggregate=15,
                        limit=200,
                        fallback_to_15m=False,
                    )
                else:
                    bars, tf = cg.fetch_pool_ohlcv(
                        cand["pool_address"],
                        timeframe="hour",
                        aggregate=1,
                        limit=168,
                        fallback_to_15m=True,
                        min_hourly_bars=12,
                    )
            except Exception as exc:
                print(f"  ! OHLCV skip {cand['name']}: {exc}", flush=True)
                continue
            if len(bars) < 12:
                continue
            stats = compute_ohlcv_stats(bars)
            stratum, reason = classify_pool_stratum(cand, stats)
            if stratum != STRATUM_VOLATILE_LONG_TAIL:
                continue
            rec = dict(cand)
            rec["ohlcv_timeframe"] = tf
            rec["ohlcv_stats"] = stats
            rec["stratum"] = stratum
            rec["stratum_reason"] = reason
            rec["ohlcv"] = bars
            by_stratum[stratum].append(rec)
            newly_added.append(rec)
            used_addrs.add(rec["pool_address"])
            if bm:
                used_mints.add(bm)
            print(
                f"  + [VOLATILE_LONG_TAIL] {rec['name']:<20} res=${rec['reserve_usd']:>10,.0f} "
                f"bars={len(bars):>3} ({tf}) dd=-{stats['peak_to_trough_collapse_pct']:>5.1f}% "
                f"({len(by_stratum[STRATUM_VOLATILE_LONG_TAIL])}/10)",
                flush=True,
            )

    if newly_added:
        print(f"[Top-Up] Probing live Jupiter Lite v1 for {len(newly_added)} new long-tail mints...", flush=True)
        with JupiterSlippageProber(pace_sec=0.2) as jup:
            for pool in newly_added:
                mint = pool.get("base_mint") or ""
                if mint == USDC_MINT:
                    mint = pool.get("quote_mint") or ""
                curve = jup.probe_mint_slippage_curve(
                    mint,
                    float(pool.get("reserve_usd") or 0.0),
                    symbol=str(pool.get("base_symbol") or ""),
                    sizes_usd=DEFAULT_PROBE_SIZES_USD,
                )
                pool["jupiter_slippage"] = curve
                p1k = next((p for p in curve["points"] if p["order_usd"] == 1_000), {})
                p10k = next((p for p in curve["points"] if p["order_usd"] == 10_000), {})
                imp1k = f"{p1k['price_impact_pct']:.2f}%" if p1k.get("price_impact_pct") is not None else p1k.get("status")
                imp10k = f"{p10k['price_impact_pct']:.2f}%" if p10k.get("price_impact_pct") is not None else p10k.get("status")
                print(f"  + JUP {pool['base_symbol']:<12}: $1K={imp1k:<16} $10K={imp10k}", flush=True)

        all_pools = (
            by_stratum[STRATUM_ACTIVE_SURVIVOR]
            + by_stratum[STRATUM_VOLATILE_LONG_TAIL]
            + by_stratum[STRATUM_DEAD_OR_COLLAPSED]
        )
        with SolanaRpcCalibrator() as rpc:
            accts = rpc.verify_accounts_on_chain([p["pool_address"] for p in all_pools])
            pf = rpc.fetch_priority_fee_profile(
                locked_accounts=[p["pool_address"] for p in all_pools[:15]],
                sol_spot_usd=float((cohort.get("sol_market") or {}).get("sol_usd") or 0.0),
            )
        for p in all_pools:
            p["on_chain_account"] = accts.get(
                p["pool_address"],
                {"on_chain_exists": False, "owner_program": None, "lamports": 0, "verified_at_slot": pf["current_slot"]},
            )
        cohort["pools"] = all_pools
        cohort["solana_slot"] = int(pf["current_slot"])
        cohort["priority_fees"] = pf
        cohort["captured_at_utc"] = datetime.now(timezone.utc).isoformat()
        cohort["on_chain_verified_count"] = sum(1 for p in all_pools if p["on_chain_account"]["on_chain_exists"])
        cohort["stratum_counts"] = {
            STRATUM_ACTIVE_SURVIVOR: len(by_stratum[STRATUM_ACTIVE_SURVIVOR]),
            STRATUM_VOLATILE_LONG_TAIL: len(by_stratum[STRATUM_VOLATILE_LONG_TAIL]),
            STRATUM_DEAD_OR_COLLAPSED: len(by_stratum[STRATUM_DEAD_OR_COLLAPSED]),
            "total": len(all_pools),
        }
        save_cohort_dataset(cohort, path)
        print(
            f"[Top-Up] Updated cohort saved: {cohort['stratum_counts']} "
            f"(slot={cohort['solana_slot']:,}, on-chain verified={cohort['on_chain_verified_count']}/{len(all_pools)})",
            flush=True,
        )
    return cohort


def main() -> None:
    parser = argparse.ArgumentParser(description="Build TailBench live Solana cohort & quantitative benchmarks.")
    parser.add_argument(
        "--reuse-cohort",
        action="store_true",
        help="Reuse existing data/solana_longtail_cohort.json to re-run benchmarks and re-render charts.",
    )
    parser.add_argument(
        "--top-up",
        action="store_true",
        help="Load existing data/solana_longtail_cohort.json and top up missing strata cleanly.",
    )
    args = parser.parse_args()
    if args.reuse_cohort:
        cohort = load_cohort_dataset(DEFAULT_COHORT_PATH)
    elif args.top_up:
        cohort = top_up_missing_strata(DEFAULT_COHORT_PATH)
    else:
        cohort = capture_live_solana_cohort()
    run_benchmark_and_artifacts(cohort)


if __name__ == "__main__":
    main()
