"""Live Solana execution calibration: Jupiter Lite v1 slippage, AMM x*y=k, and Mainnet RPC fees."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any

import httpx
import numpy as np

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
WSOL_MINT = "So11111111111111111111111111111111111111112"
JUPITER_V6_PROGRAM_ID = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"

DEFAULT_SOLANA_RPC_URL = "https://api.mainnet-beta.solana.com"
DEFAULT_JUPITER_QUOTE_URL = "https://lite-api.jup.ag/swap/v1/quote"

SOLANA_BASE_FEE_LAMPORTS = 5_000
DEFAULT_SWAP_COMPUTE_UNITS = 250_000
DEFAULT_PROBE_SIZES_USD = (100, 1_000, 5_000, 10_000)

VENUE_LP_FEE_SCHEDULE_BPS: dict[str, float] = {
    "raydium": 25.0,
    "pumpswap": 25.0,
    "orca": 30.0,
    "meteora": 30.0,
    "pump_fun": 100.0,
    "default": 30.0,
}

DEAD_POOL_RESERVE_FLOOR_USD = 2_500.0
DEAD_POOL_HAIRCUT_CAP_PCT = 85.0


def get_solana_rpc_url() -> str:
    return (os.getenv("SOLANA_RPC_URL") or DEFAULT_SOLANA_RPC_URL).strip()


def get_jupiter_quote_url() -> str:
    return (os.getenv("JUPITER_QUOTE_URL") or DEFAULT_JUPITER_QUOTE_URL).strip()


def get_venue_lp_fee_bps(dex_id: str | None) -> float:
    """Return venue LP swap fee in basis points for a Solana DEX identifier."""
    norm = (dex_id or "").strip().lower().replace("_", "-").replace(" ", "-")
    if not norm:
        return VENUE_LP_FEE_SCHEDULE_BPS["default"]
    if "pumpswap" in norm or "pump-swap" in norm or "pump-fun-amm" in norm or "pump.fun-amm" in norm:
        return VENUE_LP_FEE_SCHEDULE_BPS["pumpswap"]
    if "pump-fun" in norm or "pumpfun" in norm or "pump.fun" in norm:
        return VENUE_LP_FEE_SCHEDULE_BPS["pump_fun"]
    if "raydium" in norm:
        return VENUE_LP_FEE_SCHEDULE_BPS["raydium"]
    if "orca" in norm:
        return VENUE_LP_FEE_SCHEDULE_BPS["orca"]
    if "meteora" in norm:
        return VENUE_LP_FEE_SCHEDULE_BPS["meteora"]
    return VENUE_LP_FEE_SCHEDULE_BPS["default"]


def compute_amm_slippage_pct(order_usd: float, reserve_usd: float) -> float:
    """Constant-product AMM (x*y=k) price impact in percent: order / (2*reserve + order) * 100."""
    if order_usd <= 0.0:
        return 0.0
    if reserve_usd <= 0.0:
        return DEAD_POOL_HAIRCUT_CAP_PCT
    impact_pct = (order_usd / (2.0 * reserve_usd + order_usd)) * 100.0
    return round(min(99.9, max(0.0, impact_pct)), 4)


def compute_dead_pool_exit_haircut(order_usd: float, reserve_usd: float) -> tuple[float, bool]:
    """Compute transparent illiquidity exit slippage floor when pool reserve is critically thin."""
    if order_usd <= 0.0:
        return 0.0, False
    if reserve_usd < 2.0 * order_usd or reserve_usd < DEAD_POOL_RESERVE_FLOOR_USD:
        haircut_pct = min(DEAD_POOL_HAIRCUT_CAP_PCT, (order_usd / max(reserve_usd, 100.0)) * 50.0)
        return round(max(0.0, haircut_pct), 4), True
    return 0.0, False


def compute_solana_tx_fee_usd(
    priority_fee_microlamports_cu: float,
    sol_spot_usd: float,
    *,
    compute_units: int = DEFAULT_SWAP_COMPUTE_UNITS,
    base_fee_lamports: int = SOLANA_BASE_FEE_LAMPORTS,
) -> float:
    """Compute exact per-swap Solana network fee in USD from base signature + priority fee."""
    priority_lamports = (max(0, compute_units) * max(0.0, priority_fee_microlamports_cu)) / 1_000_000.0
    total_lamports = max(0, base_fee_lamports) + priority_lamports
    total_sol = total_lamports / 1_000_000_000.0
    return round(total_sol * max(0.0, sol_spot_usd), 6)


def resolve_priority_fee_microlamports(priority_fees: dict[str, Any] | None, tier: str = "p95") -> float:
    """Resolve microlamports/CU for tier in {zero, p50, p75, p95, max/peak}."""
    norm = (tier or "p95").strip().lower()
    if norm in ("zero", "none", "0"):
        return 0.0
    fees = priority_fees or {}
    mapping = {
        "p50": "p50_microlamports_cu",
        "p75": "p75_microlamports_cu",
        "p95": "p95_microlamports_cu",
        "max": "max_microlamports_cu",
        "peak": "max_microlamports_cu",
    }
    key = mapping.get(norm, "p95_microlamports_cu")
    val = fees.get(key)
    if val is None:
        return 0.0
    return float(val)


def estimate_slippage_pct(
    order_usd: float,
    reserve_usd: float,
    *,
    slippage_model: str = "jupiter_empirical",
    jupiter_curve: dict[str, Any] | None = None,
    stratum_amm_multiplier: float = 1.0,
) -> tuple[float, str]:
    """Estimate one-way price impact (%) under jupiter_empirical, amm_xyk, or flat_30bps."""
    if order_usd <= 0.0:
        return 0.0, "zero_order"

    model = (slippage_model or "jupiter_empirical").strip().lower()
    if model == "flat_30bps":
        return 0.30, "flat_30bps"
    if model == "amm_xyk":
        return compute_amm_slippage_pct(order_usd, reserve_usd), "amm_xyk"

    amm_pct = compute_amm_slippage_pct(order_usd, reserve_usd)
    points = (jupiter_curve or {}).get("points") or []
    if points:
        quoted = sorted(
            [
                (float(p["order_usd"]), float(p["price_impact_pct"]))
                for p in points
                if p.get("status") == "quoted" and p.get("price_impact_pct") is not None
            ],
            key=lambda x: x[0],
        )
        no_route_sizes = [
            float(p["order_usd"])
            for p in points
            if p.get("status") == "illiquid_no_route"
        ]
        if no_route_sizes and min(no_route_sizes) <= order_usd:
            haircut = min(DEAD_POOL_HAIRCUT_CAP_PCT, (order_usd / max(reserve_usd, 100.0)) * 50.0)
            return round(max(amm_pct, haircut), 4), "jupiter_no_route_haircut"

        if quoted:
            for sz, imp in quoted:
                if abs(sz - order_usd) < 1e-6:
                    return round(min(DEAD_POOL_HAIRCUT_CAP_PCT, max(0.0, imp)), 4), "jupiter_direct"

            if order_usd < quoted[0][0]:
                s0, p0 = quoted[0]
                amm0 = max(compute_amm_slippage_pct(s0, reserve_usd), 1e-6)
                scaled = p0 * (amm_pct / amm0)
                return round(min(p0, max(0.0, scaled)), 4), "jupiter_scaled_down"

            if order_usd > quoted[-1][0]:
                s_last, p_last = quoted[-1]
                amm_last = max(compute_amm_slippage_pct(s_last, reserve_usd), 1e-6)
                scaled = max(p_last, p_last * (amm_pct / amm_last))
                return round(min(DEAD_POOL_HAIRCUT_CAP_PCT, scaled), 4), "jupiter_extrapolated_up"

            for idx in range(len(quoted) - 1):
                s0, p0 = quoted[idx]
                s1, p1 = quoted[idx + 1]
                if s0 <= order_usd <= s1:
                    weight = (order_usd - s0) / max(s1 - s0, 1e-9)
                    interp = p0 + (p1 - p0) * weight
                    return round(min(DEAD_POOL_HAIRCUT_CAP_PCT, max(0.0, interp)), 4), "jupiter_interpolated"

        if no_route_sizes:
            haircut = min(DEAD_POOL_HAIRCUT_CAP_PCT, (order_usd / max(reserve_usd, 100.0)) * 50.0)
            return round(max(amm_pct, haircut), 4), "jupiter_all_no_route"

    calibrated = min(DEAD_POOL_HAIRCUT_CAP_PCT, amm_pct * max(0.25, min(3.5, stratum_amm_multiplier)))
    return round(calibrated, 4), "amm_calibrated_fallback"


class JupiterSlippageProber:
    """Live multi-size Jupiter Lite v1 aggregator quote prober (USDC -> Solana SPL mint)."""

    def __init__(
        self,
        quote_url: str | None = None,
        *,
        timeout_sec: float = 15.0,
        pace_sec: float = 0.25,
        client: httpx.Client | None = None,
        sleep_fn: Any = time.sleep,
    ) -> None:
        self.quote_url = quote_url or get_jupiter_quote_url()
        self.pace_sec = max(0.0, pace_sec)
        self._sleep = sleep_fn
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=timeout_sec,
            headers={"Accept": "application/json", "User-Agent": "TailBench/1.0"},
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "JupiterSlippageProber":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def probe_mint_slippage_curve(
        self,
        mint: str,
        reserve_usd: float,
        *,
        symbol: str = "",
        sizes_usd: tuple[int, ...] | list[int] = DEFAULT_PROBE_SIZES_USD,
        slippage_bps: int = 5000,
    ) -> dict[str, Any]:
        """Probe live Jupiter quotes across multiple USDC ticket sizes vs constant-product AMM."""
        probed_at = datetime.now(timezone.utc).isoformat()
        points: list[dict[str, Any]] = []
        ratios: list[float] = []

        if not mint or mint == USDC_MINT:
            for sz in sizes_usd:
                amm_pct = compute_amm_slippage_pct(float(sz), reserve_usd)
                points.append(
                    {
                        "order_usd": int(sz),
                        "status": "quoted",
                        "price_impact_pct": 0.0,
                        "out_amount": str(int(sz * 1_000_000)),
                        "route_labels": ["USDC-Native"],
                        "amm_model_impact_pct": amm_pct,
                        "jup_vs_amm_ratio": 0.0,
                        "error_code": None,
                    }
                )
            return {
                "mint": mint,
                "symbol": symbol,
                "input_mint": USDC_MINT,
                "reserve_usd": round(reserve_usd, 2),
                "probed_at_utc": probed_at,
                "source": "jupiter_lite_v1_live",
                "points": points,
                "quoted_count": len(points),
                "avg_jup_vs_amm_ratio": 0.0,
            }

        for idx, sz in enumerate(sizes_usd):
            if idx > 0 and self.pace_sec > 0:
                self._sleep(self.pace_sec)
            amm_pct = compute_amm_slippage_pct(float(sz), reserve_usd)
            amount_raw = int(round(float(sz) * 1_000_000))
            point: dict[str, Any] = {
                "order_usd": int(sz),
                "status": "illiquid_no_route",
                "price_impact_pct": None,
                "out_amount": None,
                "route_labels": [],
                "amm_model_impact_pct": amm_pct,
                "jup_vs_amm_ratio": None,
                "error_code": None,
            }
            try:
                resp = self._client.get(
                    self.quote_url,
                    params={
                        "inputMint": USDC_MINT,
                        "outputMint": mint,
                        "amount": amount_raw,
                        "slippageBps": slippage_bps,
                    },
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    raw_impact = payload.get("priceImpactPct")
                    out_amount = payload.get("outAmount")
                    if raw_impact is not None and out_amount is not None:
                        impact_pct = round(abs(float(raw_impact)) * 100.0, 4)
                        labels: list[str] = []
                        for hop in payload.get("routePlan") or []:
                            lbl = ((hop.get("swapInfo") or {}).get("label") or "").strip()
                            if lbl and lbl not in labels:
                                labels.append(lbl)
                        ratio = round(impact_pct / amm_pct, 3) if amm_pct > 1e-6 else None
                        if ratio is not None and ratio > 0:
                            ratios.append(ratio)
                        point.update(
                            {
                                "status": "quoted",
                                "price_impact_pct": impact_pct,
                                "out_amount": str(out_amount),
                                "route_labels": labels,
                                "jup_vs_amm_ratio": ratio,
                                "error_code": None,
                            }
                        )
                    else:
                        point["error_code"] = str(payload.get("errorCode") or "EMPTY_QUOTE")
                else:
                    try:
                        err_body = resp.json()
                        point["error_code"] = str(
                            err_body.get("errorCode") or err_body.get("error") or f"HTTP_{resp.status_code}"
                        )
                    except Exception:
                        point["error_code"] = f"HTTP_{resp.status_code}"
            except Exception as exc:
                point["error_code"] = f"REQUEST_ERROR:{type(exc).__name__}"

            points.append(point)

        quoted_count = sum(1 for p in points if p["status"] == "quoted")
        avg_ratio = round(float(np.mean(ratios)), 3) if ratios else None

        return {
            "mint": mint,
            "symbol": symbol,
            "input_mint": USDC_MINT,
            "reserve_usd": round(reserve_usd, 2),
            "probed_at_utc": probed_at,
            "source": "jupiter_lite_v1_live",
            "points": points,
            "quoted_count": quoted_count,
            "avg_jup_vs_amm_ratio": avg_ratio,
        }


class SolanaRpcCalibrator:
    """Live Solana Mainnet JSON-RPC calibrator for priority fees and on-chain account verification."""

    def __init__(
        self,
        rpc_url: str | None = None,
        *,
        timeout_sec: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.rpc_url = rpc_url or get_solana_rpc_url()
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=timeout_sec,
            headers={"Content-Type": "application/json", "User-Agent": "TailBench/1.0"},
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "SolanaRpcCalibrator":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _rpc_call(self, method: str, params: list[Any] | None = None) -> Any:
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            body["params"] = params
        resp = self._client.post(self.rpc_url, json=body)
        resp.raise_for_status()
        payload = resp.json()
        if "error" in payload:
            raise RuntimeError(f"Solana RPC {method} error: {payload['error']}")
        return payload.get("result")

    def fetch_priority_fee_profile(
        self,
        locked_accounts: list[str] | None = None,
        *,
        sol_spot_usd: float = 0.0,
    ) -> dict[str, Any]:
        """Fetch live 150-slot getRecentPrioritizationFees scoped to Jupiter v6 & hot Solana DEX pools."""
        scoped: list[str] = [JUPITER_V6_PROGRAM_ID]
        for addr in locked_accounts or []:
            if addr and addr not in scoped:
                scoped.append(addr)
            if len(scoped) >= 16:
                break

        current_slot = int(self._rpc_call("getSlot", [{"commitment": "confirmed"}]) or 0)
        raw_samples = self._rpc_call("getRecentPrioritizationFees", [scoped]) or []

        samples = sorted(
            [
                {
                    "slot": int(item.get("slot", 0)),
                    "prioritization_fee": int(item.get("prioritizationFee", 0)),
                }
                for item in raw_samples
                if isinstance(item, dict)
            ],
            key=lambda x: x["slot"],
        )
        values = np.array([s["prioritization_fee"] for s in samples], dtype=float)
        if values.size == 0:
            p50 = p75 = p95 = vmax = vmean = 0.0
            nonzero = 0
        else:
            p50 = float(np.percentile(values, 50))
            p75 = float(np.percentile(values, 75))
            p95 = float(np.percentile(values, 95))
            vmax = float(np.max(values))
            vmean = float(np.mean(values))
            nonzero = int(np.count_nonzero(values > 0))

        tiers_usd = {
            "p50": compute_solana_tx_fee_usd(p50, sol_spot_usd),
            "p75": compute_solana_tx_fee_usd(p75, sol_spot_usd),
            "p95": compute_solana_tx_fee_usd(p95, sol_spot_usd),
            "max": compute_solana_tx_fee_usd(vmax, sol_spot_usd),
        }

        return {
            "rpc_url": self.rpc_url,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "current_slot": current_slot,
            "scoped_accounts": scoped,
            "sample_count": len(samples),
            "nonzero_count": nonzero,
            "slot_min": samples[0]["slot"] if samples else current_slot,
            "slot_max": samples[-1]["slot"] if samples else current_slot,
            "p50_microlamports_cu": round(p50, 2),
            "p75_microlamports_cu": round(p75, 2),
            "p95_microlamports_cu": round(p95, 2),
            "max_microlamports_cu": round(vmax, 2),
            "mean_microlamports_cu": round(vmean, 2),
            "compute_units_per_swap": DEFAULT_SWAP_COMPUTE_UNITS,
            "base_fee_lamports": SOLANA_BASE_FEE_LAMPORTS,
            "per_swap_fee_usd_by_tier": tiers_usd,
            "slot_samples": samples,
        }

    def verify_accounts_on_chain(self, addresses: list[str]) -> dict[str, dict[str, Any]]:
        """Batch-verify live on-chain Solana account existence & owner program via getMultipleAccounts."""
        unique = [a for a in dict.fromkeys(addresses) if a]
        verified: dict[str, dict[str, Any]] = {}
        chunk_size = 50
        for start in range(0, len(unique), chunk_size):
            batch = unique[start : start + chunk_size]
            res = self._rpc_call(
                "getMultipleAccounts",
                [
                    batch,
                    {
                        "encoding": "base64",
                        "commitment": "confirmed",
                        "dataSlice": {"offset": 0, "length": 0},
                    },
                ],
            )
            slot = int(((res or {}).get("context") or {}).get("slot") or 0)
            values = (res or {}).get("value") or []
            for idx, addr in enumerate(batch):
                acct = values[idx] if idx < len(values) else None
                if isinstance(acct, dict):
                    verified[addr] = {
                        "on_chain_exists": True,
                        "owner_program": acct.get("owner"),
                        "lamports": int(acct.get("lamports") or 0),
                        "verified_at_slot": slot,
                    }
                else:
                    verified[addr] = {
                        "on_chain_exists": False,
                        "owner_program": None,
                        "lamports": 0,
                        "verified_at_slot": slot,
                    }
        return verified
