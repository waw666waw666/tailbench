"""Strict no-lookahead event-driven Solana DEX backtester with 3-stage bias & friction waterfall."""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np

from tailbench.market_data import (
    STRATUM_ACTIVE_SURVIVOR,
    STRATUM_DEAD_OR_COLLAPSED,
    STRATUM_VOLATILE_LONG_TAIL,
)
from tailbench.solana_execution import (
    DEAD_POOL_HAIRCUT_CAP_PCT,
    DEAD_POOL_RESERVE_FLOOR_USD,
    DEFAULT_SWAP_COMPUTE_UNITS,
    SOLANA_BASE_FEE_LAMPORTS,
    VENUE_LP_FEE_SCHEDULE_BPS,
    compute_dead_pool_exit_haircut,
    compute_solana_tx_fee_usd,
    estimate_slippage_pct,
    get_venue_lp_fee_bps,
    resolve_priority_fee_microlamports,
)

CAPACITY_SWEEP_SIZES_USD: tuple[int, ...] = (100, 500, 1_000, 2_500, 5_000, 10_000, 25_000)

EXECUTION_FILL_RULE = "Signal at close[t], fill at open[t+1] (strict no-lookahead)"
DEAD_POOL_EXIT_RULE = (
    f"When reserve_usd < max(2 * order_size_usd, ${DEAD_POOL_RESERVE_FLOOR_USD:,.0f}) "
    f"or Jupiter returns illiquid_no_route, exit slippage floor = "
    f"min({DEAD_POOL_HAIRCUT_CAP_PCT:.0f}%, (order_usd / max(reserve_usd, 100)) * 50%) "
    f"and dead_pool_exit_trapped = True"
)

STRATEGY_CATALOG: dict[str, dict[str, Any]] = {
    "momentum_breakout": {
        "id": "momentum_breakout",
        "name": "Momentum Breakout",
        "short_desc": "8-bar high breakout with >=1.15x volume expansion; exits on 6-bar SMA break or risk stops.",
        "default_stop_loss_pct": 12.0,
        "default_take_profit_pct": 28.0,
        "default_min_liquidity_usd": 0.0,
        "max_hold_bars": 36,
    },
    "mean_reversion_dip": {
        "id": "mean_reversion_dip",
        "name": "Mean Reversion Dip",
        "short_desc": "Buys <= -1.35 z-score dips below 10-bar SMA; catches falling knives on dying pools.",
        "default_stop_loss_pct": 15.0,
        "default_take_profit_pct": 22.0,
        "default_min_liquidity_usd": 0.0,
        "max_hold_bars": 24,
    },
    "new_pool_sniper": {
        "id": "new_pool_sniper",
        "name": "New Pool Sniper",
        "short_desc": "Snipes opening launch momentum (bar >= 1 green surge) & sharp 2-bar volume pumps across all pools.",
        "default_stop_loss_pct": 18.0,
        "default_take_profit_pct": 40.0,
        "default_min_liquidity_usd": 0.0,
        "max_hold_bars": 18,
    },
    "liquidity_gated_quality": {
        "id": "liquidity_gated_quality",
        "name": "Liquidity-Gated Quality",
        "short_desc": "Enforces >=$50K reserve, <=2% TVL size cap, <=2.5% pre-trade Jupiter impact gate, EMA6/18 & 8% trail.",
        "default_stop_loss_pct": 8.0,
        "default_take_profit_pct": 20.0,
        "default_min_liquidity_usd": 50_000.0,
        "max_hold_bars": 48,
    },
    "sol_relative_rotation": {
        "id": "sol_relative_rotation",
        "name": "SOL Relative Rotation",
        "short_desc": "Rotates into pools outperforming CoinGecko SOL spot by >= +3% over 6 bars above 8-bar SMA.",
        "default_stop_loss_pct": 12.0,
        "default_take_profit_pct": 25.0,
        "default_min_liquidity_usd": 0.0,
        "max_hold_bars": 30,
    },
}

STRATEGY_ORDER: tuple[str, ...] = (
    "momentum_breakout",
    "mean_reversion_dip",
    "new_pool_sniper",
    "liquidity_gated_quality",
    "sol_relative_rotation",
)

POSITION_SLOTS_CAPITAL_MULTIPLIER = 25.0


@dataclass(frozen=True)
class BacktestConfig:
    """Explicit parameters for a TailBench quantitative backtest run."""

    strategy: str = "momentum_breakout"
    order_size_usd: float = 1_000.0
    slippage_model: str = "jupiter_empirical"
    priority_fee_tier: str = "p95"
    include_dead_pools: bool = True
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    min_liquidity_usd: float | None = None

    def normalized(self) -> "BacktestConfig":
        strat = (self.strategy or "momentum_breakout").strip().lower()
        if strat not in STRATEGY_CATALOG:
            raise ValueError(f"Unknown strategy '{self.strategy}'. Choose from: {', '.join(STRATEGY_ORDER)}")
        meta = STRATEGY_CATALOG[strat]
        order_sz = max(10.0, float(self.order_size_usd))
        slip_model = (self.slippage_model or "jupiter_empirical").strip().lower()
        if slip_model not in ("jupiter_empirical", "amm_xyk", "flat_30bps"):
            raise ValueError(
                f"Unknown slippage_model '{self.slippage_model}'. Choose from: jupiter_empirical, amm_xyk, flat_30bps"
            )
        fee_tier = (self.priority_fee_tier or "p95").strip().lower()
        if fee_tier not in ("zero", "p50", "p75", "p95", "max", "peak"):
            raise ValueError(
                f"Unknown priority_fee_tier '{self.priority_fee_tier}'. Choose from: zero, p50, p75, p95, max"
            )
        sl = float(self.stop_loss_pct) if self.stop_loss_pct is not None else float(meta["default_stop_loss_pct"])
        tp = float(self.take_profit_pct) if self.take_profit_pct is not None else float(meta["default_take_profit_pct"])
        min_liq = (
            float(self.min_liquidity_usd)
            if self.min_liquidity_usd is not None
            else float(meta["default_min_liquidity_usd"])
        )
        if strat == "liquidity_gated_quality":
            min_liq = max(min_liq, 50_000.0)
        return BacktestConfig(
            strategy=strat,
            order_size_usd=order_sz,
            slippage_model=slip_model,
            priority_fee_tier="max" if fee_tier == "peak" else fee_tier,
            include_dead_pools=bool(self.include_dead_pools),
            stop_loss_pct=max(1.0, min(95.0, sl)),
            take_profit_pct=max(2.0, min(500.0, tp)),
            min_liquidity_usd=max(0.0, min_liq),
        )


def _ts_to_iso(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ema_series(values: list[float], span: int) -> list[float]:
    if not values:
        return []
    alpha = 2.0 / (span + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(alpha * v + (1.0 - alpha) * out[-1])
    return out


def _lookup_sol_price_at_or_before(
    sol_ts: list[int],
    sol_px: list[float],
    target_ts: int,
) -> float | None:
    """Strict no-lookahead lookup: returns SOL price at latest timestamp <= target_ts."""
    if not sol_ts:
        return None
    idx = bisect.bisect_right(sol_ts, target_ts) - 1
    if idx < 0:
        return sol_px[0]
    return sol_px[idx]


def compute_stratum_amm_multipliers(cohort: dict[str, Any]) -> dict[str, float]:
    """Compute empirical Jupiter-to-AMM slippage multipliers per stratum from live cohort probes."""
    by_stratum: dict[str, list[float]] = {
        STRATUM_ACTIVE_SURVIVOR: [],
        STRATUM_VOLATILE_LONG_TAIL: [],
        STRATUM_DEAD_OR_COLLAPSED: [],
    }
    for pool in cohort.get("pools") or []:
        stratum = pool.get("stratum") or STRATUM_VOLATILE_LONG_TAIL
        curve = pool.get("jupiter_slippage") or {}
        ratio = curve.get("avg_jup_vs_amm_ratio")
        if ratio is not None and float(ratio) > 0:
            by_stratum.setdefault(stratum, []).append(float(ratio))

    multipliers: dict[str, float] = {}
    for stratum, vals in by_stratum.items():
        if vals:
            multipliers[stratum] = round(float(np.median(vals)), 3)
        else:
            multipliers[stratum] = 1.0
    return multipliers


def _evaluate_entry_signal(
    strategy: str,
    history: list[dict[str, Any]],
    sol_ts: list[int],
    sol_px: list[float],
) -> bool:
    """Evaluate entry signal using STRICTLY history = bars[:t+1] (no future bars accessible)."""
    n = len(history)
    if n < 2:
        return False

    closes = [float(b["close"]) for b in history]
    opens = [float(b["open"]) for b in history]
    highs = [float(b["high"]) for b in history]
    lows = [float(b["low"]) for b in history]
    vols = [float(b.get("volume_usd") or 0.0) for b in history]
    cur_close = closes[-1]
    cur_open = opens[-1]
    cur_vol = vols[-1]

    if strategy == "momentum_breakout":
        lb = 8
        if n <= lb:
            return False
        prior_high = max(highs[-lb - 1 : -1])
        avg_vol = float(np.mean(vols[-lb - 1 : -1]))
        vol_ok = avg_vol <= 0.0 or cur_vol >= 1.15 * avg_vol
        return cur_close > prior_high and vol_ok

    if strategy == "mean_reversion_dip":
        lb = min(10, n)
        if lb < 6:
            return False
        window = np.array(closes[-lb:], dtype=float)
        mean_val = float(np.mean(window))
        std_val = float(np.std(window, ddof=0))
        if std_val <= 1e-12 or mean_val <= 0.0:
            return False
        z_score = (cur_close - mean_val) / std_val
        return z_score <= -1.35 and cur_close <= mean_val * 0.965

    if strategy == "new_pool_sniper":
        # Early-launch sniper: reacts to opening green/high-volatility momentum bars (bars 1..5)
        if n <= 6:
            bar_gain = (cur_close / max(cur_open, 1e-15)) - 1.0
            step_gain = (cur_close / max(closes[-2], 1e-15)) - 1.0
            wick_impulse = (highs[-1] / max(cur_open, 1e-15)) - 1.0
            if bar_gain >= 0.02 or step_gain >= 0.03 or wick_impulse >= 0.12:
                return True
        if n < 4:
            return False
        ret_2 = (cur_close / max(closes[-3], 1e-15)) - 1.0
        vol_lb = min(6, n - 1)
        avg_vol = float(np.mean(vols[-vol_lb - 1 : -1]))
        vol_spike = avg_vol <= 0.0 or cur_vol >= 1.25 * avg_vol
        return ret_2 >= 0.06 and vol_spike

    if strategy == "liquidity_gated_quality":
        if n < 18:
            return False
        ema_fast = _ema_series(closes, 6)[-1]
        ema_slow = _ema_series(closes, 18)[-1]
        bar_range_pct = ((highs[-1] - lows[-1]) / max(cur_close, 1e-15)) * 100.0
        prev_close = closes[-2]
        return (
            ema_fast > ema_slow * 1.002
            and cur_close > ema_fast
            and cur_close >= prev_close
            and bar_range_pct < 12.0
        )

    if strategy == "sol_relative_rotation":
        if n < 8:
            return False
        sma_8 = float(np.mean(closes[-8:]))
        if cur_close <= sma_8:
            return False
        pool_ret_6 = (cur_close / max(closes[-7], 1e-15)) - 1.0
        t_now = int(history[-1]["ts"])
        t_prev = int(history[-7]["ts"])
        sol_now = _lookup_sol_price_at_or_before(sol_ts, sol_px, t_now)
        sol_prev = _lookup_sol_price_at_or_before(sol_ts, sol_px, t_prev)
        if sol_now and sol_prev and sol_prev > 0:
            sol_ret_6 = (sol_now / sol_prev) - 1.0
        else:
            sol_ret_6 = 0.0
        return (pool_ret_6 - sol_ret_6) >= 0.03

    return False


def _evaluate_exit_signal(
    strategy: str,
    history: list[dict[str, Any]],
    *,
    entry_price: float,
    entry_bar_idx: int,
    peak_close_since_entry: float,
    stop_loss_pct: float,
    take_profit_pct: float,
    max_hold_bars: int,
    sol_ts: list[int],
    sol_px: list[float],
) -> str | None:
    """Evaluate exit signal strictly on history = bars[:t+1]. Returns reason string or None."""
    cur_idx = len(history) - 1
    hold_bars = cur_idx - entry_bar_idx
    cur_close = float(history[-1]["close"])
    unrealized_pct = ((cur_close / max(entry_price, 1e-15)) - 1.0) * 100.0

    if unrealized_pct <= -stop_loss_pct:
        return "stop_loss"
    if unrealized_pct >= take_profit_pct:
        return "take_profit"
    if hold_bars >= max_hold_bars:
        return "max_hold_expiry"

    closes = [float(b["close"]) for b in history]

    if strategy == "momentum_breakout":
        if len(closes) >= 6 and hold_bars >= 2:
            sma_6 = float(np.mean(closes[-6:]))
            if cur_close < sma_6:
                return "trend_breakdown"
        return None

    if strategy == "mean_reversion_dip":
        if len(closes) >= 10 and hold_bars >= 1:
            sma_10 = float(np.mean(closes[-10:]))
            if cur_close >= sma_10:
                return "mean_reversion_target"
        return None

    if strategy == "new_pool_sniper":
        if peak_close_since_entry > 0:
            trail_dd_pct = (1.0 - cur_close / peak_close_since_entry) * 100.0
            if trail_dd_pct >= 10.0 and hold_bars >= 1:
                return "trailing_stop_10pct"
        return None

    if strategy == "liquidity_gated_quality":
        if peak_close_since_entry > 0:
            trail_dd_pct = (1.0 - cur_close / peak_close_since_entry) * 100.0
            if trail_dd_pct >= 8.0 and hold_bars >= 1:
                return "trailing_stop_8pct"
        if len(closes) >= 18 and hold_bars >= 2:
            ema_fast = _ema_series(closes, 6)[-1]
            ema_slow = _ema_series(closes, 18)[-1]
            if ema_fast < ema_slow:
                return "ema_cross_exit"
        return None

    if strategy == "sol_relative_rotation":
        if len(closes) >= 8 and hold_bars >= 2:
            sma_8 = float(np.mean(closes[-8:]))
            if cur_close < sma_8:
                return "sma8_exit"
            pool_ret_6 = (cur_close / max(closes[-7], 1e-15)) - 1.0
            sol_now = _lookup_sol_price_at_or_before(sol_ts, sol_px, int(history[-1]["ts"]))
            sol_prev = _lookup_sol_price_at_or_before(sol_ts, sol_px, int(history[-7]["ts"]))
            sol_ret_6 = ((sol_now / sol_prev) - 1.0) if (sol_now and sol_prev and sol_prev > 0) else 0.0
            if (pool_ret_6 - sol_ret_6) <= -0.02:
                return "relative_strength_fade"
        return None

    return None


def _passes_pre_trade_pool_gate(
    pool: dict[str, Any],
    cfg: BacktestConfig,
    stratum_amm_multipliers: dict[str, float],
) -> bool:
    """Zero-lookahead pre-trade eligibility gate for pool reserve, size ratio, and route impact."""
    reserve_usd = float(pool.get("reserve_usd") or 0.0)
    if cfg.min_liquidity_usd and reserve_usd < cfg.min_liquidity_usd:
        return False
    if cfg.strategy == "liquidity_gated_quality":
        if cfg.order_size_usd > 0.02 * reserve_usd:
            return False
        stratum = str(pool.get("stratum") or STRATUM_VOLATILE_LONG_TAIL)
        est_slip_pct, _ = estimate_slippage_pct(
            cfg.order_size_usd,
            reserve_usd,
            slippage_model="jupiter_empirical",
            jupiter_curve=pool.get("jupiter_slippage"),
            stratum_amm_multiplier=stratum_amm_multipliers.get(stratum, 1.0),
        )
        if est_slip_pct > 2.5:
            return False
    return True


def _simulate_pool_trades(
    pool: dict[str, Any],
    cfg: BacktestConfig,
    *,
    apply_friction: bool,
    priority_fee_microlamports_cu: float,
    sol_spot_usd: float,
    stratum_amm_multipliers: dict[str, float],
    sol_ts: list[int],
    sol_px: list[float],
) -> list[dict[str, Any]]:
    """Run strict no-lookahead bar-by-bar simulation on a single Solana pool."""
    bars = pool.get("ohlcv") or []
    if len(bars) < 6:
        return []

    stratum = str(pool.get("stratum") or STRATUM_VOLATILE_LONG_TAIL)
    if not _passes_pre_trade_pool_gate(pool, cfg, stratum_amm_multipliers):
        return []

    meta = STRATEGY_CATALOG[cfg.strategy]
    max_hold_bars = int(meta["max_hold_bars"])
    stop_loss_pct = float(cfg.stop_loss_pct or meta["default_stop_loss_pct"])
    take_profit_pct = float(cfg.take_profit_pct or meta["default_take_profit_pct"])

    dex_id = str(pool.get("dex_id") or "default")
    lp_fee_bps = get_venue_lp_fee_bps(dex_id) if apply_friction else 0.0
    per_swap_sol_fee_usd = (
        compute_solana_tx_fee_usd(priority_fee_microlamports_cu, sol_spot_usd) if apply_friction else 0.0
    )
    jupiter_curve = pool.get("jupiter_slippage")
    stratum_mult = stratum_amm_multipliers.get(stratum, 1.0)

    trades: list[dict[str, Any]] = []
    in_position = False
    entry_bar_idx = -1
    entry_price = 0.0
    entry_ts = 0
    peak_close = 0.0

    # Strict event loop: evaluate at bar t using bars[:t+1], fill on bars[t+1]["open"].
    t = 0
    last_signal_bar = len(bars) - 2
    while t <= last_signal_bar:
        history = bars[: t + 1]
        if not in_position:
            if _evaluate_entry_signal(cfg.strategy, history, sol_ts, sol_px):
                fill_bar = bars[t + 1]
                entry_price = float(fill_bar["open"])
                if entry_price > 0:
                    in_position = True
                    entry_bar_idx = t + 1
                    entry_ts = int(fill_bar["ts"])
                    peak_close = float(fill_bar["close"])
                t += 1
                continue
        else:
            cur_close = float(history[-1]["close"])
            if cur_close > peak_close:
                peak_close = cur_close
            exit_reason = _evaluate_exit_signal(
                cfg.strategy,
                history,
                entry_price=entry_price,
                entry_bar_idx=entry_bar_idx,
                peak_close_since_entry=peak_close,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
                max_hold_bars=max_hold_bars,
                sol_ts=sol_ts,
                sol_px=sol_px,
            )
            if exit_reason is not None:
                exit_bar = bars[t + 1]
                exit_price = float(exit_bar["open"])
                exit_ts = int(exit_bar["ts"])
                trades.append(
                    _finalize_trade(
                        pool=pool,
                        order_size_usd=cfg.order_size_usd,
                        slippage_model=cfg.slippage_model,
                        apply_friction=apply_friction,
                        lp_fee_bps=lp_fee_bps,
                        per_swap_sol_fee_usd=per_swap_sol_fee_usd,
                        jupiter_curve=jupiter_curve,
                        stratum_mult=stratum_mult,
                        entry_ts=entry_ts,
                        exit_ts=exit_ts,
                        entry_price=entry_price,
                        exit_price=exit_price,
                        hold_bars=(t + 1) - entry_bar_idx,
                        exit_reason=exit_reason,
                    )
                )
                in_position = False
                entry_bar_idx = -1
                entry_price = 0.0
                entry_ts = 0
                peak_close = 0.0
                t += 1
                continue
        t += 1

    # Close any open position cleanly at final observed bar close (end of sample window)
    if in_position:
        final_bar = bars[-1]
        trades.append(
            _finalize_trade(
                pool=pool,
                order_size_usd=cfg.order_size_usd,
                slippage_model=cfg.slippage_model,
                apply_friction=apply_friction,
                lp_fee_bps=lp_fee_bps,
                per_swap_sol_fee_usd=per_swap_sol_fee_usd,
                jupiter_curve=jupiter_curve,
                stratum_mult=stratum_mult,
                entry_ts=entry_ts,
                exit_ts=int(final_bar["ts"]),
                entry_price=entry_price,
                exit_price=float(final_bar["close"]),
                hold_bars=(len(bars) - 1) - entry_bar_idx,
                exit_reason="end_of_window",
            )
        )

    return trades


def _finalize_trade(
    *,
    pool: dict[str, Any],
    order_size_usd: float,
    slippage_model: str,
    apply_friction: bool,
    lp_fee_bps: float,
    per_swap_sol_fee_usd: float,
    jupiter_curve: dict[str, Any] | None,
    stratum_mult: float,
    entry_ts: int,
    exit_ts: int,
    entry_price: float,
    exit_price: float,
    hold_bars: int,
    exit_reason: str,
) -> dict[str, Any]:
    reserve_usd = float(pool.get("reserve_usd") or 0.0)
    gross_return_pct = ((exit_price / max(entry_price, 1e-15)) - 1.0) * 100.0

    if not apply_friction:
        net_pnl_usd = order_size_usd * ((exit_price / max(entry_price, 1e-15)) - 1.0)
        return {
            "pool_address": pool["pool_address"],
            "pool_name": pool["name"],
            "symbol": pool.get("base_symbol") or pool["name"].split("/")[0].strip(),
            "stratum": pool.get("stratum") or STRATUM_VOLATILE_LONG_TAIL,
            "dex_id": pool.get("dex_id") or "default",
            "reserve_usd": round(reserve_usd, 2),
            "entry_ts": entry_ts,
            "entry_iso": _ts_to_iso(entry_ts),
            "exit_ts": exit_ts,
            "exit_iso": _ts_to_iso(exit_ts),
            "entry_price": entry_price,
            "exit_price": exit_price,
            "effective_entry_price": entry_price,
            "effective_exit_price": exit_price,
            "order_size_usd": round(order_size_usd, 2),
            "gross_return_pct": round(gross_return_pct, 4),
            "net_return_pct": round(gross_return_pct, 4),
            "net_pnl_usd": round(net_pnl_usd, 4),
            "lp_fee_bps": 0.0,
            "lp_fee_usd": 0.0,
            "entry_slippage_bps": 0.0,
            "exit_slippage_bps": 0.0,
            "avg_slippage_bps": 0.0,
            "slippage_cost_usd": 0.0,
            "slippage_source": "zero_friction",
            "solana_fee_usd": 0.0,
            "dead_pool_exit_trapped": False,
            "exit_reason": exit_reason,
            "hold_bars": hold_bars,
        }

    entry_slip_pct, slip_source = estimate_slippage_pct(
        order_size_usd,
        reserve_usd,
        slippage_model=slippage_model,
        jupiter_curve=jupiter_curve,
        stratum_amm_multiplier=stratum_mult,
    )
    entry_lp_fee_usd = order_size_usd * (lp_fee_bps / 10_000.0)
    eff_entry_price = entry_price * (1.0 + entry_slip_pct / 100.0)
    qty = max(0.0, (order_size_usd - entry_lp_fee_usd) / max(eff_entry_price, 1e-18))

    gross_exit_usd = qty * exit_price
    base_exit_slip_pct, exit_slip_source = estimate_slippage_pct(
        max(gross_exit_usd, 1.0),
        reserve_usd,
        slippage_model=slippage_model,
        jupiter_curve=jupiter_curve,
        stratum_amm_multiplier=stratum_mult,
    )
    haircut_pct, trapped = compute_dead_pool_exit_haircut(order_size_usd, reserve_usd)
    if exit_slip_source in ("jupiter_no_route_haircut", "jupiter_all_no_route"):
        trapped = True
    exit_slip_pct = max(base_exit_slip_pct, haircut_pct) if trapped else base_exit_slip_pct

    eff_exit_price = exit_price * max(0.0, 1.0 - exit_slip_pct / 100.0)
    post_slip_exit_usd = qty * eff_exit_price
    exit_lp_fee_usd = post_slip_exit_usd * (lp_fee_bps / 10_000.0)
    total_lp_fee_usd = entry_lp_fee_usd + exit_lp_fee_usd
    total_sol_fee_usd = 2.0 * per_swap_sol_fee_usd

    net_exit_usd = post_slip_exit_usd - exit_lp_fee_usd - total_sol_fee_usd
    net_pnl_usd = max(-order_size_usd - total_sol_fee_usd, net_exit_usd - order_size_usd)
    gross_pnl_usd = order_size_usd * ((exit_price / max(entry_price, 1e-15)) - 1.0)
    slippage_cost_usd = max(0.0, (gross_pnl_usd - net_pnl_usd) - total_lp_fee_usd - total_sol_fee_usd)
    net_return_pct = (net_pnl_usd / order_size_usd) * 100.0

    return {
        "pool_address": pool["pool_address"],
        "pool_name": pool["name"],
        "symbol": pool.get("base_symbol") or pool["name"].split("/")[0].strip(),
        "stratum": pool.get("stratum") or STRATUM_VOLATILE_LONG_TAIL,
        "dex_id": pool.get("dex_id") or "default",
        "reserve_usd": round(reserve_usd, 2),
        "entry_ts": entry_ts,
        "entry_iso": _ts_to_iso(entry_ts),
        "exit_ts": exit_ts,
        "exit_iso": _ts_to_iso(exit_ts),
        "entry_price": entry_price,
        "exit_price": exit_price,
        "effective_entry_price": eff_entry_price,
        "effective_exit_price": eff_exit_price,
        "order_size_usd": round(order_size_usd, 2),
        "gross_return_pct": round(gross_return_pct, 4),
        "net_return_pct": round(net_return_pct, 4),
        "net_pnl_usd": round(net_pnl_usd, 4),
        "lp_fee_bps": round(lp_fee_bps, 2),
        "lp_fee_usd": round(total_lp_fee_usd, 4),
        "entry_slippage_bps": round(entry_slip_pct * 100.0, 2),
        "exit_slippage_bps": round(exit_slip_pct * 100.0, 2),
        "avg_slippage_bps": round(((entry_slip_pct + exit_slip_pct) / 2.0) * 100.0, 2),
        "slippage_cost_usd": round(slippage_cost_usd, 4),
        "slippage_source": f"{slip_source}+exit_haircut" if trapped else slip_source,
        "solana_fee_usd": round(total_sol_fee_usd, 6),
        "dead_pool_exit_trapped": bool(trapped),
        "exit_reason": exit_reason,
        "hold_bars": hold_bars,
    }


def _build_common_ts_grid(pools: list[dict[str, Any]]) -> list[int]:
    """Build hourly UTC grid spanning the cohort's real OHLCV window."""
    all_starts: list[int] = []
    all_ends: list[int] = []
    for pool in pools:
        bars = pool.get("ohlcv") or []
        if bars:
            all_starts.append(int(bars[0]["ts"]))
            all_ends.append(int(bars[-1]["ts"]))
    if not all_starts or not all_ends:
        return []
    start_ts = min(all_starts)
    end_ts = max(all_ends)
    if end_ts <= start_ts:
        return [start_ts]

    grid: list[int] = []
    cur = start_ts
    step = 3600
    while cur < end_ts:
        grid.append(cur)
        cur += step
    grid.append(end_ts)
    return grid


def _build_sol_benchmark_curve(
    ts_grid: list[int],
    sol_ts: list[int],
    sol_px: list[float],
) -> tuple[list[dict[str, Any]], float]:
    """Build aligned CoinGecko SOL Buy-and-Hold return curve over ts_grid."""
    if not ts_grid or not sol_ts:
        return [], 0.0
    base_px = _lookup_sol_price_at_or_before(sol_ts, sol_px, ts_grid[0]) or sol_px[0]
    if base_px <= 0:
        return [], 0.0
    curve: list[dict[str, Any]] = []
    peak = base_px
    for ts in ts_grid:
        px = _lookup_sol_price_at_or_before(sol_ts, sol_px, ts) or base_px
        if px > peak:
            peak = px
        ret_pct = ((px / base_px) - 1.0) * 100.0
        dd_pct = ((px / peak) - 1.0) * 100.0 if peak > 0 else 0.0
        curve.append(
            {
                "ts": ts,
                "iso": _ts_to_iso(ts),
                "sol_price_usd": round(px, 4),
                "return_pct": round(ret_pct, 4),
                "drawdown_pct": round(dd_pct, 4),
            }
        )
    final_ret = curve[-1]["return_pct"] if curve else 0.0
    return curve, round(float(final_ret), 4)


def _aggregate_portfolio(
    *,
    trades: list[dict[str, Any]],
    pools_by_addr: dict[str, dict[str, Any]],
    ts_grid: list[int],
    initial_capital_usd: float,
    sol_buy_hold_return_pct: float,
) -> dict[str, Any]:
    """Build hourly mark-to-market equity/drawdown curves and exact risk metrics."""
    # Pre-index bar timestamps & closes per pool for O(log N) no-lookahead mark-to-market
    pool_bar_index: dict[str, tuple[list[int], list[float]]] = {}
    for addr, pool in pools_by_addr.items():
        bars = pool.get("ohlcv") or []
        pool_bar_index[addr] = ([int(b["ts"]) for b in bars], [float(b["close"]) for b in bars])

    equity_curve: list[dict[str, Any]] = []
    drawdown_curve: list[dict[str, Any]] = []
    running_peak = initial_capital_usd
    max_drawdown_pct = 0.0
    equities: list[float] = []

    for ts in ts_grid:
        realized = 0.0
        unrealized = 0.0
        for tr in trades:
            if tr["exit_ts"] <= ts:
                realized += tr["net_pnl_usd"]
            elif tr["entry_ts"] <= ts < tr["exit_ts"]:
                b_ts, b_cl = pool_bar_index.get(tr["pool_address"], ([], []))
                idx = bisect.bisect_right(b_ts, ts) - 1
                if idx >= 0:
                    mark_px = b_cl[idx]
                    eff_entry = max(float(tr["effective_entry_price"]), 1e-18)
                    unrealized += tr["order_size_usd"] * ((mark_px / eff_entry) - 1.0)
        eq = initial_capital_usd + realized + unrealized
        equities.append(eq)
        if eq > running_peak:
            running_peak = eq
        dd_pct = ((eq / running_peak) - 1.0) * 100.0 if running_peak > 0 else 0.0
        dd_pct = max(-100.0, min(0.0, dd_pct))
        if dd_pct < max_drawdown_pct:
            max_drawdown_pct = dd_pct
        ret_pct = ((eq / initial_capital_usd) - 1.0) * 100.0
        iso = _ts_to_iso(ts)
        equity_curve.append(
            {
                "ts": ts,
                "iso": iso,
                "equity_usd": round(eq, 2),
                "return_pct": round(ret_pct, 4),
                "drawdown_pct": round(dd_pct, 4),
            }
        )
        drawdown_curve.append({"ts": ts, "iso": iso, "drawdown_pct": round(dd_pct, 4)})

    total_pnl_usd = sum(float(t["net_pnl_usd"]) for t in trades)
    total_return_pct = (total_pnl_usd / initial_capital_usd) * 100.0

    # Hourly returns on equity series
    bar_returns: list[float] = []
    for i in range(1, len(equities)):
        prev = equities[i - 1]
        denom = prev if prev > initial_capital_usd * 0.05 else initial_capital_usd * 0.05
        bar_returns.append((equities[i] - prev) / denom)

    arr = np.array(bar_returns, dtype=float)
    hours_per_year = 8760.0
    n_hours = max(1, len(bar_returns))

    if arr.size >= 2:
        std_r = float(np.std(arr, ddof=1))
        mean_r = float(np.mean(arr))
        ann_vol_pct = std_r * math.sqrt(hours_per_year) * 100.0
        sharpe = (mean_r / std_r) * math.sqrt(hours_per_year) if std_r > 1e-12 else 0.0
        downside = np.minimum(arr, 0.0)
        downside_dev = float(np.sqrt(np.mean(downside**2)))
        sortino = (mean_r / downside_dev) * math.sqrt(hours_per_year) if downside_dev > 1e-12 else 0.0
    else:
        ann_vol_pct = 0.0
        sharpe = 0.0
        sortino = 0.0

    annualized_ret_pct = total_return_pct * (hours_per_year / n_hours)
    calmar = (annualized_ret_pct / abs(max_drawdown_pct)) if abs(max_drawdown_pct) > 1e-6 else 0.0

    trade_count = len(trades)
    wins = [t for t in trades if t["net_pnl_usd"] > 0]
    losses = [t for t in trades if t["net_pnl_usd"] < 0]
    win_rate_pct = (len(wins) / trade_count * 100.0) if trade_count > 0 else 0.0
    gross_win = sum(t["net_pnl_usd"] for t in wins)
    gross_loss = abs(sum(t["net_pnl_usd"] for t in losses))
    if gross_loss > 1e-9:
        profit_factor = gross_win / gross_loss
    elif gross_win > 0:
        profit_factor = 99.99
    else:
        profit_factor = 0.0

    dead_pool_trades = sum(1 for t in trades if t["stratum"] == STRATUM_DEAD_OR_COLLAPSED)
    trapped_trades = sum(1 for t in trades if t["dead_pool_exit_trapped"])
    avg_slippage_bps = (
        float(np.mean([t["avg_slippage_bps"] for t in trades])) if trade_count > 0 else 0.0
    )
    total_lp_fees_usd = sum(t["lp_fee_usd"] for t in trades)
    total_solana_fees_usd = sum(t["solana_fee_usd"] for t in trades)
    total_slippage_cost_usd = sum(t["slippage_cost_usd"] for t in trades)

    return {
        "total_return_pct": round(total_return_pct, 4),
        "total_pnl_usd": round(total_pnl_usd, 2),
        "final_equity_usd": round(initial_capital_usd + total_pnl_usd, 2),
        "annualized_vol_pct": round(ann_vol_pct, 2),
        "sharpe_ratio": round(sharpe, 3),
        "sortino_ratio": round(sortino, 3),
        "calmar_ratio": round(calmar, 3),
        "max_drawdown_pct": round(max_drawdown_pct, 4),
        "win_rate_pct": round(win_rate_pct, 2),
        "profit_factor": round(profit_factor, 3),
        "trade_count": trade_count,
        "dead_pool_trades": dead_pool_trades,
        "dead_pool_exit_trapped_trades": trapped_trades,
        "avg_slippage_bps": round(avg_slippage_bps, 2),
        "total_lp_fees_usd": round(total_lp_fees_usd, 2),
        "total_solana_fees_usd": round(total_solana_fees_usd, 4),
        "total_slippage_cost_usd": round(total_slippage_cost_usd, 2),
        "sol_buy_hold_return_pct": round(sol_buy_hold_return_pct, 4),
        "equity_curve": equity_curve,
        "drawdown_curve": drawdown_curve,
        "trades": sorted(trades, key=lambda x: (x["entry_ts"], x["pool_address"])),
    }


def build_assumptions_ledger(
    cohort: dict[str, Any],
    cfg: BacktestConfig,
    *,
    eligible_pool_count: int,
    stratum_amm_multipliers: dict[str, float],
) -> dict[str, Any]:
    """Build mandatory AssumptionsLedger printed beside every backtest result, matrix row, and export."""
    pools = cohort.get("pools") or []
    counts = {
        STRATUM_ACTIVE_SURVIVOR: sum(1 for p in pools if p.get("stratum") == STRATUM_ACTIVE_SURVIVOR),
        STRATUM_VOLATILE_LONG_TAIL: sum(1 for p in pools if p.get("stratum") == STRATUM_VOLATILE_LONG_TAIL),
        STRATUM_DEAD_OR_COLLAPSED: sum(1 for p in pools if p.get("stratum") == STRATUM_DEAD_OR_COLLAPSED),
        "total": len(pools),
        "eligible_for_strategy": eligible_pool_count,
    }
    sol_market = cohort.get("sol_market") or {}
    sol_spot_usd = float(sol_market.get("sol_usd") or 0.0)
    priority_fees = cohort.get("priority_fees") or {}
    prio_fee_ul = resolve_priority_fee_microlamports(priority_fees, cfg.priority_fee_tier)
    per_swap_usd = compute_solana_tx_fee_usd(prio_fee_ul, sol_spot_usd)

    return {
        "universe_counts": counts,
        "order_size_usd": round(cfg.order_size_usd, 2),
        "initial_capital_usd": round(cfg.order_size_usd * POSITION_SLOTS_CAPITAL_MULTIPLIER, 2),
        "position_sizing_rule": f"Fixed ticket ${cfg.order_size_usd:,.0f} per trade (4% of 25-slot capital budget)",
        "slippage_model": cfg.slippage_model,
        "stratum_amm_multipliers": stratum_amm_multipliers,
        "venue_lp_fee_schedule_bps": dict(VENUE_LP_FEE_SCHEDULE_BPS),
        "solana_priority_fee_tier": cfg.priority_fee_tier,
        "solana_priority_fee_microlamports_cu": round(prio_fee_ul, 2),
        "compute_units_per_swap": DEFAULT_SWAP_COMPUTE_UNITS,
        "solana_base_fee_lamports": SOLANA_BASE_FEE_LAMPORTS,
        "per_swap_solana_fee_usd": per_swap_usd,
        "round_trip_solana_fee_usd": round(per_swap_usd * 2.0, 6),
        "sol_spot_usd": round(sol_spot_usd, 4),
        "solana_slot": int(cohort.get("solana_slot") or priority_fees.get("current_slot") or 0),
        "include_dead_pools": cfg.include_dead_pools,
        "stop_loss_pct": cfg.stop_loss_pct,
        "take_profit_pct": cfg.take_profit_pct,
        "min_liquidity_usd": cfg.min_liquidity_usd,
        "dead_pool_exit_rule": DEAD_POOL_EXIT_RULE,
        "execution_fill_rule": EXECUTION_FILL_RULE,
        "annualization_convention": "Hourly MTM returns: sqrt(8760) for vol/Sharpe/Sortino, linear 8760/N_hours for Calmar",
    }


def _extract_sol_series(cohort: dict[str, Any]) -> tuple[list[int], list[float]]:
    raw = cohort.get("sol_benchmark_series") or []
    pts = sorted(
        [(int(item["ts"]), float(item["price_usd"])) for item in raw if float(item.get("price_usd") or 0) > 0],
        key=lambda x: x[0],
    )
    if pts:
        return [p[0] for p in pts], [p[1] for p in pts]
    sol_usd = float((cohort.get("sol_market") or {}).get("sol_usd") or 0.0)
    if sol_usd > 0:
        return [0], [sol_usd]
    return [], []


def run_single_model_backtest(
    cohort: dict[str, Any],
    cfg: BacktestConfig,
    *,
    survivors_only: bool,
    apply_friction: bool,
    ts_grid: list[int] | None = None,
    sol_ts: list[int] | None = None,
    sol_px: list[float] | None = None,
    sol_buy_hold_return_pct: float | None = None,
    stratum_amm_multipliers: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Run one specific execution model (naive_survivor_only, bias_free_zero_friction, or net_solana)."""
    all_pools = cohort.get("pools") or []
    selected_pools = (
        [p for p in all_pools if p.get("stratum") == STRATUM_ACTIVE_SURVIVOR]
        if survivors_only
        else list(all_pools)
    )
    grid = ts_grid if ts_grid is not None else _build_common_ts_grid(all_pools)
    if sol_ts is None or sol_px is None:
        sol_ts, sol_px = _extract_sol_series(cohort)
    if sol_buy_hold_return_pct is None:
        _, sol_buy_hold_return_pct = _build_sol_benchmark_curve(grid, sol_ts, sol_px)

    mults = stratum_amm_multipliers if stratum_amm_multipliers is not None else compute_stratum_amm_multipliers(cohort)
    sol_spot_usd = float((cohort.get("sol_market") or {}).get("sol_usd") or 0.0)
    prio_fee_ul = (
        resolve_priority_fee_microlamports(cohort.get("priority_fees"), cfg.priority_fee_tier)
        if apply_friction
        else 0.0
    )

    trades: list[dict[str, Any]] = []
    pools_by_addr: dict[str, dict[str, Any]] = {}
    for pool in selected_pools:
        pools_by_addr[pool["pool_address"]] = pool
        pool_trades = _simulate_pool_trades(
            pool,
            cfg,
            apply_friction=apply_friction,
            priority_fee_microlamports_cu=prio_fee_ul,
            sol_spot_usd=sol_spot_usd,
            stratum_amm_multipliers=mults,
            sol_ts=sol_ts,
            sol_px=sol_px,
        )
        trades.extend(pool_trades)

    initial_capital_usd = cfg.order_size_usd * POSITION_SLOTS_CAPITAL_MULTIPLIER
    return _aggregate_portfolio(
        trades=trades,
        pools_by_addr=pools_by_addr,
        ts_grid=grid,
        initial_capital_usd=initial_capital_usd,
        sol_buy_hold_return_pct=sol_buy_hold_return_pct,
    )


def run_strategy_waterfall(cohort: dict[str, Any], config: BacktestConfig) -> dict[str, Any]:
    """Execute full 3-stage survivorship & execution attribution waterfall for one strategy."""
    cfg = config.normalized()
    all_pools = cohort.get("pools") or []
    ts_grid = _build_common_ts_grid(all_pools)
    sol_ts, sol_px = _extract_sol_series(cohort)
    sol_curve, sol_bh_ret = _build_sol_benchmark_curve(ts_grid, sol_ts, sol_px)
    stratum_mults = compute_stratum_amm_multipliers(cohort)

    naive = run_single_model_backtest(
        cohort,
        cfg,
        survivors_only=True,
        apply_friction=False,
        ts_grid=ts_grid,
        sol_ts=sol_ts,
        sol_px=sol_px,
        sol_buy_hold_return_pct=sol_bh_ret,
        stratum_amm_multipliers=stratum_mults,
    )
    bias_free_zero = run_single_model_backtest(
        cohort,
        cfg,
        survivors_only=False,
        apply_friction=False,
        ts_grid=ts_grid,
        sol_ts=sol_ts,
        sol_px=sol_px,
        sol_buy_hold_return_pct=sol_bh_ret,
        stratum_amm_multipliers=stratum_mults,
    )
    bias_free_net = run_single_model_backtest(
        cohort,
        cfg,
        survivors_only=False,
        apply_friction=True,
        ts_grid=ts_grid,
        sol_ts=sol_ts,
        sol_px=sol_px,
        sol_buy_hold_return_pct=sol_bh_ret,
        stratum_amm_multipliers=stratum_mults,
    )

    if cfg.include_dead_pools:
        active_result = bias_free_net
        eligible_pools = [p for p in all_pools if _passes_pre_trade_pool_gate(p, cfg, stratum_mults)]
    else:
        active_result = run_single_model_backtest(
            cohort,
            cfg,
            survivors_only=True,
            apply_friction=True,
            ts_grid=ts_grid,
            sol_ts=sol_ts,
            sol_px=sol_px,
            sol_buy_hold_return_pct=sol_bh_ret,
            stratum_amm_multipliers=stratum_mults,
        )
        eligible_pools = [
            p
            for p in all_pools
            if p.get("stratum") == STRATUM_ACTIVE_SURVIVOR and _passes_pre_trade_pool_gate(p, cfg, stratum_mults)
        ]

    sb_delta = round(bias_free_zero["total_return_pct"] - naive["total_return_pct"], 4)
    ex_delta = round(bias_free_net["total_return_pct"] - bias_free_zero["total_return_pct"], 4)
    total_gap = round(bias_free_net["total_return_pct"] - naive["total_return_pct"], 4)

    ledger = build_assumptions_ledger(
        cohort,
        cfg,
        eligible_pool_count=len(eligible_pools),
        stratum_amm_multipliers=stratum_mults,
    )

    return {
        "strategy": cfg.strategy,
        "strategy_meta": STRATEGY_CATALOG[cfg.strategy],
        "params": {
            "strategy": cfg.strategy,
            "order_size_usd": cfg.order_size_usd,
            "slippage_model": cfg.slippage_model,
            "priority_fee_tier": cfg.priority_fee_tier,
            "include_dead_pools": cfg.include_dead_pools,
            "stop_loss_pct": cfg.stop_loss_pct,
            "take_profit_pct": cfg.take_profit_pct,
            "min_liquidity_usd": cfg.min_liquidity_usd,
        },
        "assumptions_ledger": ledger,
        "waterfall": {
            "naive_survivor_only": naive,
            "bias_free_zero_friction": bias_free_zero,
            "bias_free_net_solana": bias_free_net,
            "survivorship_bias_delta_pct": sb_delta,
            "execution_drag_delta_pct": ex_delta,
            "total_illusion_gap_pct": total_gap,
        },
        "active_result": active_result,
        "sol_benchmark_curve": sol_curve,
    }


def _strip_curves_for_matrix(model_result: dict[str, Any]) -> dict[str, Any]:
    return {
        k: v
        for k, v in model_result.items()
        if k not in ("equity_curve", "drawdown_curve", "trades")
    }


def run_strategy_matrix_and_capacity_sweep(
    cohort: dict[str, Any],
    *,
    order_size_usd: float = 1_000.0,
    slippage_model: str = "jupiter_empirical",
    priority_fee_tier: str = "p95",
    capacity_sizes: tuple[int, ...] = CAPACITY_SWEEP_SIZES_USD,
) -> dict[str, Any]:
    """Run all 5 strategies x 3 execution models + 7-point order-size capacity cliff sweep."""
    all_pools = cohort.get("pools") or []
    ts_grid = _build_common_ts_grid(all_pools)
    sol_ts, sol_px = _extract_sol_series(cohort)
    _, sol_bh_ret = _build_sol_benchmark_curve(ts_grid, sol_ts, sol_px)
    stratum_mults = compute_stratum_amm_multipliers(cohort)

    strategies_summary: list[dict[str, Any]] = []
    capacity_sweep: dict[str, list[dict[str, Any]]] = {}

    for strat in STRATEGY_ORDER:
        base_cfg = BacktestConfig(
            strategy=strat,
            order_size_usd=order_size_usd,
            slippage_model=slippage_model,
            priority_fee_tier=priority_fee_tier,
            include_dead_pools=True,
        ).normalized()

        wf_full = run_strategy_waterfall(cohort, base_cfg)
        wf = wf_full["waterfall"]

        strategies_summary.append(
            {
                "strategy": strat,
                "name": STRATEGY_CATALOG[strat]["name"],
                "short_desc": STRATEGY_CATALOG[strat]["short_desc"],
                "assumptions_ledger": wf_full["assumptions_ledger"],
                "naive_survivor_only": _strip_curves_for_matrix(wf["naive_survivor_only"]),
                "bias_free_zero_friction": _strip_curves_for_matrix(wf["bias_free_zero_friction"]),
                "bias_free_net_solana": _strip_curves_for_matrix(wf["bias_free_net_solana"]),
                "survivorship_bias_delta_pct": wf["survivorship_bias_delta_pct"],
                "execution_drag_delta_pct": wf["execution_drag_delta_pct"],
                "total_illusion_gap_pct": wf["total_illusion_gap_pct"],
            }
        )

        sweep_rows: list[dict[str, Any]] = []
        for sz in capacity_sizes:
            sz_cfg = BacktestConfig(
                strategy=strat,
                order_size_usd=float(sz),
                slippage_model=slippage_model,
                priority_fee_tier=priority_fee_tier,
                include_dead_pools=True,
            ).normalized()
            net_res = run_single_model_backtest(
                cohort,
                sz_cfg,
                survivors_only=False,
                apply_friction=True,
                ts_grid=ts_grid,
                sol_ts=sol_ts,
                sol_px=sol_px,
                sol_buy_hold_return_pct=sol_bh_ret,
                stratum_amm_multipliers=stratum_mults,
            )
            sweep_rows.append(
                {
                    "order_size_usd": int(sz),
                    "net_return_pct": net_res["total_return_pct"],
                    "sharpe_ratio": net_res["sharpe_ratio"],
                    "max_drawdown_pct": net_res["max_drawdown_pct"],
                    "trade_count": net_res["trade_count"],
                    "avg_slippage_bps": net_res["avg_slippage_bps"],
                    "total_lp_fees_usd": net_res["total_lp_fees_usd"],
                    "total_solana_fees_usd": net_res["total_solana_fees_usd"],
                    "dead_pool_exit_trapped_trades": net_res["dead_pool_exit_trapped_trades"],
                }
            )
        capacity_sweep[strat] = sweep_rows

    root_cfg = BacktestConfig(
        strategy="momentum_breakout",
        order_size_usd=order_size_usd,
        slippage_model=slippage_model,
        priority_fee_tier=priority_fee_tier,
        include_dead_pools=True,
    ).normalized()
    root_ledger = build_assumptions_ledger(
        cohort,
        root_cfg,
        eligible_pool_count=len(all_pools),
        stratum_amm_multipliers=stratum_mults,
    )

    return {
        "order_size_usd": round(order_size_usd, 2),
        "slippage_model": slippage_model,
        "priority_fee_tier": priority_fee_tier,
        "capacity_sizes_usd": list(capacity_sizes),
        "sol_buy_hold_return_pct": sol_bh_ret,
        "assumptions_ledger": root_ledger,
        "strategies": strategies_summary,
        "capacity_sweep": capacity_sweep,
    }


def simulate_pool_sample_trades(
    cohort: dict[str, Any],
    pool_address: str,
    *,
    strategy: str = "momentum_breakout",
    order_size_usd: float = 1_000.0,
    slippage_model: str = "jupiter_empirical",
    priority_fee_tier: str = "p95",
) -> list[dict[str, Any]]:
    """Return executed trades for a single pool under the chosen strategy & net Solana execution."""
    pool = next((p for p in (cohort.get("pools") or []) if p.get("pool_address") == pool_address), None)
    if pool is None:
        return []
    cfg = BacktestConfig(
        strategy=strategy,
        order_size_usd=order_size_usd,
        slippage_model=slippage_model,
        priority_fee_tier=priority_fee_tier,
        include_dead_pools=True,
    ).normalized()
    sol_ts, sol_px = _extract_sol_series(cohort)
    sol_spot_usd = float((cohort.get("sol_market") or {}).get("sol_usd") or 0.0)
    prio_ul = resolve_priority_fee_microlamports(cohort.get("priority_fees"), cfg.priority_fee_tier)
    mults = compute_stratum_amm_multipliers(cohort)
    return _simulate_pool_trades(
        pool,
        cfg,
        apply_friction=True,
        priority_fee_microlamports_cu=prio_ul,
        sol_spot_usd=sol_spot_usd,
        stratum_amm_multipliers=mults,
        sol_ts=sol_ts,
        sol_px=sol_px,
    )
