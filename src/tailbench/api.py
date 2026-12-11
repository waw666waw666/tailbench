"""FastAPI application for TailBench: Solana Long-Tail Survivorship-Bias-Free Backtester."""

from __future__ import annotations

import csv
import io
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from tailbench import ATTRIBUTION, __version__
from tailbench.backtester import (
    STRATEGY_CATALOG,
    STRATEGY_ORDER,
    BacktestConfig,
    run_strategy_matrix_and_capacity_sweep,
    run_strategy_waterfall,
    simulate_pool_sample_trades,
)
from tailbench.market_data import (
    DEFAULT_COHORT_PATH,
    PROJECT_ROOT,
    STRATUM_ACTIVE_SURVIVOR,
    STRATUM_DEAD_OR_COLLAPSED,
    STRATUM_VOLATILE_LONG_TAIL,
    load_cohort_dataset,
    resolve_api_tier,
)
from tailbench.solana_execution import (
    DEFAULT_PROBE_SIZES_USD,
    JupiterSlippageProber,
    compute_amm_slippage_pct,
    get_jupiter_quote_url,
    get_solana_rpc_url,
)

DEFAULT_WEB_DIR = PROJECT_ROOT / "web"
DEFAULT_EVIDENCE_DIR = PROJECT_ROOT / "docs" / "evidence"
_SOLANA_BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


class BacktestRequest(BaseModel):
    """Interactive POST /api/backtest payload."""

    strategy: str = Field(default="momentum_breakout", description="One of 5 TailBench strategies")
    order_size_usd: float = Field(default=1_000.0, ge=10.0, le=250_000.0)
    slippage_model: str = Field(default="jupiter_empirical")
    priority_fee_tier: str = Field(default="p95")
    include_dead_pools: bool = Field(default=True)
    stop_loss_pct: float | None = Field(default=None, ge=1.0, le=95.0)
    take_profit_pct: float | None = Field(default=None, ge=2.0, le=500.0)
    min_liquidity_usd: float | None = Field(default=None, ge=0.0)


def _compute_pool_drawdown_series(ohlcv: list[dict[str, Any]]) -> list[dict[str, Any]]:
    series: list[dict[str, Any]] = []
    peak = 0.0
    for bar in ohlcv:
        close_px = float(bar.get("close") or 0.0)
        high_px = max(float(bar.get("high") or close_px), close_px)
        if high_px > peak:
            peak = high_px
        dd = ((close_px / peak) - 1.0) * 100.0 if peak > 0 else 0.0
        ts = int(bar["ts"])
        series.append(
            {
                "ts": ts,
                "iso": datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "close": close_px,
                "peak_to_date": peak,
                "drawdown_pct": round(min(0.0, dd), 4),
            }
        )
    return series


def _summarize_pool_for_cohort(pool: dict[str, Any]) -> dict[str, Any]:
    ohlcv = pool.get("ohlcv") or []
    closes = [float(b["close"]) for b in ohlcv]
    if len(closes) > 48:
        step = max(1, len(closes) // 48)
        sparkline = closes[::step]
        if sparkline[-1] != closes[-1]:
            sparkline.append(closes[-1])
    else:
        sparkline = closes

    summary = {k: v for k, v in pool.items() if k != "ohlcv"}
    summary["bar_count"] = len(ohlcv)
    summary["sparkline"] = sparkline
    return summary


def _build_audit_csv(
    cohort: dict[str, Any],
    *,
    strategy: str,
    order_size_usd: float,
    slippage_model: str,
    priority_fee_tier: str,
) -> str:
    if strategy not in STRATEGY_CATALOG:
        raise ValueError(f"Unknown strategy '{strategy}'. Expected one of {STRATEGY_ORDER}.")
    strategy_rows: list[dict[str, Any]] = []
    selected_wf: dict[str, Any] | None = None
    for strat_id in STRATEGY_ORDER:
        res = run_strategy_waterfall(
            cohort,
            BacktestConfig(
                strategy=strat_id,
                order_size_usd=order_size_usd,
                slippage_model=slippage_model,
                priority_fee_tier=priority_fee_tier,
                include_dead_pools=True,
            ),
        )
        if strat_id == strategy:
            selected_wf = res
        w = res["waterfall"]
        strategy_rows.append(
            {
                "strategy": strat_id,
                "name": STRATEGY_CATALOG[strat_id]["name"],
                "naive_survivor_only": w["naive_survivor_only"],
                "bias_free_zero_friction": w["bias_free_zero_friction"],
                "bias_free_net_solana": w["bias_free_net_solana"],
                "survivorship_bias_delta_pct": w["survivorship_bias_delta_pct"],
                "execution_drag_delta_pct": w["execution_drag_delta_pct"],
                "total_illusion_gap_pct": w["total_illusion_gap_pct"],
            }
        )
    assert selected_wf is not None
    matrix = {"strategies": strategy_rows}
    wf = selected_wf
    ledger = wf["assumptions_ledger"]

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["# TailBench Quantitative Audit & Assumptions Report"])
    writer.writerow(["# Attribution (CoinGecko)", f"{ATTRIBUTION['coingecko_text']} ({ATTRIBUTION['coingecko_url']})"])
    writer.writerow(
        ["# Attribution (GeckoTerminal)", f"{ATTRIBUTION['geckoterminal_text']} ({ATTRIBUTION['geckoterminal_url']})"]
    )
    writer.writerow(["# Execution Fill Rule", ledger["execution_fill_rule"]])
    writer.writerow(["# Dead-Pool Exit Rule", ledger["dead_pool_exit_rule"]])
    writer.writerow(["# Order Size USD", ledger["order_size_usd"]])
    writer.writerow(["# Initial Capital USD", ledger["initial_capital_usd"]])
    writer.writerow(["# Slippage Model", ledger["slippage_model"]])
    writer.writerow(
        [
            "# Solana Priority Fee",
            f"tier={ledger['solana_priority_fee_tier']} ({ledger['solana_priority_fee_microlamports_cu']} uLamports/CU, "
            f"slot={ledger['solana_slot']}, SOL=${ledger['sol_spot_usd']}, per_swap=${ledger['per_swap_solana_fee_usd']})",
        ]
    )
    writer.writerow(["# Universe Counts", json.dumps(ledger["universe_counts"], separators=(",", ":"))])
    writer.writerow(
        ["# Venue LP Fee Schedule (bps)", json.dumps(ledger["venue_lp_fee_schedule_bps"], separators=(",", ":"))]
    )
    writer.writerow([])

    writer.writerow(["[STRATEGY_MATRIX]"])
    writer.writerow(
        [
            "strategy",
            "name",
            "naive_survivor_return_pct",
            "bias_free_zero_friction_return_pct",
            "bias_free_net_solana_return_pct",
            "survivorship_bias_delta_pct",
            "execution_drag_delta_pct",
            "total_illusion_gap_pct",
            "net_sharpe_ratio",
            "net_sortino_ratio",
            "net_calmar_ratio",
            "net_max_drawdown_pct",
            "net_win_rate_pct",
            "net_trade_count",
            "dead_pool_trades",
            "dead_pool_exit_trapped_trades",
            "avg_slippage_bps",
            "total_lp_fees_usd",
            "total_solana_fees_usd",
            "sol_buy_hold_return_pct",
            "order_size_usd",
            "slippage_model",
            "priority_fee_tier",
        ]
    )
    for row in matrix["strategies"]:
        naive = row["naive_survivor_only"]
        bf_zero = row["bias_free_zero_friction"]
        bf_net = row["bias_free_net_solana"]
        writer.writerow(
            [
                row["strategy"],
                row["name"],
                naive["total_return_pct"],
                bf_zero["total_return_pct"],
                bf_net["total_return_pct"],
                row["survivorship_bias_delta_pct"],
                row["execution_drag_delta_pct"],
                row["total_illusion_gap_pct"],
                bf_net["sharpe_ratio"],
                bf_net["sortino_ratio"],
                bf_net["calmar_ratio"],
                bf_net["max_drawdown_pct"],
                bf_net["win_rate_pct"],
                bf_net["trade_count"],
                bf_net["dead_pool_trades"],
                bf_net["dead_pool_exit_trapped_trades"],
                bf_net["avg_slippage_bps"],
                bf_net["total_lp_fees_usd"],
                bf_net["total_solana_fees_usd"],
                bf_net["sol_buy_hold_return_pct"],
                order_size_usd,
                slippage_model,
                priority_fee_tier,
            ]
        )

    writer.writerow([])
    writer.writerow([f"[EXECUTED_TRADES:{strategy}]"])
    writer.writerow(
        [
            "pool_address",
            "pool_name",
            "symbol",
            "stratum",
            "dex_id",
            "reserve_usd",
            "entry_iso",
            "exit_iso",
            "entry_price",
            "exit_price",
            "gross_return_pct",
            "net_return_pct",
            "net_pnl_usd",
            "lp_fee_bps",
            "lp_fee_usd",
            "entry_slippage_bps",
            "exit_slippage_bps",
            "avg_slippage_bps",
            "slippage_source",
            "solana_fee_usd",
            "dead_pool_exit_trapped",
            "exit_reason",
            "hold_bars",
        ]
    )
    for tr in wf["waterfall"]["bias_free_net_solana"]["trades"]:
        writer.writerow(
            [
                tr["pool_address"],
                tr["pool_name"],
                tr["symbol"],
                tr["stratum"],
                tr["dex_id"],
                tr["reserve_usd"],
                tr["entry_iso"],
                tr["exit_iso"],
                tr["entry_price"],
                tr["exit_price"],
                tr["gross_return_pct"],
                tr["net_return_pct"],
                tr["net_pnl_usd"],
                tr["lp_fee_bps"],
                tr["lp_fee_usd"],
                tr["entry_slippage_bps"],
                tr["exit_slippage_bps"],
                tr["avg_slippage_bps"],
                tr["slippage_source"],
                tr["solana_fee_usd"],
                tr["dead_pool_exit_trapped"],
                tr["exit_reason"],
                tr["hold_bars"],
            ]
        )

    return buf.getvalue()


def create_app(
    *,
    cohort_data: dict[str, Any] | None = None,
    cohort_path: Path | None = None,
    evidence_dir: Path | None = None,
    web_dir: Path | None = None,
    prober: JupiterSlippageProber | None = None,
) -> FastAPI:
    """Create configured TailBench FastAPI application."""
    app = FastAPI(
        title="TailBench",
        version=__version__,
        description="Survivorship-Bias-Free Solana Long-Tail DEX Strategy Backtester & Live Jupiter Slippage Lab",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    resolved_cohort_path = cohort_path or DEFAULT_COHORT_PATH
    resolved_evidence_dir = (evidence_dir or DEFAULT_EVIDENCE_DIR).resolve()
    resolved_web_dir = (web_dir or DEFAULT_WEB_DIR).resolve()
    state: dict[str, Any] = {"cohort": cohort_data, "waterfall_cache": {}, "matrix_cache": {}}

    def get_cohort() -> dict[str, Any]:
        if state["cohort"] is None:
            try:
                state["cohort"] = load_cohort_dataset(resolved_cohort_path)
            except FileNotFoundError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        return state["cohort"]

    def _serve_web_file(filename: str, media_type: str) -> Response:
        target = (resolved_web_dir / filename).resolve()
        if target.parent != resolved_web_dir or not target.is_file():
            raise HTTPException(status_code=404, detail=f"Frontend asset '{filename}' not found.")
        return FileResponse(path=str(target), media_type=media_type)

    @app.get("/", include_in_schema=False)
    def serve_index() -> Response:
        return _serve_web_file("index.html", "text/html; charset=utf-8")

    @app.get("/styles.css", include_in_schema=False)
    def serve_styles() -> Response:
        return _serve_web_file("styles.css", "text/css; charset=utf-8")

    @app.get("/app.js", include_in_schema=False)
    def serve_app_js() -> Response:
        return _serve_web_file("app.js", "application/javascript; charset=utf-8")

    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        tier_cfg, _ = resolve_api_tier()
        pool_count = 0
        solana_slot = 0
        try:
            cohort = get_cohort()
            pool_count = len(cohort.get("pools") or [])
            solana_slot = int(cohort.get("solana_slot") or 0)
        except HTTPException:
            pass
        return {
            "status": "ok",
            "service": "TailBench",
            "version": __version__,
            "api_tier": tier_cfg.tier,
            "solana_rpc_url": get_solana_rpc_url(),
            "jupiter_url": get_jupiter_quote_url(),
            "cohort_pool_count": pool_count,
            "solana_slot": solana_slot,
            "strategies": list(STRATEGY_ORDER),
            "attribution": ATTRIBUTION,
        }

    @app.get("/api/cohort")
    def api_cohort() -> dict[str, Any]:
        cohort = get_cohort()
        pools = cohort.get("pools") or []
        stratum_counts = {
            STRATUM_ACTIVE_SURVIVOR: sum(1 for p in pools if p.get("stratum") == STRATUM_ACTIVE_SURVIVOR),
            STRATUM_VOLATILE_LONG_TAIL: sum(1 for p in pools if p.get("stratum") == STRATUM_VOLATILE_LONG_TAIL),
            STRATUM_DEAD_OR_COLLAPSED: sum(1 for p in pools if p.get("stratum") == STRATUM_DEAD_OR_COLLAPSED),
            "total": len(pools),
        }
        return {
            "captured_at_utc": cohort.get("captured_at_utc"),
            "api_tier": cohort.get("api_tier", "public_zero_key"),
            "data_source": cohort.get("data_source", "CoinGecko v3 + GeckoTerminal v2 + Jupiter Lite v1 + Solana Mainnet RPC"),
            "solana_slot": int(cohort.get("solana_slot") or 0),
            "sol_market": cohort.get("sol_market") or {},
            "priority_fees": cohort.get("priority_fees") or {},
            "stratum_counts": stratum_counts,
            "pools": [_summarize_pool_for_cohort(p) for p in pools],
            "strategies": [STRATEGY_CATALOG[s] for s in STRATEGY_ORDER],
            "attribution": ATTRIBUTION,
        }

    @app.get("/api/pool/{pool_address}")
    def api_pool_detail(
        pool_address: str,
        strategy: str = Query(default="momentum_breakout"),
        order_size_usd: float = Query(default=1_000.0, ge=10.0, le=250_000.0),
        slippage_model: str = Query(default="jupiter_empirical"),
        priority_fee_tier: str = Query(default="p95"),
    ) -> dict[str, Any]:
        cohort = get_cohort()
        pool = next((p for p in (cohort.get("pools") or []) if p.get("pool_address") == pool_address), None)
        if pool is None:
            raise HTTPException(status_code=404, detail=f"Pool '{pool_address}' not found in cohort.")

        ohlcv = pool.get("ohlcv") or []
        drawdown_series = _compute_pool_drawdown_series(ohlcv)
        reserve_usd = float(pool.get("reserve_usd") or 0.0)
        amm_curve = [
            {
                "order_usd": int(sz),
                "amm_model_impact_pct": compute_amm_slippage_pct(float(sz), reserve_usd),
            }
            for sz in DEFAULT_PROBE_SIZES_USD
        ]
        try:
            sample_trades = simulate_pool_sample_trades(
                cohort,
                pool_address,
                strategy=strategy,
                order_size_usd=order_size_usd,
                slippage_model=slippage_model,
                priority_fee_tier=priority_fee_tier,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return {
            "pool": {k: v for k, v in pool.items() if k != "ohlcv"},
            "ohlcv": ohlcv,
            "drawdown_series": drawdown_series,
            "jupiter_slippage": pool.get("jupiter_slippage"),
            "amm_curve": amm_curve,
            "sample_trades": sample_trades,
            "attribution": ATTRIBUTION,
        }

    @app.post("/api/backtest")
    def api_backtest(req: BacktestRequest) -> dict[str, Any]:
        cohort = get_cohort()
        cache_key = (
            req.strategy,
            round(float(req.order_size_usd), 2),
            req.slippage_model,
            req.priority_fee_tier,
            bool(req.include_dead_pools),
            req.stop_loss_pct,
            req.take_profit_pct,
            req.min_liquidity_usd,
        )
        cached = state["waterfall_cache"].get(cache_key)
        if cached is not None:
            return cached
        try:
            cfg = BacktestConfig(
                strategy=req.strategy,
                order_size_usd=req.order_size_usd,
                slippage_model=req.slippage_model,
                priority_fee_tier=req.priority_fee_tier,
                include_dead_pools=req.include_dead_pools,
                stop_loss_pct=req.stop_loss_pct,
                take_profit_pct=req.take_profit_pct,
                min_liquidity_usd=req.min_liquidity_usd,
            )
            result = run_strategy_waterfall(cohort, cfg)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        result["attribution"] = ATTRIBUTION
        if len(state["waterfall_cache"]) < 64:
            state["waterfall_cache"][cache_key] = result
        return result

    @app.get("/api/matrix")
    def api_matrix(
        order_size_usd: float = Query(default=1_000.0, ge=10.0, le=250_000.0),
        slippage_model: str = Query(default="jupiter_empirical"),
        priority_fee_tier: str = Query(default="p95"),
    ) -> dict[str, Any]:
        cohort = get_cohort()
        mkey = (round(float(order_size_usd), 2), slippage_model, priority_fee_tier)
        cached = state["matrix_cache"].get(mkey)
        if cached is not None:
            return cached
        # Fast path: reuse verified precomputed benchmark matrix when defaults & cohort slot match exactly
        if (
            cohort_data is None
            and mkey == (1000.0, "jupiter_empirical", "p95")
        ):
            bench_path = resolved_evidence_dir / "tailbench-benchmark.json"
            if bench_path.is_file():
                try:
                    bench = json.loads(bench_path.read_text(encoding="utf-8"))
                    bench_matrix = bench.get("matrix") if isinstance(bench.get("matrix"), dict) else {}
                    if (
                        int(bench.get("solana_slot") or 0) == int(cohort.get("solana_slot") or -1)
                        and isinstance(bench_matrix.get("strategies"), list)
                        and isinstance(bench_matrix.get("capacity_sweep"), dict)
                    ):
                        bench_resp = dict(bench_matrix)
                        bench_resp["attribution"] = ATTRIBUTION
                        state["matrix_cache"][mkey] = bench_resp
                        return bench_resp
                except (OSError, json.JSONDecodeError, KeyError, TypeError):
                    pass
        try:
            matrix = run_strategy_matrix_and_capacity_sweep(
                cohort,
                order_size_usd=order_size_usd,
                slippage_model=slippage_model,
                priority_fee_tier=priority_fee_tier,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        matrix["attribution"] = ATTRIBUTION
        if len(state["matrix_cache"]) < 16:
            state["matrix_cache"][mkey] = matrix
        return matrix

    @app.get("/api/slippage/{mint}")
    def api_slippage(
        mint: str,
        live: bool = Query(default=False),
        reserve_usd: float | None = Query(default=None, ge=0.0),
    ) -> dict[str, Any]:
        cohort = get_cohort()
        matched_pool = next(
            (
                p
                for p in (cohort.get("pools") or [])
                if p.get("base_mint") == mint or p.get("pool_address") == mint
            ),
            None,
        )
        effective_mint = matched_pool["base_mint"] if matched_pool and matched_pool.get("base_mint") else mint
        effective_reserve = (
            float(reserve_usd)
            if reserve_usd is not None
            else float((matched_pool or {}).get("reserve_usd") or 0.0)
        )
        symbol = str((matched_pool or {}).get("base_symbol") or effective_mint[:6])

        if live:
            if matched_pool is None and not _SOLANA_BASE58_RE.match(effective_mint):
                raise HTTPException(
                    status_code=422,
                    detail="Invalid Solana Base58 mint address for live Jupiter probe.",
                )
            try:
                if prober is not None:
                    curve = prober.probe_mint_slippage_curve(effective_mint, effective_reserve, symbol=symbol)
                else:
                    with JupiterSlippageProber() as live_prober:
                        curve = live_prober.probe_mint_slippage_curve(effective_mint, effective_reserve, symbol=symbol)
                return {
                    "mint": effective_mint,
                    "symbol": symbol,
                    "pool_address": (matched_pool or {}).get("pool_address"),
                    "pool_name": (matched_pool or {}).get("name"),
                    "stratum": (matched_pool or {}).get("stratum"),
                    "reserve_usd": round(effective_reserve, 2),
                    "live": True,
                    "curve": curve,
                    "attribution": ATTRIBUTION,
                }
            except Exception as exc:
                cached = (matched_pool or {}).get("jupiter_slippage")
                if cached:
                    return {
                        "mint": effective_mint,
                        "symbol": symbol,
                        "pool_address": (matched_pool or {}).get("pool_address"),
                        "pool_name": (matched_pool or {}).get("name"),
                        "stratum": (matched_pool or {}).get("stratum"),
                        "reserve_usd": round(effective_reserve, 2),
                        "live": False,
                        "live_fallback_reason": f"{type(exc).__name__}: {exc}",
                        "curve": cached,
                        "attribution": ATTRIBUTION,
                    }
                raise HTTPException(status_code=502, detail=f"Live Jupiter probe failed: {exc}") from exc

        cached = (matched_pool or {}).get("jupiter_slippage")
        if cached:
            return {
                "mint": effective_mint,
                "symbol": symbol,
                "pool_address": (matched_pool or {}).get("pool_address"),
                "pool_name": (matched_pool or {}).get("name"),
                "stratum": (matched_pool or {}).get("stratum"),
                "reserve_usd": round(effective_reserve, 2),
                "live": False,
                "curve": cached,
                "attribution": ATTRIBUTION,
            }

        fallback_points = [
            {
                "order_usd": int(sz),
                "status": "amm_only",
                "price_impact_pct": None,
                "out_amount": None,
                "route_labels": [],
                "amm_model_impact_pct": compute_amm_slippage_pct(float(sz), effective_reserve),
                "jup_vs_amm_ratio": None,
                "error_code": None,
            }
            for sz in DEFAULT_PROBE_SIZES_USD
        ]
        return {
            "mint": effective_mint,
            "symbol": symbol,
            "pool_address": (matched_pool or {}).get("pool_address"),
            "pool_name": (matched_pool or {}).get("name"),
            "stratum": (matched_pool or {}).get("stratum"),
            "reserve_usd": round(effective_reserve, 2),
            "live": False,
            "curve": {
                "mint": effective_mint,
                "symbol": symbol,
                "reserve_usd": round(effective_reserve, 2),
                "source": "amm_model_only",
                "points": fallback_points,
                "quoted_count": 0,
                "avg_jup_vs_amm_ratio": None,
            },
            "attribution": ATTRIBUTION,
        }

    @app.get("/api/export/csv")
    def api_export_csv(
        strategy: str = Query(default="momentum_breakout"),
        order_size_usd: float = Query(default=1_000.0, ge=10.0, le=250_000.0),
        slippage_model: str = Query(default="jupiter_empirical"),
        priority_fee_tier: str = Query(default="p95"),
    ) -> PlainTextResponse:
        cohort = get_cohort()
        try:
            csv_text = _build_audit_csv(
                cohort,
                strategy=strategy,
                order_size_usd=order_size_usd,
                slippage_model=slippage_model,
                priority_fee_tier=priority_fee_tier,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="tailbench-audit-report.csv"'},
        )

    @app.get("/api/benchmark")
    def api_benchmark() -> dict[str, Any]:
        bench_path = resolved_evidence_dir / "tailbench-benchmark.json"
        if bench_path.is_file():
            payload = json.loads(bench_path.read_text(encoding="utf-8"))
            payload["attribution"] = ATTRIBUTION
            return payload
        cohort = get_cohort()
        computed = run_strategy_matrix_and_capacity_sweep(cohort)
        computed["attribution"] = ATTRIBUTION
        return computed

    @app.get("/api/evidence/{filename}")
    def api_evidence(filename: str) -> Response:
        if "/" in filename or "\\" in filename or ".." in filename:
            raise HTTPException(status_code=400, detail="Invalid evidence filename.")
        target = (resolved_evidence_dir / filename).resolve()
        if target.parent != resolved_evidence_dir or not target.is_file():
            raise HTTPException(status_code=404, detail=f"Evidence file '{filename}' not found.")
        suffix = target.suffix.lower()
        media_map = {
            ".png": "image/png",
            ".json": "application/json",
            ".csv": "text/csv; charset=utf-8",
        }
        return FileResponse(path=str(target), media_type=media_map.get(suffix, "application/octet-stream"))

    return app


app = create_app()


def main() -> None:
    """CLI entrypoint for `tailbench-api`."""
    host = (os.getenv("TAILBENCH_HOST") or "127.0.0.1").strip()
    port = int(os.getenv("TAILBENCH_PORT") or "8085")
    uvicorn.run("tailbench.api:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
