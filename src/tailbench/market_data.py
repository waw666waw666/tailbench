"""CoinGecko v3 and GeckoTerminal v2 Solana market data client and cohort loader."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_COHORT_PATH = PROJECT_ROOT / "data" / "solana_longtail_cohort.json"

COINGECKO_PUBLIC_BASE = "https://api.coingecko.com/api/v3"
COINGECKO_PRO_BASE = "https://pro-api.coingecko.com/api/v3"
GECKOTERMINAL_BASE = "https://api.geckoterminal.com/api/v2"

STRATUM_ACTIVE_SURVIVOR = "ACTIVE_SURVIVOR"
STRATUM_VOLATILE_LONG_TAIL = "VOLATILE_LONG_TAIL"
STRATUM_DEAD_OR_COLLAPSED = "DEAD_OR_COLLAPSED"

DEFAULT_BACKOFF_SECONDS = (5.0, 10.0, 20.0)


@dataclass(frozen=True)
class ApiTierConfig:
    """Resolved CoinGecko/GeckoTerminal API routing tier without exposing raw keys."""

    tier: str
    coingecko_base_url: str
    onchain_base_url: str
    header_name: str | None
    has_key: bool


def resolve_api_tier(env: dict[str, str] | None = None) -> tuple[ApiTierConfig, dict[str, str]]:
    """Resolve 3-tier CoinGecko routing: Pro -> Demo -> Public zero-key."""
    source = env if env is not None else os.environ
    pro_key = (source.get("COINGECKO_PRO_API_KEY") or "").strip()
    demo_key = (source.get("COINGECKO_DEMO_API_KEY") or "").strip()

    if pro_key:
        cfg = ApiTierConfig(
            tier="pro",
            coingecko_base_url=COINGECKO_PRO_BASE,
            onchain_base_url=f"{COINGECKO_PRO_BASE}/onchain",
            header_name="x-cg-pro-api-key",
            has_key=True,
        )
        return cfg, {"x-cg-pro-api-key": pro_key}

    if demo_key:
        cfg = ApiTierConfig(
            tier="demo",
            coingecko_base_url=COINGECKO_PUBLIC_BASE,
            onchain_base_url=GECKOTERMINAL_BASE,
            header_name="x-cg-demo-api-key",
            has_key=True,
        )
        return cfg, {"x-cg-demo-api-key": demo_key}

    cfg = ApiTierConfig(
        tier="public_zero_key",
        coingecko_base_url=COINGECKO_PUBLIC_BASE,
        onchain_base_url=GECKOTERMINAL_BASE,
        header_name=None,
        has_key=False,
    )
    return cfg, {}


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        parsed = float(value)
        if parsed != parsed or parsed in (float("inf"), float("-inf")):
            return default
        return parsed
    except (TypeError, ValueError):
        return default


def _strip_solana_prefix(token_id: str | None) -> str:
    if not token_id:
        return ""
    if token_id.startswith("solana_"):
        return token_id[len("solana_") :]
    return token_id


def parse_geckoterminal_pool(
    raw_pool: dict[str, Any],
    included_index: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Normalize a GeckoTerminal Solana pool record into a clean TailBench pool dict."""
    attrs = raw_pool.get("attributes") or {}
    rels = raw_pool.get("relationships") or {}
    inc = included_index or {}

    base_rel_id = ((rels.get("base_token") or {}).get("data") or {}).get("id", "")
    quote_rel_id = ((rels.get("quote_token") or {}).get("data") or {}).get("id", "")
    dex_rel_id = ((rels.get("dex") or {}).get("data") or {}).get("id", "unknown")

    base_inc = inc.get(base_rel_id) or {}
    quote_inc = inc.get(quote_rel_id) or {}
    dex_inc = inc.get(dex_rel_id) or {}

    name = str(attrs.get("name") or "UNKNOWN / SOL").strip()
    parts = [p.strip() for p in name.split("/")]
    fallback_base = parts[0] if parts else "UNKNOWN"
    fallback_quote = parts[1] if len(parts) > 1 else "SOL"

    base_symbol = str((base_inc.get("attributes") or {}).get("symbol") or fallback_base).strip()
    quote_symbol = str((quote_inc.get("attributes") or {}).get("symbol") or fallback_quote).strip()
    dex_name = str((dex_inc.get("attributes") or {}).get("name") or dex_rel_id).strip()

    price_changes = attrs.get("price_change_percentage") or {}
    volumes = attrs.get("volume_usd") or {}
    txns = attrs.get("transactions") or {}
    h24_txns = txns.get("h24") or {}

    reserve_usd = _safe_float(attrs.get("reserve_in_usd"), 0.0)
    volume_24h_usd = _safe_float(volumes.get("h24"), 0.0)
    price_usd = _safe_float(attrs.get("base_token_price_usd"), 0.0)
    price_change_24h_pct = _safe_float(price_changes.get("h24"), 0.0)
    price_change_1h_pct = _safe_float(price_changes.get("h1"), 0.0)
    fdv_usd = _safe_float(attrs.get("fdv_usd"), 0.0)
    buys_24h = int(h24_txns.get("buys") or 0)
    sells_24h = int(h24_txns.get("sells") or 0)

    return {
        "pool_address": str(attrs.get("address") or _strip_solana_prefix(raw_pool.get("id"))).strip(),
        "name": name,
        "base_symbol": base_symbol,
        "quote_symbol": quote_symbol,
        "base_mint": _strip_solana_prefix(base_rel_id),
        "quote_mint": _strip_solana_prefix(quote_rel_id),
        "dex_id": str(dex_rel_id).lower(),
        "dex_name": dex_name,
        "reserve_usd": round(reserve_usd, 2),
        "volume_24h_usd": round(volume_24h_usd, 2),
        "price_usd": price_usd,
        "price_change_24h_pct": round(price_change_24h_pct, 2),
        "price_change_1h_pct": round(price_change_1h_pct, 2),
        "fdv_usd": round(fdv_usd, 2),
        "pool_created_at": attrs.get("pool_created_at"),
        "transactions_24h": buys_24h + sells_24h,
        "buys_24h": buys_24h,
        "sells_24h": sells_24h,
    }


def compute_ohlcv_stats(bars: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute peak-to-trough collapse, close-vs-peak drawdown, return, and volume stats."""
    if not bars:
        return {
            "bar_count": 0,
            "start_ts": 0,
            "end_ts": 0,
            "open_price": 0.0,
            "close_price": 0.0,
            "peak_price": 0.0,
            "min_price": 0.0,
            "peak_to_trough_collapse_pct": 0.0,
            "close_vs_peak_drawdown_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "period_return_pct": 0.0,
            "total_volume_usd": 0.0,
            "avg_bar_volume_usd": 0.0,
        }

    open_px = _safe_float(bars[0]["open"], _safe_float(bars[0]["close"], 0.0))
    close_px = _safe_float(bars[-1]["close"], 0.0)
    running_peak = 0.0
    max_collapse_pct = 0.0
    global_peak = 0.0
    global_min = float("inf")
    total_vol = 0.0

    for bar in bars:
        hi = max(_safe_float(bar["high"]), _safe_float(bar["close"]), _safe_float(bar["open"]))
        lo = min(
            v
            for v in (
                _safe_float(bar["low"]),
                _safe_float(bar["close"]),
                _safe_float(bar["open"]),
            )
            if v > 0
        ) if any(_safe_float(bar[k]) > 0 for k in ("low", "close", "open")) else 0.0

        if hi > global_peak:
            global_peak = hi
        if lo > 0 and lo < global_min:
            global_min = lo
        if hi > running_peak:
            running_peak = hi
        if running_peak > 0 and lo > 0:
            collapse = (1.0 - lo / running_peak) * 100.0
            if collapse > max_collapse_pct:
                max_collapse_pct = collapse
        total_vol += max(0.0, _safe_float(bar.get("volume_usd"), 0.0))

    if global_min == float("inf"):
        global_min = 0.0

    close_vs_peak = ((1.0 - close_px / global_peak) * 100.0) if global_peak > 0 and close_px > 0 else 0.0
    period_ret = ((close_px / open_px) - 1.0) * 100.0 if open_px > 0 else 0.0

    return {
        "bar_count": len(bars),
        "start_ts": int(bars[0]["ts"]),
        "end_ts": int(bars[-1]["ts"]),
        "open_price": open_px,
        "close_price": close_px,
        "peak_price": global_peak,
        "min_price": global_min,
        "peak_to_trough_collapse_pct": round(max(0.0, max_collapse_pct), 2),
        "close_vs_peak_drawdown_pct": round(max(0.0, close_vs_peak), 2),
        "max_drawdown_pct": round(-max(0.0, max_collapse_pct), 2),
        "period_return_pct": round(period_ret, 2),
        "total_volume_usd": round(total_vol, 2),
        "avg_bar_volume_usd": round(total_vol / len(bars), 2),
    }


def classify_pool_stratum(pool_meta: dict[str, Any], ohlcv_stats: dict[str, Any]) -> tuple[str, str]:
    """Classify a Solana pool into ACTIVE_SURVIVOR, VOLATILE_LONG_TAIL, or DEAD_OR_COLLAPSED."""
    reserve_usd = _safe_float(pool_meta.get("reserve_usd"), 0.0)
    collapse_pct = _safe_float(ohlcv_stats.get("peak_to_trough_collapse_pct"), 0.0)
    close_dd_pct = _safe_float(ohlcv_stats.get("close_vs_peak_drawdown_pct"), 0.0)

    if reserve_usd < 5_000.0:
        return (
            STRATUM_DEAD_OR_COLLAPSED,
            f"Drained reserve ${reserve_usd:,.0f} (< $5,000 exit-trap threshold)",
        )
    if collapse_pct >= 65.0 and (reserve_usd < 250_000.0 or close_dd_pct >= 65.0):
        return (
            STRATUM_DEAD_OR_COLLAPSED,
            f"Peak-to-trough OHLCV collapse -{collapse_pct:.1f}% (>= 65% threshold)",
        )
    if reserve_usd >= 250_000.0:
        return (
            STRATUM_ACTIVE_SURVIVOR,
            f"Established Solana survivor reserve ${reserve_usd:,.0f} (>= $250K)",
        )
    return (
        STRATUM_VOLATILE_LONG_TAIL,
        f"Active long-tail reserve ${reserve_usd:,.0f} ($5K-$250K, drawdown -{collapse_pct:.1f}%)",
    )


class CoinGeckoMarketClient:
    """Rate-limited 3-tier CoinGecko v3 + GeckoTerminal v2 HTTP client."""

    def __init__(
        self,
        *,
        gt_min_interval_sec: float = 2.35,
        backoff_seconds: tuple[float, ...] = DEFAULT_BACKOFF_SECONDS,
        timeout_sec: float = 20.0,
        client: httpx.Client | None = None,
        env: dict[str, str] | None = None,
        sleep_fn: Any = time.sleep,
        monotonic_fn: Any = time.monotonic,
    ) -> None:
        self.tier_config, self._auth_headers = resolve_api_tier(env)
        self.gt_min_interval_sec = max(0.0, gt_min_interval_sec)
        self.backoff_seconds = backoff_seconds
        self._sleep = sleep_fn
        self._monotonic = monotonic_fn
        self._last_gt_request_ts = 0.0
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=timeout_sec,
            headers={"Accept": "application/json", "User-Agent": "TailBench/1.0"},
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "CoinGeckoMarketClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _pace_geckoterminal(self) -> None:
        if self.gt_min_interval_sec <= 0:
            return
        now = self._monotonic()
        elapsed = now - self._last_gt_request_ts
        if self._last_gt_request_ts > 0 and elapsed < self.gt_min_interval_sec:
            self._sleep(self.gt_min_interval_sec - elapsed)
        self._last_gt_request_ts = self._monotonic()

    def _get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        is_onchain: bool = False,
        include_auth: bool = False,
    ) -> dict[str, Any]:
        headers: dict[str, str] = {}
        if include_auth and self._auth_headers:
            headers.update(self._auth_headers)

        attempts = len(self.backoff_seconds) + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            if is_onchain:
                self._pace_geckoterminal()
            try:
                resp = self._client.get(url, params=params, headers=headers)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in (429, 502, 503, 504) and attempt < len(self.backoff_seconds):
                    wait = self.backoff_seconds[attempt]
                    retry_after = resp.headers.get("Retry-After")
                    if retry_after:
                        try:
                            wait = min(30.0, max(wait, float(retry_after)))
                        except ValueError:
                            pass
                    self._sleep(wait)
                    continue
                resp.raise_for_status()
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt < len(self.backoff_seconds):
                    self._sleep(self.backoff_seconds[attempt])
                    continue
                raise
            except httpx.HTTPStatusError as exc:
                last_error = exc
                raise

        if last_error is not None:
            raise last_error
        raise RuntimeError(f"Failed to fetch {url}")

    def fetch_sol_market_snapshot(self) -> dict[str, Any]:
        """Fetch live CoinGecko v3 SOL & Solana DEX ecosystem spot prices."""
        url = f"{self.tier_config.coingecko_base_url}/simple/price"
        data = self._get_json(
            url,
            params={
                "ids": "solana,usd-coin,raydium,jupiter-exchange-solana,orca",
                "vs_currencies": "usd",
                "include_24hr_vol": "true",
                "include_24hr_change": "true",
            },
            is_onchain=False,
            include_auth=True,
        )
        sol = data.get("solana") or {}
        return {
            "sol_usd": round(_safe_float(sol.get("usd"), 0.0), 4),
            "sol_24h_vol_usd": round(_safe_float(sol.get("usd_24h_vol"), 0.0), 2),
            "sol_24h_change_pct": round(_safe_float(sol.get("usd_24h_change"), 0.0), 2),
            "ecosystem_spot": data,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "api_tier": self.tier_config.tier,
        }

    def fetch_sol_market_chart(self, days: int = 7) -> list[dict[str, Any]]:
        """Fetch hourly CoinGecko SOL/USD historical price series for benchmark alignment."""
        url = f"{self.tier_config.coingecko_base_url}/coins/solana/market_chart"
        data = self._get_json(
            url,
            params={"vs_currency": "usd", "days": str(days)},
            is_onchain=False,
            include_auth=True,
        )
        raw_prices = data.get("prices") or []
        series: list[dict[str, Any]] = []
        for entry in raw_prices:
            if not isinstance(entry, list) or len(entry) < 2:
                continue
            ts_sec = int(float(entry[0]) / 1000.0)
            price = _safe_float(entry[1], 0.0)
            if price > 0:
                series.append({"ts": ts_sec, "price_usd": round(price, 4)})
        series.sort(key=lambda x: x["ts"])
        return series

    def fetch_solana_pools(
        self,
        endpoint: str = "pools",
        *,
        page: int = 1,
        sort: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch normalized Solana pools from GeckoTerminal pools / trending_pools / new_pools."""
        url = f"{self.tier_config.onchain_base_url}/networks/solana/{endpoint}"
        params: dict[str, Any] = {"include": "base_token,quote_token,dex", "page": page}
        if sort:
            params["sort"] = sort
        payload = self._get_json(
            url,
            params=params,
            is_onchain=True,
            include_auth=(self.tier_config.tier == "pro"),
        )
        return self._parse_pool_collection(payload)

    def fetch_dex_pools(self, dex_id: str, *, page: int = 1, sort: str | None = None) -> list[dict[str, Any]]:
        """Fetch Solana pools for a specific DEX venue (e.g. raydium, pump-fun, pumpswap)."""
        url = f"{self.tier_config.onchain_base_url}/networks/solana/dexes/{dex_id}/pools"
        params: dict[str, Any] = {"include": "base_token,quote_token,dex", "page": page}
        if sort:
            params["sort"] = sort
        payload = self._get_json(
            url,
            params=params,
            is_onchain=True,
            include_auth=(self.tier_config.tier == "pro"),
        )
        return self._parse_pool_collection(payload)

    def search_solana_pools(self, query: str, *, page: int = 1) -> list[dict[str, Any]]:
        """Search Solana pools on GeckoTerminal by token symbol, name, or mint address."""
        url = f"{self.tier_config.onchain_base_url}/search/pools"
        params = {"query": query, "network": "solana", "include": "base_token,quote_token,dex", "page": page}
        payload = self._get_json(
            url,
            params=params,
            is_onchain=True,
            include_auth=(self.tier_config.tier == "pro"),
        )
        return self._parse_pool_collection(payload)

    def _parse_pool_collection(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        included_index: dict[str, dict[str, Any]] = {}
        for item in payload.get("included") or []:
            item_id = item.get("id")
            if item_id:
                included_index[item_id] = item
        pools: list[dict[str, Any]] = []
        for raw_pool in payload.get("data") or []:
            pools.append(parse_geckoterminal_pool(raw_pool, included_index))
        return pools

    def fetch_pool_ohlcv(
        self,
        pool_address: str,
        *,
        timeframe: str = "hour",
        aggregate: int = 1,
        limit: int = 168,
        fallback_to_15m: bool = True,
        min_hourly_bars: int = 12,
    ) -> tuple[list[dict[str, Any]], str]:
        """Fetch chronological OHLCV bars for a Solana pool, with 15m fallback for young pools."""
        bars = self._fetch_ohlcv_once(pool_address, timeframe=timeframe, aggregate=aggregate, limit=limit)
        label = f"{aggregate}h" if timeframe == "hour" else f"{aggregate}m"

        if fallback_to_15m and timeframe == "hour" and len(bars) < min_hourly_bars:
            m15_bars = self._fetch_ohlcv_once(pool_address, timeframe="minute", aggregate=15, limit=200)
            if len(m15_bars) > len(bars):
                return m15_bars, "15m"
        return bars, label

    def _fetch_ohlcv_once(
        self,
        pool_address: str,
        *,
        timeframe: str,
        aggregate: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        url = f"{self.tier_config.onchain_base_url}/networks/solana/pools/{pool_address}/ohlcv/{timeframe}"
        payload = self._get_json(
            url,
            params={"aggregate": aggregate, "limit": limit, "currency": "usd"},
            is_onchain=True,
            include_auth=(self.tier_config.tier == "pro"),
        )
        raw_list = (((payload.get("data") or {}).get("attributes") or {}).get("ohlcv_list")) or []
        by_ts: dict[int, dict[str, Any]] = {}
        for row in raw_list:
            if not isinstance(row, list) or len(row) < 6:
                continue
            ts = int(row[0])
            o, h, l, c, v = (
                _safe_float(row[1]),
                _safe_float(row[2]),
                _safe_float(row[3]),
                _safe_float(row[4]),
                max(0.0, _safe_float(row[5])),
            )
            if o <= 0 or h <= 0 or l <= 0 or c <= 0:
                continue
            by_ts[ts] = {
                "ts": ts,
                "open": o,
                "high": max(h, o, c),
                "low": min(l, o, c),
                "close": c,
                "volume_usd": round(v, 2),
            }
        return [by_ts[ts] for ts in sorted(by_ts)]

    def fetch_pool_trades(self, pool_address: str, limit: int = 15) -> list[dict[str, Any]]:
        """Fetch recent on-chain DEX trades for a Solana pool."""
        url = f"{self.tier_config.onchain_base_url}/networks/solana/pools/{pool_address}/trades"
        payload = self._get_json(
            url,
            is_onchain=True,
            include_auth=(self.tier_config.tier == "pro"),
        )
        out: list[dict[str, Any]] = []
        for item in (payload.get("data") or [])[:limit]:
            attrs = item.get("attributes") or {}
            out.append(
                {
                    "tx_hash": attrs.get("tx_hash"),
                    "block_timestamp": attrs.get("block_timestamp"),
                    "kind": attrs.get("kind"),
                    "volume_usd": round(_safe_float(attrs.get("volume_in_usd")), 2),
                    "price_from_usd": _safe_float(attrs.get("price_from_in_usd")),
                    "price_to_usd": _safe_float(attrs.get("price_to_in_usd")),
                }
            )
        return out


def save_cohort_dataset(cohort: dict[str, Any], path: Path = DEFAULT_COHORT_PATH) -> Path:
    """Persist verified Solana cohort dataset to disk as formatted JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cohort, indent=2), encoding="utf-8")
    return path


def load_cohort_dataset(path: Path = DEFAULT_COHORT_PATH) -> dict[str, Any]:
    """Load persisted Solana cohort dataset from disk."""
    if not path.exists():
        raise FileNotFoundError(
            f"Cohort dataset not found at {path}. Run benchmarks/build_solana_cohort_and_benchmark.py first."
        )
    return json.loads(path.read_text(encoding="utf-8"))
