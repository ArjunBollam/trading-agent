/* The Trend line sim page (paperbot/tlsim.py): replay any past day of SPY's 1-minute chart, or today's live, with the
   trend lines drawing themselves as they were known at each candle, the BUY/SELL entries, stop and target boxes and the
   exits. Paper only: nothing here, or in the server behind it, places an order. */

const TL = {
  summary: null, data: null, day: null, variant: "A2", tf: "1m", mode: "auto", mine: [], k: 0, playing: false, timer: null, speed: 4, follow: true,
  chart: null, candles: null, kLine: null, dLine: null, prim: null, idx: new Map(), events: [], started: false, liveTimer: null,
};
const TL_COLORS = { support: "#26a69a", resistance: "#ef5350" };
const tlHM = (t) => etTime(new Date(t * 1000));

// the lines, touches, trade boxes and labels, drawn over the candles (a Lightweight Charts series primitive)
class TlDrawing {
  constructor() { this.views = [{ zOrder: () => "top", renderer: () => ({ draw: (t) => this.draw(t) }) }]; }
  attached({ chart, series, requestUpdate }) { this.chart = chart; this.series = series; this.requestUpdate = requestUpdate; }
  detached() { this.chart = this.series = null; }
  updateAllViews() {}
  paneViews() { return this.views; }
  update() { this.requestUpdate?.(); }
  draw(target) {
    const d = TL.data;
    if (!this.chart || !d || !d.bars.length) return;
    const ts = this.chart.timeScale(), k = TL.k, tk = d.bars[k][0];
    const X = (L) => ts.logicalToCoordinate(L);
    const Y = (p) => this.series.priceToCoordinate(p);
    // a line's price at candle L, on the regular-hours clock the engine used (d.x: minutes; nights don't count)
    const step = { "1m": 1, "5m": 5, "1h": 60, "4h": 240 }[d.tf || "1m"];
    const xAt = (L) => (L <= k ? d.x[Math.max(0, Math.round(L))] : d.x[k] + (L - k) * step);
    const lineAt = (ln, L) => (d.x && ln.i1 != null ? ln.p1 + ln.slope * (xAt(L) - (ln.x1 ?? d.x[ln.i1]))
      : ln.p1 + ln.slope * ((L <= k ? d.bars[Math.max(0, Math.round(L))][0] : tk + (L - k) * 60) - ln.t1) / 60);
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      ctx.font = "600 11px -apple-system, BlinkMacSystemFont, sans-serif";
      if (TL.dayStart > 0 && TL.dayStart <= k) { // where the chosen day starts, after the warm-up days
        const xa = X(TL.dayStart - 0.5);
        if (xa != null) {
          ctx.strokeStyle = "rgba(96,165,250,0.55)"; ctx.lineWidth = 1; ctx.setLineDash([4, 4]);
          ctx.beginPath(); ctx.moveTo(xa, 0); ctx.lineTo(xa, mediaSize.height); ctx.stroke(); ctx.setLineDash([]);
          ctx.fillStyle = "rgba(96,165,250,0.9)"; ctx.textAlign = "left"; ctx.fillText(`${d.date} open`, xa + 4, 14);
        }
      }
      // trade boxes: the target above (green) and the stop below (red) for a call, mirrored for a put
      for (const t of tlTrades()) {
        if (t.entry_t > tk) continue;
        const a = TL.idx.get(t.entry_t), z = t.exit_t != null && t.exit_t <= tk ? TL.idx.get(t.exit_t) : k;
        const x1 = X(a), x2 = X(Math.max(z, a + 1));
        if (x1 == null || x2 == null) continue;
        if (t.trail) { // C and Tori Trades: no target; the stop trails along the floor line, candle by candle
          const pts = (t.trail || []).filter((q) => q[0] <= tk && TL.idx.has(q[0])).map((q) => [X(TL.idx.get(q[0])), Y(q[1])]);
          const ye = Y(t.entry);
          if (ye != null) {
            ctx.strokeStyle = "rgba(200,200,200,0.6)"; ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
            ctx.beginPath(); ctx.moveTo(x1, ye); ctx.lineTo(x2, ye); ctx.stroke(); ctx.setLineDash([]);
          }
          if (pts.length && pts.every((q) => q[0] != null && q[1] != null)) {
            ctx.strokeStyle = "#f77c80"; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]);
            for (const q of pts.slice(1)) { ctx.lineTo(q[0], pts[pts.indexOf(q) - 1][1]); ctx.lineTo(q[0], q[1]); }
            ctx.stroke();
            const last = pts.at(-1), lv = t.trail.filter((q) => q[0] <= tk).at(-1)[1];
            ctx.fillStyle = "#f77c80"; ctx.textAlign = "left";
            ctx.fillText(`stop ${num(lv)} (trails)`, last[0] + 4, last[1] + (t.side === "long" ? 12 : -4));
          }
          continue;
        }
        // the target (green) and stop (red) boxes; a manual trade may have either, both or neither
        const ye = Y(t.entry), yt = t.target != null ? Y(t.target) : null, ys = t.stop != null ? Y(t.stop) : null;
        if (ye == null) continue;
        ctx.textAlign = "left";
        if (yt != null) {
          ctx.fillStyle = "rgba(38,166,154,0.18)"; ctx.fillRect(x1, Math.min(ye, yt), x2 - x1, Math.abs(yt - ye));
          ctx.fillStyle = "#4fc0a8"; ctx.fillText(`target ${num(t.target)}`, x1 + 3, yt + (yt < ye ? 12 : -4));
        }
        if (ys != null) {
          ctx.fillStyle = "rgba(239,83,80,0.18)"; ctx.fillRect(x1, Math.min(ye, ys), x2 - x1, Math.abs(ys - ye));
          ctx.fillStyle = "#f77c80"; ctx.fillText(`stop ${num(t.stop)}`, x1 + 3, ys + (ys > ye ? -4 : 12));
        }
        ctx.strokeStyle = t.variant === "M" ? "rgba(96,165,250,0.9)" : "rgba(200,200,200,0.6)"; ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
        ctx.beginPath(); ctx.moveTo(x1, ye); ctx.lineTo(x2, ye); ctx.stroke(); ctx.setLineDash([]);
      }
      // the trend lines: the ones drawn by now, from their first point to just past the newest candle
      for (const ln of tlLines()) {
        if (ln.born > tk) continue;
        const current = ln.end == null || ln.end > tk;
        const brokeRecently = ln.why === "broken" && ln.end <= tk && tk - ln.end <= 20 * 60;
        if (!current && !brokeRecently) continue;
        const a = TL.idx.get(ln.t1) ?? (ln.i1 != null ? Math.max(0, ln.i1) : undefined); // started earlier: from the left edge
        const z = current ? k + 6 : TL.idx.get(ln.end);
        const x1 = X(a), x2 = X(z), y1 = Y(lineAt(ln, a)), y2 = Y(lineAt(ln, z));
        if ([x1, x2, y1, y2].some((v) => v == null)) continue;
        ctx.strokeStyle = current ? TL_COLORS[ln.side] : "#787b86";
        ctx.lineWidth = current ? 2 : 1.5;
        ctx.setLineDash(current ? [] : [6, 4]);
        ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); ctx.setLineDash([]);
        for (const [tt, known] of ln.touches) { // each swing point it touches, once it was known
          if (known > tk || !TL.idx.has(tt)) continue;
          const L = TL.idx.get(tt), x = X(L), y = Y(lineAt(ln, L));
          if (x == null || y == null) continue;
          ctx.strokeStyle = current ? TL_COLORS[ln.side] : "#787b86"; ctx.lineWidth = 1.5;
          ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.stroke();
        }
        const n = ln.touches.filter((q) => q[1] <= tk).length;
        ctx.fillStyle = current ? TL_COLORS[ln.side] : "#787b86"; ctx.textAlign = "right";
        ctx.fillText(current ? (ln.label || `${n} touches`) : `broke ${tlHM(ln.end)}`, x2 - 4, y2 + (ln.side === "support" ? 14 : -6));
      }
    });
  }
}

function tlTrades() {
  if (TL.mode === "manual") return TL.mine; // yours; the strategy's own trades stay hidden
  return (TL.data?.trades?.[TL.variant] || []);
}

// each strategy's own lines: A and B draw theirs, C the Charts tab's line keeper, Tori Trades the Auto trend lines
function tlLines() {
  const d = TL.data;
  return (TL.variant === "C" ? d?.klines : TL.variant === "T" ? d?.alines : d?.lines) || [];
}
function tlMarks() {
  const d = TL.data;
  return (TL.variant === "C" ? d?.kmarks : TL.variant === "T" ? d?.amarks : []) || [];
}

async function tlInit() {
  if (TL.started) { tlRender(); return; }
  TL.started = true;
  await loadChartLibrary();
  const box = $("#tl-chart");
  TL.chart = LightweightCharts.createChart(box, {
    autoSize: true,
    layout: { background: { type: "solid", color: "#12161d" }, textColor: "#8a93a3", fontSize: 11 },
    grid: { vertLines: { color: "#1a2029" }, horzLines: { color: "#1a2029" } },
    rightPriceScale: { borderColor: "#232a36", minimumWidth: 70 },
    timeScale: { borderColor: "#232a36", timeVisible: true, secondsVisible: false, rightOffset: 8,
      tickMarkFormatter: (t, type) => (type <= 2 ? new Date(t * 1000).toLocaleDateString("en-US", { timeZone: ET, month: "short", day: "numeric" }) : tlHM(t)) },
    localization: { timeFormatter: (t) => tlHM(t) },
    crosshair: { mode: 0 },
  });
  TL.candles = TL.chart.addCandlestickSeries({ upColor: "#22c55e", downColor: "#ef4444", borderVisible: false,
    wickUpColor: "#22c55e", wickDownColor: "#ef4444", priceLineVisible: false });
  TL.candles.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.26 } });
  TL.kLine = TL.chart.addLineSeries({ priceScaleId: "stoch", color: "#2962ff", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false });
  TL.dLine = TL.chart.addLineSeries({ priceScaleId: "stoch", color: "#ff9800", lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
  TL.chart.priceScale("stoch").applyOptions({ scaleMargins: { top: 0.8, bottom: 0.02 }, visible: false });
  for (const [v, title] of [[80, "80 overbought"], [20, "20 oversold"]]) {
    TL.kLine.createPriceLine({ price: v, color: "rgba(138,147,163,0.5)", lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title });
  }
  TL.prim = new TlDrawing();
  TL.candles.attachPrimitive(TL.prim);
  tlWire();
  try { TL.summary = await api("/api/tlsim"); } catch (e) { TL.summary = { ready: false, error: e.message }; }
  const savedDay = tlRestoreUi(); // the strategy, candle size, mode and day you had, after a reload
  tlFillDays();
  if (savedDay && [...$("#tl-day").options].some((o) => o.value === savedDay)) $("#tl-day").value = savedDay;
  tlSummary();
  await tlLoadDay($("#tl-day").value);
}

// the backtest of the chosen candle size (1m is also the summary's top level, from before there were others)
function tlPart() {
  const s = TL.summary;
  return s?.tfs?.[TL.tf] || (TL.tf === "1m" && s?.ready && s.variants ? s : null);
}

function tlFillDays() {
  const sel = $("#tl-day"), was = sel.value;
  const days = (tlPart()?.days || []).slice().reverse();
  const today = new Date().toLocaleDateString("en-CA", { timeZone: ET });
  const opts = [`<option value="live">Today, live${days[0]?.date === today ? "" : ` (${today})`}</option>`];
  for (const d of days) {
    const v = TL.variant, n = d[`${v}_n`], pnl = d[v];
    const day = new Date(`${d.date}T12:00:00`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
    // in Manual mode only the date: the strategy's result for the day would give the answer away
    opts.push(`<option value="${d.date}">${day}${TL.mode === "manual" ? "" : ` · ${n} trade${n === 1 ? "" : "s"} ${n ? money(pnl) : ""}`}</option>`);
  }
  sel.innerHTML = opts.join("");
  sel.value = was && [...sel.options].some((o) => o.value === was) ? was : (days[0]?.date || "live");
}

function tlSummary() {
  const s = tlPart();
  const el = $("#tl-summary");
  if (!s) {
    el.innerHTML = `<p class="muted">No backtest on ${esc(TL.tf)} candles yet. Run <b>Trend line backtest</b> on the Paper bot tab (or <code>paperbot tl-sim</code>): a few minutes.</p>`;
    return;
  }
  const size = { "1m": "1-minute", "5m": "5-minute", "1h": "1-hour", "4h": "4-hour" }[TL.tf];
  el.innerHTML = `<div class="muted small">${esc(s.from)} to ${esc(s.to)}, SPY ${size} candles, 1 contract per trade, 0DTE at the strike nearest the entry</div>
    <table class="grid tl-sum"><tr><th>Strategy</th><th>Trades</th><th>Win rate</th><th>Options</th><th>SPY</th></tr>` +
    Object.entries(s.variants).map(([v, r]) => `<tr class="${v === TL.variant ? "on" : ""}" data-v="${v}" title="Wins are trades whose option closed above its entry. ${r.targets} hit the target, ${r.stops} the stop, ${r.timeouts} closed at the end of the day. Average win ${money(r.avg_win)}, average loss ${money(r.avg_loss)}, worst drawdown ${money(r.max_drawdown)}.${r.priced < r.trades ? ` ${r.trades - r.priced} trade(s) had no option price (a gap in the option data) and aren't counted in the dollars or win rate.` : ""}">
      <td>${esc(r.name)}</td><td>${r.trades}</td><td>${r.win_rate == null ? "–" : r.win_rate + "%"}</td>
      <td class="${r.dollars >= 0 ? "up" : "down"}">${money(r.dollars)}</td><td class="${r.spy_points >= 0 ? "up" : "down"}">${r.spy_points >= 0 ? "+" : ""}${num(r.spy_points)}</td></tr>`).join("") +
    `</table><div class="muted small">A past result is not a promise: 40 days is a small sample, and the fills are approximations (see How it works).</div>`;
  $$("#tl-summary tr[data-v]").forEach((tr) => tr.addEventListener("click", () => { $("#tl-variant").value = tr.dataset.v; tlSetVariant(tr.dataset.v); }));
}

async function tlLoadDay(day) {
  tlPause();
  clearInterval(TL.liveTimer); TL.liveTimer = null;
  TL.day = day;
  tlSaveUi();
  $("#tl-note").textContent = "Loading…";
  let d;
  const seq = (TL.seq = (TL.seq || 0) + 1); // only the newest request may draw: a slow older answer is dropped
  try {
    d = day === "live" ? await api(`/api/tlsim/live?tf=${TL.tf}`) : await api(`/api/tlsim/day?date=${encodeURIComponent(day)}&tf=${TL.tf}`);
  } catch (e) { if (seq === TL.seq) $("#tl-note").textContent = e.message; return; }
  if (seq !== TL.seq) return;
  if (day === "live") {
    TL.liveTimer = setInterval(tlRefreshLive, 15000);
    if (!d.date || !d.bars?.length) {
      TL.data = null; tlClear();
      $("#tl-note").textContent = d.closed ? "The market is closed today: pick a past day, or come back from 9:30 ET (8:30 your time)."
        : "No candles yet today: the first ones come from 9:30 ET.";
      return;
    }
  }
  tlSetData(d, true);
}

async function tlRefreshLive() {
  if (TL.day !== "live" || activeTab() !== "tlsim" || document.hidden) return;
  let d;
  const seq = TL.seq;
  try { d = await api(`/api/tlsim/live?tf=${TL.tf}`); } catch { return; }
  if (!d.bars?.length || seq !== TL.seq || TL.day !== "live") return;
  const atEnd = !TL.data || TL.k >= TL.data.bars.length - 1;
  tlSetData(d, false, atEnd);
}

// only the chosen day on screen: on 5m, 1h and 4h the server sends the days before it too, because the lines and the
// Stochastic are worked out from them; they're cut off here (a line that started on an earlier day is drawn from the
// left edge, at its price there), so the day plays from its own first candle and you can trade from it
function tlDayOnly(d) {
  const off = d.bars.findIndex((b) => tlDateOf(b[0]) === d.date);
  if (off <= 0) return { ...d, hidden: 0 };
  const cut = (ln) => ({ ...ln, x1: ln.i1 != null && d.x ? d.x[ln.i1] : null, i1: ln.i1 != null ? ln.i1 - off : null });
  const hidden = new Set(d.bars.slice(0, off).map((b) => tlDateOf(b[0]))).size;
  return { ...d, bars: d.bars.slice(off), stoch: d.stoch.slice(off), x: d.x ? d.x.slice(off) : d.x,
    lines: (d.lines || []).map(cut), klines: (d.klines || []).map(cut), alines: (d.alines || []).map(cut), hidden };
}

function tlSetData(d, fresh, toEnd = false) {
  const keepT = TL.data?.bars[TL.k]?.[0];
  d = tlDayOnly(d);
  TL.data = d;
  TL.idx = new Map(d.bars.map((b, i) => [b[0], i]));
  tlLoadMine();
  TL.events = tlEvents();
  const n = d.bars.length;
  $("#tl-scrub").max = Math.max(0, n - 1);
  TL.dayStart = 0; // the day's own first candle is the first one on screen
  if (fresh) TL.k = d.live ? n - 1 : 0;
  else if (toEnd) TL.k = n - 1;
  else TL.k = Math.min(n - 1, TL.idx.get(keepT) ?? TL.k);
  const behind = d.hidden ? ` The lines and the Stochastic also use the ${d.hidden} trading day${d.hidden === 1 ? "" : "s"} before it (not shown), so they're there at the open.` : "";
  const fewCandles = TL.tf === "4h" ? " 4-hour candles: just 2 a day (9:30-13:30 and 13:30-16:00), so a day is short; 5m or 1m give you more to trade." : "";
  $("#tl-note").textContent = d.live
    ? `Live: today's candles to ${tlHM(d.bars[n - 1][0])} ET. Trades are taken as each candle closes and priced on the option's quote then (bought at the ask, sold at the bid). Paper only, no orders.`
    : `${d.date}: ${n} candles, from the open.${behind}${fewCandles} Press Play, or step with ← and →.`;
  tlDayTrades();
  tlRender(fresh); // a live refresh keeps your zoom; a new day starts at the default
}

function tlClear() {
  TL.candles?.setData([]); TL.kLine?.setData([]); TL.dLine?.setData([]); TL.candles?.setMarkers([]);
  $("#tl-trades").innerHTML = ""; $("#tl-log").innerHTML = ""; $("#tl-clock").textContent = "";
  TL.prim?.update();
}

// what happened, candle by candle, for the caption and the log
function tlEvents() {
  const d = TL.data, out = [];
  for (const ln of tlLines()) {
    const i = TL.idx.get(ln.born);
    if (i != null) out.push({ i, cls: ln.side, text: `${ln.why === "redrawn" || TL.variant === "C" || TL.variant === "T" ? "Drew the" : "Drew a"} ${esc(ln.text)}.` });
    if (ln.why === "broken" && TL.idx.has(ln.end)) {
      const j = TL.idx.get(ln.end), b = d.bars[j];
      out.push({ i: j, cls: "muted", text: `The ${ln.side === "support" ? "rising" : "falling"} line broke: the ${tlHM(b[0])} candle closed at ${num(b[4])}, ${ln.side === "support" ? "below" : "above"} it.` });
    }
  }
  for (const m of tlMarks()) { // C and Tori Trades: the chart's Break / Retest marks as they happen
    if (TL.idx.has(m.t) && m.stage !== "confirmed") out.push({ i: TL.idx.get(m.t), cls: "muted", text: `${esc(m.name)}: ${esc(m.text)}` });
  }
  for (const t of tlTrades()) {
    const i = TL.idx.get(t.entry_t), o = t.option;
    const what = t.side === "long" ? "BUY 1 call" : "BUY 1 put";
    out.push({ i, cls: t.side === "long" ? "up" : "down", trade: t,
      text: `${esc(t.text)} → <b>${what}${o ? ` ${o.strike} (${esc(o.symbol)})` : ""}</b>${o?.entry != null ? ` at $${num(o.entry)}` : " (no option price)"}; ${t.trail ? `stop at the line, ${num(t.stop)}, trailing with the lines; no target (it rides the trend)` : t.variant === "M" ? `${t.stop != null ? `stop ${num(t.stop)}` : "no stop"}, ${t.target != null ? `target ${num(t.target)}` : "no target"}` : `stop ${num(t.stop)}, target ${num(t.target)} (risk ${num(t.risk)} on SPY)`}.` });
    if (t.exit_t != null && TL.idx.has(t.exit_t)) {
      const why = { stop: "Stop hit", target: "Target reached", time: "Closed at the end of the day", line: "Closed through its floor line (the guard's EXIT)", you: "You closed it" }[t.why];
      out.push({ i: TL.idx.get(t.exit_t), cls: t.option?.pnl > 0 ? "up" : "down", trade: t,
        text: `${why} at ${num(t.exit)} on SPY (${t.spy_pnl >= 0 ? "+" : ""}${num(t.spy_pnl)}): option sold at ${o?.exit != null ? "$" + num(o.exit) : "–"}, <b>${o?.pnl != null ? money(o.pnl) : "no option price"}</b>.` });
    }
  }
  return out.sort((a, b) => a.i - b.i);
}

function tlDayTrades() {
  const rows = tlTrades();
  $("#tl-trades").innerHTML = rows.length ? `<table class="grid tl-list"><tr><th>In</th><th></th><th>Contract</th><th>Out</th><th>Why</th><th>P&L</th></tr>` +
    rows.map((t) => { const o = t.option || {};
      return `<tr data-i="${TL.idx.get(t.entry_t)}" title="${esc(t.text)}"><td>${tlHM(t.entry_t)}</td><td class="${t.side === "long" ? "up" : "down"}">${t.side === "long" ? "Call" : "Put"}</td>
        <td>${o.strike ?? "–"} ${o.entry != null ? "@" + num(o.entry) : ""}</td><td>${t.exit_t ? tlHM(t.exit_t) : "open"}${o.exit != null ? " @" + num(o.exit) : ""}</td>
        <td>${t.why || ""}</td><td class="${(o.pnl ?? 0) >= 0 ? "up" : "down"}">${o.pnl != null ? money(o.pnl) : "–"}</td></tr>`; }).join("") +
    `<tr class="total"><td colspan="5">Day</td><td>${money(rows.reduce((s, t) => s + (t.option?.pnl || 0), 0))}</td></tr></table>`
    : `<p class="muted">${TL.mode === "manual" ? "No trades of yours yet. Play the candles and press Buy call or Buy put (keys C and P), then Close (X)." : "No trades for this strategy on this day."}</p>`;
  if (TL.mode === "manual" && rows.length) {
    const done = rows.filter((t) => t.option?.pnl != null), wins = done.filter((t) => t.option.pnl > 0).length;
    $("#tl-trades").insertAdjacentHTML("beforeend", `<div class="muted small">${done.length} closed, ${wins} won (${done.length ? Math.round(100 * wins / done.length) : 0}%). Kept in this browser for this day and candle size.</div>`);
  }
  $("#tl-trades-title").textContent = TL.mode === "manual" ? "Your trades" : "This day's trades";
  $$("#tl-trades tr[data-i]").forEach((tr) => tr.addEventListener("click", () => tlGo(Number(tr.dataset.i))));
}

function tlRender(rescale = false) {
  const d = TL.data;
  if (!d || !d.bars.length) return;
  const k = TL.k, tk = d.bars[k][0];
  if (TL.mode === "manual") tlRewindMine();
  const shown = d.bars.slice(0, k + 1);
  const tsc = TL.chart.timeScale(), cur = tsc.getVisibleLogicalRange(); // your view, before new data moves it
  TL.candles.setData(shown.map((b) => ({ time: b[0], open: b[1], high: b[2], low: b[3], close: b[4] })));
  const st = d.stoch.slice(0, k + 1);
  TL.kLine.setData(shown.map((b, i) => (st[i]?.[0] != null ? { time: b[0], value: st[i][0] } : { time: b[0] })));
  TL.dLine.setData(shown.map((b, i) => (st[i]?.[1] != null ? { time: b[0], value: st[i][1] } : { time: b[0] })));
  const marks = [];
  for (const t of tlTrades()) {
    if (t.entry_t > tk) continue;
    const call = t.side === "long";
    marks.push({ time: t.entry_t, position: call ? "belowBar" : "aboveBar", color: call ? "#22c55e" : "#ef4444",
      shape: call ? "arrowUp" : "arrowDown", text: `${call ? "BUY call" : "BUY put"}${t.option?.strike ? " " + t.option.strike : ""}` });
    if (t.exit_t != null && t.exit_t <= tk) {
      const pnl = t.option?.pnl;
      marks.push({ time: t.exit_t, position: call ? "aboveBar" : "belowBar", color: (pnl ?? t.spy_pnl) > 0 ? "#22c55e" : "#ef4444",
        shape: "circle", text: `${t.why === "target" ? "Target" : t.why === "stop" ? "Stop" : "Close"} ${pnl != null ? money(pnl) : ""}` });
    }
  }
  for (const m of tlMarks()) { // the Charts tab's Break / Retest marks, for C and Tori Trades
    if (m.t > tk) continue;
    const up = m.side === "up";
    marks.push({ time: m.t, position: up ? "belowBar" : "aboveBar", shape: "square",
      color: m.stage === "broken" ? "#ff9800" : m.stage === "confirmed" ? (up ? "#089981" : "#f23645") : "#787b86", text: m.name });
  }
  marks.sort((a, b) => a.time - b.time);
  TL.candles.setMarkers(marks);
  // keep your zoom: a new day starts at the default width; after that, with Follow the newest candle stays near the
  // right edge at the width you zoomed to (stepping back too); without it the view stays exactly where you left it.
  // (The chart moves its own view when the candles change, so the view from before the new data is put back.)
  if (rescale || !cur) tsc.setVisibleLogicalRange({ from: Math.max(-2, k - 110), to: Math.max(k + 10, 60) });
  else if (TL.follow) {
    const w = cur.to - cur.from;
    tsc.setVisibleLogicalRange({ from: k + 5 - w, to: k + 5 });
  } else tsc.setVisibleLogicalRange({ from: cur.from, to: cur.to });
  TL.prim.update();
  const b = d.bars[k];
  $("#tl-clock").innerHTML = `<b>${tlHM(b[0])}</b> ET · candle ${k + 1} of ${d.bars.length} · O ${num(b[1])} H ${num(b[2])} L ${num(b[3])} C ${num(b[4])}` +
    (st[k]?.[0] != null ? ` · Stoch ${num(st[k][0], 0)}` : "");
  $("#tl-scrub").value = k;
  const now = TL.events.filter((e) => e.i === k);
  $("#tl-caption").innerHTML = now.length ? now.map((e) => `<div class="${e.cls}">${tlHM(d.bars[e.i][0])} ${e.text}</div>`).join("")
    : `<div class="muted">${tlOpenText(tk) || "Watching the lines…"}</div>`;
  const past = TL.events.filter((e) => e.i <= k).slice(-40).reverse();
  $("#tl-log").innerHTML = past.map((e) => `<div class="tl-ev ${e.cls}" data-i="${e.i}"><span class="muted">${tlHM(d.bars[e.i][0])}</span> ${e.text}</div>`).join("");
  $$("#tl-log .tl-ev").forEach((el) => el.addEventListener("click", () => tlGo(Number(el.dataset.i))));
  $("#tl-play").textContent = TL.playing ? "❚❚ Pause" : "▶ Play";
  if (TL.mode === "manual") { tlWatchMine(); tlPosText(); }
}

function tlOpenText(tk) {
  const t = tlTrades().find((x) => x.entry_t <= tk && (x.exit_t == null || x.exit_t > tk));
  if (!t) return "";
  const b = TL.data.bars[TL.k];
  const move = t.side === "long" ? b[4] - t.entry : t.entry - b[4];
  const trail = t.trail ? t.trail.filter((q) => q[0] <= tk).at(-1)?.[1] : null;
  return `In a ${t.side === "long" ? "call" : "put"} since ${tlHM(t.entry_t)}: SPY ${num(b[4])}, ${move >= 0 ? "+" : ""}${num(move)} from the entry; ` +
    (t.trail ? `stop ${num(trail ?? t.stop)}, trailing with the lines, no target.`
      : `${t.stop != null ? `stop ${num(t.stop)}` : "no stop"}, ${t.target != null ? `target ${num(t.target)}` : "no target"}.`);
}

/* ---------- Manual mode: you place the trades; the candles play and the lines draw themselves as before ---------- */

const tlMineKey = () => `tl-mine-${TL.data?.date}-${TL.tf}`;
const tlDateOf = (t) => new Date(t * 1000).toLocaleDateString("en-CA", { timeZone: ET });

function tlLoadMine() {
  try { TL.mine = JSON.parse(localStorage.getItem(tlMineKey()) || "[]"); } catch { TL.mine = []; }
}

function tlSaveMine() {
  try { localStorage.setItem(tlMineKey(), JSON.stringify(TL.mine)); } catch { /* private window */ }
  TL.events = tlEvents();
  tlDayTrades();
  tlRender();
}

// your trade that is open on the candle on screen (one bought later doesn't exist yet at this candle)
function tlOpenMine() {
  const tk = TL.data?.bars[TL.k]?.[0];
  return tk == null ? null : TL.mine.find((t) => !t.why && t.entry_t <= tk);
}

// stepping back before one of your exits takes that exit back: the trade is open again on the candle on screen, so the
// panel, Close and the chart agree, and playing on closes it again (stop, target, the close-out, or you)
function tlRewindMine() {
  const tk = TL.data?.bars[TL.k]?.[0];
  let changed = false;
  for (const t of TL.mine) {
    if (t.pending) continue;
    if (t.entry_t <= tk && t.exit_t != null && t.exit_t > tk) {
      Object.assign(t, { exit_t: null, exit: null, why: null, spy_pnl: null, checked: tk });
      Object.assign(t.option, { exit: null, pnl: null });
      changed = true;
    } else if (!t.why && t.entry_t <= tk && t.checked > tk) {
      t.checked = tk; // watch again from here
      changed = true;
    }
  }
  if (!changed) return;
  try { localStorage.setItem(tlMineKey(), JSON.stringify(TL.mine)); } catch { /* private window */ }
  TL.events = tlEvents();
  tlDayTrades();
}

// the price of your trade on that candle, from the server (the option's real candles, or its quote today)
async function tlPriceMine(t, kind, at, level = null) {
  const d = TL.data, b = d.bars[at];
  const q = new URLSearchParams({ date: d.date, tf: TL.tf, t: b[0], right: t.option.right, spy: t.entry, kind,
    ...(t.option.strike != null ? { strike: t.option.strike } : {}), ...(level != null ? { level } : {}) });
  return api(`/api/tlsim/price?${q}`);
}

async function tlBuy(side) {
  const d = TL.data;
  if (!d || TL.mode !== "manual") return;
  if (tlOpenMine()) { toast("Close your open trade first (X)", true); return; }
  const b = d.bars[TL.k];
  const later = TL.mine.find((t) => t.entry_t > b[0]);
  if (later) { toast(`You have a trade from ${tlHM(later.entry_t)} later in this day: play on past it, or Clear my trades`, true); return; }
  if (tlDateOf(b[0]) !== d.date) { toast(`Trades are on ${d.date} itself: play on to its first candle`, true); return; }
  // your own trades: any candle of the day, from the first one, until the 3:55 PM close-out
  const flat = d.rules?.flat_at || "15:55";
  if (tlHM(b[0]) >= flat) { toast(`Trades close at ${flat} ET; this candle starts at ${tlHM(b[0])}`, true); return; }
  const call = side === "long";
  const stop = $("#tl-stop").value === "" ? null : Number($("#tl-stop").value);
  const target = $("#tl-target").value === "" ? null : Number($("#tl-target").value);
  if (stop != null && (call ? stop >= b[4] : stop <= b[4])) { toast(`A ${call ? "call" : "put"}'s stop goes ${call ? "under" : "over"} SPY (${num(b[4])})`, true); return; }
  if (target != null && (call ? target <= b[4] : target >= b[4])) { toast(`A ${call ? "call" : "put"}'s target goes ${call ? "over" : "under"} SPY (${num(b[4])})`, true); return; }
  tlPause();
  const t = { variant: "M", kind: "M", side, entry_i: TL.k, entry_t: b[0], entry: b[4], stop, target,
    risk: stop != null ? Math.round(Math.abs(b[4] - stop) * 100) / 100 : null,
    text: `You bought 1 ${call ? "call" : "put"} at the ${tlHM(b[0])} candle's close, SPY ${num(b[4])}`,
    exit_t: null, exit: null, why: null, spy_pnl: null, checked: b[0],
    option: { symbol: null, strike: Math.round(b[4]), right: call ? "C" : "P", entry: null, exit: null, pnl: null } };
  try {
    const q = await tlPriceMine(t, "entry", TL.k);
    Object.assign(t.option, { symbol: q.symbol, strike: q.strike, entry: q.price });
    if (q.price == null) toast("No option price on that candle (a gap in the option data): the trade counts on SPY only", true);
  } catch (e) { toast(e.message, true); return; }
  TL.mine.push(t);
  tlSaveMine();
}

async function tlCloseMine(why = "you", at = TL.k, level = null) {
  const t = tlOpenMine();
  if (!t || t.pending) return;
  const b = TL.data.bars[at], px = level ?? b[4];
  t.pending = true;
  try {
    const q = await tlPriceMine(t, "exit", at, level);
    Object.assign(t, { exit_t: b[0], exit: Math.round(px * 100) / 100, why,
      spy_pnl: Math.round(((t.side === "long" ? px - t.entry : t.entry - px)) * 100) / 100 });
    t.option.exit = q.price;
    t.option.pnl = q.price != null && t.option.entry != null ? Math.round(100 * (q.price - t.option.entry) * 100) / 100 : null;
  } catch (e) { toast(e.message, true); } finally { delete t.pending; }
  tlSaveMine();
}

// as the candles play: your stop or target reached inside a candle (past its open: at the open), or the day's close
function tlWatchMine() {
  const t = tlOpenMine(), d = TL.data;
  if (!t || t.pending || !d) return;
  const step = { "1m": 1, "5m": 5, "1h": 60, "4h": 240 }[TL.tf];
  const flat = d.rules?.flat_at || "15:55";
  for (let j = (TL.idx.get(t.checked) ?? TL.k) + 1; j <= TL.k; j++) {
    const b = d.bars[j], long = t.side === "long";
    t.checked = b[0];
    if (t.stop != null && (long ? b[3] <= t.stop : b[2] >= t.stop)) { tlCloseMine("stop", j, long ? Math.min(t.stop, b[1]) : Math.max(t.stop, b[1])); return; }
    if (t.target != null && (long ? b[2] >= t.target : b[3] <= t.target)) { tlCloseMine("target", j, long ? Math.max(t.target, b[1]) : Math.min(t.target, b[1])); return; }
    if (tlHM(b[0] + step * 60) >= flat || tlDateOf(b[0]) !== d.date) { tlCloseMine("time", j); return; }
  }
}

function tlPosText() {
  const t = tlOpenMine(), el = $("#tl-pos");
  if (!el) return;
  if (!t) { el.textContent = "No open trade."; return; }
  const b = TL.data.bars[TL.k], move = t.side === "long" ? b[4] - t.entry : t.entry - b[4];
  el.innerHTML = `<b>${t.side === "long" ? "Call" : "Put"} ${t.option.strike}</b> from ${tlHM(t.entry_t)} at ${t.option.entry != null ? "$" + num(t.option.entry) : "–"}: ` +
    `SPY <span class="${move >= 0 ? "up" : "down"}">${move >= 0 ? "+" : ""}${num(move)}</span> since the entry`;
}

function tlSetMode(mode) {
  TL.mode = mode;
  tlSaveUi();
  $("#tl-manual").hidden = mode !== "manual";
  tlFillDays();
  if (TL.data) { tlLoadMine(); TL.events = tlEvents(); tlDayTrades(); tlRender(); }
}

function tlGo(k) {
  if (!TL.data) return;
  TL.k = Math.max(0, Math.min(TL.data.bars.length - 1, k));
  tlRender();
}

function tlPlay() {
  if (!TL.data) return;
  if (TL.k >= TL.data.bars.length - 1 && !TL.data.live) TL.k = 0;
  TL.playing = true;
  clearInterval(TL.timer);
  TL.timer = setInterval(() => {
    if (!TL.data || TL.k >= TL.data.bars.length - 1) { if (!TL.data?.live) tlPause(); return; }
    TL.k++; tlRender();
  }, 1000 / TL.speed);
  tlRender();
}

function tlPause() {
  TL.playing = false;
  clearInterval(TL.timer); TL.timer = null;
  if ($("#tl-play")) $("#tl-play").textContent = "▶ Play";
}

function tlJumpTrade(dir) {
  const stops = [...new Set(TL.events.filter((e) => e.trade).map((e) => e.i))].sort((a, b) => a - b);
  const next = dir > 0 ? stops.find((i) => i > TL.k) : stops.reverse().find((i) => i < TL.k);
  if (next != null) tlGo(next);
}

function tlSaveUi() {
  try {
    localStorage.setItem("tl-ui", JSON.stringify({ variant: TL.variant, tf: TL.tf, mode: TL.mode, day: TL.day, speed: TL.speed, follow: TL.follow }));
  } catch { /* private window */ }
}

// put the page back as you left it; returns the day you were on
function tlRestoreUi() {
  let u = {};
  try { u = JSON.parse(localStorage.getItem("tl-ui") || "{}"); } catch { /* none */ }
  const has = (id, v) => v != null && [...$(id).options].some((o) => o.value === String(v));
  if (has("#tl-variant", u.variant)) { TL.variant = u.variant; $("#tl-variant").value = u.variant; }
  if (has("#tl-tf", u.tf)) { TL.tf = u.tf; $("#tl-tf").value = u.tf; }
  if (has("#tl-speed", u.speed)) { TL.speed = Number(u.speed); $("#tl-speed").value = String(u.speed); }
  if (typeof u.follow === "boolean") { TL.follow = u.follow; $("#tl-follow").checked = u.follow; }
  if (u.mode === "manual") { TL.mode = "manual"; $("#tl-mode").value = "manual"; $("#tl-manual").hidden = false; }
  return u.day;
}

function tlSetVariant(v) {
  TL.variant = v;
  tlSaveUi();
  tlFillDays(); tlSummary();
  if (TL.data) { TL.events = tlEvents(); tlDayTrades(); tlRender(); }
}

function tlWire() {
  $("#tl-variant").addEventListener("change", (e) => tlSetVariant(e.target.value));
  $("#tl-tf").addEventListener("change", (e) => { TL.tf = e.target.value; tlFillDays(); tlSummary(); tlLoadDay($("#tl-day").value); });
  $("#tl-mode").addEventListener("change", (e) => tlSetMode(e.target.value));
  $("#tl-buy-call").addEventListener("click", () => tlBuy("long"));
  $("#tl-buy-put").addEventListener("click", () => tlBuy("short"));
  $("#tl-close").addEventListener("click", () => (tlOpenMine() ? tlCloseMine("you") : toast("No open trade to close", true)));
  $("#tl-clear-mine").addEventListener("click", () => {
    if (TL.mine.length && confirm(`Remove your ${TL.mine.length} trade(s) on ${TL.data?.date}, ${TL.tf} candles?`)) { TL.mine = []; tlSaveMine(); }
  });
  $(".tl-manual").addEventListener("mousedown", (e) => { if (e.target.tagName === "BUTTON") e.preventDefault(); });
  // after typing a stop or target, a click on the chart (or Enter) gives the keys back to the player: C, P, X, Space...
  $("#tl-chart").addEventListener("mousedown", () => { if (document.activeElement?.closest?.("#tab-tlsim")) document.activeElement.blur(); });
  for (const id of ["#tl-stop", "#tl-target"]) {
    $(id).addEventListener("keydown", (e) => { if (e.key === "Enter") e.target.blur(); });
  }
  $("#tl-day").addEventListener("change", (e) => tlLoadDay(e.target.value));
  $("#tl-play").addEventListener("click", () => (TL.playing ? tlPause() : tlPlay()));
  $("#tl-back").addEventListener("click", () => { tlPause(); tlGo(TL.k - 1); });
  $("#tl-fwd").addEventListener("click", () => { tlPause(); tlGo(TL.k + 1); });
  $("#tl-start").addEventListener("click", () => { tlPause(); tlGo(0); });
  $("#tl-end").addEventListener("click", () => { tlPause(); tlGo(Infinity); });
  $("#tl-prev").addEventListener("click", () => { tlPause(); tlJumpTrade(-1); });
  $("#tl-next").addEventListener("click", () => { tlPause(); tlJumpTrade(1); });
  $("#tl-speed").addEventListener("change", (e) => { TL.speed = Number(e.target.value); tlSaveUi(); if (TL.playing) tlPlay(); });
  $("#tl-follow").addEventListener("change", (e) => { TL.follow = e.target.checked; tlSaveUi(); tlRender(); });
  $("#tl-scrub").addEventListener("input", (e) => { tlPause(); tlGo(Number(e.target.value)); });
  // the buttons don't keep the keyboard's focus, so Space after a click plays or pauses once, not twice
  $(".tl-player").addEventListener("mousedown", (e) => e.preventDefault());
  document.addEventListener("keydown", (e) => {
    if (activeTab() !== "tlsim" || e.target.closest?.("input, select, textarea")) return;
    if (e.key === " ") { e.preventDefault(); TL.playing ? tlPause() : tlPlay(); }
    else if (e.key === "ArrowRight") { e.preventDefault(); tlPause(); tlGo(TL.k + (e.shiftKey ? 10 : 1)); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); tlPause(); tlGo(TL.k - (e.shiftKey ? 10 : 1)); }
    else if (e.key === "Home") { tlPause(); tlGo(0); }
    else if (e.key === "End") { tlPause(); tlGo(Infinity); }
    else if (TL.mode === "manual" && !e.metaKey && !e.ctrlKey && (e.key === "c" || e.key === "C")) tlBuy("long");
    else if (TL.mode === "manual" && !e.metaKey && !e.ctrlKey && (e.key === "p" || e.key === "P")) tlBuy("short");
    else if (TL.mode === "manual" && !e.metaKey && !e.ctrlKey && (e.key === "x" || e.key === "X")) tlCloseMine("you");
  });
}

loaders.tlsim = () => { tlInit().catch((e) => { $("#tl-note").textContent = e.message; }); };
if (activeTab() === "tlsim") loaders.tlsim();
