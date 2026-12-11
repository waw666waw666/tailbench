"""Offline deterministic pytest suite for TailBench quantitative backtester & FastAPI endpoints."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tailbench import ATTRIBUTION
from tailbench.api import create_app
from tailbench.backtester import (
    CAPACITY_SWEEP_SIZES_USD,
    EXECUTION_FILL_RULE,
    STRATEGY_ORDER,
    BacktestConfig,
    run_strategy_matrix_and_capacity_sweep,
    run_strategy_waterfall,
)
from tailbench.market_data import (
    STRATUM_ACTIVE_SURVIVOR,
    STRATUM_DEAD_OR_COLLAPSED,
    STRATUM_VOLATILE_LONG_TAIL,
    CoinGeckoMarketClient,
    classify_pool_stratum,
    compute_ohlcv_stats,
    resolve_api_tier,
)
from tailbench.solana_execution import (
    DEFAULT_SWAP_COMPUTE_UNITS,
    SOLANA_BASE_FEE_LAMPORTS,
    JupiterSlippageProber,
    SolanaRpcCalibrator,
    compute_amm_slippage_pct,
    compute_dead_pool_exit_haircut,
    compute_solana_tx_fee_usd,
    estimate_slippage_pct,
    get_venue_lp_fee_bps,
)


def _make_bars(
    start_ts: int,
    prices: list[float],
    *,
    step_sec: int = 3600,
    open_offset_ratio: float = 0.004,
    vol_base: float = 50_000.0,
    vol_spikes: dict[int, float] | None = None,
) -> list[dict[str, Any]]:
    bars: list[dict[str, Any]] = []
    spikes = vol_spikes or {}
    for i, close_px in enumerate(prices):
        prev_close = prices[i - 1] if i > 0 else close_px
        open_px = round(prev_close * (1.0 + open_offset_ratio), 8)
        high_px = round(max(open_px, close_px) * 1.012, 8)
        low_px = round(min(open_px, close_px) * 0.988, 8)
        vol = spikes.get(i, vol_base * (1.0 + 0.1 * (i % 3)))
        bars.append(
            {
                "ts": start_ts + i * step_sec,
                "open": open_px,
                "high": high_px,
                "low": low_px,
                "close": round(close_px, 8),
                "volume_usd": round(vol, 2),
            }
        )
    return bars


def _build_synthetic_cohort() -> dict[str, Any]:
    """Build a realistic 3-stratum offline cohort with deterministic OHLCV, Jupiter curves & RPC fees."""
    base_ts = 1_760_000_000
    n_bars = 80

    # Survivor 1: clean uptrend with breakouts & pullbacks
    surv1_px = [1.0 * (1.0 + 0.008 * i + 0.05 * math.sin(i / 4.0)) for i in range(n_bars)]
    surv1_bars = _make_bars(
        base_ts,
        surv1_px,
        vol_base=250_000.0,
        vol_spikes={15: 650_000.0, 32: 720_000.0, 52: 800_000.0},
    )

    # Survivor 2: cyclical dip-and-recover blue chip
    surv2_px = [10.0 * (1.0 + 0.004 * i + 0.09 * math.sin(i / 3.5)) for i in range(n_bars)]
    surv2_bars = _make_bars(
        base_ts,
        surv2_px,
        vol_base=180_000.0,
        vol_spikes={18: 550_000.0, 42: 610_000.0},
    )

    # Volatile long-tail: choppy mid-cap with sharp pumps & mean reversion
    lt_px = [
        0.50 * (1.0 + 0.14 * math.sin(i / 2.6) - 0.002 * i + (0.18 if i in (14, 15, 36, 37) else 0.0))
        for i in range(n_bars)
    ]
    lt_bars = _make_bars(
        base_ts,
        lt_px,
        vol_base=25_000.0,
        vol_spikes={14: 95_000.0, 36: 110_000.0},
    )

    # Dead/Collapsed 1: initial hype pump then -92% rug collapse with drained reserve $1,200
    dead1_px: list[float] = []
    for i in range(n_bars):
        if i < 12:
            dead1_px.append(0.10 * (1.0 + 0.05 * i))
        elif i < 16:
            dead1_px.append(0.16 * (1.0 + 0.12 * (i - 11)))
        else:
            decay = max(0.015, 0.24 * (0.91 ** (i - 15)))
            dead1_px.append(decay)
    dead1_bars = _make_bars(
        base_ts,
        dead1_px,
        vol_base=12_000.0,
        vol_spikes={12: 65_000.0, 14: 90_000.0, 15: 110_000.0},
    )

    # Dead/Collapsed 2: brief bounce dead-cat trap then -85% bleed with $900 reserve
    dead2_px: list[float] = []
    for i in range(n_bars):
        if i < 10:
            dead2_px.append(1.0 + 0.03 * i)
        elif i < 15:
            dead2_px.append(1.30 + 0.10 * (i - 9))
        elif i in (28, 29):
            dead2_px.append(0.55)
        else:
            dead2_px.append(max(0.08, 1.75 * (0.92 ** (i - 14))))
    dead2_bars = _make_bars(
        base_ts,
        dead2_px,
        vol_base=8_000.0,
        vol_spikes={11: 42_000.0, 28: 35_000.0},
    )

    sol_series = [
        {"ts": base_ts + i * 3600, "price_usd": round(100.0 * (1.0 - 0.001 * i), 4)}
        for i in range(n_bars)
    ]

    pools = [
        {
            "pool_address": "PoolSurv11111111111111111111111111111111111",
            "name": "BONK / USDC",
            "base_symbol": "BONK",
            "quote_symbol": "USDC",
            "base_mint": "MintSurv11111111111111111111111111111111111",
            "quote_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
            "dex_id": "raydium",
            "dex_name": "Raydium",
            "reserve_usd": 2_500_000.0,
            "volume_24h_usd": 4_200_000.0,
            "price_usd": surv1_bars[-1]["close"],
            "price_change_24h_pct": 8.4,
            "ohlcv_timeframe": "1h",
            "ohlcv_stats": compute_ohlcv_stats(surv1_bars),
            "stratum": STRATUM_ACTIVE_SURVIVOR,
            "stratum_reason": "Established survivor reserve $2,500,000",
            "ohlcv": surv1_bars,
            "jupiter_slippage": {
                "mint": "MintSurv11111111111111111111111111111111111",
                "symbol": "BONK",
                "reserve_usd": 2_500_000.0,
                "source": "jupiter_lite_v1_live",
                "quoted_count": 4,
                "avg_jup_vs_amm_ratio": 0.9,
                "points": [
                    {"order_usd": 100, "status": "quoted", "price_impact_pct": 0.01, "route_labels": ["Raydium"], "amm_model_impact_pct": compute_amm_slippage_pct(100, 2_500_000)},
                    {"order_usd": 1000, "status": "quoted", "price_impact_pct": 0.02, "route_labels": ["Raydium"], "amm_model_impact_pct": compute_amm_slippage_pct(1000, 2_500_000)},
                    {"order_usd": 5000, "status": "quoted", "price_impact_pct": 0.09, "route_labels": ["Raydium", "Orca"], "amm_model_impact_pct": compute_amm_slippage_pct(5000, 2_500_000)},
                    {"order_usd": 10000, "status": "quoted", "price_impact_pct": 0.18, "route_labels": ["Raydium", "Orca"], "amm_model_impact_pct": compute_amm_slippage_pct(10000, 2_500_000)},
                ],
            },
        },
        {
            "pool_address": "PoolSurv22222222222222222222222222222222222",
            "name": "JUP / USDC",
            "base_symbol": "JUP",
            "quote_symbol": "USDC",
            "base_mint": "MintSurv22222222222222222222222222222222222",
            "quote_mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
            "dex_id": "orca",
            "dex_name": "Orca",
            "reserve_usd": 1_800_000.0,
            "volume_24h_usd": 3_100_000.0,
            "price_usd": surv2_bars[-1]["close"],
            "price_change_24h_pct": 4.2,
            "ohlcv_timeframe": "1h",
            "ohlcv_stats": compute_ohlcv_stats(surv2_bars),
            "stratum": STRATUM_ACTIVE_SURVIVOR,
            "stratum_reason": "Established survivor reserve $1,800,000",
            "ohlcv": surv2_bars,
            "jupiter_slippage": {
                "mint": "MintSurv22222222222222222222222222222222222",
                "symbol": "JUP",
                "reserve_usd": 1_800_000.0,
                "source": "jupiter_lite_v1_live",
                "quoted_count": 4,
                "avg_jup_vs_amm_ratio": 1.0,
                "points": [
                    {"order_usd": 100, "status": "quoted", "price_impact_pct": 0.01, "route_labels": ["Orca"], "amm_model_impact_pct": compute_amm_slippage_pct(100, 1_800_000)},
                    {"order_usd": 1000, "status": "quoted", "price_impact_pct": 0.03, "route_labels": ["Orca"], "amm_model_impact_pct": compute_amm_slippage_pct(1000, 1_800_000)},
                    {"order_usd": 5000, "status": "quoted", "price_impact_pct": 0.14, "route_labels": ["Orca"], "amm_model_impact_pct": compute_amm_slippage_pct(5000, 1_800_000)},
                    {"order_usd": 10000, "status": "quoted", "price_impact_pct": 0.28, "route_labels": ["Orca", "Meteora"], "amm_model_impact_pct": compute_amm_slippage_pct(10000, 1_800_000)},
                ],
            },
        },
        {
            "pool_address": "PoolTail33333333333333333333333333333333333",
            "name": "JELLY / SOL",
            "base_symbol": "JELLY",
            "quote_symbol": "SOL",
            "base_mint": "MintTail33333333333333333333333333333333333",
            "quote_mint": "So11111111111111111111111111111111111111112",
            "dex_id": "pumpswap",
            "dex_name": "PumpSwap",
            "reserve_usd": 36_000.0,
            "volume_24h_usd": 120_000.0,
            "price_usd": lt_bars[-1]["close"],
            "price_change_24h_pct": -14.5,
            "ohlcv_timeframe": "1h",
            "ohlcv_stats": compute_ohlcv_stats(lt_bars),
            "stratum": STRATUM_VOLATILE_LONG_TAIL,
            "stratum_reason": "Active long-tail reserve $36,000",
            "ohlcv": lt_bars,
            "jupiter_slippage": {
                "mint": "MintTail33333333333333333333333333333333333",
                "symbol": "JELLY",
                "reserve_usd": 36_000.0,
                "source": "jupiter_lite_v1_live",
                "quoted_count": 4,
                "avg_jup_vs_amm_ratio": 2.1,
                "points": [
                    {"order_usd": 100, "status": "quoted", "price_impact_pct": 1.8, "route_labels": ["Pump.fun Amm"], "amm_model_impact_pct": compute_amm_slippage_pct(100, 36_000)},
                    {"order_usd": 1000, "status": "quoted", "price_impact_pct": 6.5, "route_labels": ["Pump.fun Amm"], "amm_model_impact_pct": compute_amm_slippage_pct(1000, 36_000)},
                    {"order_usd": 5000, "status": "quoted", "price_impact_pct": 18.0, "route_labels": ["Meteora", "Pump.fun Amm"], "amm_model_impact_pct": compute_amm_slippage_pct(5000, 36_000)},
                    {"order_usd": 10000, "status": "quoted", "price_impact_pct": 36.0, "route_labels": ["Meteora", "Pump.fun Amm"], "amm_model_impact_pct": compute_amm_slippage_pct(10000, 36_000)},
                ],
            },
        },
        {
            "pool_address": "PoolDead44444444444444444444444444444444444",
            "name": "RUGCAT / SOL",
            "base_symbol": "RUGCAT",
            "quote_symbol": "SOL",
            "base_mint": "MintDead44444444444444444444444444444444444",
            "quote_mint": "So11111111111111111111111111111111111111112",
            "dex_id": "pump-fun",
            "dex_name": "Pump.fun",
            "reserve_usd": 1_200.0,
            "volume_24h_usd": 18_500.0,
            "price_usd": dead1_bars[-1]["close"],
            "price_change_24h_pct": -91.2,
            "ohlcv_timeframe": "1h",
            "ohlcv_stats": compute_ohlcv_stats(dead1_bars),
            "stratum": STRATUM_DEAD_OR_COLLAPSED,
            "stratum_reason": "Drained reserve $1,200 & -93% collapse",
            "ohlcv": dead1_bars,
            "jupiter_slippage": {
                "mint": "MintDead44444444444444444444444444444444444",
                "symbol": "RUGCAT",
                "reserve_usd": 1_200.0,
                "source": "jupiter_lite_v1_live",
                "quoted_count": 1,
                "avg_jup_vs_amm_ratio": 1.6,
                "points": [
                    {"order_usd": 100, "status": "quoted", "price_impact_pct": 6.4, "route_labels": ["Pump.fun"], "amm_model_impact_pct": compute_amm_slippage_pct(100, 1_200)},
                    {"order_usd": 1000, "status": "illiquid_no_route", "price_impact_pct": None, "route_labels": [], "amm_model_impact_pct": compute_amm_slippage_pct(1000, 1_200), "error_code": "COULD_NOT_FIND_ANY_ROUTE"},
                    {"order_usd": 5000, "status": "illiquid_no_route", "price_impact_pct": None, "route_labels": [], "amm_model_impact_pct": compute_amm_slippage_pct(5000, 1_200), "error_code": "COULD_NOT_FIND_ANY_ROUTE"},
                    {"order_usd": 10000, "status": "illiquid_no_route", "price_impact_pct": None, "route_labels": [], "amm_model_impact_pct": compute_amm_slippage_pct(10000, 1_200), "error_code": "COULD_NOT_FIND_ANY_ROUTE"},
                ],
            },
        },
        {
            "pool_address": "PoolDead55555555555555555555555555555555555",
            "name": "BLEED / SOL",
            "base_symbol": "BLEED",
            "quote_symbol": "SOL",
            "base_mint": "MintDead55555555555555555555555555555555555",
            "quote_mint": "So11111111111111111111111111111111111111112",
            "dex_id": "meteora",
            "dex_name": "Meteora",
            "reserve_usd": 900.0,
            "volume_24h_usd": 9_400.0,
            "price_usd": dead2_bars[-1]["close"],
            "price_change_24h_pct": -85.0,
            "ohlcv_timeframe": "1h",
            "ohlcv_stats": compute_ohlcv_stats(dead2_bars),
            "stratum": STRATUM_DEAD_OR_COLLAPSED,
            "stratum_reason": "Drained reserve $900 & -95% collapse",
            "ohlcv": dead2_bars,
            "jupiter_slippage": {
                "mint": "MintDead55555555555555555555555555555555555",
                "symbol": "BLEED",
                "reserve_usd": 900.0,
                "source": "jupiter_lite_v1_live",
                "quoted_count": 0,
                "avg_jup_vs_amm_ratio": None,
                "points": [
                    {"order_usd": sz, "status": "illiquid_no_route", "price_impact_pct": None, "route_labels": [], "amm_model_impact_pct": compute_amm_slippage_pct(sz, 900), "error_code": "TOKEN_NOT_TRADABLE"}
                    for sz in (100, 1000, 5000, 10000)
                ],
            },
        },
    ]

    return {
        "captured_at_utc": "2026-12-03T12:00:00+00:00",
        "api_tier": "public_zero_key",
        "data_source": "Synthetic Deterministic Unit Test Fixture",
        "solana_slot": 476_976_564,
        "sol_market": {"sol_usd": 63.06, "sol_24h_vol_usd": 5_200_000_000.0, "sol_24h_change_pct": -12.8},
        "sol_benchmark_series": sol_series,
        "priority_fees": {
            "current_slot": 476_976_564,
            "sample_count": 150,
            "nonzero_count": 120,
            "p50_microlamports_cu": 25_000.0,
            "p75_microlamports_cu": 80_000.0,
            "p95_microlamports_cu": 250_000.0,
            "max_microlamports_cu": 650_000.0,
            "mean_microlamports_cu": 68_000.0,
            "compute_units_per_swap": DEFAULT_SWAP_COMPUTE_UNITS,
            "base_fee_lamports": SOLANA_BASE_FEE_LAMPORTS,
            "slot_samples": [{"slot": 476_976_415 + i, "prioritization_fee": 1000 * (i % 50)} for i in range(150)],
        },
        "stratum_counts": {
            STRATUM_ACTIVE_SURVIVOR: 2,
            STRATUM_VOLATILE_LONG_TAIL: 1,
            STRATUM_DEAD_OR_COLLAPSED: 2,
            "total": 5,
        },
        "pools": pools,
        "attribution": ATTRIBUTION,
    }


def test_three_tier_coingecko_routing_and_key_isolation() -> None:
    cfg_pub, hdr_pub = resolve_api_tier({})
    assert cfg_pub.tier == "public_zero_key"
    assert cfg_pub.has_key is False
    assert hdr_pub == {}

    cfg_demo, hdr_demo = resolve_api_tier({"COINGECKO_DEMO_API_KEY": "demo-secret-123"})
    assert cfg_demo.tier == "demo"
    assert cfg_demo.header_name == "x-cg-demo-api-key"
    assert hdr_demo["x-cg-demo-api-key"] == "demo-secret-123"
    assert "demo-secret-123" not in repr(cfg_demo)

    cfg_pro, hdr_pro = resolve_api_tier(
        {"COINGECKO_PRO_API_KEY": "pro-secret-999", "COINGECKO_DEMO_API_KEY": "demo-secret-123"}
    )
    assert cfg_pro.tier == "pro"
    assert cfg_pro.coingecko_base_url.startswith("https://pro-api.coingecko.com")
    assert hdr_pro["x-cg-pro-api-key"] == "pro-secret-999"
    assert "pro-secret-999" not in repr(cfg_pro)


def test_geckoterminal_rate_pacing_and_429_backoff() -> None:
    call_count = 0
    sleeps: list[float] = []
    clock = {"t": 100.0}

    def fake_sleep(sec: float) -> None:
        sleeps.append(sec)
        clock["t"] += sec

    def fake_monotonic() -> float:
        return clock["t"]

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count <= 2:
            return httpx.Response(429, json={"error": "rate_limited"})
        return httpx.Response(200, json={"data": [], "included": []})

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as raw_client:
        cg = CoinGeckoMarketClient(
            gt_min_interval_sec=2.35,
            backoff_seconds=(5.0, 10.0, 20.0),
            client=raw_client,
            env={},
            sleep_fn=fake_sleep,
            monotonic_fn=fake_monotonic,
        )
        pools = cg.fetch_solana_pools("pools", page=1)
        assert pools == []
        assert call_count == 3
        assert 5.0 in sleeps and 10.0 in sleeps


def test_ohlcv_15m_fallback_for_young_pools() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/ohlcv/hour" in str(request.url):
            return httpx.Response(
                200,
                json={"data": {"attributes": {"ohlcv_list": [[1760003600, 1.0, 1.1, 0.9, 1.05, 1000.0]]}}},
            )
        if "/ohlcv/minute" in str(request.url):
            rows = [[1760000000 + i * 900, 1.0, 1.2, 0.8, 1.0 - i * 0.02, 500.0] for i in range(25)]
            return httpx.Response(200, json={"data": {"attributes": {"ohlcv_list": list(reversed(rows))}}})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as raw_client:
        cg = CoinGeckoMarketClient(gt_min_interval_sec=0.0, client=raw_client, env={})
        bars, tf = cg.fetch_pool_ohlcv("PoolYoung111", fallback_to_15m=True, min_hourly_bars=12)
        assert tf == "15m"
        assert len(bars) == 25
        assert [b["ts"] for b in bars] == sorted(b["ts"] for b in bars)


def test_pool_stratum_classification() -> None:
    s1, _ = classify_pool_stratum({"reserve_usd": 500_000.0}, {"peak_to_trough_collapse_pct": 22.0, "close_vs_peak_drawdown_pct": 12.0})
    assert s1 == STRATUM_ACTIVE_SURVIVOR

    s2, _ = classify_pool_stratum({"reserve_usd": 45_000.0}, {"peak_to_trough_collapse_pct": 38.0, "close_vs_peak_drawdown_pct": 25.0})
    assert s2 == STRATUM_VOLATILE_LONG_TAIL

    s3, _ = classify_pool_stratum({"reserve_usd": 2_200.0}, {"peak_to_trough_collapse_pct": 20.0, "close_vs_peak_drawdown_pct": 10.0})
    assert s3 == STRATUM_DEAD_OR_COLLAPSED

    s4, _ = classify_pool_stratum({"reserve_usd": 40_000.0}, {"peak_to_trough_collapse_pct": 74.5, "close_vs_peak_drawdown_pct": 70.0})
    assert s4 == STRATUM_DEAD_OR_COLLAPSED


def test_amm_xyk_formula_and_zero_reserve_cap() -> None:
    # Exact formula: order / (2 * reserve + order) * 100
    assert compute_amm_slippage_pct(1_000.0, 50_000.0) == pytest.approx((1000.0 / 101000.0) * 100.0, rel=1e-4)
    assert compute_amm_slippage_pct(10_000.0, 10_000.0) == pytest.approx((10000.0 / 30000.0) * 100.0, rel=1e-4)
    assert compute_amm_slippage_pct(1_000.0, 0.0) == 85.0
    assert compute_amm_slippage_pct(0.0, 50_000.0) == 0.0


def test_venue_lp_fee_schedule() -> None:
    assert get_venue_lp_fee_bps("raydium") == 25.0
    assert get_venue_lp_fee_bps("raydium-clmm") == 25.0
    assert get_venue_lp_fee_bps("pumpswap") == 25.0
    assert get_venue_lp_fee_bps("pump-fun-amm") == 25.0
    assert get_venue_lp_fee_bps("orca") == 30.0
    assert get_venue_lp_fee_bps("meteora-dlmm") == 30.0
    assert get_venue_lp_fee_bps("pump-fun") == 100.0
    assert get_venue_lp_fee_bps("unknown-dex") == 30.0


def test_dead_pool_exit_haircut_rules() -> None:
    # Deep pool: no haircut
    pct, trapped = compute_dead_pool_exit_haircut(1_000.0, 100_000.0)
    assert pct == 0.0 and trapped is False

    # Drained reserve < $2,500 triggers haircut even on small ticket
    pct2, trapped2 = compute_dead_pool_exit_haircut(100.0, 1_000.0)
    assert trapped2 is True
    assert pct2 == pytest.approx(5.0, abs=1e-4)

    # Order > 0.5x reserve triggers haircut capped at 85%
    pct3, trapped3 = compute_dead_pool_exit_haircut(5_000.0, 1_000.0)
    assert trapped3 is True
    assert pct3 == 85.0


def test_jupiter_empirical_interpolation_and_no_route_haircut() -> None:
    curve = {
        "points": [
            {"order_usd": 100, "status": "quoted", "price_impact_pct": 2.0},
            {"order_usd": 1000, "status": "quoted", "price_impact_pct": 6.0},
            {"order_usd": 5000, "status": "quoted", "price_impact_pct": 18.0},
            {"order_usd": 10000, "status": "quoted", "price_impact_pct": 36.0},
        ]
    }
    direct, src = estimate_slippage_pct(1000.0, 36_000.0, slippage_model="jupiter_empirical", jupiter_curve=curve)
    assert direct == pytest.approx(6.0, abs=1e-4) and src == "jupiter_direct"

    mid, src_mid = estimate_slippage_pct(3000.0, 36_000.0, slippage_model="jupiter_empirical", jupiter_curve=curve)
    assert mid == pytest.approx(12.0, abs=1e-4) and src_mid == "jupiter_interpolated"

    up, src_up = estimate_slippage_pct(25_000.0, 36_000.0, slippage_model="jupiter_empirical", jupiter_curve=curve)
    assert up > 36.0 and src_up == "jupiter_extrapolated_up"

    dead_curve = {"points": [{"order_usd": 1000, "status": "illiquid_no_route", "price_impact_pct": None}]}
    dead_slip, dead_src = estimate_slippage_pct(1000.0, 1_200.0, slippage_model="jupiter_empirical", jupiter_curve=dead_curve)
    assert dead_slip >= 40.0 and dead_src == "jupiter_no_route_haircut"


def test_solana_priority_fee_usd_math() -> None:
    # (5_000 + 250_000 * 200_000 / 1e6) = 55_000 lamports = 0.000055 SOL * $100 = $0.0055
    fee = compute_solana_tx_fee_usd(200_000.0, 100.0, compute_units=250_000, base_fee_lamports=5_000)
    assert fee == pytest.approx(0.0055, abs=1e-6)


def test_strict_no_lookahead_invariance_all_five_strategies() -> None:
    """Violently perturbing future bars[K+1:] must NEVER alter signals/fills decided at t <= K-1."""
    base_cohort = _build_synthetic_cohort()
    cutoff_k = 45

    truncated = copy.deepcopy(base_cohort)
    perturbed = copy.deepcopy(base_cohort)
    for pool in truncated["pools"]:
        pool["ohlcv"] = pool["ohlcv"][: cutoff_k + 1]
    for pool in perturbed["pools"]:
        for idx in range(cutoff_k + 1, len(pool["ohlcv"])):
            mult = 12.0 if idx % 2 == 0 else 0.02
            for field in ("open", "high", "low", "close"):
                pool["ohlcv"][idx][field] = round(pool["ohlcv"][idx][field] * mult, 8)
            pool["ohlcv"][idx]["volume_usd"] *= 50.0

    cutoff_ts = base_cohort["pools"][0]["ohlcv"][cutoff_k]["ts"]

    for strat in STRATEGY_ORDER:
        cfg = BacktestConfig(strategy=strat, order_size_usd=1_000.0, include_dead_pools=True)
        res_trunc = run_strategy_waterfall(truncated, cfg)["waterfall"]["bias_free_net_solana"]["trades"]
        res_pert = run_strategy_waterfall(perturbed, cfg)["waterfall"]["bias_free_net_solana"]["trades"]

        # Compare every entry up to cutoff_ts and every non-end_of_window exit up to cutoff_ts
        entries_trunc = [(t["pool_address"], t["entry_ts"], t["entry_price"]) for t in res_trunc if t["entry_ts"] <= cutoff_ts]
        entries_pert = [(t["pool_address"], t["entry_ts"], t["entry_price"]) for t in res_pert if t["entry_ts"] <= cutoff_ts]
        assert entries_trunc == entries_pert, f"Lookahead detected in entries for {strat}"

        exits_trunc = [
            (t["pool_address"], t["entry_ts"], t["exit_ts"], t["exit_price"], t["exit_reason"])
            for t in res_trunc
            if t["exit_ts"] <= cutoff_ts and t["exit_reason"] != "end_of_window"
        ]
        exits_pert = [
            (t["pool_address"], t["entry_ts"], t["exit_ts"], t["exit_price"], t["exit_reason"])
            for t in res_pert
            if t["exit_ts"] <= cutoff_ts and t["exit_reason"] != "end_of_window"
        ]
        assert exits_trunc == exits_pert, f"Lookahead detected in exits for {strat}"


def test_signal_close_fill_next_open_exactness() -> None:
    """Entry triggered on bar t close MUST fill at bars[t+1]['open'], never bars[t]['close']."""
    base_ts = 1_760_000_000
    bars = []
    for i in range(25):
        close_px = 1.00 if i < 14 else (1.35 if i == 14 else 1.40)
        open_px = 1.00 if i < 15 else (1.77 if i == 15 else 1.40)
        bars.append(
            {
                "ts": base_ts + i * 3600,
                "open": open_px,
                "high": max(open_px, close_px) * 1.01,
                "low": min(open_px, close_px) * 0.99,
                "close": close_px,
                "volume_usd": 500_000.0 if i == 14 else 50_000.0,
            }
        )
    cohort = _build_synthetic_cohort()
    cohort["pools"] = [
        {
            **cohort["pools"][0],
            "pool_address": "PoolExactFill111",
            "ohlcv": bars,
        }
    ]
    wf = run_strategy_waterfall(cohort, BacktestConfig(strategy="momentum_breakout", order_size_usd=1_000.0))
    trades = wf["waterfall"]["bias_free_zero_friction"]["trades"]
    assert len(trades) >= 1
    first = trades[0]
    assert first["entry_ts"] == bars[15]["ts"]
    assert first["entry_price"] == pytest.approx(1.77, abs=1e-6)


def test_survivorship_bias_and_execution_drag_additivity() -> None:
    cohort = _build_synthetic_cohort()
    for strat in STRATEGY_ORDER:
        wf = run_strategy_waterfall(cohort, BacktestConfig(strategy=strat, order_size_usd=1_000.0))["waterfall"]
        sb = wf["survivorship_bias_delta_pct"]
        ex = wf["execution_drag_delta_pct"]
        gap = wf["total_illusion_gap_pct"]
        assert sb + ex == pytest.approx(gap, abs=1e-3)
        if wf["bias_free_net_solana"]["trade_count"] > 0:
            assert ex <= 0.0, f"Execution friction should not increase returns for {strat}"

    # Ungated sniper hits dead pools & gets trapped; liquidity_gated_quality avoids dead pools completely
    sniper_net = run_strategy_waterfall(cohort, BacktestConfig(strategy="new_pool_sniper", order_size_usd=1_000.0))["waterfall"]["bias_free_net_solana"]
    qual_net = run_strategy_waterfall(cohort, BacktestConfig(strategy="liquidity_gated_quality", order_size_usd=1_000.0))["waterfall"]["bias_free_net_solana"]
    assert sniper_net["dead_pool_trades"] > 0
    assert sniper_net["dead_pool_exit_trapped_trades"] > 0
    assert qual_net["dead_pool_trades"] == 0


def test_assumptions_ledger_completeness() -> None:
    cohort = _build_synthetic_cohort()
    res = run_strategy_waterfall(cohort, BacktestConfig(strategy="momentum_breakout", order_size_usd=1_000.0))
    ledger = res["assumptions_ledger"]
    required_keys = {
        "universe_counts",
        "order_size_usd",
        "slippage_model",
        "venue_lp_fee_schedule_bps",
        "solana_priority_fee_tier",
        "solana_priority_fee_microlamports_cu",
        "compute_units_per_swap",
        "solana_base_fee_lamports",
        "sol_spot_usd",
        "solana_slot",
        "dead_pool_exit_rule",
        "execution_fill_rule",
    }
    assert required_keys.issubset(ledger.keys())
    assert ledger["execution_fill_rule"] == EXECUTION_FILL_RULE


def test_order_size_capacity_cliff_monotonic_slippage() -> None:
    cohort = _build_synthetic_cohort()
    matrix = run_strategy_matrix_and_capacity_sweep(cohort, order_size_usd=1_000.0)
    assert matrix["capacity_sizes_usd"] == list(CAPACITY_SWEEP_SIZES_USD)
    sniper_sweep = matrix["capacity_sweep"]["new_pool_sniper"]
    assert len(sniper_sweep) == 7
    slips = [row["avg_slippage_bps"] for row in sniper_sweep]
    assert slips[-1] > slips[0]
    assert sniper_sweep[-1]["net_return_pct"] < sniper_sweep[0]["net_return_pct"]


def test_fastapi_health_cohort_pool_and_backtest_routes(tmp_path: Path) -> None:
    cohort = _build_synthetic_cohort()
    app = create_app(cohort_data=cohort, evidence_dir=tmp_path, web_dir=tmp_path)
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    h = r_health.json()
    assert h["status"] == "ok" and h["service"] == "TailBench" and h["cohort_pool_count"] == 5
    assert h["attribution"] == ATTRIBUTION

    r_cohort = client.get("/api/cohort")
    assert r_cohort.status_code == 200
    c = r_cohort.json()
    assert c["stratum_counts"]["total"] == 5
    assert len(c["pools"]) == 5
    assert c["attribution"] == ATTRIBUTION

    addr = cohort["pools"][0]["pool_address"]
    r_pool = client.get(f"/api/pool/{addr}")
    assert r_pool.status_code == 200
    p = r_pool.json()
    assert len(p["ohlcv"]) == 80 and len(p["drawdown_series"]) == 80
    assert p["attribution"] == ATTRIBUTION

    assert client.get("/api/pool/NonExistentPool999").status_code == 404

    r_bt = client.post(
        "/api/backtest",
        json={
            "strategy": "momentum_breakout",
            "order_size_usd": 1000,
            "slippage_model": "jupiter_empirical",
            "priority_fee_tier": "p95",
            "include_dead_pools": True,
        },
    )
    assert r_bt.status_code == 200
    bt = r_bt.json()
    assert "waterfall" in bt and "assumptions_ledger" in bt and "sol_benchmark_curve" in bt
    assert bt["attribution"] == ATTRIBUTION

    assert client.post("/api/backtest", json={"strategy": "invalid_strat"}).status_code == 422


def test_fastapi_matrix_slippage_and_csv_export(tmp_path: Path) -> None:
    cohort = _build_synthetic_cohort()

    def jup_handler(request: httpx.Request) -> httpx.Response:
        amt = int(request.url.params["amount"])
        imp = 0.01 if amt <= 100_000_000 else 0.08
        return httpx.Response(
            200,
            json={
                "priceImpactPct": str(imp),
                "outAmount": "123456789",
                "routePlan": [{"swapInfo": {"label": "Raydium"}}],
            },
        )

    mock_client = httpx.Client(transport=httpx.MockTransport(jup_handler))
    prober = JupiterSlippageProber(pace_sec=0.0, client=mock_client)
    app = create_app(cohort_data=cohort, evidence_dir=tmp_path, web_dir=tmp_path, prober=prober)
    client = TestClient(app)

    r_mat = client.get("/api/matrix?order_size_usd=1000&slippage_model=amm_xyk&priority_fee_tier=p50")
    assert r_mat.status_code == 200
    mat = r_mat.json()
    assert len(mat["strategies"]) == 5
    assert set(mat["capacity_sweep"].keys()) == set(STRATEGY_ORDER)
    assert mat["attribution"] == ATTRIBUTION

    mint = cohort["pools"][2]["base_mint"]
    r_slip_cached = client.get(f"/api/slippage/{mint}?live=false")
    assert r_slip_cached.status_code == 200 and r_slip_cached.json()["live"] is False

    r_slip_live = client.get(f"/api/slippage/{mint}?live=true")
    assert r_slip_live.status_code == 200
    sl_live = r_slip_live.json()
    assert sl_live["live"] is True
    assert sl_live["curve"]["quoted_count"] == 4
    assert sl_live["attribution"] == ATTRIBUTION

    # Reject malformed non-Base58 mint addresses before calling Jupiter live
    assert client.get("/api/slippage/not-a-valid-mint!@?live=true").status_code == 422

    r_csv = client.get("/api/export/csv?strategy=new_pool_sniper&order_size_usd=1000")
    assert r_csv.status_code == 200
    assert "text/csv" in r_csv.headers["content-type"]
    body = r_csv.text
    assert "Data provided by CoinGecko" in body
    assert "[STRATEGY_MATRIX]" in body
    assert "[EXECUTED_TRADES:new_pool_sniper]" in body
    mock_client.close()


def test_fastapi_evidence_path_traversal_protection(tmp_path: Path) -> None:
    cohort = _build_synthetic_cohort()
    ev_dir = tmp_path / "evidence"
    ev_dir.mkdir()
    (ev_dir / "valid.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
    (tmp_path / "secret.txt").write_text("should-not-leak", encoding="utf-8")

    app = create_app(cohort_data=cohort, evidence_dir=ev_dir, web_dir=tmp_path)
    client = TestClient(app)

    assert client.get("/api/evidence/valid.json").status_code == 200
    assert client.get("/api/evidence/..%2Fsecret.txt").status_code in (400, 404)
    assert client.get("/api/evidence/nonexistent.png").status_code == 404

    # Verify default /api/matrix precomputed benchmark fast-path matches nested matrix structure
    cohort_file = tmp_path / "cohort.json"
    cohort_file.write_text(json.dumps(cohort), encoding="utf-8")
    (ev_dir / "tailbench-benchmark.json").write_text(
        json.dumps(
            {
                "solana_slot": cohort["solana_slot"],
                "matrix": {
                    "order_size_usd": 1000.0,
                    "slippage_model": "jupiter_empirical",
                    "priority_fee_tier": "p95",
                    "strategies": [{"strategy": "fastpath_marker"}],
                    "capacity_sweep": {"momentum_breakout": []},
                    "assumptions_ledger": {},
                },
            }
        ),
        encoding="utf-8",
    )
    fast_app = create_app(cohort_path=cohort_file, evidence_dir=ev_dir, web_dir=tmp_path)
    fast_client = TestClient(fast_app)
    r_fast = fast_client.get("/api/matrix")
    assert r_fast.status_code == 200
    assert r_fast.json()["strategies"] == [{"strategy": "fastpath_marker"}]


def test_solana_rpc_calibrator_mocked() -> None:
    def rpc_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body["method"]
        if method == "getSlot":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": 476_999_001})
        if method == "getRecentPrioritizationFees":
            samples = [{"slot": 476_998_850 + i, "prioritizationFee": i * 2_000} for i in range(150)]
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": samples})
        if method == "getMultipleAccounts":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {
                        "context": {"slot": 476_999_001},
                        "value": [
                            {"owner": "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8", "lamports": 12_345_678},
                            None,
                        ],
                    },
                },
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(rpc_handler)) as raw_client:
        cal = SolanaRpcCalibrator(rpc_url="https://mock.rpc", client=raw_client)
        pf = cal.fetch_priority_fee_profile(["PoolA"], sol_spot_usd=65.0)
        assert pf["current_slot"] == 476_999_001
        assert pf["sample_count"] == 150
        assert pf["max_microlamports_cu"] == 298_000.0
        assert pf["p95_microlamports_cu"] > pf["p50_microlamports_cu"]

        acct = cal.verify_accounts_on_chain(["PoolA", "PoolDeadMissing"])
        assert acct["PoolA"]["on_chain_exists"] is True
        assert acct["PoolDeadMissing"]["on_chain_exists"] is False
