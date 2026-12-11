/* ==========================================================================
   TailBench — Institutional Solana Quant Desk Controller & Inline SVG Engine
   Strict XSS escaping · Zero external libs · 1-to-1 FastAPI schema binding
   ========================================================================== */
(function () {
  'use strict';

  /* ------------------------------------------------------------------------
     Security & Formatting Utilities
     ------------------------------------------------------------------------ */
  function esc(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function safeUrl(url) {
    if (!url || typeof url !== 'string') return '#';
    var trimmed = url.trim();
    if (/^https?:\/\//i.test(trimmed) || trimmed.charAt(0) === '/') {
      return trimmed;
    }
    return '#';
  }

  function num(val, fallback) {
    var n = Number(val);
    return Number.isFinite(n) ? n : (fallback !== undefined ? fallback : 0);
  }

  function fmtPct(val, signed, decimals) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return '--';
    var n = Number(val);
    var d = decimals !== undefined ? decimals : 2;
    var prefix = signed && n > 0 ? '+' : '';
    return prefix + n.toFixed(d) + '%';
  }

  function fmtPp(val, decimals) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return '--';
    var n = Number(val);
    var d = decimals !== undefined ? decimals : 2;
    var prefix = n > 0 ? '+' : '';
    return prefix + n.toFixed(d) + ' pp';
  }

  function fmtUsd(val, compact) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return '--';
    var n = Number(val);
    var sign = n < 0 ? '-' : '';
    var abs = Math.abs(n);
    if (compact !== false) {
      if (abs >= 1e9) return sign + '$' + (abs / 1e9).toFixed(2) + 'B';
      if (abs >= 1e6) return sign + '$' + (abs / 1e6).toFixed(2) + 'M';
      if (abs >= 1e4) return sign + '$' + (abs / 1e3).toFixed(1) + 'K';
      if (abs >= 1e3) return sign + '$' + abs.toLocaleString('en-US', { maximumFractionDigits: 0 });
    }
    if (abs >= 100) return sign + '$' + abs.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    if (abs >= 1) return sign + '$' + abs.toFixed(2);
    if (abs >= 0.01) return sign + '$' + abs.toFixed(4);
    if (abs > 0) return sign + '$' + abs.toFixed(6);
    return '$0.00';
  }

  function fmtPrice(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return '--';
    var n = Number(val);
    if (n === 0) return '$0.00';
    var abs = Math.abs(n);
    if (abs >= 1000) return '$' + n.toLocaleString('en-US', { maximumFractionDigits: 2 });
    if (abs >= 1) return '$' + n.toFixed(4);
    if (abs >= 0.001) return '$' + n.toFixed(6);
    if (abs >= 0.000001) return '$' + n.toFixed(8);
    return '$' + n.toExponential(2);
  }

  function fmtInt(val) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return '--';
    return Math.round(Number(val)).toLocaleString('en-US');
  }

  function fmtRatio(val, decimals) {
    if (val === null || val === undefined || !Number.isFinite(Number(val))) return '--';
    var d = decimals !== undefined ? decimals : 2;
    return Number(val).toFixed(d);
  }

  function fmtTicket(val) {
    var n = num(val, 0);
    if (n >= 1000 && n % 1000 === 0) return '$' + (n / 1000) + 'K';
    if (n >= 1000) return '$' + (n / 1000).toFixed(1) + 'K';
    return '$' + n.toFixed(0);
  }

  function fmtShortAddr(addr) {
    if (!addr || typeof addr !== 'string') return '--';
    if (addr.length <= 12) return addr;
    return addr.slice(0, 5) + '...' + addr.slice(-5);
  }

  function fmtShortIso(isoOrTs) {
    if (!isoOrTs) return '--';
    var d;
    if (typeof isoOrTs === 'number') {
      d = new Date(isoOrTs * 1000);
    } else {
      d = new Date(isoOrTs);
    }
    if (Number.isNaN(d.getTime())) return String(isoOrTs);
    var mo = String(d.getUTCMonth() + 1).padStart(2, '0');
    var da = String(d.getUTCDate()).padStart(2, '0');
    var hh = String(d.getUTCHours()).padStart(2, '0');
    var mm = String(d.getUTCMinutes()).padStart(2, '0');
    return mo + '-' + da + ' ' + hh + ':' + mm;
  }

  function stratumMeta(stratum) {
    if (stratum === 'ACTIVE_SURVIVOR') {
      return { label: 'Active Survivor', short: 'Survivor', cls: 'is-active-survivor' };
    }
    if (stratum === 'DEAD_OR_COLLAPSED') {
      return { label: 'Dead / Collapsed', short: 'Dead', cls: 'is-dead' };
    }
    return { label: 'Volatile Long-Tail', short: 'Volatile', cls: 'is-volatile' };
  }

  function humanExitReason(reason) {
    if (!reason) return '--';
    return String(reason).replace(/_/g, ' ');
  }

  function strategyShortName(id) {
    var map = {
      momentum_breakout: 'Momentum',
      mean_reversion_dip: 'Mean-Rev',
      new_pool_sniper: 'Pool Sniper',
      liquidity_gated_quality: 'Liq-Gated',
      sol_relative_rotation: 'SOL Rotation',
    };
    return map[id] || id || '--';
  }

  function strategyColorVar(id) {
    var map = {
      momentum_breakout: 'var(--accent-amber)',
      mean_reversion_dip: 'var(--accent-rose)',
      new_pool_sniper: 'var(--accent-cyan)',
      liquidity_gated_quality: 'var(--accent-emerald)',
      sol_relative_rotation: 'var(--accent-teal)',
    };
    return map[id] || 'var(--accent-amber)';
  }

  function strategySwatchClass(id) {
    var map = {
      momentum_breakout: 'swatch-amber',
      mean_reversion_dip: 'swatch-rose',
      new_pool_sniper: 'swatch-cyan',
      liquidity_gated_quality: 'swatch-emerald',
      sol_relative_rotation: 'swatch-teal',
    };
    return map[id] || 'swatch-amber';
  }

  function cssColor(varName) {
    var val = getComputedStyle(document.documentElement).getPropertyValue(varName);
    return (val || '').trim() || '#F59E0B';
  }

  /* ------------------------------------------------------------------------
     Global Application State
     ------------------------------------------------------------------------ */
  var state = {
    activeView: 'studio',
    params: {
      strategy: 'momentum_breakout',
      order_size_usd: 1000,
      slippage_model: 'jupiter_empirical',
      priority_fee_tier: 'p95',
      include_dead_pools: true,
    },
    cohort: null,
    backtest: null,
    backtestSeq: 0,
    cohortSearch: '',
    cohortStratum: 'ALL',
    selectedPoolAddress: null,
    poolDetail: null,
    poolSeq: 0,
    selectedSlippageMint: null,
    slippageData: null,
    slippageSeq: 0,
    matrix: null,
    matrixKey: '',
    matrixSeq: 0,
    studioHoverIdx: null,
    capacityHoverIdx: null,
  };

  /* ------------------------------------------------------------------------
     DOM Helpers & Non-Blocking Toast
     ------------------------------------------------------------------------ */
  function $(id) {
    return document.getElementById(id);
  }

  function showToast(message, kind) {
    var region = $('toast-region');
    if (!region) return;
    var el = document.createElement('div');
    el.className = 'toast-item' + (kind ? ' is-' + kind : '');
    el.textContent = message;
    region.appendChild(el);
    window.setTimeout(function () {
      if (el.parentNode === region) {
        region.removeChild(el);
      }
    }, 3200);
  }

  async function apiJson(url, options) {
    var resp = await fetch(url, options);
    if (!resp.ok) {
      var detail = 'HTTP ' + resp.status;
      try {
        var err = await resp.json();
        if (err && err.detail) detail = String(err.detail);
      } catch (e) {
        // ignore json parse failure
      }
      throw new Error(detail);
    }
    return resp.json();
  }

  /* ------------------------------------------------------------------------
     Theme & View Routing
     ------------------------------------------------------------------------ */
  function toggleTheme() {
    var root = document.documentElement;
    var cur = root.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
    var next = cur === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    try {
      localStorage.setItem('tailbench-theme', next);
    } catch (e) {
      // ignore storage errors
    }
    redrawActiveViewCharts();
  }

  function switchView(viewName) {
    if (!viewName) return;
    state.activeView = viewName;

    var tabs = document.querySelectorAll('.nav-tab');
    for (var i = 0; i < tabs.length; i++) {
      var tab = tabs[i];
      var match = tab.getAttribute('data-target-view') === viewName;
      tab.classList.toggle('is-active', match);
      tab.setAttribute('aria-selected', match ? 'true' : 'false');
    }

    var panels = document.querySelectorAll('.view-panel');
    for (var j = 0; j < panels.length; j++) {
      var panel = panels[j];
      panel.classList.toggle('is-active', panel.getAttribute('data-view') === viewName);
    }

    if (viewName === 'cohort') {
      renderCohortTable();
      if (state.selectedPoolAddress) {
        if (!state.poolDetail || (state.poolDetail.pool && state.poolDetail.pool.pool_address !== state.selectedPoolAddress)) {
          loadPoolDetail(state.selectedPoolAddress);
        } else {
          window.requestAnimationFrame(renderPoolAutopsyChart);
        }
      }
    } else if (viewName === 'slippage') {
      renderSlippageChips();
      renderSolanaPriorityFees();
      renderVenueSchedule();
      if (!state.slippageData && state.selectedSlippageMint) {
        loadSlippageCurve(state.selectedSlippageMint, false);
      } else {
        window.requestAnimationFrame(function () {
          renderSlippageCurveChart();
          renderPriorityFeeChart();
        });
      }
    } else if (viewName === 'matrix') {
      ensureMatrixLoaded();
    } else if (viewName === 'studio') {
      window.requestAnimationFrame(function () {
        renderEquityChart();
        renderDrawdownChart();
      });
    }
  }

  function syncExportLinks() {
    var qs = new URLSearchParams({
      strategy: state.params.strategy,
      order_size_usd: String(state.params.order_size_usd),
      slippage_model: state.params.slippage_model,
      priority_fee_tier: state.params.priority_fee_tier,
    }).toString();
    var href = '/api/export/csv?' + qs;
    var hdrLink = $('hdr-export-csv');
    var matLink = $('matrix-export-csv');
    if (hdrLink) hdrLink.setAttribute('href', href);
    if (matLink) matLink.setAttribute('href', href);
  }

  function syncParamControls() {
    var groups = document.querySelectorAll('.param-ribbon .seg-group');
    for (var i = 0; i < groups.length; i++) {
      var grp = groups[i];
      var key = grp.getAttribute('data-param');
      var targetVal = '';
      if (key === 'universe_mode') {
        targetVal = state.params.include_dead_pools ? 'bias_free' : 'survivors_only';
      } else if (key === 'order_size_usd') {
        targetVal = String(state.params.order_size_usd);
      } else if (key) {
        targetVal = String(state.params[key] || '');
      }
      var btns = grp.querySelectorAll('.seg-btn');
      for (var j = 0; j < btns.length; j++) {
        var isMatch = btns[j].getAttribute('data-value') === targetVal;
        btns[j].classList.toggle('is-active', isMatch);
        btns[j].setAttribute('aria-pressed', isMatch ? 'true' : 'false');
      }
    }
  }

  /* ------------------------------------------------------------------------
     Telemetry Header & Footer Rendering
     ------------------------------------------------------------------------ */
  function renderGlobalTelemetry() {
    var cohort = state.cohort;
    if (!cohort) return;

    var solUsd = cohort.sol_market && cohort.sol_market.sol_usd;
    var slot = cohort.solana_slot || (cohort.priority_fees && cohort.priority_fees.current_slot);
    var counts = cohort.stratum_counts || {};
    var total = counts.total || (cohort.pools ? cohort.pools.length : 0);

    var hdrSol = $('hdr-sol-price');
    var hdrSlot = $('hdr-slot');
    var hdrCohort = $('hdr-cohort-count');
    if (hdrSol) hdrSol.textContent = solUsd ? fmtUsd(solUsd, false) : '--';
    if (hdrSlot) hdrSlot.textContent = slot ? fmtInt(slot) : '--';
    if (hdrCohort) {
      hdrCohort.textContent = total + ' (' + num(counts.DEAD_OR_COLLAPSED, 0) + ' dead)';
    }

    var pf = cohort.priority_fees || {};
    var p95 = pf.p95_microlamports_cu;
    var ftrSource = $('ftr-source');
    var ftrPrio = $('ftr-priority-fee');
    if (ftrSource) {
      ftrSource.textContent = 'Tier: ' + (cohort.api_tier || 'public_zero_key') + ' · ' + total + ' Solana pools';
    }
    if (ftrPrio) {
      ftrPrio.textContent = 'Solana RPC p95: ' + (p95 !== undefined ? fmtInt(p95) + ' uL/CU' : '--') +
        (slot ? ' @ Slot ' + fmtInt(slot) : '');
    }

    // Bind validated attribution links from API metadata when present
    var attr = cohort.attribution || {};
    var cgHref = safeUrl(attr.coingecko_url || 'https://www.coingecko.com/en/api');
    var gtHref = safeUrl(attr.geckoterminal_url || 'https://www.geckoterminal.com');
    var attrLinks = document.querySelectorAll('.attr-link');
    for (var i = 0; i < attrLinks.length; i++) {
      var text = (attrLinks[i].textContent || '').toLowerCase();
      if (text.indexOf('coingecko') !== -1) {
        attrLinks[i].setAttribute('href', cgHref);
      } else if (text.indexOf('geckoterminal') !== -1) {
        attrLinks[i].setAttribute('href', gtHref);
      }
    }
  }

  /* ------------------------------------------------------------------------
     VIEW 1: SURVIVORSHIP BACKTEST STUDIO
     ------------------------------------------------------------------------ */
  function setStudioStatus(label, busy) {
    var wrap = $('studio-run-status');
    var txt = $('studio-run-label');
    if (wrap) wrap.classList.toggle('is-busy', !!busy);
    if (txt) txt.textContent = label;
  }

  async function runBacktest() {
    var seq = ++state.backtestSeq;
    setStudioStatus('RUNNING...', true);
    syncExportLinks();
    var t0 = performance.now();

    try {
      var res = await apiJson('/api/backtest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          strategy: state.params.strategy,
          order_size_usd: state.params.order_size_usd,
          slippage_model: state.params.slippage_model,
          priority_fee_tier: state.params.priority_fee_tier,
          include_dead_pools: state.params.include_dead_pools,
        }),
      });
      if (seq !== state.backtestSeq) return;
      state.backtest = res;
      state.studioHoverIdx = null;
      var elapsed = Math.max(1, Math.round(performance.now() - t0));
      setStudioStatus('VERIFIED · ' + elapsed + 'ms', false);
      renderStudio();
    } catch (err) {
      if (seq !== state.backtestSeq) return;
      setStudioStatus('API ERROR', false);
      showToast('Backtest request failed: ' + err.message, 'error');
    }
  }

  function renderStudio() {
    var bt = state.backtest;
    if (!bt || !bt.waterfall) return;

    var wf = bt.waterfall;
    var naive = wf.naive_survivor_only || {};
    var bfZero = wf.bias_free_zero_friction || {};
    var bfNet = wf.bias_free_net_solana || {};
    var active = bt.active_result || bfNet;
    var ledger = bt.assumptions_ledger || {};
    var includeDead = state.params.include_dead_pools;

    // 1. KPI Cards
    $('kpi-naive-return').textContent = fmtPct(naive.total_return_pct, true);
    $('kpi-naive-sub').textContent =
      'Sharpe ' + fmtRatio(naive.sharpe_ratio) + ' · ' + fmtInt(naive.trade_count) + ' trades · 0 bps drag';

    $('kpi-bias-delta').textContent = fmtPp(wf.survivorship_bias_delta_pct);
    $('kpi-bias-sub').textContent =
      'Bias-free ideal ' + fmtPct(bfZero.total_return_pct, true) + ' · ' +
      fmtInt(bfZero.dead_pool_trades) + ' dead-pool entries';

    $('kpi-exec-delta').textContent = fmtPp(wf.execution_drag_delta_pct);
    $('kpi-exec-sub').textContent =
      'Avg slip ' + fmtRatio(bfNet.avg_slippage_bps, 0) + ' bps · LP ' +
      fmtUsd(bfNet.total_lp_fees_usd) + ' · SOL ' + fmtUsd(bfNet.total_solana_fees_usd, false);

    var netCard = $('kpi-net-card');
    var netBadge = $('kpi-net-sharpe-badge');
    var netRet = num(active.total_return_pct, 0);
    var toneClass = netRet >= 0 ? 'tone-emerald' : 'tone-amber';
    if (netCard) {
      netCard.classList.remove('tone-emerald', 'tone-amber', 'tone-rose');
      netCard.classList.add(toneClass);
    }
    if (netBadge) {
      netBadge.classList.remove('tone-emerald', 'tone-amber', 'tone-rose');
      netBadge.classList.add(toneClass);
      netBadge.textContent = includeDead
        ? 'SHARPE ' + fmtRatio(active.sharpe_ratio)
        : 'SURVIVORS · SHARPE ' + fmtRatio(active.sharpe_ratio);
    }
    $('kpi-net-return').textContent = fmtPct(active.total_return_pct, true);
    $('kpi-net-sub').textContent =
      (includeDead ? 'Full cohort' : 'Survivors only (biased)') +
      ' · SOL B&H ' + fmtPct(active.sol_buy_hold_return_pct, true) +
      ' · Max DD ' + fmtPct(active.max_drawdown_pct, false, 1);

    // 2. Chart Captions & Legends
    var meta = bt.strategy_meta || {};
    var capUsd = ledger.initial_capital_usd ? fmtUsd(ledger.initial_capital_usd) : '$25K';
    $('equity-strategy-caption').textContent =
      (meta.name || strategyShortName(bt.strategy)) + ' · Capital ' + capUsd +
      ' (25x ' + fmtTicket(state.params.order_size_usd) + ') · close[t] -> open[t+1]';

    $('leg-naive').textContent = fmtPct(naive.total_return_pct, true);
    $('leg-biasfree').textContent = fmtPct(bfZero.total_return_pct, true);
    $('leg-net').textContent = fmtPct(active.total_return_pct, true);
    $('leg-sol').textContent = fmtPct(active.sol_buy_hold_return_pct, true);

    $('dd-net-max').textContent = 'Net Max DD ' + fmtPct(active.max_drawdown_pct, false, 1);
    $('dd-naive-max').textContent = 'Naive Max DD ' + fmtPct(naive.max_drawdown_pct, false, 1);

    // 3. Explicit Assumptions Ledger (Right 35% Panel)
    renderAssumptionsLedger(ledger);

    // 4. Risk Diagnostics Grid
    $('diag-trades-count').textContent =
      fmtInt(active.trade_count) + ' trades (' + fmtInt(active.dead_pool_exit_trapped_trades) + ' trapped)';
    $('m-sharpe').textContent = fmtRatio(active.sharpe_ratio, 2);
    $('m-sortino').textContent = fmtRatio(active.sortino_ratio, 2);
    $('m-calmar').textContent = fmtRatio(active.calmar_ratio, 2);
    $('m-maxdd').textContent = fmtPct(active.max_drawdown_pct, false, 2);
    $('m-winrate').textContent = fmtPct(active.win_rate_pct, false, 1);
    $('m-pf').textContent = fmtRatio(active.profit_factor, 2);
    $('m-deadhits').textContent =
      fmtInt(active.dead_pool_trades) + ' (' + fmtInt(active.dead_pool_exit_trapped_trades) + ' exit-cut)';
    $('m-slipbps').textContent = fmtRatio(active.avg_slippage_bps, 0) + ' bps';
    $('m-solfees').textContent = fmtUsd(active.total_solana_fees_usd, false);

    // 5. Render SVGs
    window.requestAnimationFrame(function () {
      renderEquityChart();
      renderDrawdownChart();
    });
  }

  function renderAssumptionsLedger(ledger) {
    var container = $('assumptions-ledger-list');
    if (!container) return;

    var uc = ledger.universe_counts || {};
    var lp = ledger.venue_lp_fee_schedule_bps || {};
    var lpSummary =
      'Raydium ' + num(lp.raydium, 25) + ' / PumpSwap ' + num(lp.pumpswap, 25) +
      ' / Orca ' + num(lp.orca, 30) + ' / Meteora ' + num(lp.meteora, 30) +
      ' / Pump.fun ' + num(lp.pump_fun, 100) + ' bps';

    var strataText =
      num(uc.ACTIVE_SURVIVOR, 0) + ' Active / ' +
      num(uc.VOLATILE_LONG_TAIL, 0) + ' Volatile / ' +
      num(uc.DEAD_OR_COLLAPSED, 0) + ' Dead (' +
      num(uc.eligible_for_strategy, num(uc.total, 0)) + ' eligible)';

    var prioText =
      String(ledger.solana_priority_fee_tier || 'p95').toUpperCase() + ': ' +
      fmtInt(ledger.solana_priority_fee_microlamports_cu) + ' uL/CU @ Slot ' +
      fmtInt(ledger.solana_slot) + ' (' + fmtUsd(ledger.round_trip_solana_fee_usd, false) + ' RT)';

    var slipLabel = ledger.slippage_model === 'amm_xyk'
      ? 'Constant-Product AMM (x*y=k)'
      : 'Jupiter v1 Empirical Multi-Size Curve';

    var rows = [
      ['Cohort Strata', strataText, true],
      ['Universe Mode', ledger.include_dead_pools ? 'Bias-Free (All Strata)' : 'Survivors Only (Biased)', false],
      ['Order Size / Cap', fmtUsd(ledger.order_size_usd, false) + ' ticket / ' + fmtUsd(ledger.initial_capital_usd) + ' cap', true],
      ['Slippage Model', slipLabel, false],
      ['Venue LP Fees', lpSummary, true],
      ['Solana Priority Fee', prioText, true],
      ['SOL Spot Reference', fmtUsd(ledger.sol_spot_usd, false) + ' (CoinGecko v3)', true],
      ['Risk Stops / Floor', 'SL -' + num(ledger.stop_loss_pct, 12) + '% / TP +' + num(ledger.take_profit_pct, 25) + '% / Min Liq ' + fmtUsd(ledger.min_liquidity_usd), true],
      ['Dead-Pool Haircut', 'Reserve < max(2x ticket, $2.5K) or No Route -> up to 85% exit haircut', false],
      ['Fill & Lookahead', ledger.execution_fill_rule || 'Signal at close[t], fill at open[t+1]', false],
    ];

    var html = '';
    for (var i = 0; i < rows.length; i++) {
      html +=
        '<div class="assumption-row">' +
          '<dt>' + esc(rows[i][0]) + '</dt>' +
          '<dd class="' + (rows[i][2] ? 'mono' : '') + '">' + esc(rows[i][1]) + '</dd>' +
        '</div>';
    }
    container.innerHTML = html;
  }

  /* ------------------------------------------------------------------------
     SVG CHART 1 & 2: SYNCED MULTI-CURVE EQUITY & UNDERWATER DRAWDOWN
     ------------------------------------------------------------------------ */
  function getStageDims(el, fallbackW, fallbackH) {
    if (!el) return { w: fallbackW, h: fallbackH };
    var rect = el.getBoundingClientRect();
    var w = rect.width > 80 ? Math.floor(rect.width) : fallbackW;
    var h = rect.height > 60 ? Math.floor(rect.height) : fallbackH;
    return { w: w, h: h };
  }

  function buildPolylinePath(points) {
    if (!points || !points.length) return '';
    var parts = ['M' + points[0][0].toFixed(1) + ',' + points[0][1].toFixed(1)];
    for (var i = 1; i < points.length; i++) {
      parts.push('L' + points[i][0].toFixed(1) + ',' + points[i][1].toFixed(1));
    }
    return parts.join(' ');
  }

  function buildStudioSeriesData() {
    var bt = state.backtest;
    if (!bt || !bt.waterfall) return null;
    var wf = bt.waterfall;
    var naiveCurve = (wf.naive_survivor_only && wf.naive_survivor_only.equity_curve) || [];
    var bfCurve = (wf.bias_free_zero_friction && wf.bias_free_zero_friction.equity_curve) || [];
    var activeCurve = (bt.active_result && bt.active_result.equity_curve) ||
      (wf.bias_free_net_solana && wf.bias_free_net_solana.equity_curve) || [];
    var solCurve = bt.sol_benchmark_curve || [];
    var n = Math.max(naiveCurve.length, bfCurve.length, activeCurve.length);
    if (n < 2) return null;

    var base = activeCurve.length === n ? activeCurve : (naiveCurve.length === n ? naiveCurve : bfCurve);
    return {
      n: n,
      base: base,
      naive: naiveCurve,
      bf: bfCurve,
      active: activeCurve,
      sol: solCurve,
    };
  }

  function updateStudioHoverReadout(idx) {
    var el = $('equity-hover-readout');
    if (!el) return;
    var data = buildStudioSeriesData();
    if (!data || idx === null || idx === undefined || idx < 0 || idx >= data.n) {
      el.textContent = 'Hover curve to inspect bar-level equity attribution & synchronized drawdown';
      return;
    }
    var tsLabel = fmtShortIso(data.base[idx].iso || data.base[idx].ts);
    var naiveVal = data.naive[idx] ? fmtPct(data.naive[idx].return_pct, true) : '--';
    var bfVal = data.bf[idx] ? fmtPct(data.bf[idx].return_pct, true) : '--';
    var netVal = data.active[idx] ? fmtPct(data.active[idx].return_pct, true) : '--';
    var solVal = data.sol[idx] ? fmtPct(data.sol[idx].return_pct, true) : '--';
    var netDd = data.active[idx] ? fmtPct(data.active[idx].drawdown_pct, false, 2) : '--';
    el.innerHTML =
      'UTC <strong>' + esc(tsLabel) + '</strong>' +
      ' &nbsp;|&nbsp; Naive <span class="tone-cyan-text">' + esc(naiveVal) + '</span>' +
      ' &nbsp;|&nbsp; Bias-Free ' + esc(bfVal) +
      ' &nbsp;|&nbsp; Net Reality <span class="tone-amber-text">' + esc(netVal) + '</span>' +
      ' &nbsp;|&nbsp; SOL B&amp;H <span class="tone-emerald-text">' + esc(solVal) + '</span>' +
      ' &nbsp;|&nbsp; Net DD <span class="tone-rose-text">' + esc(netDd) + '</span>';
  }

  function renderEquityChart() {
    var stage = $('chart-equity-stage');
    if (!stage) return;
    var data = buildStudioSeriesData();
    var dims = getStageDims(stage, 840, 290);
    var W = dims.w;
    var H = dims.h;

    if (!data) {
      stage.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '"><text x="' + (W / 2) + '" y="' + (H / 2) + '" text-anchor="middle" class="svg-empty-text">Waiting for backtest equity series...</text></svg>';
      return;
    }

    var padL = 56;
    var padR = 18;
    var padT = 14;
    var padB = 26;
    var plotW = Math.max(40, W - padL - padR);
    var plotH = Math.max(40, H - padT - padB);

    var minY = 0;
    var maxY = 0;
    var seriesList = [data.naive, data.bf, data.active, data.sol];
    for (var s = 0; s < seriesList.length; s++) {
      var arr = seriesList[s];
      for (var i = 0; i < arr.length; i++) {
        var v = num(arr[i].return_pct, 0);
        if (v < minY) minY = v;
        if (v > maxY) maxY = v;
      }
    }
    var span = Math.max(4, maxY - minY);
    minY -= span * 0.08;
    maxY += span * 0.10;

    function xAt(idx) {
      return padL + (idx / Math.max(1, data.n - 1)) * plotW;
    }
    function yAt(val) {
      return padT + ((maxY - val) / Math.max(1e-6, maxY - minY)) * plotH;
    }

    var yZero = yAt(0);
    var cGrid = cssColor('--chart-grid');
    var cZero = cssColor('--chart-zero');
    var cNeg = cssColor('--chart-neg-fill');
    var cCyan = cssColor('--accent-cyan');
    var cSlate = cssColor('--accent-slate-line');
    var cAmber = cssColor('--accent-amber');
    var cEmerald = cssColor('--accent-emerald');
    var cCross = cssColor('--chart-crosshair');

    var svg = [];
    svg.push('<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="3-Stage Attribution Equity Curve">');

    // Negative zone shading below 0%
    if (yZero < padT + plotH) {
      var negTop = Math.max(padT, yZero);
      svg.push('<rect x="' + padL + '" y="' + negTop.toFixed(1) + '" width="' + plotW + '" height="' + (padT + plotH - negTop).toFixed(1) + '" fill="' + cNeg + '"/>');
    }

    // Horizontal grid + Y labels (5 steps)
    var yTicks = 5;
    for (var t = 0; t <= yTicks; t++) {
      var val = minY + ((maxY - minY) * t) / yTicks;
      var py = yAt(val);
      svg.push('<line x1="' + padL + '" y1="' + py.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + py.toFixed(1) + '" stroke="' + cGrid + '" stroke-width="1"/>');
      svg.push('<text x="' + (padL - 8) + '" y="' + (py + 3.5).toFixed(1) + '" text-anchor="end" class="svg-axis-text">' + esc(fmtPct(val, true, 1)) + '</text>');
    }

    // Zero baseline
    if (yZero >= padT && yZero <= padT + plotH) {
      svg.push('<line x1="' + padL + '" y1="' + yZero.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + yZero.toFixed(1) + '" stroke="' + cZero + '" stroke-width="1.1" stroke-dasharray="3 3"/>');
    }

    // X-axis labels (5 evenly spaced)
    var xTicks = 5;
    for (var xk = 0; xk <= xTicks; xk++) {
      var xi = Math.min(data.n - 1, Math.round(((data.n - 1) * xk) / xTicks));
      var px = xAt(xi);
      var lbl = fmtShortIso(data.base[xi].iso || data.base[xi].ts);
      var anchor = xk === 0 ? 'start' : (xk === xTicks ? 'end' : 'middle');
      svg.push('<line x1="' + px.toFixed(1) + '" y1="' + padT + '" x2="' + px.toFixed(1) + '" y2="' + (padT + plotH) + '" stroke="' + cGrid + '" stroke-width="0.8"/>');
      svg.push('<text x="' + px.toFixed(1) + '" y="' + (H - 7) + '" text-anchor="' + anchor + '" class="svg-axis-text">' + esc(lbl) + '</text>');
    }

    function ptsFor(arr) {
      var out = [];
      for (var k = 0; k < arr.length; k++) {
        out.push([xAt(k), yAt(num(arr[k].return_pct, 0))]);
      }
      return out;
    }

    var pSol = ptsFor(data.sol);
    var pBf = ptsFor(data.bf);
    var pNaive = ptsFor(data.naive);
    var pNet = ptsFor(data.active);

    if (pSol.length > 1) {
      svg.push('<path d="' + buildPolylinePath(pSol) + '" fill="none" stroke="' + cEmerald + '" stroke-width="1.45" stroke-opacity="0.82"/>');
    }
    if (pBf.length > 1) {
      svg.push('<path d="' + buildPolylinePath(pBf) + '" fill="none" stroke="' + cSlate + '" stroke-width="1.5" stroke-opacity="0.88"/>');
    }
    if (pNaive.length > 1) {
      svg.push('<path d="' + buildPolylinePath(pNaive) + '" fill="none" stroke="' + cCyan + '" stroke-width="1.9" stroke-dasharray="5 4"/>');
    }
    if (pNet.length > 1) {
      svg.push('<path d="' + buildPolylinePath(pNet) + '" fill="none" stroke="' + cAmber + '" stroke-width="2.5" stroke-linejoin="round"/>');
      var lastNet = pNet[pNet.length - 1];
      svg.push('<circle cx="' + lastNet[0].toFixed(1) + '" cy="' + lastNet[1].toFixed(1) + '" r="3.4" fill="' + cAmber + '"/>');
    }
    if (pNaive.length > 1) {
      var lastN = pNaive[pNaive.length - 1];
      svg.push('<circle cx="' + lastN[0].toFixed(1) + '" cy="' + lastN[1].toFixed(1) + '" r="2.8" fill="' + cCyan + '"/>');
    }

    // Hover crosshair group
    svg.push('<g class="crosshair-layer" id="equity-crosshair" style="display:none;">');
    svg.push('<line id="eq-xhair-line" x1="0" y1="' + padT + '" x2="0" y2="' + (padT + plotH) + '" stroke="' + cCross + '" stroke-width="1.2" stroke-dasharray="3 2"/>');
    svg.push('<circle id="eq-dot-naive" r="3.5" fill="' + cCyan + '"/>');
    svg.push('<circle id="eq-dot-bf" r="3" fill="' + cSlate + '"/>');
    svg.push('<circle id="eq-dot-net" r="4.2" fill="' + cAmber + '"/>');
    svg.push('<circle id="eq-dot-sol" r="3" fill="' + cEmerald + '"/>');
    svg.push('</g>');

    svg.push('<rect class="svg-hit-area" x="' + padL + '" y="' + padT + '" width="' + plotW + '" height="' + plotH + '" fill="transparent" style="cursor:crosshair;"/>');
    svg.push('</svg>');
    stage.innerHTML = svg.join('');

    stage._chartMeta = {
      padL: padL,
      plotW: plotW,
      n: data.n,
      xAt: xAt,
      yAt: yAt,
      data: data,
    };

    var hit = stage.querySelector('.svg-hit-area');
    if (hit) {
      hit.addEventListener('mousemove', function (ev) {
        handleStudioHover(ev, stage);
      });
      hit.addEventListener('mouseleave', clearStudioHover);
    }

    if (state.studioHoverIdx !== null) {
      applyStudioCrosshair(state.studioHoverIdx);
    }
  }

  function renderDrawdownChart() {
    var stage = $('chart-dd-stage');
    if (!stage) return;
    var data = buildStudioSeriesData();
    var dims = getStageDims(stage, 840, 145);
    var W = dims.w;
    var H = dims.h;

    if (!data) {
      stage.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '"><text x="' + (W / 2) + '" y="' + (H / 2) + '" text-anchor="middle" class="svg-empty-text">Waiting for drawdown series...</text></svg>';
      return;
    }

    var padL = 56;
    var padR = 18;
    var padT = 10;
    var padB = 22;
    var plotW = Math.max(40, W - padL - padR);
    var plotH = Math.max(30, H - padT - padB);

    var minDd = -5;
    for (var i = 0; i < data.active.length; i++) {
      var d1 = num(data.active[i].drawdown_pct, 0);
      if (d1 < minDd) minDd = d1;
    }
    for (var j = 0; j < data.naive.length; j++) {
      var d2 = num(data.naive[j].drawdown_pct, 0);
      if (d2 < minDd) minDd = d2;
    }
    minDd = Math.max(-100, minDd * 1.12);

    function xAt(idx) {
      return padL + (idx / Math.max(1, data.n - 1)) * plotW;
    }
    function yAt(ddVal) {
      var clamped = Math.min(0, Math.max(minDd, ddVal));
      return padT + ((0 - clamped) / Math.max(1e-6, 0 - minDd)) * plotH;
    }

    var cGrid = cssColor('--chart-grid');
    var cZero = cssColor('--chart-zero');
    var cRose = cssColor('--accent-rose');
    var cDdFill = cssColor('--chart-dd-fill');
    var cCyan = cssColor('--accent-cyan');
    var cCross = cssColor('--chart-crosshair');

    var svg = [];
    svg.push('<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Underwater Drawdown Chart">');

    // Horizontal ticks: 0%, mid, minDd
    var ticks = [0, minDd * 0.5, minDd];
    for (var t = 0; t < ticks.length; t++) {
      var py = yAt(ticks[t]);
      svg.push('<line x1="' + padL + '" y1="' + py.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + py.toFixed(1) + '" stroke="' + (t === 0 ? cZero : cGrid) + '" stroke-width="1"/>');
      svg.push('<text x="' + (padL - 8) + '" y="' + (py + 3.5).toFixed(1) + '" text-anchor="end" class="svg-axis-text">' + esc(fmtPct(ticks[t], false, 0)) + '</text>');
    }

    var pNet = [];
    for (var k = 0; k < data.active.length; k++) {
      pNet.push([xAt(k), yAt(num(data.active[k].drawdown_pct, 0))]);
    }
    var pNaive = [];
    for (var m = 0; m < data.naive.length; m++) {
      pNaive.push([xAt(m), yAt(num(data.naive[m].drawdown_pct, 0))]);
    }

    if (pNet.length > 1) {
      var areaPath = buildPolylinePath(pNet) +
        ' L' + pNet[pNet.length - 1][0].toFixed(1) + ',' + padT.toFixed(1) +
        ' L' + pNet[0][0].toFixed(1) + ',' + padT.toFixed(1) + ' Z';
      svg.push('<path d="' + areaPath + '" fill="' + cDdFill + '"/>');
      svg.push('<path d="' + buildPolylinePath(pNet) + '" fill="none" stroke="' + cRose + '" stroke-width="1.8"/>');
    }

    if (pNaive.length > 1) {
      svg.push('<path d="' + buildPolylinePath(pNaive) + '" fill="none" stroke="' + cCyan + '" stroke-width="1.35" stroke-dasharray="4 3"/>');
    }

    // X labels
    var xTicks = 5;
    for (var xk = 0; xk <= xTicks; xk++) {
      var xi = Math.min(data.n - 1, Math.round(((data.n - 1) * xk) / xTicks));
      var px = xAt(xi);
      var lbl = fmtShortIso(data.base[xi].iso || data.base[xi].ts);
      var anchor = xk === 0 ? 'start' : (xk === xTicks ? 'end' : 'middle');
      svg.push('<text x="' + px.toFixed(1) + '" y="' + (H - 5) + '" text-anchor="' + anchor + '" class="svg-axis-text">' + esc(lbl) + '</text>');
    }

    svg.push('<g class="crosshair-layer" id="dd-crosshair" style="display:none;">');
    svg.push('<line id="dd-xhair-line" x1="0" y1="' + padT + '" x2="0" y2="' + (padT + plotH) + '" stroke="' + cCross + '" stroke-width="1.2" stroke-dasharray="3 2"/>');
    svg.push('<circle id="dd-dot-net" r="3.6" fill="' + cRose + '"/>');
    svg.push('<circle id="dd-dot-naive" r="2.8" fill="' + cCyan + '"/>');
    svg.push('</g>');

    svg.push('<rect class="svg-hit-area" x="' + padL + '" y="' + padT + '" width="' + plotW + '" height="' + plotH + '" fill="transparent" style="cursor:crosshair;"/>');
    svg.push('</svg>');
    stage.innerHTML = svg.join('');

    stage._chartMeta = {
      padL: padL,
      plotW: plotW,
      n: data.n,
      xAt: xAt,
      yAt: yAt,
      data: data,
    };

    var hit = stage.querySelector('.svg-hit-area');
    if (hit) {
      hit.addEventListener('mousemove', function (ev) {
        handleStudioHover(ev, stage);
      });
      hit.addEventListener('mouseleave', clearStudioHover);
    }

    if (state.studioHoverIdx !== null) {
      applyStudioCrosshair(state.studioHoverIdx);
    }
  }

  function handleStudioHover(ev, stage) {
    var meta = stage._chartMeta;
    if (!meta) return;
    var rect = stage.getBoundingClientRect();
    var relX = ev.clientX - rect.left - meta.padL;
    var ratio = Math.max(0, Math.min(1, relX / Math.max(1, meta.plotW)));
    var idx = Math.round(ratio * (meta.n - 1));
    state.studioHoverIdx = idx;
    applyStudioCrosshair(idx);
  }

  function applyStudioCrosshair(idx) {
    var eqStage = $('chart-equity-stage');
    var ddStage = $('chart-dd-stage');
    var eqMeta = eqStage && eqStage._chartMeta;
    var ddMeta = ddStage && ddStage._chartMeta;

    if (eqMeta) {
      var eqGrp = $('equity-crosshair');
      var eqLine = $('eq-xhair-line');
      if (eqGrp && eqLine) {
        var x = eqMeta.xAt(idx).toFixed(1);
        eqGrp.style.display = 'inline';
        eqLine.setAttribute('x1', x);
        eqLine.setAttribute('x2', x);
        var setDot = function (id, arr) {
          var dot = $(id);
          if (!dot) return;
          if (arr && arr[idx]) {
            dot.setAttribute('cx', x);
            dot.setAttribute('cy', eqMeta.yAt(num(arr[idx].return_pct, 0)).toFixed(1));
            dot.style.display = 'inline';
          } else {
            dot.style.display = 'none';
          }
        };
        setDot('eq-dot-naive', eqMeta.data.naive);
        setDot('eq-dot-bf', eqMeta.data.bf);
        setDot('eq-dot-net', eqMeta.data.active);
        setDot('eq-dot-sol', eqMeta.data.sol);
      }
    }

    if (ddMeta) {
      var ddGrp = $('dd-crosshair');
      var ddLine = $('dd-xhair-line');
      if (ddGrp && ddLine) {
        var dx = ddMeta.xAt(idx).toFixed(1);
        ddGrp.style.display = 'inline';
        ddLine.setAttribute('x1', dx);
        ddLine.setAttribute('x2', dx);
        var dNet = $('dd-dot-net');
        var dNaive = $('dd-dot-naive');
        if (dNet && ddMeta.data.active[idx]) {
          dNet.setAttribute('cx', dx);
          dNet.setAttribute('cy', ddMeta.yAt(num(ddMeta.data.active[idx].drawdown_pct, 0)).toFixed(1));
        }
        if (dNaive && ddMeta.data.naive[idx]) {
          dNaive.setAttribute('cx', dx);
          dNaive.setAttribute('cy', ddMeta.yAt(num(ddMeta.data.naive[idx].drawdown_pct, 0)).toFixed(1));
        }
      }
    }

    updateStudioHoverReadout(idx);
  }

  function clearStudioHover() {
    state.studioHoverIdx = null;
    var eqGrp = $('equity-crosshair');
    var ddGrp = $('dd-crosshair');
    if (eqGrp) eqGrp.style.display = 'none';
    if (ddGrp) ddGrp.style.display = 'none';
    updateStudioHoverReadout(null);
  }

  /* ------------------------------------------------------------------------
     VIEW 2: DEAD-POOL GRAVEYARD & COHORT EXPLORER
     ------------------------------------------------------------------------ */
  function getPoolStats(pool) {
    var st = pool.ohlcv_stats || {};
    var collapse = st.peak_to_trough_collapse_pct !== undefined
      ? num(st.peak_to_trough_collapse_pct, 0)
      : Math.abs(num(pool.peak_to_trough_collapse_pct !== undefined ? pool.peak_to_trough_collapse_pct : pool.max_drawdown_pct, 0));
    var peak = st.peak_price !== undefined ? num(st.peak_price, 0) : num(pool.peak_price, 0);
    var trough = st.min_price !== undefined ? num(st.min_price, 0) : num(pool.min_price, 0);
    var bars = pool.bar_count !== undefined ? num(pool.bar_count, 0) : num(st.bar_count, 0);
    return {
      collapsePct: collapse,
      peakPrice: peak,
      troughPrice: trough,
      barCount: bars,
    };
  }

  function getFilteredPools() {
    var pools = (state.cohort && state.cohort.pools) || [];
    var q = (state.cohortSearch || '').trim().toLowerCase();
    var strat = state.cohortStratum || 'ALL';

    return pools.filter(function (p) {
      if (strat !== 'ALL' && p.stratum !== strat) return false;
      if (!q) return true;
      var hay = [
        p.name,
        p.base_symbol,
        p.quote_symbol,
        p.dex_name,
        p.dex_id,
        p.pool_address,
        p.base_mint,
      ].join(' ').toLowerCase();
      return hay.indexOf(q) !== -1;
    });
  }

  function renderCohortTable() {
    var tbody = $('cohort-tbody');
    if (!tbody || !state.cohort) return;

    var allPools = state.cohort.pools || [];
    var filtered = getFilteredPools();
    var counts = state.cohort.stratum_counts || {};

    $('cohort-filter-count').textContent = filtered.length + ' / ' + allPools.length + ' pools';
    $('cohort-summary-line').textContent =
      num(counts.ACTIVE_SURVIVOR, 0) + ' Active Survivors · ' +
      num(counts.VOLATILE_LONG_TAIL, 0) + ' Volatile Long-Tail · ' +
      num(counts.DEAD_OR_COLLAPSED, 0) + ' Dead & Collapsed';

    if (!filtered.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="empty-cell">No Solana pools match the current search or stratum filter.</td></tr>';
      return;
    }

    var html = '';
    for (var i = 0; i < filtered.length; i++) {
      var p = filtered[i];
      var sm = stratumMeta(p.stratum);
      var st = getPoolStats(p);
      var selected = p.pool_address === state.selectedPoolAddress;
      var ddTone = st.collapsePct >= 65 ? 'tone-rose-text' : (st.collapsePct >= 30 ? 'tone-amber-text' : '');

      html +=
        '<tr class="is-clickable' + (selected ? ' is-selected' : '') + '" data-pool-address="' + esc(p.pool_address) + '">' +
          '<td>' +
            '<div class="pair-cell">' +
              '<span class="pair-main">' + esc(p.name || (p.base_symbol + ' / ' + p.quote_symbol)) + '</span>' +
              '<span class="pair-sub mono">' + esc(fmtShortAddr(p.pool_address)) + '</span>' +
            '</div>' +
          '</td>' +
          '<td>' + esc(p.dex_name || p.dex_id || '--') + '</td>' +
          '<td><span class="stratum-badge ' + sm.cls + '">' + esc(sm.short) + '</span></td>' +
          '<td class="num">' + esc(fmtUsd(p.reserve_usd)) + '</td>' +
          '<td class="num ' + ddTone + '">-' + esc(st.collapsePct.toFixed(1)) + '%</td>' +
          '<td class="num">' + esc(fmtUsd(p.volume_24h_usd)) + '</td>' +
          '<td class="num">' + esc(fmtInt(st.barCount)) + '</td>' +
          '<td class="act-col"><button type="button" class="row-action-btn" data-inspect-pool="' + esc(p.pool_address) + '">Inspect</button></td>' +
        '</tr>';
    }
    tbody.innerHTML = html;
  }

  async function loadPoolDetail(poolAddress) {
    if (!poolAddress) return;
    state.selectedPoolAddress = poolAddress;
    renderCohortTable();

    var seq = ++state.poolSeq;
    var qs = new URLSearchParams({
      strategy: state.params.strategy,
      order_size_usd: String(state.params.order_size_usd),
      slippage_model: state.params.slippage_model,
      priority_fee_tier: state.params.priority_fee_tier,
    }).toString();

    try {
      var detail = await apiJson('/api/pool/' + encodeURIComponent(poolAddress) + '?' + qs);
      if (seq !== state.poolSeq) return;
      state.poolDetail = detail;
      renderPoolInspector();
    } catch (err) {
      if (seq !== state.poolSeq) return;
      showToast('Failed to load pool autopsy: ' + err.message, 'error');
    }
  }

  function venueLpFeeForDex(dexId) {
    var norm = String(dexId || '').toLowerCase();
    if (norm.indexOf('pumpswap') !== -1 || norm.indexOf('pump-fun-amm') !== -1 || norm.indexOf('pump.fun-amm') !== -1) return 25;
    if (norm.indexOf('pump') !== -1) return 100;
    if (norm.indexOf('raydium') !== -1) return 25;
    if (norm.indexOf('orca') !== -1) return 30;
    if (norm.indexOf('meteora') !== -1) return 30;
    return 30;
  }

  function renderPoolInspector() {
    var detail = state.poolDetail;
    if (!detail || !detail.pool) return;
    var p = detail.pool;
    var ohlcv = detail.ohlcv || [];
    var sm = stratumMeta(p.stratum);
    var st = getPoolStats(p);

    // Derive exact peak/trough from OHLCV if missing in summary
    var peak = st.peakPrice;
    var trough = st.troughPrice;
    var collapse = st.collapsePct;
    if (ohlcv.length) {
      var runPeak = 0;
      var calcPeak = 0;
      var calcMin = Infinity;
      var calcDd = 0;
      for (var i = 0; i < ohlcv.length; i++) {
        var hi = Math.max(num(ohlcv[i].high), num(ohlcv[i].close));
        var lo = Math.min(num(ohlcv[i].low, num(ohlcv[i].close)), num(ohlcv[i].close));
        if (hi > calcPeak) calcPeak = hi;
        if (lo > 0 && lo < calcMin) calcMin = lo;
        if (hi > runPeak) runPeak = hi;
        if (runPeak > 0 && lo > 0) {
          var c = (1 - lo / runPeak) * 100;
          if (c > calcDd) calcDd = c;
        }
      }
      if (!peak) peak = calcPeak;
      if (!trough && Number.isFinite(calcMin)) trough = calcMin;
      if (!collapse) collapse = calcDd;
    }

    $('insp-pair-name').textContent = p.name || (p.base_symbol + ' / ' + p.quote_symbol);
    var badge = $('insp-stratum-badge');
    badge.className = 'stratum-badge ' + sm.cls;
    badge.textContent = sm.label;

    $('insp-dex-name').textContent = p.dex_name || p.dex_id || '--';
    $('insp-pool-short').textContent = fmtShortAddr(p.pool_address);
    var copyBtn = $('insp-copy-pool');
    copyBtn.setAttribute('data-copy-value', p.pool_address || '');
    copyBtn.classList.remove('is-copied');
    $('insp-copy-tag').textContent = 'COPY';

    $('insp-peak').textContent = fmtPrice(peak);
    $('insp-trough').textContent = fmtPrice(trough);
    $('insp-collapse').textContent = '-' + collapse.toFixed(1) + '%';
    $('insp-reserve').textContent = fmtUsd(p.reserve_usd);

    var onChain = p.on_chain_account || p.on_chain_verification || p.on_chain || {};
    var exists = onChain.on_chain_exists !== undefined ? onChain.on_chain_exists : p.on_chain_exists;
    var verifiedSlot = num(onChain.verified_at_slot, 0);
    var onChainEl = $('insp-onchain');
    if (exists === true) {
      onChainEl.textContent = verifiedSlot > 0 ? 'VERIFIED @ #' + fmtInt(verifiedSlot) : 'VERIFIED ON-CHAIN';
      onChainEl.className = 'metric-val mono tone-emerald-text';
    } else if (exists === false) {
      onChainEl.textContent = verifiedSlot > 0 ? 'MISSING @ #' + fmtInt(verifiedSlot) : 'CLOSED / MISSING';
      onChainEl.className = 'metric-val mono tone-rose-text';
    } else {
      onChainEl.textContent = p.reserve_usd < 5000 ? 'DRAINED (<$5K)' : 'MAINNET ACTIVE';
      onChainEl.className = 'metric-val mono ' + (p.reserve_usd < 5000 ? 'tone-rose-text' : 'tone-cyan-text');
    }

    $('insp-lpfee').textContent = venueLpFeeForDex(p.dex_id) + ' bps / leg';

    if (ohlcv.length) {
      var tfTag = p.ohlcv_timeframe ? ' (' + p.ohlcv_timeframe + ')' : '';
      $('insp-chart-range').textContent =
        ohlcv.length + ' bars' + tfTag + ' · ' + fmtShortIso(ohlcv[0].ts) + ' -> ' + fmtShortIso(ohlcv[ohlcv.length - 1].ts);
    } else {
      $('insp-chart-range').textContent = '0 bars';
    }

    // Per-pool backtest trades
    var trades = detail.sample_trades || [];
    $('insp-trades-meta').textContent =
      strategyShortName(state.params.strategy) + ' @ ' + fmtTicket(state.params.order_size_usd) + ' · ' + trades.length + ' trades';

    var tBody = $('insp-trades-tbody');
    if (!trades.length) {
      tBody.innerHTML = '<tr><td colspan="5" class="empty-cell">No entries triggered on this pool under ' + esc(strategyShortName(state.params.strategy)) + '.</td></tr>';
    } else {
      var rowsHtml = '';
      for (var j = 0; j < trades.length; j++) {
        var tr = trades[j];
        var pnlCls = num(tr.net_pnl_usd) >= 0 ? 'tone-emerald-text' : 'tone-rose-text';
        var reasonLabel = humanExitReason(tr.exit_reason) + (tr.dead_pool_exit_trapped ? ' · HAIRCUT' : '');
        rowsHtml +=
          '<tr>' +
            '<td class="mono">' + esc(fmtShortIso(tr.entry_iso || tr.entry_ts)) + '</td>' +
            '<td class="mono">' + esc(fmtShortIso(tr.exit_iso || tr.exit_ts)) + '</td>' +
            '<td class="num tone-amber-text">' + esc(fmtRatio(tr.avg_slippage_bps, 0)) + '</td>' +
            '<td class="num ' + pnlCls + '">' + esc(fmtPct(tr.net_return_pct, true, 1)) + '</td>' +
            '<td class="' + (tr.dead_pool_exit_trapped ? 'tone-rose-text' : '') + '">' + esc(reasonLabel) + '</td>' +
          '</tr>';
      }
      tBody.innerHTML = rowsHtml;
    }

    window.requestAnimationFrame(renderPoolAutopsyChart);
  }

  /* ------------------------------------------------------------------------
     SVG CHART 3: POOL OHLCV CLOSE & COLLAPSE DRAWDOWN INSPECTOR
     ------------------------------------------------------------------------ */
  function renderPoolAutopsyChart() {
    var stage = $('chart-pool-stage');
    if (!stage) return;
    var detail = state.poolDetail;
    var dims = getStageDims(stage, 620, 190);
    var W = dims.w;
    var H = dims.h;

    var ohlcv = (detail && detail.ohlcv) || [];
    var ddSeries = (detail && detail.drawdown_series) || [];
    if (ohlcv.length < 2) {
      stage.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '"><text x="' + (W / 2) + '" y="' + (H / 2) + '" text-anchor="middle" class="svg-empty-text">Select a Solana pool to inspect OHLCV collapse curve</text></svg>';
      return;
    }

    var padL = 78;
    var padR = 16;
    var padT = 12;
    var padB = 20;
    var gap = 10;
    var usableH = Math.max(60, H - padT - padB - gap);
    var priceH = Math.floor(usableH * 0.68);
    var ddTop = padT + priceH + gap;
    var ddH = Math.max(24, usableH - priceH);
    var plotW = Math.max(40, W - padL - padR);

    var closes = ohlcv.map(function (b) { return num(b.close, 0); });
    var minP = Infinity;
    var maxP = -Infinity;
    var peakIdx = 0;
    var troughIdx = 0;
    for (var i = 0; i < closes.length; i++) {
      if (closes[i] > maxP) {
        maxP = closes[i];
        peakIdx = i;
      }
      if (closes[i] < minP) {
        minP = closes[i];
        troughIdx = i;
      }
    }
    var pSpan = Math.max(maxP * 0.02, maxP - minP);
    var yMinP = Math.max(0, minP - pSpan * 0.08);
    var yMaxP = maxP + pSpan * 0.10;

    function xAt(idx) {
      return padL + (idx / Math.max(1, closes.length - 1)) * plotW;
    }
    function yPrice(v) {
      return padT + ((yMaxP - v) / Math.max(1e-12, yMaxP - yMinP)) * priceH;
    }
    function yDd(ddVal) {
      var clamped = Math.max(-100, Math.min(0, ddVal));
      return ddTop + ((0 - clamped) / 100) * ddH;
    }

    var stratum = detail.pool && detail.pool.stratum;
    var strokeCol = stratum === 'DEAD_OR_COLLAPSED'
      ? cssColor('--accent-rose')
      : (stratum === 'ACTIVE_SURVIVOR' ? cssColor('--accent-emerald') : cssColor('--accent-amber'));
    var cGrid = cssColor('--chart-grid');
    var cRose = cssColor('--accent-rose');
    var cDdFill = cssColor('--chart-dd-fill');

    var svg = [];
    svg.push('<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Pool Historical Close and Drawdown">');

    // Price gridlines (3)
    var pTicks = [yMaxP, (yMaxP + yMinP) / 2, yMinP];
    for (var pt = 0; pt < pTicks.length; pt++) {
      var py = yPrice(pTicks[pt]);
      svg.push('<line x1="' + padL + '" y1="' + py.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + py.toFixed(1) + '" stroke="' + cGrid + '" stroke-width="1"/>');
      svg.push('<text x="' + (padL - 6) + '" y="' + (py + 3.5).toFixed(1) + '" text-anchor="end" class="svg-axis-text">' + esc(fmtPrice(pTicks[pt])) + '</text>');
    }

    // Price polyline
    var pts = [];
    for (var k = 0; k < closes.length; k++) {
      pts.push([xAt(k), yPrice(closes[k])]);
    }
    svg.push('<path d="' + buildPolylinePath(pts) + '" fill="none" stroke="' + strokeCol + '" stroke-width="2" stroke-linejoin="round"/>');

    // Peak and Trough markers
    var pkX = xAt(peakIdx);
    var pkY = yPrice(closes[peakIdx]);
    var trX = xAt(troughIdx);
    var trY = yPrice(closes[troughIdx]);
    svg.push('<circle cx="' + pkX.toFixed(1) + '" cy="' + pkY.toFixed(1) + '" r="3.4" fill="' + cssColor('--accent-cyan') + '"/>');
    svg.push('<circle cx="' + trX.toFixed(1) + '" cy="' + trY.toFixed(1) + '" r="3.4" fill="' + cRose + '"/>');

    // Bottom mini drawdown band
    svg.push('<line x1="' + padL + '" y1="' + ddTop.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + ddTop.toFixed(1) + '" stroke="' + cGrid + '" stroke-width="1"/>');
    svg.push('<text x="' + (padL - 6) + '" y="' + (ddTop + 4).toFixed(1) + '" text-anchor="end" class="svg-axis-text">0%</text>');
    svg.push('<text x="' + (padL - 6) + '" y="' + (ddTop + ddH + 2).toFixed(1) + '" text-anchor="end" class="svg-axis-text">-100%</text>');

    if (ddSeries.length > 1) {
      var ddPts = [];
      for (var d = 0; d < ddSeries.length; d++) {
        ddPts.push([xAt(d), yDd(num(ddSeries[d].drawdown_pct, 0))]);
      }
      var ddArea = buildPolylinePath(ddPts) +
        ' L' + ddPts[ddPts.length - 1][0].toFixed(1) + ',' + ddTop.toFixed(1) +
        ' L' + ddPts[0][0].toFixed(1) + ',' + ddTop.toFixed(1) + ' Z';
      svg.push('<path d="' + ddArea + '" fill="' + cDdFill + '"/>');
      svg.push('<path d="' + buildPolylinePath(ddPts) + '" fill="none" stroke="' + cRose + '" stroke-width="1.4"/>');
    }

    // X labels (start, mid, end)
    var idxs = [0, Math.floor((ohlcv.length - 1) / 2), ohlcv.length - 1];
    for (var xi = 0; xi < idxs.length; xi++) {
      var barIdx = idxs[xi];
      var anc = xi === 0 ? 'start' : (xi === idxs.length - 1 ? 'end' : 'middle');
      svg.push('<text x="' + xAt(barIdx).toFixed(1) + '" y="' + (H - 4) + '" text-anchor="' + anc + '" class="svg-axis-text">' + esc(fmtShortIso(ohlcv[barIdx].ts)) + '</text>');
    }

    svg.push('</svg>');
    stage.innerHTML = svg.join('');
  }

  /* ------------------------------------------------------------------------
     VIEW 3: JUPITER SLIPPAGE & SOLANA FEE LAB
     ------------------------------------------------------------------------ */
  function poolProbeMint(pool) {
    if (!pool) return '';
    return (pool.jupiter_slippage && pool.jupiter_slippage.mint) || pool.base_mint || pool.pool_address || '';
  }

  function pickRepresentativeSlippagePools() {
    var pools = (state.cohort && state.cohort.pools) || [];
    if (!pools.length) return [];

    // Prioritize pools that have live Jupiter slippage quotes across all 3 strata
    var withJup = pools.filter(function (p) {
      return p.jupiter_slippage && p.jupiter_slippage.points && p.jupiter_slippage.points.length > 0;
    });
    var source = withJup.length >= 4 ? withJup : pools;

    var chosen = [];
    var seenMints = {};
    var addGroup = function (stratum, limit) {
      var added = 0;
      for (var i = 0; i < source.length && added < limit; i++) {
        var p = source[i];
        var key = poolProbeMint(p);
        if (p.stratum === stratum && key && !seenMints[key]) {
          seenMints[key] = true;
          chosen.push(p);
          added++;
        }
      }
    };

    // Put volatile long-tail first (most dramatic Jupiter empirical curve!), then dead, then survivors
    addGroup('VOLATILE_LONG_TAIL', 4);
    addGroup('DEAD_OR_COLLAPSED', 4);
    addGroup('ACTIVE_SURVIVOR', 4);

    // Fill up to 10 if any stratum had fewer
    for (var k = 0; k < pools.length && chosen.length < 10; k++) {
      var key2 = poolProbeMint(pools[k]);
      if (key2 && !seenMints[key2]) {
        seenMints[key2] = true;
        chosen.push(pools[k]);
      }
    }
    return chosen;
  }

  function renderSlippageChips() {
    var strip = $('slippage-token-chips');
    if (!strip || !state.cohort) return;
    var chips = pickRepresentativeSlippagePools();
    if (!chips.length) {
      strip.innerHTML = '<span class="panel-subtitle">No Solana pools loaded</span>';
      return;
    }

    // Ensure currently selected mint is included even if navigated from View 2
    if (state.selectedSlippageMint) {
      var exists = chips.some(function (p) {
        return poolProbeMint(p) === state.selectedSlippageMint || p.pool_address === state.selectedSlippageMint;
      });
      if (!exists) {
        var found = (state.cohort.pools || []).find(function (p) {
          return poolProbeMint(p) === state.selectedSlippageMint || p.pool_address === state.selectedSlippageMint;
        });
        if (found) chips.unshift(found);
      }
    } else {
      state.selectedSlippageMint = poolProbeMint(chips[0]);
    }

    var html = '';
    for (var i = 0; i < chips.length; i++) {
      var p = chips[i];
      var mint = poolProbeMint(p);
      var sm = stratumMeta(p.stratum);
      var active = mint === state.selectedSlippageMint;
      html +=
        '<button type="button" class="token-chip' + (active ? ' is-active' : '') + '" data-slip-mint="' + esc(mint) + '" aria-pressed="' + (active ? 'true' : 'false') + '">' +
          '<span class="chip-dot ' + sm.cls + '" aria-hidden="true"></span>' +
          '<span>' + esc(p.base_symbol || p.name) + '</span>' +
          '<span class="chip-liq mono">' + esc(fmtUsd(p.reserve_usd)) + '</span>' +
        '</button>';
    }
    strip.innerHTML = html;
  }

  async function loadSlippageCurve(mint, liveProbe) {
    if (!mint) return;
    state.selectedSlippageMint = mint;
    renderSlippageChips();

    var seq = ++state.slippageSeq;
    var btn = $('btn-live-reprobe');
    var btnTxt = $('btn-live-reprobe-text');
    if (liveProbe && btn && btnTxt) {
      btn.disabled = true;
      btnTxt.textContent = 'Probing Jupiter v1...';
    }

    try {
      var data = await apiJson('/api/slippage/' + encodeURIComponent(mint) + '?live=' + (liveProbe ? 'true' : 'false'));
      if (seq !== state.slippageSeq) return;
      state.slippageData = data;
      renderSlippageDetail();
      if (liveProbe) {
        if (data.live) {
          showToast('Live Jupiter Lite v1 quotes refreshed for ' + (data.symbol || fmtShortAddr(mint)), 'success');
        } else if (data.live_fallback_reason) {
          showToast('Live probe fell back to calibrated curve: ' + data.live_fallback_reason, 'error');
        }
      }
    } catch (err) {
      if (seq !== state.slippageSeq) return;
      showToast('Jupiter slippage lookup failed: ' + err.message, 'error');
    } finally {
      if (btn && btnTxt) {
        btn.disabled = false;
        btnTxt.textContent = 'Live Re-Probe Jupiter';
      }
    }
  }

  function renderSlippageDetail() {
    var data = state.slippageData;
    if (!data) return;
    var curve = data.curve || {};
    var points = curve.points || [];

    var srcTag = $('slippage-source-tag');
    if (srcTag) {
      var isLive = Boolean(data.live) || curve.source === 'jupiter_lite_v1_live';
      srcTag.classList.toggle('is-live', isLive);
      srcTag.textContent = data.live
        ? 'LIVE JUPITER V1'
        : (curve.source === 'jupiter_lite_v1_live' ? 'RECORDED JUPITER V1' : 'AMM FALLBACK');
    }

    $('slip-chart-title').textContent =
      (data.symbol || 'Token') + ' · Empirical Jupiter v1 vs Constant-Product AMM (x*y=k)';
    var ratioTxt = curve.avg_jup_vs_amm_ratio !== null && curve.avg_jup_vs_amm_ratio !== undefined
      ? ' · Avg Jupiter/AMM Ratio: ' + fmtRatio(curve.avg_jup_vs_amm_ratio, 2) + 'x'
      : '';
    $('slip-chart-subtitle').textContent =
      (data.pool_name || data.symbol || '--') + ' · Reserve ' + fmtUsd(data.reserve_usd) + ratioTxt;
    $('slip-mint-label').textContent = 'Mint ' + fmtShortAddr(data.mint) + ' · ' + num(curve.quoted_count, 0) + '/' + points.length + ' quoted';

    var tbody = $('slippage-hops-tbody');
    if (!points.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="empty-cell">No multi-size quote points available.</td></tr>';
    } else {
      var html = '';
      for (var i = 0; i < points.length; i++) {
        var pt = points[i];
        var quoted = pt.status === 'quoted' && pt.price_impact_pct !== null && pt.price_impact_pct !== undefined;
        var jupTxt = quoted ? fmtPct(pt.price_impact_pct, false, 2) : 'NO ROUTE';
        var ammTxt = fmtPct(pt.amm_model_impact_pct, false, 2);
        var gapBps = quoted ? ((num(pt.price_impact_pct) - num(pt.amm_model_impact_pct)) * 100) : null;
        var gapTxt = gapBps !== null ? (gapBps >= 0 ? '+' : '') + gapBps.toFixed(0) + ' bps' : 'ILLIQUID';
        var gapCls = gapBps === null ? 'tone-rose-text' : (gapBps > 50 ? 'tone-amber-text' : 'tone-cyan-text');

        var hopsHtml = '';
        var hops = pt.route_labels || [];
        if (hops.length) {
          hopsHtml = '<div class="route-hop-list">';
          for (var h = 0; h < hops.length; h++) {
            if (h > 0) hopsHtml += '<span class="hop-arrow">-&gt;</span>';
            hopsHtml += '<span class="hop-pill">' + esc(hops[h]) + '</span>';
          }
          hopsHtml += '</div>';
        } else {
          hopsHtml = '<span class="tone-rose-text mono">' + esc(pt.error_code || pt.status || 'No Route') + '</span>';
        }

        html +=
          '<tr>' +
            '<td class="mono">' + esc(fmtTicket(pt.order_usd)) + '</td>' +
            '<td class="num ' + (quoted ? 'tone-amber-text' : 'tone-rose-text') + '">' + esc(jupTxt) + '</td>' +
            '<td class="num tone-cyan-text">' + esc(ammTxt) + '</td>' +
            '<td class="num ' + gapCls + '">' + esc(gapTxt) + '</td>' +
            '<td>' + hopsHtml + '</td>' +
            '<td class="mono">' + esc(pt.status === 'quoted' ? 'Jupiter v1' : (pt.status === 'amm_only' ? 'AMM x*y=k' : 'No Route')) + '</td>' +
          '</tr>';
      }
      tbody.innerHTML = html;
    }

    window.requestAnimationFrame(renderSlippageCurveChart);
  }

  /* ------------------------------------------------------------------------
     SVG CHART 4: JUPITER EMPIRICAL VS AMM x*y=k MULTI-SIZE SLIPPAGE CURVE
     ------------------------------------------------------------------------ */
  function renderSlippageCurveChart() {
    var stage = $('chart-slippage-stage');
    if (!stage) return;
    var dims = getStageDims(stage, 720, 260);
    var W = dims.w;
    var H = dims.h;

    var points = (state.slippageData && state.slippageData.curve && state.slippageData.curve.points) || [];
    if (!points.length) {
      stage.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '"><text x="' + (W / 2) + '" y="' + (H / 2) + '" text-anchor="middle" class="svg-empty-text">Select a Solana pool chip to view slippage curve</text></svg>';
      return;
    }

    var padL = 54;
    var padR = 26;
    var padT = 22;
    var padB = 30;
    var plotW = Math.max(40, W - padL - padR);
    var plotH = Math.max(40, H - padT - padB);

    var maxY = 1.0;
    for (var i = 0; i < points.length; i++) {
      var a = num(points[i].amm_model_impact_pct, 0);
      var j = points[i].price_impact_pct !== null && points[i].price_impact_pct !== undefined
        ? num(points[i].price_impact_pct, 0) : 0;
      if (a > maxY) maxY = a;
      if (j > maxY) maxY = j;
    }
    maxY = Math.min(100, maxY * 1.18);

    function xAt(idx) {
      if (points.length === 1) return padL + plotW / 2;
      return padL + (idx / (points.length - 1)) * plotW;
    }
    function yAt(val) {
      return padT + ((maxY - Math.min(maxY, Math.max(0, val))) / Math.max(1e-6, maxY)) * plotH;
    }

    var cGrid = cssColor('--chart-grid');
    var cAmber = cssColor('--accent-amber');
    var cCyan = cssColor('--accent-cyan');
    var cRose = cssColor('--accent-rose');
    var cSurface = cssColor('--bg-surface');

    var svg = [];
    svg.push('<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Jupiter vs AMM Multi-Size Slippage Curve">');

    // Horizontal Y grid (5 ticks)
    for (var t = 0; t <= 4; t++) {
      var yVal = (maxY * t) / 4;
      var py = yAt(yVal);
      svg.push('<line x1="' + padL + '" y1="' + py.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + py.toFixed(1) + '" stroke="' + cGrid + '" stroke-width="1"/>');
      svg.push('<text x="' + (padL - 8) + '" y="' + (py + 3.5).toFixed(1) + '" text-anchor="end" class="svg-axis-text">' + esc(yVal.toFixed(maxY >= 10 ? 0 : 1)) + '%</text>');
    }

    var ammPts = [];
    var jupPts = [];
    for (var k = 0; k < points.length; k++) {
      var px = xAt(k);
      svg.push('<line x1="' + px.toFixed(1) + '" y1="' + padT + '" x2="' + px.toFixed(1) + '" y2="' + (padT + plotH) + '" stroke="' + cGrid + '" stroke-width="0.8"/>');
      svg.push('<text x="' + px.toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" class="svg-axis-text">' + esc(fmtTicket(points[k].order_usd)) + '</text>');

      ammPts.push([px, yAt(num(points[k].amm_model_impact_pct, 0)), num(points[k].amm_model_impact_pct, 0)]);
      if (points[k].status === 'quoted' && points[k].price_impact_pct !== null && points[k].price_impact_pct !== undefined) {
        jupPts.push([px, yAt(num(points[k].price_impact_pct, 0)), num(points[k].price_impact_pct, 0)]);
      }
    }

    // AMM dashed cyan curve
    if (ammPts.length > 1) {
      svg.push('<path d="' + buildPolylinePath(ammPts) + '" fill="none" stroke="' + cCyan + '" stroke-width="2" stroke-dasharray="5 4"/>');
    }

    // Jupiter solid amber curve
    if (jupPts.length > 1) {
      svg.push('<path d="' + buildPolylinePath(jupPts) + '" fill="none" stroke="' + cAmber + '" stroke-width="2.6" stroke-linejoin="round"/>');
    }

    // Smart collision-free point dots & labels at each order size
    for (var idx = 0; idx < points.length; idx++) {
      var pxPt = xAt(idx);
      var ammVal = num(points[idx].amm_model_impact_pct, 0);
      var ammY = yAt(ammVal);
      var hasJup = points[idx].status === 'quoted' && points[idx].price_impact_pct !== null && points[idx].price_impact_pct !== undefined;
      var jupVal = hasJup ? num(points[idx].price_impact_pct, 0) : null;
      var jupY = hasJup ? yAt(jupVal) : null;

      svg.push('<circle cx="' + pxPt.toFixed(1) + '" cy="' + ammY.toFixed(1) + '" r="4" fill="' + cSurface + '" stroke="' + cCyan + '" stroke-width="2"/>');
      if (hasJup) {
        svg.push('<circle cx="' + pxPt.toFixed(1) + '" cy="' + jupY.toFixed(1) + '" r="4.8" fill="' + cAmber + '" stroke="' + cSurface + '" stroke-width="1.5"/>');
        var jupHigher = jupY <= ammY;
        var jupLblY = jupHigher ? Math.max(12, jupY - 10) : Math.min(padT + plotH - 4, jupY + 15);
        var ammLblY = jupHigher ? Math.min(padT + plotH - 4, ammY + 15) : Math.max(12, ammY - 10);
        if (Math.abs(jupLblY - ammLblY) < 15) {
          var topY = Math.min(jupY, ammY);
          if (topY > padT + plotH - 22) {
            jupLblY = Math.max(12, topY - 24);
            ammLblY = Math.max(25, topY - 10);
          } else {
            jupLblY = Math.max(12, topY - 11);
            ammLblY = Math.min(padT + plotH - 4, Math.max(jupY, ammY) + 15);
          }
        }
        svg.push('<text x="' + pxPt.toFixed(1) + '" y="' + jupLblY.toFixed(1) + '" text-anchor="middle" class="svg-label-text" style="fill:' + cAmber + ';">' + esc(jupVal.toFixed(2)) + '%</text>');
        svg.push('<text x="' + pxPt.toFixed(1) + '" y="' + ammLblY.toFixed(1) + '" text-anchor="middle" class="svg-axis-text" style="fill:' + cCyan + ';">' + esc(ammVal.toFixed(2)) + '%</text>');
      } else {
        svg.push('<text x="' + pxPt.toFixed(1) + '" y="' + Math.max(12, ammY - 8).toFixed(1) + '" text-anchor="middle" class="svg-axis-text" style="fill:' + cCyan + ';">' + esc(ammVal.toFixed(2)) + '%</text>');
      }
    }

    // Mark illiquid no-route points clearly in rose
    for (var nr = 0; nr < points.length; nr++) {
      if (points[nr].status === 'illiquid_no_route') {
        var nx = xAt(nr);
        var ny = padT + 14;
        svg.push('<rect x="' + (nx - 32).toFixed(1) + '" y="' + (ny - 10).toFixed(1) + '" width="64" height="16" rx="3" fill="' + cssColor('--accent-rose-soft') + '" stroke="' + cRose + '" stroke-width="1"/>');
        svg.push('<text x="' + nx.toFixed(1) + '" y="' + (ny + 1.5).toFixed(1) + '" text-anchor="middle" class="svg-axis-text" style="fill:' + cRose + ';font-weight:700;">NO ROUTE</text>');
      }
    }

    svg.push('</svg>');
    stage.innerHTML = svg.join('');
  }

  /* ------------------------------------------------------------------------
     VIEW 3 RIGHT: SOLANA MAINNET PRIORITY FEES & VENUE LP SCHEDULE
     ------------------------------------------------------------------------ */
  function renderSolanaPriorityFees() {
    var cohort = state.cohort;
    if (!cohort) return;
    var pf = cohort.priority_fees || {};
    var solUsd = num(cohort.sol_market && cohort.sol_market.sol_usd, 0);
    var cu = num(pf.compute_units_per_swap, 250000);
    var baseLamports = num(pf.base_fee_lamports, 5000);
    var slot = pf.current_slot || cohort.solana_slot || 0;

    $('solfee-slot-badge').textContent = 'SLOT ' + (slot ? fmtInt(slot) : '--');
    $('solfee-rpc-meta').textContent =
      'getRecentPrioritizationFees · ' + fmtInt(pf.sample_count || 150) +
      ' slots · ' + fmtInt(cu) + ' CU · SOL ' + fmtUsd(solUsd, false);

    var perSwap = pf.per_swap_fee_usd_by_tier || {};
    var rows = [
      { label: 'Median (p50)', key: 'p50', ul: num(pf.p50_microlamports_cu, 0), usd: perSwap.p50 },
      { label: 'Active (p75)', key: 'p75', ul: num(pf.p75_microlamports_cu, 0), usd: perSwap.p75 },
      { label: 'Congested (p95)', key: 'p95', ul: num(pf.p95_microlamports_cu, 0), usd: perSwap.p95 },
      { label: 'Peak Spike (Max)', key: 'max', ul: num(pf.max_microlamports_cu, 0), usd: perSwap.max },
    ];

    var tbody = $('solfee-tiers-tbody');
    var html = '';
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var totalLamports = baseLamports + (cu * r.ul) / 1e6;
      var totalSol = totalLamports / 1e9;
      var legUsd = r.usd !== undefined ? num(r.usd, 0) : totalSol * solUsd;
      var rtUsd = legUsd * 2;
      var isSel = (state.params.priority_fee_tier === r.key) ||
        (state.params.priority_fee_tier === 'peak' && r.key === 'max');
      html +=
        '<tr class="' + (isSel ? 'is-selected' : '') + '">' +
          '<td>' + esc(r.label) + '</td>' +
          '<td class="num tone-amber-text">' + esc(fmtInt(r.ul)) + '</td>' +
          '<td class="num">' + esc(totalSol.toFixed(6)) + ' SOL</td>' +
          '<td class="num tone-cyan-text">' + esc(fmtUsd(rtUsd, false)) + '</td>' +
        '</tr>';
    }
    tbody.innerHTML = html;

    window.requestAnimationFrame(renderPriorityFeeChart);
  }

  function renderPriorityFeeChart() {
    var stage = $('chart-solfee-stage');
    if (!stage) return;
    var dims = getStageDims(stage, 540, 130);
    var W = dims.w;
    var H = dims.h;

    var pf = (state.cohort && state.cohort.priority_fees) || {};
    var samples = pf.slot_samples || [];
    var padL = 56;
    var padR = 14;
    var padT = 14;
    var padB = 20;
    var plotW = Math.max(40, W - padL - padR);
    var plotH = Math.max(30, H - padT - padB);

    var cGrid = cssColor('--chart-grid');
    var cAmber = cssColor('--accent-amber');
    var cCyan = cssColor('--accent-cyan');
    var cRose = cssColor('--accent-rose');

    if (!samples.length) {
      stage.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '"><text x="' + (W / 2) + '" y="' + (H / 2) + '" text-anchor="middle" class="svg-empty-text">No slot priority fee samples available</text></svg>';
      return;
    }

    var maxFee = Math.max(1000, num(pf.max_microlamports_cu, 1000));
    for (var s = 0; s < samples.length; s++) {
      var fv = num(samples[s].prioritization_fee, 0);
      if (fv > maxFee) maxFee = fv;
    }

    function yAt(v) {
      return padT + ((maxFee - Math.max(0, v)) / Math.max(1, maxFee)) * plotH;
    }

    var svg = [];
    svg.push('<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Solana 150-Slot Priority Fee Histogram">');

    var ticks = [maxFee, maxFee * 0.5, 0];
    for (var t = 0; t < ticks.length; t++) {
      var py = yAt(ticks[t]);
      svg.push('<line x1="' + padL + '" y1="' + py.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + py.toFixed(1) + '" stroke="' + cGrid + '" stroke-width="1"/>');
      var tLbl = ticks[t] >= 1000 ? (ticks[t] / 1000).toFixed(0) + 'K' : ticks[t].toFixed(0);
      svg.push('<text x="' + (padL - 7) + '" y="' + (py + 3.5).toFixed(1) + '" text-anchor="end" class="svg-axis-text">' + esc(tLbl) + '</text>');
    }

    var p95 = num(pf.p95_microlamports_cu, 0);
    var barW = Math.max(1.5, plotW / samples.length - 0.6);
    for (var i = 0; i < samples.length; i++) {
      var val = num(samples[i].prioritization_fee, 0);
      var bx = padL + (i / samples.length) * plotW;
      var by = yAt(val);
      var bh = Math.max(1, padT + plotH - by);
      var fill = val >= p95 && p95 > 0 ? cRose : (val > 0 ? cAmber : cCyan);
      svg.push('<rect x="' + bx.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + bh.toFixed(1) + '" fill="' + fill + '" fill-opacity="0.82"/>');
    }

    // p95 dashed line
    if (p95 > 0) {
      var y95 = yAt(p95);
      svg.push('<line x1="' + padL + '" y1="' + y95.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + y95.toFixed(1) + '" stroke="' + cCyan + '" stroke-width="1.2" stroke-dasharray="4 3"/>');
      svg.push('<text x="' + (W - padR - 2) + '" y="' + Math.max(11, y95 - 4).toFixed(1) + '" text-anchor="end" class="svg-axis-text" style="fill:' + cCyan + ';">p95: ' + esc(fmtInt(p95)) + ' uL/CU</text>');
    }

    svg.push('<text x="' + padL + '" y="' + (H - 4) + '" text-anchor="start" class="svg-axis-text">Slot ' + esc(fmtInt(pf.slot_min || samples[0].slot)) + '</text>');
    svg.push('<text x="' + (W - padR) + '" y="' + (H - 4) + '" text-anchor="end" class="svg-axis-text">Slot ' + esc(fmtInt(pf.slot_max || samples[samples.length - 1].slot)) + '</text>');
    svg.push('</svg>');
    stage.innerHTML = svg.join('');
  }

  function renderVenueSchedule() {
    var tbody = $('venue-schedule-tbody');
    if (!tbody) return;
    var lp = (state.backtest && state.backtest.assumptions_ledger && state.backtest.assumptions_ledger.venue_lp_fee_schedule_bps) || {
      raydium: 25,
      pumpswap: 25,
      orca: 30,
      meteora: 30,
      pump_fun: 100,
    };

    var rows = [
      ['Raydium AMM / CLMM', num(lp.raydium, 25) + ' bps / leg', 'Per-swap LP fee charged on entry & exit'],
      ['PumpSwap (Pump.fun AMM)', num(lp.pumpswap, 25) + ' bps / leg', 'Graduated Solana meme AMM liquidity tier'],
      ['Orca Whirlpools', num(lp.orca, 30) + ' bps / leg', 'Concentrated liquidity standard tier'],
      ['Meteora DLMM', num(lp.meteora, 30) + ' bps / leg', 'Dynamic liquidity market maker base tier'],
      ['Pump.fun Bonding Curve', num(lp.pump_fun, 100) + ' bps / leg', 'Pre-graduation bonding curve protocol fee'],
      ['Dead-Pool Exit Haircut', 'Up to 85% exit cut', 'Triggered when reserve < max(2x ticket, $2.5K) or Jupiter No Route'],
    ];

    var html = '';
    for (var i = 0; i < rows.length; i++) {
      var isHaircut = i === rows.length - 1;
      html +=
        '<tr>' +
          '<td class="' + (isHaircut ? 'tone-rose-text' : '') + '">' + esc(rows[i][0]) + '</td>' +
          '<td class="num ' + (isHaircut ? 'tone-rose-text' : 'tone-amber-text') + '">' + esc(rows[i][1]) + '</td>' +
          '<td>' + esc(rows[i][2]) + '</td>' +
        '</tr>';
    }
    tbody.innerHTML = html;
  }

  /* ------------------------------------------------------------------------
     VIEW 4: STRATEGY MATRIX & ORDER-SIZE CAPACITY CLIFF
     ------------------------------------------------------------------------ */
  function currentMatrixKey() {
    return [
      state.params.order_size_usd,
      state.params.slippage_model,
      state.params.priority_fee_tier,
    ].join('|');
  }

  async function ensureMatrixLoaded() {
    var key = currentMatrixKey();
    if (state.matrix && state.matrixKey === key) {
      renderMatrixView();
      return;
    }

    var seq = ++state.matrixSeq;
    var qs = new URLSearchParams({
      order_size_usd: String(state.params.order_size_usd),
      slippage_model: state.params.slippage_model,
      priority_fee_tier: state.params.priority_fee_tier,
    }).toString();

    try {
      var res = await apiJson('/api/matrix?' + qs);
      if (seq !== state.matrixSeq) return;
      state.matrix = res;
      state.matrixKey = key;
      state.capacityHoverIdx = null;
      renderMatrixView();
    } catch (err) {
      if (seq !== state.matrixSeq) return;
      showToast('Failed to load strategy matrix: ' + err.message, 'error');
    }
  }

  function renderMatrixView() {
    var mat = state.matrix;
    if (!mat) return;

    $('matrix-benchmark-pill').textContent = 'SOL B&H ' + fmtPct(mat.sol_buy_hold_return_pct, true);
    $('matrix-context-line').textContent =
      'Ticket ' + fmtTicket(mat.order_size_usd) + ' · Slippage ' +
      (mat.slippage_model === 'amm_xyk' ? 'AMM x*y=k' : 'Jupiter Empirical') +
      ' · Solana Fee ' + String(mat.priority_fee_tier || 'p95').toUpperCase() +
      ' · Click row to open in Studio';

    var ledger = mat.assumptions_ledger || {};
    var uc = ledger.universe_counts || {};
    $('matrix-assumptions-strip').textContent =
      'Assumptions: ' + num(uc.total, 0) + ' Solana pools (' +
      num(uc.ACTIVE_SURVIVOR, 0) + ' active / ' + num(uc.VOLATILE_LONG_TAIL, 0) + ' volatile / ' +
      num(uc.DEAD_OR_COLLAPSED, 0) + ' dead) · Slippage: ' + (mat.slippage_model || 'jupiter_empirical') +
      ' · Solana Priority Fee: ' + String(mat.priority_fee_tier || 'p95').toUpperCase() +
      ' @ Slot ' + fmtInt(ledger.solana_slot) + ' · Fill: close[t] -> open[t+1]';

    var rows = mat.strategies || [];
    var tbody = $('matrix-tbody');
    var html = '';
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var naive = r.naive_survivor_only || {};
      var bf = r.bias_free_zero_friction || {};
      var net = r.bias_free_net_solana || {};
      var isSel = r.strategy === state.params.strategy;
      var netCls = num(net.total_return_pct) >= 0 ? 'tone-emerald-text' : 'tone-amber-text';

      html +=
        '<tr class="is-clickable' + (isSel ? ' is-selected' : '') + '" data-matrix-strategy="' + esc(r.strategy) + '">' +
          '<td>' +
            '<div class="pair-cell">' +
              '<span class="pair-main">' + esc(r.name || strategyShortName(r.strategy)) + '</span>' +
              '<span class="pair-sub">' + esc(r.short_desc || '') + '</span>' +
            '</div>' +
          '</td>' +
          '<td class="num tone-cyan-text">' + esc(fmtPct(naive.total_return_pct, true)) + '</td>' +
          '<td class="num">' + esc(fmtPct(bf.total_return_pct, true)) + '</td>' +
          '<td class="num ' + netCls + '"><strong>' + esc(fmtPct(net.total_return_pct, true)) + '</strong></td>' +
          '<td class="num tone-rose-text">' + esc(fmtPp(r.survivorship_bias_delta_pct)) + '</td>' +
          '<td class="num tone-amber-text">' + esc(fmtPp(r.execution_drag_delta_pct)) + '</td>' +
          '<td class="num">' + esc(fmtRatio(net.sharpe_ratio, 2)) + '</td>' +
          '<td class="num tone-rose-text">' + esc(fmtPct(net.max_drawdown_pct, false, 1)) + '</td>' +
          '<td class="num">' + esc(fmtPct(net.win_rate_pct, false, 1)) + '</td>' +
          '<td class="num tone-amber-text">' + esc(fmtRatio(net.avg_slippage_bps, 0)) + '</td>' +
          '<td class="num">' + esc(fmtInt(net.trade_count)) + ' / <span class="tone-rose-text">' + esc(fmtInt(net.dead_pool_trades)) + '</span></td>' +
        '</tr>';
    }
    tbody.innerHTML = html;

    // Legend for Capacity Cliff Chart
    var legHtml = '';
    for (var j = 0; j < rows.length; j++) {
      var sid = rows[j].strategy;
      legHtml +=
        '<span class="legend-item">' +
          '<span class="swatch ' + strategySwatchClass(sid) + '"></span>' +
          esc(strategyShortName(sid)) +
        '</span>';
    }
    $('capacity-legend').innerHTML = legHtml;

    window.requestAnimationFrame(renderCapacityCliffChart);
  }

  /* ------------------------------------------------------------------------
     SVG CHART 6: ORDER-SIZE CAPACITY CLIFF ($100 -> $25,000)
     ------------------------------------------------------------------------ */
  function updateCapacityHoverReadout(idx) {
    var el = $('capacity-hover-readout');
    var mat = state.matrix;
    if (!el || !mat) return;
    var sizes = mat.capacity_sizes_usd || [];
    if (idx === null || idx === undefined || idx < 0 || idx >= sizes.length) {
      el.textContent = 'Hover capacity curve to compare exact dollar ceiling across all 5 strategies';
      return;
    }
    var sz = sizes[idx];
    var sweep = mat.capacity_sweep || {};
    var parts = ['Ticket <strong>' + esc(fmtTicket(sz)) + '</strong>'];
    var rows = mat.strategies || [];
    for (var i = 0; i < rows.length; i++) {
      var sid = rows[i].strategy;
      var pt = (sweep[sid] || [])[idx];
      var val = pt ? fmtPct(pt.net_return_pct, true, 2) : '--';
      parts.push(esc(strategyShortName(sid)) + ' <strong>' + esc(val) + '</strong>');
    }
    el.innerHTML = parts.join(' &nbsp;|&nbsp; ');
  }

  function renderCapacityCliffChart() {
    var stage = $('chart-capacity-stage');
    if (!stage) return;
    var mat = state.matrix;
    var dims = getStageDims(stage, 1180, 235);
    var W = dims.w;
    var H = dims.h;

    var sizes = (mat && mat.capacity_sizes_usd) || [];
    var sweep = (mat && mat.capacity_sweep) || {};
    var strats = (mat && mat.strategies) || [];
    if (!sizes.length || !strats.length) {
      stage.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '"><text x="' + (W / 2) + '" y="' + (H / 2) + '" text-anchor="middle" class="svg-empty-text">Loading order-size capacity sweep...</text></svg>';
      return;
    }

    var padL = 56;
    var padR = 24;
    var padT = 16;
    var padB = 28;
    var plotW = Math.max(60, W - padL - padR);
    var plotH = Math.max(50, H - padT - padB);

    var minY = 0;
    var maxY = 0;
    for (var s = 0; s < strats.length; s++) {
      var ptsArr = sweep[strats[s].strategy] || [];
      for (var p = 0; p < ptsArr.length; p++) {
        var v = num(ptsArr[p].net_return_pct, 0);
        if (v < minY) minY = v;
        if (v > maxY) maxY = v;
      }
    }
    var span = Math.max(4, maxY - minY);
    minY -= span * 0.10;
    maxY += span * 0.12;

    function xAt(idx) {
      if (sizes.length === 1) return padL + plotW / 2;
      return padL + (idx / (sizes.length - 1)) * plotW;
    }
    function yAt(v) {
      return padT + ((maxY - v) / Math.max(1e-6, maxY - minY)) * plotH;
    }

    var yZero = yAt(0);
    var cGrid = cssColor('--chart-grid');
    var cZero = cssColor('--chart-zero');
    var cNeg = cssColor('--chart-neg-fill');
    var cSurface = cssColor('--bg-surface');
    var cCross = cssColor('--chart-crosshair');

    var svg = [];
    svg.push('<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Order-Size Capacity Cliff Chart">');

    // Negative zone shading below 0%
    if (yZero < padT + plotH) {
      var negTop = Math.max(padT, yZero);
      svg.push('<rect x="' + padL + '" y="' + negTop.toFixed(1) + '" width="' + plotW + '" height="' + (padT + plotH - negTop).toFixed(1) + '" fill="' + cNeg + '"/>');
    }

    // Horizontal Y grid
    for (var t = 0; t <= 4; t++) {
      var yVal = minY + ((maxY - minY) * t) / 4;
      var py = yAt(yVal);
      svg.push('<line x1="' + padL + '" y1="' + py.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + py.toFixed(1) + '" stroke="' + cGrid + '" stroke-width="1"/>');
      svg.push('<text x="' + (padL - 8) + '" y="' + (py + 3.5).toFixed(1) + '" text-anchor="end" class="svg-axis-text">' + esc(fmtPct(yVal, true, 1)) + '</text>');
    }

    // 0% Breakeven line
    if (yZero >= padT && yZero <= padT + plotH) {
      svg.push('<line x1="' + padL + '" y1="' + yZero.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + yZero.toFixed(1) + '" stroke="' + cZero + '" stroke-width="1.2" stroke-dasharray="4 3"/>');
    }

    // Vertical X ticks for each ticket size
    for (var xi = 0; xi < sizes.length; xi++) {
      var px = xAt(xi);
      var isCurrentSz = Number(sizes[xi]) === Number(state.params.order_size_usd);
      svg.push('<line x1="' + px.toFixed(1) + '" y1="' + padT + '" x2="' + px.toFixed(1) + '" y2="' + (padT + plotH) + '" stroke="' + (isCurrentSz ? cCross : cGrid) + '" stroke-width="' + (isCurrentSz ? '1.3' : '0.8') + '"' + (isCurrentSz ? ' stroke-dasharray="3 2"' : '') + '/>');
      svg.push('<text x="' + px.toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" class="svg-axis-text"' + (isCurrentSz ? ' style="fill:' + cssColor('--accent-amber') + ';font-weight:700;"' : '') + '>' + esc(fmtTicket(sizes[xi])) + '</text>');
    }

    // Strategy lines
    for (var stIdx = 0; stIdx < strats.length; stIdx++) {
      var sid = strats[stIdx].strategy;
      var col = cssColor(strategyColorVar(sid).replace(/^var\((.*)\)$/, '$1'));
      var arr = sweep[sid] || [];
      var pts = [];
      for (var k = 0; k < arr.length; k++) {
        pts.push([xAt(k), yAt(num(arr[k].net_return_pct, 0))]);
      }
      if (pts.length > 1) {
        var isFocus = sid === state.params.strategy;
        svg.push('<path d="' + buildPolylinePath(pts) + '" fill="none" stroke="' + col + '" stroke-width="' + (isFocus ? '2.7' : '1.9') + '" stroke-linejoin="round"/>');
      }
      for (var d = 0; d < pts.length; d++) {
        svg.push('<circle cx="' + pts[d][0].toFixed(1) + '" cy="' + pts[d][1].toFixed(1) + '" r="3.4" fill="' + col + '" stroke="' + cSurface + '" stroke-width="1.2"/>');
      }
    }

    svg.push('<line id="cap-xhair-line" x1="0" y1="' + padT + '" x2="0" y2="' + (padT + plotH) + '" stroke="' + cCross + '" stroke-width="1.4" style="display:none;"/>');
    svg.push('<rect class="svg-hit-area" x="' + padL + '" y="' + padT + '" width="' + plotW + '" height="' + plotH + '" fill="transparent" style="cursor:crosshair;"/>');
    svg.push('</svg>');
    stage.innerHTML = svg.join('');

    var hit = stage.querySelector('.svg-hit-area');
    if (hit) {
      hit.addEventListener('mousemove', function (ev) {
        var rect = stage.getBoundingClientRect();
        var relX = ev.clientX - rect.left - padL;
        var ratio = Math.max(0, Math.min(1, relX / Math.max(1, plotW)));
        var idx = Math.round(ratio * (sizes.length - 1));
        state.capacityHoverIdx = idx;
        var line = $('cap-xhair-line');
        if (line) {
          var cx = xAt(idx).toFixed(1);
          line.style.display = 'inline';
          line.setAttribute('x1', cx);
          line.setAttribute('x2', cx);
        }
        updateCapacityHoverReadout(idx);
      });
      hit.addEventListener('mouseleave', function () {
        state.capacityHoverIdx = null;
        var line = $('cap-xhair-line');
        if (line) line.style.display = 'none';
        updateCapacityHoverReadout(null);
      });
    }
  }

  /* ------------------------------------------------------------------------
     Resize Redraw Dispatcher
     ------------------------------------------------------------------------ */
  function redrawActiveViewCharts() {
    if (state.activeView === 'studio') {
      renderEquityChart();
      renderDrawdownChart();
    } else if (state.activeView === 'cohort') {
      renderPoolAutopsyChart();
    } else if (state.activeView === 'slippage') {
      renderSlippageCurveChart();
      renderPriorityFeeChart();
    } else if (state.activeView === 'matrix') {
      renderCapacityCliffChart();
    }
  }

  /* ------------------------------------------------------------------------
     Event Wiring
     ------------------------------------------------------------------------ */
  function bindEvents() {
    // Topbar view tabs
    var nav = document.querySelector('.view-nav');
    if (nav) {
      nav.addEventListener('click', function (ev) {
        var btn = ev.target.closest('.nav-tab');
        if (!btn) return;
        switchView(btn.getAttribute('data-target-view'));
      });
    }

    // Theme toggle
    var themeBtn = $('btn-theme-toggle');
    if (themeBtn) {
      themeBtn.addEventListener('click', toggleTheme);
    }

    // View 1 Parameter Ribbon (custom segmented buttons)
    var ribbon = document.querySelector('.param-ribbon');
    if (ribbon) {
      ribbon.addEventListener('click', function (ev) {
        var btn = ev.target.closest('.seg-btn');
        if (!btn) return;
        var grp = btn.closest('.seg-group');
        if (!grp) return;
        var param = grp.getAttribute('data-param');
        var val = btn.getAttribute('data-value');

        if (param === 'strategy') {
          state.params.strategy = val;
        } else if (param === 'order_size_usd') {
          state.params.order_size_usd = Number(val);
        } else if (param === 'slippage_model') {
          state.params.slippage_model = val;
        } else if (param === 'priority_fee_tier') {
          state.params.priority_fee_tier = val;
        } else if (param === 'universe_mode') {
          state.params.include_dead_pools = (val === 'bias_free');
        }

        syncParamControls();
        runBacktest();
        // Refresh pool detail trades in background if a pool is selected
        if (state.selectedPoolAddress && state.poolDetail) {
          loadPoolDetail(state.selectedPoolAddress);
        }
      });
    }

    // View 2 Search + Clear + Stratum Filter
    var searchInput = $('cohort-search-input');
    if (searchInput) {
      searchInput.addEventListener('input', function () {
        state.cohortSearch = searchInput.value;
        renderCohortTable();
      });
    }
    var clearBtn = $('cohort-clear-btn');
    if (clearBtn) {
      clearBtn.addEventListener('click', function () {
        state.cohortSearch = '';
        state.cohortStratum = 'ALL';
        if (searchInput) searchInput.value = '';
        var sBtns = document.querySelectorAll('#cohort-stratum-filter .seg-btn');
        for (var i = 0; i < sBtns.length; i++) {
          var isAll = sBtns[i].getAttribute('data-stratum') === 'ALL';
          sBtns[i].classList.toggle('is-active', isAll);
          sBtns[i].setAttribute('aria-pressed', isAll ? 'true' : 'false');
        }
        renderCohortTable();
      });
    }

    var stratumFilter = $('cohort-stratum-filter');
    if (stratumFilter) {
      stratumFilter.addEventListener('click', function (ev) {
        var btn = ev.target.closest('.seg-btn');
        if (!btn) return;
        state.cohortStratum = btn.getAttribute('data-stratum') || 'ALL';
        var sBtns = stratumFilter.querySelectorAll('.seg-btn');
        for (var i = 0; i < sBtns.length; i++) {
          var match = sBtns[i] === btn;
          sBtns[i].classList.toggle('is-active', match);
          sBtns[i].setAttribute('aria-pressed', match ? 'true' : 'false');
        }
        renderCohortTable();
      });
    }

    var cohortTbody = $('cohort-tbody');
    if (cohortTbody) {
      cohortTbody.addEventListener('click', function (ev) {
        var inspectBtn = ev.target.closest('[data-inspect-pool]');
        var row = ev.target.closest('tr[data-pool-address]');
        var addr = inspectBtn
          ? inspectBtn.getAttribute('data-inspect-pool')
          : (row ? row.getAttribute('data-pool-address') : null);
        if (addr) {
          loadPoolDetail(addr);
        }
      });
    }

    // View 2 Copy Pool Address (silent static emerald feedback, zero jump)
    var copyBtn = $('insp-copy-pool');
    if (copyBtn) {
      copyBtn.addEventListener('click', function () {
        var addr = copyBtn.getAttribute('data-copy-value');
        if (!addr) return;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(addr).then(function () {
            copyBtn.classList.add('is-copied');
            $('insp-copy-tag').textContent = 'COPIED';
          }).catch(function () {
            showToast('Clipboard permission unavailable', 'error');
          });
        }
      });
    }

    // View 2 Jump to View 3 Slippage Lab for inspected pool
    var jumpSlipBtn = $('insp-jump-slippage');
    if (jumpSlipBtn) {
      jumpSlipBtn.addEventListener('click', function () {
        var pool = state.poolDetail && state.poolDetail.pool;
        if (!pool) return;
        var mint = poolProbeMint(pool);
        state.selectedSlippageMint = mint;
        switchView('slippage');
        loadSlippageCurve(mint, false);
      });
    }

    // View 3 Token Quick-Pick Chips & Live Re-Probe
    var chipStrip = $('slippage-token-chips');
    if (chipStrip) {
      chipStrip.addEventListener('click', function (ev) {
        var chip = ev.target.closest('.token-chip');
        if (!chip) return;
        var mint = chip.getAttribute('data-slip-mint');
        if (mint) loadSlippageCurve(mint, false);
      });
    }

    var reprobeBtn = $('btn-live-reprobe');
    if (reprobeBtn) {
      reprobeBtn.addEventListener('click', function () {
        if (!state.selectedSlippageMint) return;
        loadSlippageCurve(state.selectedSlippageMint, true);
      });
    }

    // View 4 Matrix Row Click -> Open strategy in View 1
    var matTbody = $('matrix-tbody');
    if (matTbody) {
      matTbody.addEventListener('click', function (ev) {
        var row = ev.target.closest('tr[data-matrix-strategy]');
        if (!row) return;
        var strat = row.getAttribute('data-matrix-strategy');
        if (!strat) return;
        state.params.strategy = strat;
        syncParamControls();
        switchView('studio');
        runBacktest();
      });
    }

    // Keyboard shortcuts 1-4 for fast quant view switching
    document.addEventListener('keydown', function (ev) {
      if (ev.target && (ev.target.tagName === 'INPUT' || ev.target.tagName === 'TEXTAREA')) return;
      if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
      var map = { '1': 'studio', '2': 'cohort', '3': 'slippage', '4': 'matrix' };
      if (map[ev.key]) {
        switchView(map[ev.key]);
      }
    });

    // Debounced window resize handler for crisp SVG re-render
    var resizeTimer = null;
    window.addEventListener('resize', function () {
      if (resizeTimer) window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(redrawActiveViewCharts, 80);
    });
  }

  /* ------------------------------------------------------------------------
     Bootstrap
     ------------------------------------------------------------------------ */
  async function init() {
    bindEvents();
    syncParamControls();
    syncExportLinks();

    try {
      var cohort = await apiJson('/api/cohort');
      state.cohort = cohort;
      renderGlobalTelemetry();

      // Default View 2 pool selection: pick a striking dead/collapsed pool first so Graveyard shines immediately
      var pools = cohort.pools || [];
      var deadFirst = pools.find(function (p) { return p.stratum === 'DEAD_OR_COLLAPSED'; });
      state.selectedPoolAddress = (deadFirst || pools[0] || {}).pool_address || null;

      // Default View 3 mint selection: pick a volatile long-tail pool with Jupiter empirical curve
      var repPools = pickRepresentativeSlippagePools();
      state.selectedSlippageMint = repPools.length
        ? poolProbeMint(repPools[0])
        : (pools[0] ? poolProbeMint(pools[0]) : null);

      renderCohortTable();
      renderSlippageChips();
      renderSolanaPriorityFees();
      renderVenueSchedule();

      // Kick off primary backtest immediately, plus pre-warm pool detail & slippage in parallel
      var tasks = [runBacktest()];
      if (state.selectedPoolAddress) {
        tasks.push(loadPoolDetail(state.selectedPoolAddress));
      }
      if (state.selectedSlippageMint) {
        tasks.push(loadSlippageCurve(state.selectedSlippageMint, false));
      }
      await Promise.all(tasks);
    } catch (err) {
      setStudioStatus('OFFLINE', false);
      showToast('Failed to initialize TailBench API: ' + err.message, 'error');
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
