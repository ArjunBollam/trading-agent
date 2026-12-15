"use strict";

// The AI desk tab: whether the bigger charts are with or against a trade (paperbot/htf.py, paperbot/desk.py), and an AI
// trade plan built from those levels and facts and checked by code (paperbot/agents/plan_graph.py, a LangGraph graph).
// A separate tab: it reads the same candles, lines and positions as the others and changes none of them. Every price and
// sentence shown here is the code's; the AI only chooses among the IDs it was given. Information only.

const DESK = {
  wired: false, data: null, timer: null, runTimer: null, posTimer: null, tick: null,
  symbol: localStorage.getItem("desk-symbol") || "SPY",
  mode: localStorage.getItem("desk-mode") || "day",
  dir: localStorage.getItem("desk-dir") || "either",
  running: null, // the id of a plan run still going
  charts: {}, chartKey: "", ranges: {}, watchData: null, // the timeframe charts (deskCharts) and the zoom you left each at
};
const DESK_VERDICT = { bullish: "bull", bearish: "bear", mixed: "", "no data": "" };
const DESK_BADGE = { bull: "up", bear: "down" };
const DESK_STATUS = { clear: ["Clear", "bull"], caution: ["Caution", "warn"], against: ["Against", "bear"] };
const deskBadge = (cls) => DESK_BADGE[cls] || cls;

function deskStart() {
  deskWire();
  deskLive();
  deskAudit();
  deskLoad();
  deskPositions();
  deskRuns();
  deskWatch();
}

function deskSeg(id, value) {
  $$(`#${id} button`).forEach((b) => b.classList.toggle("on", b.dataset.v === value));
}

function deskWire() {
  if (DESK.wired) return;
  DESK.wired = true;
  deskSeg("desk-mode", DESK.mode);
  deskSeg("desk-dir", DESK.dir);
  $("#desk-mode").addEventListener("click", (e) => {
    const v = e.target.closest("button")?.dataset.v;
    if (!v || v === DESK.mode) return;
    DESK.mode = v;
    localStorage.setItem("desk-mode", v);
    deskSeg("desk-mode", v);
    deskLoad();
    deskPositions();
    deskRuns();
  });
  $("#desk-dir").addEventListener("click", (e) => {
    const v = e.target.closest("button")?.dataset.v;
    if (!v) return;
    DESK.dir = v;
    localStorage.setItem("desk-dir", v);
    deskSeg("desk-dir", v);
    if (DESK.data) deskRender();
  });
  $("#desk-symbol").addEventListener("change", (e) => {
    DESK.symbol = e.target.value;
    localStorage.setItem("desk-symbol", DESK.symbol);
    deskLiveFollow();
    deskAudit();
    deskLoad();
    deskRuns();
  });
  $("#desk-plan").addEventListener("click", deskAskPlan);
  $("#desk-watch").addEventListener("change", async (e) => {
    const k = e.target.dataset.watch;
    if (!k) return;
    try {
      await api("/api/desk/watch", { body: { [k]: e.target.checked } });
      toast(`Background ${k === "ai" ? "AI checks" : "watch"} ${e.target.checked ? "on" : "off"}`);
    } catch (err) {
      toast(err.message, true);
    }
    deskWatch();
  });
  $("#desk-card").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-choice]");
    if (!b) return;
    try {
      await api("/api/desk/decide", { body: { id: b.dataset.id, choice: b.dataset.choice } });
      toast(b.dataset.choice === "took" ? "Recorded: you took it" : "Recorded: you passed");
    } catch (err) {
      toast(err.message, true);
    }
    deskRuns();
  });
}

async function deskLoad() {
  clearTimeout(DESK.timer);
  $("#desk-status").textContent = "Reading the charts…";
  try {
    const q = `symbol=${encodeURIComponent(DESK.symbol)}&mode=${DESK.mode}&charts=1`;
    DESK.data = await api(`/api/desk?${q}`);
    $("#desk-status").textContent = "";
    deskSymbols();
    deskRender();
  } catch (e) {
    $("#desk-status").textContent = "Couldn't load: " + e.message;
  }
  if (activeTab() === "desk") DESK.timer = setTimeout(deskLoad, 60000);
}

function deskSymbols() {
  const sel = $("#desk-symbol");
  const syms = [...new Set([DESK.symbol, ...(DESK.data?.symbols || [])])];
  if (sel.dataset.list === syms.join(",")) return;
  sel.dataset.list = syms.join(",");
  sel.innerHTML = syms.map((s) => `<option${s === DESK.symbol ? " selected" : ""}>${esc(s)}</option>`).join("");
}

const deskLean = (x) => (x > 0 ? '<span class="up">▲</span>' : x < 0 ? '<span class="down">▼</span>' : '<span class="faint">•</span>');
const deskDirName = (d) => (d === "up" ? "up (call)" : "down (put)");

function deskAlign(a) {
  const [word, cls] = DESK_STATUS[a.status] || [a.status, ""];
  const rows = a.conflicts.map((c) =>
    `<li><b class="${c.major ? "down" : "warn-text"}">${c.major ? "Major" : "Minor"}</b> ${esc(c.text)} <span class="faint">${esc(c.id)}</span></li>`).join("");
  const room = a.room ? `<div class="small muted">Nearest level ahead: <b>${num(a.room.price)}</b> ${esc(a.room.text)}, ${num(a.room.points)} away${a.room.atr != null ? ` (${num(a.room.atr)} of a ${esc(a.room.tf)} ATR)` : ""}</div>` : "";
  return `<div class="desk-align ${cls}"><div class="desk-align-head">If you go <b>${deskDirName(a.direction)}</b>: <span class="psy-badge ${deskBadge(cls)}">${word}</span></div>
    ${rows ? `<ul class="desk-list">${rows}</ul>` : '<div class="small muted">No bigger timeframe is against it.</div>'}${room}</div>`;
}

function deskRender() {
  const s = DESK.data.snapshot;
  deskChartsDrop(`${s.symbol}|${s.mode}`);
  const open = s.open ? "market open" : "market closed: the last closed candles";
  $("#desk-meta").innerHTML = `<b>${esc(s.symbol)}</b> ${num(s.price)} as of ${when(s.price_t)} ET · ${esc(s.mode_label)} · ${open} · read ${when(s.at)} ET`;
  const dirs = DESK.dir === "either" ? ["up", "down"] : [DESK.dir];
  const align = dirs.map((d) => deskAlign(s.alignment[d])).join("");
  const frames = s.frames.map((f) => {
    const trade = s.trade_frames.includes(f.tf);
    const facts = f.facts.map((x) => `<li>${deskLean(x.lean)} ${esc(x.text)} <span class="faint">${esc(x.id)}</span></li>`).join("");
    return `<div class="desk-frame ${DESK_VERDICT[f.verdict] || ""}">
      <div class="desk-frame-head"><b>${esc(f.tf)}</b> <span class="psy-badge ${deskBadge(DESK_VERDICT[f.verdict] || "")}">${esc(f.verdict)}</span>
        <span class="small muted">score ${f.score > 0 ? "+" : ""}${f.score} · ${f.candles} closed candles${f.last ? ` · last ${["1D", "1W"].includes(f.tf) ? etDate(f.last) : when(f.last)}` : ""}${trade ? " · trade chart" : ""}</span></div>
      ${s.charts ? `<div class="desk-chart" id="desk-chart-${esc(f.tf)}"></div><div class="desk-chart-info small muted" id="desk-chart-info-${esc(f.tf)}">${deskLegend(trade)}</div>` : ""}
      <ul class="desk-list">${facts}</ul></div>`;
  }).join("");
  const lv = s.levels.map((l) => {
    const gap = l.price - s.price;
    return `<tr><td class="num">${num(l.price)}</td><td class="num ${gap >= 0 ? "up" : "down"}">${gap >= 0 ? "+" : ""}${num(gap)}</td>
      <td>${esc(l.tf)}</td><td>${esc(l.text)}</td><td class="faint">${esc(l.id)}</td></tr>`;
  });
  const at = s.levels.findIndex((l) => l.price < s.price);
  if (at >= 0) lv.splice(at, 0, `<tr class="desk-now"><td class="num"><b>${num(s.price)}</b></td><td></td><td></td><td><b>price now</b></td><td></td></tr>`);
  $("#desk-main").innerHTML = `
    <div class="panel"><div class="panel-head"><h3>Bigger timeframes vs your trade</h3>
      <span class="small muted">A conflict is major when a bigger timeframe's structure points the other way, or its swing point, prior high/low or line is in the way within one 1-hour ATR (day trade) or half a daily ATR (swing). Backtest, 60 SPY sessions (Sep 18-Dec 11): plans marked Against did no worse than Clear ones, so treat this as context, not an exit signal.</span></div>
      <div class="desk-aligns">${align}</div></div>
    <div class="panel"><div class="panel-head"><h3>Timeframes</h3>
      <span class="small muted">Verdict: structure counts 2; price vs 50 EMA, 20 EMA slope, smart-money swing bias and a QQE signal in the last 20 candles count 1 each. +3 or more bullish, −3 or less bearish.</span></div>
      ${deskScores(s)}
      <div class="desk-frames">${frames}</div></div>
    <div class="panel"><div class="panel-head"><h3>Levels</h3><span class="small muted">From closed candles; distance from price now</span></div>
      <div class="table-wrap"><table class="desk-levels"><thead><tr><th>Price</th><th>Away</th><th>Chart</th><th>What</th><th>ID</th></tr></thead>
      <tbody>${lv.join("")}</tbody></table></div></div>`;
  deskCard();
  deskCharts();
}

// ---- pictures: the score strip and one chart a timeframe, drawn only from what the code worked out ----

const DESK_MAX_SCORE = 6; // structure 2 + 50 EMA, 20 EMA slope, smart money, QQE 1 each
const DESK_SHOW = { "1W": 104, "1D": 120, "4h": 80, "1h": 90, "15m": 70, "5m": 80 }; // candles in view at first
const DESK_C = { up: "#22c55e", down: "#ef4444", ema20: "#f59e0b", ema50: "#60a5fa", now: "#e5e7eb", line: "#a78bfa",
  high: "rgba(239,68,68,.75)", low: "rgba(34,197,94,.75)", close: "rgba(138,147,163,.8)",
  entry: "#38bdf8", stop: "#f87171", target: "#4ade80" };

function deskScores(s) {
  // each timeframe's score on one scale, -6 to +6, with the ±3 lines where the verdict turns bullish or bearish
  const W = 640, rowH = 22, left = 44, right = 120, mid = left + (W - left - right) / 2, half = (W - left - right) / 2;
  const x = (v) => mid + (Math.max(-DESK_MAX_SCORE, Math.min(DESK_MAX_SCORE, v)) / DESK_MAX_SCORE) * half;
  const H = s.frames.length * rowH + 22;
  const rows = s.frames.map((f, i) => {
    const y = 4 + i * rowH, v = f.score || 0, cls = DESK_VERDICT[f.verdict];
    const color = cls === "bull" ? DESK_C.up : cls === "bear" ? DESK_C.down : "#8a93a3";
    const x0 = Math.min(mid, x(v)), w = Math.max(2, Math.abs(x(v) - mid));
    const trade = s.trade_frames.includes(f.tf);
    return `<text x="${left - 8}" y="${y + 14}" text-anchor="end" class="desk-svg-tf">${esc(f.tf)}${trade ? "*" : ""}</text>
      <rect x="${x0}" y="${y + 4}" width="${w}" height="${rowH - 8}" rx="2" fill="${color}" opacity="${f.verdict === "no data" ? 0.25 : 0.85}"><title>${esc(f.tf)} score ${v > 0 ? "+" : ""}${v}: ${esc(f.verdict)}</title></rect>
      <text x="${W - right + 10}" y="${y + 14}" class="desk-svg-v" style="fill:${color}">${v > 0 ? "+" : ""}${v} ${esc(f.verdict)}</text>`;
  }).join("");
  const tick = (v, label) => `<line x1="${x(v)}" x2="${x(v)}" y1="2" y2="${H - 16}" class="${v === 0 ? "desk-svg-zero" : "desk-svg-gate"}"/>
    <text x="${x(v)}" y="${H - 3}" text-anchor="middle" class="desk-svg-ax">${label}</text>`;
  return `<div class="desk-scores"><svg viewBox="0 0 ${W} ${H}" width="100%" style="max-width:${W}px" role="img" aria-label="Score of each timeframe">
    ${tick(-6, "−6")}${tick(-3, "−3 bearish")}${tick(0, "0")}${tick(3, "+3 bullish")}${tick(6, "+6")}${rows}</svg>
    <div class="small faint">Each timeframe's score from its closed candles (* = the trade charts). Past a dashed line the verdict is bullish or bearish.</div></div>`;
}

function deskLegend(trade) {
  return `<span style="color:${DESK_C.ema20}">━ 20 EMA</span> · <span style="color:${DESK_C.ema50}">━ 50 EMA</span> ·
    <span style="color:${DESK_C.now}">━ now</span> · dashed: levels by ID · H/L: the swing points the structure fact compares${trade ? ` · <span style="color:${DESK_C.entry}">thick: plan entry/stop/target</span>` : ""}`;
}

const deskET = (t, withTime) => new Date(t * 1000).toLocaleString("en-US", withTime
  ? { timeZone: ET, month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }
  : { timeZone: ET, month: "short", day: "numeric", year: "numeric" });
const deskTick = (t) => new Date(t * 1000).toLocaleString("en-US", { timeZone: ET, month: "short", day: "numeric" });
const deskYear = (t) => new Date(t * 1000).toLocaleString("en-US", { timeZone: ET, year: "numeric" });
const deskHM = (t) => new Date(t * 1000).toLocaleTimeString("en-US", { timeZone: ET, hour: "2-digit", minute: "2-digit", hour12: false });

function deskChartsDrop(key) {
  // keep the zoom you left each chart at while the symbol and mode stay the same; a new symbol or mode starts fresh
  for (const [tf, c] of Object.entries(DESK.charts)) {
    if (DESK.chartKey === key) {
      try { DESK.ranges[tf] = c.chart.timeScale().getVisibleLogicalRange(); } catch { /* removed */ }
    }
    try { c.chart.remove(); } catch { /* already gone */ }
  }
  if (DESK.chartKey !== key) DESK.ranges = {};
  DESK.charts = {};
  DESK.chartKey = key;
}

async function deskCharts() {
  const s = DESK.data?.snapshot;
  if (!s?.charts) return;
  try {
    await loadChartLibrary();
  } catch (e) {
    $$("#tab-desk .desk-chart").forEach((el) => { el.innerHTML = `<p class="small err-text">Charts: ${esc(e.message)}</p>`; });
    return;
  }
  if (DESK.data?.snapshot !== s) return; // a newer read came in while the library loaded
  for (const f of s.frames) {
    const box = $(`#desk-chart-${CSS.escape(f.tf)}`), data = s.charts[f.tf];
    if (!box || !data || !data.candles.length) continue;
    DESK.charts[f.tf] = deskChart(box, f, data, s);
  }
  deskChartPlans();
}

function deskChart(box, f, data, s) {
  const daily = f.tf === "1D" || f.tf === "1W";
  const chart = LightweightCharts.createChart(box, {
    autoSize: true,
    layout: { background: { type: "solid", color: "#12161d" }, textColor: "#8a93a3", fontSize: 10 },
    grid: { vertLines: { color: "#1a2029" }, horzLines: { color: "#1a2029" } },
    rightPriceScale: { borderColor: "#232a36", minimumWidth: 62, scaleMargins: { top: 0.08, bottom: 0.08 } },
    timeScale: { borderColor: "#232a36", timeVisible: !daily, secondsVisible: false, rightOffset: 3,
      tickMarkFormatter: (t, type) => (type === 0 ? deskYear(t) : type <= 2 || daily ? deskTick(t) : deskHM(t)) },
    localization: { timeFormatter: (t) => deskET(t, !daily) },
    crosshair: { mode: 0 },
    handleScroll: { mouseWheel: false, pressedMouseMove: true }, // the page scrolls with the wheel; drag to pan
    handleScale: { mouseWheel: false, pinch: true, axisPressedMouseMove: true },
  });
  const candles = chart.addCandlestickSeries({ upColor: DESK_C.up, downColor: DESK_C.down, borderVisible: false,
    wickUpColor: DESK_C.up, wickDownColor: DESK_C.down, priceLineVisible: false, lastValueVisible: false });
  candles.setData(data.candles.map((c) => ({ time: c.t, open: c.o, high: c.h, low: c.l, close: c.c })));
  const line = (pts, color, width, style = 0) => {
    const ser = chart.addLineSeries({ color, lineWidth: width, lineStyle: style, priceLineVisible: false, lastValueVisible: false,
      crosshairMarkerVisible: false });
    ser.setData(pts.map((p) => ({ time: p.t, value: p.v })));
    return ser;
  };
  line(data.ema20, DESK_C.ema20, 1);
  line(data.ema50, DESK_C.ema50, 1.5);
  for (const ln of data.lines || []) line(ln.points, DESK_C.line, 1, 2);
  const word = (w) => (/^(HH|HL)$/.test(w) ? DESK_C.up : /^(LH|LL)$/.test(w) ? DESK_C.down : "#cbd5e1");
  candles.setMarkers(data.marks.map((m) => {
    const parts = m.text.split(" · ");
    return { time: m.t, position: m.side === "low" ? "belowBar" : "aboveBar", shape: "circle", size: 0.6,
      color: parts.length === 1 ? word(parts[0]) : "#cbd5e1", text: m.text };
  }));
  for (const lv of data.levels) {
    const color = /high/.test(lv.kind) ? DESK_C.high : /low/.test(lv.kind) ? DESK_C.low : DESK_C.close;
    candles.createPriceLine({ price: lv.price, color, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: lv.id });
  }
  candles.createPriceLine({ price: s.price, color: DESK_C.now, lineWidth: 1, lineStyle: 0, axisLabelVisible: true, title: "now" });
  const n = data.candles.length, saved = DESK.ranges[f.tf];
  chart.timeScale().setVisibleLogicalRange(saved || { from: Math.max(0, n - (DESK_SHOW[f.tf] || 80)), to: n + 2 });
  // hover: the candle's prices and, on a marked candle, what the mark stands for
  const marks = Object.fromEntries(data.marks.map((m) => [m.t, m]));
  const info = $(`#desk-chart-info-${CSS.escape(f.tf)}`);
  const legend = info ? info.innerHTML : "";
  chart.subscribeCrosshairMove((p) => {
    if (!info) return;
    const bar = p && p.time != null ? p.seriesData.get(candles) : null;
    if (!bar) { info.innerHTML = legend; return; }
    const m = marks[p.time];
    info.innerHTML = `${esc(f.tf)} ${esc(deskET(p.time, !daily))}${daily ? "" : " ET"} · O ${num(bar.open)} H ${num(bar.high)} L ${num(bar.low)} C ${num(bar.close)}`
      + (m ? ` · <b>${esc(m.text)}</b>: ${esc(m.detail)}` : "");
  });
  return { chart, candles, trade: s.trade_frames.includes(f.tf), plan: [] };
}

function deskPlanLines(s) {
  // the plan you took today on this symbol and mode (still followed, or how it ended), else the plan card shown
  const today = new Date().toLocaleDateString("en-US", { timeZone: ET });
  const took = (DESK.watchData?.plans || []).find((p) => p.symbol === s.symbol && p.mode === s.mode
    && (!p.done || new Date(p.took * 1000).toLocaleDateString("en-US", { timeZone: ET }) === today));
  const run = (DESK.runs || []).find((x) => x.symbol === s.symbol && x.mode === s.mode && x.card?.status === "plan");
  const ended = took?.done ? { stop: " (hit)", target: " (reached)", time: " (time up)" }[took.done] || ` (${took.done})` : "";
  const lines = took
    ? [["your plan entry" + (took.done ? " (ended)" : ""), took.entry, DESK_C.entry], ["your plan stop" + (took.done === "stop" ? ended : ""), took.stop, DESK_C.stop],
      ["your plan target" + (took.done === "target" ? ended : ""), took.target, DESK_C.target]]
    : run ? [["AI plan entry", run.card.entry?.price, DESK_C.entry], ["AI plan stop", run.card.stop?.price, DESK_C.stop],
      ["AI plan target", run.card.target?.price, DESK_C.target]] : [];
  return lines.filter(([, price]) => price != null);
}

function deskChartPlans() {
  // on the timeframe charts: the trade charts only
  const s = DESK.data?.snapshot;
  if (!s) return;
  const lines = deskPlanLines(s);
  deskLiveLines();
  for (const c of Object.values(DESK.charts)) {
    for (const pl of c.plan) { try { c.candles.removePriceLine(pl); } catch { /* gone */ } }
    c.plan = [];
    if (!c.trade) continue;
    for (const [title, price, color] of lines) {
      c.plan.push(c.candles.createPriceLine({ price, color, lineWidth: 2, lineStyle: 0, axisLabelVisible: true, title }));
    }
  }
}

async function deskAskPlan() {
  const btn = $("#desk-plan");
  btn.disabled = true;
  try {
    const r = await api("/api/desk/plan", { body: { symbol: DESK.symbol, mode: DESK.mode, direction: DESK.dir } });
    DESK.running = r.id;
    $("#desk-status").innerHTML = '<span class="psy-spin"></span> The AI is planning; code checks each answer…';
  } catch (e) {
    toast(e.message, true);
  }
  btn.disabled = false;
  deskRuns();
}

async function deskRuns() {
  clearTimeout(DESK.runTimer);
  try {
    const r = await api("/api/desk/runs");
    DESK.runs = r.runs || [];
    DESK.decisions = r.decisions || [];
  } catch {
    DESK.runs = DESK.runs || [];
  }
  const going = DESK.runs.find((x) => x.status === "running");
  if (!going && DESK.running) {
    DESK.running = null;
    $("#desk-status").textContent = "";
  }
  deskCard();
  deskHistory();
  deskChartPlans();
  if (activeTab() === "desk") DESK.runTimer = setTimeout(deskRuns, going ? 1500 : 15000);
}

function deskLevel(l) {
  if (!l) return "–";
  return l.id === "NOW" ? `<b>${num(l.price)}</b>` : `<b>${num(l.price)}</b> <span class="small">${esc(l.text)}</span>`;
}
const deskLeft = (s) => (s >= 60 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s` : `${s} s`);

function deskCard() {
  const el = $("#desk-card");
  const run = (DESK.runs || []).find((x) => x.symbol === DESK.symbol && x.mode === DESK.mode);
  clearInterval(DESK.tick);
  if (!run) {
    el.innerHTML = `<div class="panel"><h3>AI trade plan</h3><p class="small muted">Press <b>Ask AI for a plan</b>. The AI may only pick entry, stop and
      target from the levels on the left and cite the facts by ID; code checks the order of the prices, reward:risk of 1.5 or more, the time limit,
      that every fact it cites leans its way, and that every major bigger-timeframe conflict is admitted. A failed answer goes back to it, twice at most.</p></div>`;
    return;
  }
  const c = run.card || {};
  const head = `<div class="panel-head"><h3>AI trade plan · ${esc(run.symbol)}</h3><span class="small muted">${when(run.started)} ET</span></div>`;
  const ai = c.ai ? `<div class="small faint">${esc(c.ai.provider)} ${esc(c.ai.model)} · ${c.attempts} answer${c.attempts === 1 ? "" : "s"} · ${c.ai.tokens} tokens</div>` : "";
  let body;
  if (run.status === "running") {
    body = '<p><span class="psy-spin"></span> Planning…</p>';
  } else if (c.status === "plan") {
    const dec = run.decision;
    const left = Math.max(0, Math.round(c.expires - Date.now() / 1000));
    const buttons = run.status === "waiting" && left > 0
      ? `<div class="desk-choice"><button class="primary" data-choice="took" data-id="${esc(run.id)}">Took it</button>
         <button data-choice="pass" data-id="${esc(run.id)}">Pass</button><span class="small muted" id="desk-left">good for ${deskLeft(left)}</span></div>`
      : dec ? `<div class="small">You answered <b>${dec.choice === "took" ? "Took it" : "Pass"}</b> at ${when(dec.at)} ET${dec.price ? `, price ${num(dec.price)} (${num(dec.drift_pct, 2)}% from the plan)` : ""}${dec.expired ? ", after the card ran out" : ""}${dec.stale ? "; price had moved more than 0.3%" : ""}.</div>`
        : '<div class="small muted">This card ran out without an answer.</div>';
    const cites = (xs) => xs.map((x) => `<li>${esc(x.text)} <span class="faint">${esc(x.id)}</span></li>`).join("") || '<li class="muted">none</li>';
    const trig = { now: "at the price now", break: "on a close through it", hold: "on a test that holds" }[c.entry?.trigger] || "";
    body = `<div class="desk-plan ${c.direction === "up" ? "bull" : "bear"}">
      <div class="desk-plan-dir">${c.direction === "up" ? "▲ Up (call)" : "▼ Down (put)"} · reward:risk <b>${num(c.rr)}</b> · ends ${when(c.until)} ET</div>
      <table class="desk-plan-t"><tr><td>Entry</td><td>${deskLevel(c.entry)} <span class="small muted">${trig}</span></td></tr>
        <tr><td>Stop</td><td>${deskLevel(c.stop)}</td></tr><tr><td>Target</td><td>${deskLevel(c.target)}</td></tr>
        <tr><td>Time limit</td><td>${c.time_limit} ${esc(c.time_unit)}</td></tr></table>
      <div class="small"><b>For it</b><ul class="desk-list">${cites(c.support || [])}</ul>
      <b>Against it</b><ul class="desk-list">${cites(c.against || [])}</ul></div>
      ${c.open === false ? `<div class="small warn-text">Made while the market was closed, from the last price (${when(c.price_t)} ET): "now" means at the next open, so check the price first.</div>` : ""}
      ${buttons}<div class="small faint">Price when planned ${num(c.price)}. The prices and text are the code's; the AI chose which.</div></div>`;
    if (run.status === "waiting" && left > 0) {
      DESK.tick = setInterval(() => {
        const s = Math.max(0, Math.round(c.expires - Date.now() / 1000));
        const t = $("#desk-left");
        if (t) t.textContent = s ? `good for ${deskLeft(s)}` : "ran out";
        if (!s) { clearInterval(DESK.tick); deskCard(); }
      }, 1000);
    }
  } else if (c.status === "no_trade") {
    body = `<p><b>No trade.</b> The AI found no plan that passes the rules, because:</p>
      <ul class="desk-list">${(c.reasons || []).map((x) => `<li>${esc(x.text)} <span class="faint">${esc(x.id)}</span></li>`).join("")}</ul>`;
  } else if (c.status === "failed") {
    body = `<p><b>No plan passed the checks</b> after ${c.attempts} answers. The last one failed on:</p>
      <ul class="desk-list">${(c.errors || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  } else if (c.status === "ai_unavailable") {
    body = `<p class="warn-text"><b>The AI couldn't answer:</b> ${esc(c.error)}</p>${(c.errors || []).length ? `<p class="small">Its last answer had failed on:</p><ul class="desk-list small">${c.errors.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
      <p class="small muted">The timeframe facts and levels on the left are code only and still current.</p>`;
  } else {
    body = `<p class="err-text">${esc(c.error || "Something went wrong.")}</p>`;
  }
  el.innerHTML = `<div class="panel">${head}${body}${ai}</div>`;
}

async function deskPositions() {
  clearTimeout(DESK.posTimer);
  const el = $("#desk-positions");
  try {
    const r = await api(`/api/desk/positions?mode=${DESK.mode}`);
    const rows = (r.positions || []).map((p) => {
      if (p.error) return `<li>${esc(p.position)}: <span class="err-text">${esc(p.error)}</span></li>`;
      const [word, cls] = DESK_STATUS[p.alignment.status] || [p.alignment.status, ""];
      const majors = p.alignment.conflicts.filter((c) => c.major).map((c) => esc(c.text)).join("; ");
      return `<li><b>${esc(p.position)}</b> (${deskDirName(p.direction)}) <span class="psy-badge ${deskBadge(cls)}">${word}</span>${majors ? `<div class="small">${majors}</div>` : ""}</li>`;
    }).join("");
    el.innerHTML = `<div class="panel"><h3>Your positions vs the bigger timeframes</h3>
      ${rows ? `<ul class="desk-list">${rows}</ul>` : '<p class="small muted">No positions: the position guard has none, or hasn\'t updated in the last 10 minutes (it runs while you hold positions).</p>'}</div>`;
  } catch (e) {
    el.innerHTML = `<div class="panel small err-text">Positions: ${esc(e.message)}</div>`;
  }
  if (activeTab() === "desk") DESK.posTimer = setTimeout(deskPositions, 60000);
}

function deskHistory() {
  const name = { plan: "plan", no_trade: "no trade", failed: "failed checks", ai_unavailable: "AI unavailable", error: "error" };
  const rows = (DESK.runs || []).slice(0, 12).map((r) => {
    const c = r.card || {};
    const dec = r.decision ? ` · ${r.decision.choice === "took" ? "took it" : "passed"}` : r.status === "waiting" ? " · waiting" : "";
    return `<li><span class="faint">${when(r.started)}</span> ${esc(r.symbol)} ${r.mode === "day" ? "day" : "swing"} · ${r.status === "running" ? "running" : esc(name[c.status] || c.status || "")}${c.status === "plan" ? ` ${c.direction} R:R ${num(c.rr)}` : ""}${dec}</li>`;
  }).join("");
  $("#desk-runs").innerHTML = `<div class="panel"><h3>Plans this session</h3>${rows ? `<ul class="desk-list small">${rows}</ul>` : '<p class="small muted">None yet. Every run and your answers are also kept in logs/desk/.</p>'}</div>`;
}

// the background watch (paperbot/desk_watch.py): runs in the web service whether or not this tab is open
async function deskWatch() {
  clearTimeout(DESK.watchTimer);
  const el = $("#desk-watch");
  try {
    const w = await api("/api/desk/watch");
    DESK.watchData = w;
    deskChartPlans();
    const on = w.settings.enabled, ai = w.settings.ai;
    const pos = Object.entries(w.positions || {}).map(([k, p]) => {
      const [word, cls] = DESK_STATUS[p.status] || [p.status || "–", ""];
      return `<li><b>${esc(k)}</b> <span class="psy-badge ${deskBadge(cls)}">${esc(word)}</span>
        <span class="small muted">${p.mode === "day" ? "day trade" : "swing"} · checked ${when(p.checked)} ET at ${num(p.price)}</span>
        ${p.ai_error ? `<div class="small warn-text">AI check: ${esc(p.ai_error)}</div>` : ""}</li>`;
    }).join("");
    const plans = (w.plans || []).slice(0, 5).map((p) => `<li>${esc(p.symbol)} ${p.direction === "up" ? "call/long" : "put/short"}: stop ${num(p.stop)},
      target ${num(p.target)}, until ${p.until ? when(p.until) : "–"} ET · <b>${p.done ? ({ stop: "stop hit", target: "target reached", time: "time limit ended" }[p.done] || p.done) : "following"}</b></li>`).join("");
    const log = (w.log || []).slice(0, 12).map((r) => `<li><span class="faint">${when(r.at)}</span> ${esc(r.text)}</li>`).join("");
    el.innerHTML = `<div class="panel"><div class="panel-head"><h3>Background watch</h3>
        <span class="small muted">${w.checked ? `last check ${when(w.checked)} ET` : "no check yet"}</span></div>
      <label class="small"><input type="checkbox" data-watch="enabled"${on ? " checked" : ""}> Watch my positions every ${w.every_minutes} min of regular hours and alert my phone on changes</label><br>
      <label class="small"><input type="checkbox" data-watch="ai"${ai ? " checked" : ""}> Ask the AI on a guard EXIT / Against you or a turn against (${(w.ai && w.ai.count) || 0} of ${w.ai_daily} today)</label>
      <p class="small muted">Runs in the background even with this tab closed. Code checks the bigger charts and the plans you took (Took it); the AI only picks a verdict that code checks.</p>
      ${pos ? `<ul class="desk-list">${pos}</ul>` : '<p class="small muted">No positions right now (from the position guard, while it is running).</p>'}
      ${plans ? `<b class="small">Plans you took</b><ul class="desk-list small">${plans}</ul>` : ""}
      ${log ? `<b class="small">Its alerts</b><ul class="desk-list small">${log}</ul>` : ""}</div>`;
  } catch (e) {
    el.innerHTML = `<div class="panel small err-text">Background watch: ${esc(e.message)}</div>`;
  }
  if (activeTab() === "desk") DESK.watchTimer = setTimeout(deskWatch, 30000);
}


// ---- Live charts: the Charts tab itself, in a frame (/desk-charts) at the top of this tab ----
// Everything the Charts tab has (intervals, chart types, indicators, signals, lines and drawing, positions, replay, the
// watchlist and symbol lookup) updating live as it does there, next to the plan card and the background watch. The frame
// keeps its own saved layout (server.py DESK_EMBED), so the Charts tab stays as you left it; it is unloaded while you
// are on another tab, so the two never both refresh at once. On its charts of this tab's symbol it adds the plan's
// entry, stop and target and, if you switch them on, this tab's levels by ID.

const DESK_LIVE = {
  wired: false, timer: null, follow: null, keys: new WeakMap(),
  open: localStorage.getItem("desk-live-open") !== "0",
  height: Math.max(320, Number(localStorage.getItem("desk-live-h")) || 640),
  opt: { follow: localStorage.getItem("desk-live-follow") !== "0", plan: localStorage.getItem("desk-live-plan") !== "0",
    levels: localStorage.getItem("desk-live-levels") === "1" },
};
const DESK_LIVE_SKIP = new Set(["ema20", "ema50", "vwap", "line"]); // not flat, or drawn by the Charts tab itself

function deskLive() {
  const el = $("#desk-live");
  if (!el) return;
  if (!DESK_LIVE.wired) {
    DESK_LIVE.wired = true;
    const box = (k, label, title) => `<label class="small" title="${title}"><input type="checkbox" data-live="${k}"${DESK_LIVE.opt[k] ? " checked" : ""}> ${label}</label>`;
    el.innerHTML = `<div class="panel desk-live">
      <div class="panel-head"><h3>Live charts</h3>
        <span class="small muted">The Charts tab itself, updating live: every interval, chart type, indicator, signal, line, position mark and
          the symbol lookup. Its layout here is its own, so the Charts tab stays as you left it.</span></div>
      <div class="desk-live-bar">
        ${box("follow", "Follow this tab's symbol", "When you pick a symbol above, the selected chart switches to it")}
        ${box("plan", "Plan lines", "Your plan's entry, stop and target (the one you took today, else the AI's card) on charts of this symbol")}
        ${box("levels", "AI desk levels", "This tab's levels (swing highs and lows, prior day and week high, low and close, high and low of day) by ID on charts of this symbol")}
        <span class="small faint" id="desk-live-note"></span>
        <button type="button" class="small" id="desk-live-toggle">${DESK_LIVE.open ? "Hide" : "Show"}</button>
      </div>
      <div class="desk-live-box" id="desk-live-box" style="height:${DESK_LIVE.height}px"${DESK_LIVE.open ? "" : " hidden"}>
        <iframe id="desk-live-frame" title="Live charts" src="about:blank"></iframe></div>
      <div class="small faint">Drag the bottom edge to make it taller or shorter. Lines you draw here are the same lines as on the Charts tab.</div></div>`;
    $("#desk-live-toggle").addEventListener("click", () => {
      DESK_LIVE.open = !DESK_LIVE.open;
      localStorage.setItem("desk-live-open", DESK_LIVE.open ? "1" : "0");
      $("#desk-live-box").hidden = !DESK_LIVE.open;
      $("#desk-live-toggle").textContent = DESK_LIVE.open ? "Hide" : "Show";
      deskLiveLoad();
    });
    el.addEventListener("change", (e) => {
      const k = e.target.dataset.live;
      if (!k) return;
      DESK_LIVE.opt[k] = e.target.checked;
      localStorage.setItem(`desk-live-${k}`, e.target.checked ? "1" : "0");
      if (k === "follow" && e.target.checked) deskLiveFollow(true);
      deskLiveLines(true);
    });
    // the height you drag it to, kept
    if ("ResizeObserver" in window) {
      let t = null;
      new ResizeObserver(() => {
        const h = $("#desk-live-box").offsetHeight;
        if (!h) return;
        clearTimeout(t);
        t = setTimeout(() => { DESK_LIVE.height = h; localStorage.setItem("desk-live-h", String(h)); }, 400);
      }).observe($("#desk-live-box"));
    }
    // unloaded while another tab is open: the Charts tab and this copy never both refresh every few seconds
    new MutationObserver(deskLiveLoad).observe($("#tab-desk"), { attributes: true, attributeFilter: ["class"] });
    $("#desk-live-frame").addEventListener("load", () => { DESK_LIVE.follow = null; deskLiveFollow(); deskLiveLines(true); });
  }
  deskLiveLoad();
}

function deskLiveLoad() {
  const f = $("#desk-live-frame");
  if (!f) return;
  const want = DESK_LIVE.open && $("#tab-desk").classList.contains("active");
  const loaded = f.getAttribute("src") !== "about:blank";
  if (want && !loaded) f.setAttribute("src", "/desk-charts#charts");
  if (!want && loaded) f.setAttribute("src", "about:blank");
  clearInterval(DESK_LIVE.timer);
  if (want) DESK_LIVE.timer = setInterval(() => { deskLiveFollow(); deskLiveLines(); }, 2000);
}

function deskLiveWin() {
  // the frame's Charts tab once it has started: { CT, ctApply }, else null. CT is a top-level const of charts.js, so it
  // isn't on the frame's window; the frame's own eval reads it (same page origin)
  try {
    const w = $("#desk-live-frame")?.contentWindow;
    const CT = w && w.eval("typeof CT === 'undefined' ? null : CT");
    return CT && CT.started && typeof w.ctApply === "function" ? { CT, ctApply: w.ctApply } : null;
  } catch {
    return null;
  }
}

function deskLiveFollow(force = false) {
  // the selected chart to this tab's symbol: when the frame loads and when you pick another symbol, not in between,
  // so a symbol you type in the chart's own box stays
  if (!DESK_LIVE.opt.follow) return;
  const w = deskLiveWin();
  if (!w) return;
  if (!force && DESK_LIVE.follow === DESK.symbol) return;
  DESK_LIVE.follow = DESK.symbol;
  try {
    const active = w.CT.panels[w.CT.active];
    if (active && String(active.symbol).toUpperCase() !== DESK.symbol) w.ctApply({ symbol: DESK.symbol });
  } catch { /* the chart keeps its symbol */ }
}

function deskLiveLines(force = false) {
  // on each chart of the frame that shows this tab's symbol: the plan's lines and, if on, the levels; added again when
  // the chart makes a new series (another chart type) and when the plan or levels change
  const w = deskLiveWin();
  const s = DESK.data?.snapshot;
  if (!w || !s) return;
  const want = [];
  if (DESK_LIVE.opt.plan) for (const [title, price, color] of deskPlanLines(s)) want.push({ title, price, color, width: 2, style: 0 });
  if (DESK_LIVE.opt.levels) {
    for (const lv of s.levels || []) {
      if (DESK_LIVE_SKIP.has(lv.kind)) continue;
      const color = /high/.test(lv.kind) ? DESK_C.high : /low/.test(lv.kind) ? DESK_C.low : DESK_C.close;
      want.push({ title: lv.id, price: lv.price, color, width: 1, style: 2 });
    }
  }
  const key = JSON.stringify(want.map((x) => [x.title, Math.round(x.price * 100)]));
  let shown = 0;
  for (const v of w.CT.views || []) {
    if (!v || !v.series || !v.panel) continue;
    const mine = String(v.panel.symbol || "").toUpperCase() === s.symbol;
    const had = DESK_LIVE.keys.get(v.series);
    if (had && (had.key !== key || !mine || force)) {
      for (const pl of had.lines) { try { v.series.removePriceLine(pl); } catch { /* gone with the series */ } }
      DESK_LIVE.keys.delete(v.series);
    }
    if (!mine) continue;
    shown++;
    if (DESK_LIVE.keys.has(v.series)) continue;
    const lines = [];
    for (const x of want) {
      try {
        lines.push(v.series.createPriceLine({ price: x.price, color: x.color, lineWidth: x.width, lineStyle: x.style, axisLabelVisible: true, title: x.title }));
      } catch { /* a chart type without price lines */ }
    }
    DESK_LIVE.keys.set(v.series, { key, lines });
  }
  const note = $("#desk-live-note");
  if (note) note.textContent = want.length && !shown ? `(lines show on charts of ${s.symbol})` : "";
}

// ---- AI signal check (paperbot/ai_audit.py): every Charts tab label on closed candles, checked by a free AI ----
// The AI says which comparisons a label's definition needs; code works each one out from the candles, and the verdict
// shown is code's. A row says when the AI's own verdict disagreed with its tests, or when it named a number that
// isn't in the evidence ("AI misread").

const AUD = { timer: null, filter: localStorage.getItem("desk-aud-filter") || "invalid", wired: false, data: null };
const AUD_V = { valid: ["Valid", "up"], invalid: ["Invalid", "down"], unsure: ["Unsure", "warn"], "AI misread": ["AI misread", ""], "no answer": ["No answer", ""] };
const AUD_KEYS = ["valid", "invalid", "unsure", "AI misread"];
const AUD_COL = { valid: "#22c55e", invalid: "#ef4444", unsure: "#f59e0b", "AI misread": "#64748b" };
const AUD_F = { o: "open", h: "high", l: "low", c: "close", v: "volume", body: "body", upper: "upper wick", lower: "lower wick",
  range: "range", level: "level", line: "line", rsi: "RSI", qqe: "QQE line", osc: "volume osc" };

async function deskAudit() {
  clearTimeout(AUD.timer);
  const el = $("#desk-audit");
  if (!el) return;
  try {
    AUD.data = await api(`/api/desk/audit?symbol=${encodeURIComponent(DESK.symbol)}`);
    deskAuditRender();
  } catch (e) {
    el.innerHTML = `<div class="panel small err-text">AI signal check: ${esc(e.message)}</div>`;
  }
  if (activeTab() === "desk") AUD.timer = setTimeout(deskAudit, AUD.data?.state?.running ? 4000 : 30000);
}

function deskAuditTest(t) {
  const name = (f) => AUD_F[f] || f;
  const left = `${esc(t.a_t)} ${name(t.a)}`;
  const k = Number(t.k) && Number(t.k) !== 1 ? `${num(Number(t.k))} × ` : "";
  const right = t.b === "num" ? `${num(Number(t.num))}` : `${k}${t.b_t && t.b_t !== t.a_t ? esc(t.b_t) + " " : ""}${name(t.b)}`;
  const vals = t.a_value == null || t.b_value == null ? " <span class=\"warn-text\">(a number that isn't in the evidence)</span>"
    : ` <span class="faint">${num(t.a_value)} ${esc(t.op)} ${num(t.b_value)}</span>`;
  const mark = t.holds == null ? "?" : t.holds ? '<span class="up">✓</span>' : '<span class="down">✗</span>';
  return `<li>${mark} ${left} ${esc(t.op)} ${right}${vals}</li>`;
}

function deskAuditRender() {
  const d = AUD.data, el = $("#desk-audit");
  const rows = d.results || [];
  // per interval: how many of each verdict, as one bar
  const by = Object.fromEntries(d.tfs.map((tf) => [tf, Object.fromEntries(AUD_KEYS.map((k) => [k, 0]))]));
  for (const r of rows) if (by[r.tf] && r.verdict in by[r.tf]) by[r.tf][r.verdict]++;
  const bars = d.tfs.map((tf) => {
    const c = by[tf], n = AUD_KEYS.reduce((a, k) => a + c[k], 0);
    const seg = n ? AUD_KEYS.filter((k) => c[k]).map((k) => `<span style="width:${(100 * c[k]) / n}%;background:${AUD_COL[k]}" title="${c[k]} ${k}"></span>`).join("") : "";
    return `<div class="aud-row"><b>${esc(tf)}</b><div class="aud-bar">${seg}</div><span class="small">${n ? AUD_KEYS.filter((k) => c[k]).map((k) => `${c[k]} ${k}`).join(" · ") : '<span class="faint">none checked yet</span>'}</span></div>`;
  }).join("");
  const st = d.state || {};
  const last = st.last ? `last check ${when(st.last.at)} ET: ${st.last.checked} labels${st.last.stopped ? ` · stopped: ${esc(st.last.stopped)}` : ""}${(st.last.errors || []).length ? ` · ${esc(st.last.errors.join("; "))}` : ""}` : "";
  const shown = rows.filter((r) => AUD.filter === "all" || r.verdict === AUD.filter || (AUD.filter === "flagged" && r.said && r.said !== r.verdict && r.verdict !== "AI misread"));
  const list = shown.slice(0, 120).map((r) => {
    const [word, cls] = AUD_V[r.verdict] || [r.verdict, ""];
    const flip = r.said && r.said !== r.verdict && !["AI misread", "unsure"].includes(r.verdict)
      ? `<span class="small warn-text"> · the AI said ${esc(r.said)}; its own tests say ${esc(r.verdict)}</span>` : "";
    const at = r.tf === "1D" ? etDate(r.t) : ["1h", "4h"].includes(r.tf) ? `${etDate(r.t)} ${when(r.t)}` : when(r.t);
    return `<li class="aud-item"><div><span class="faint">${at}</span> <b>${esc(r.tf)}</b> ${esc(r.symbol)} ${esc(r.label)}
      <span class="psy-badge ${cls}">${esc(word)}</span>${flip}</div>
      <div class="small muted">${esc(r.claim)}</div>
      ${r.tests && r.tests.length ? `<ul class="aud-tests small">${r.tests.map(deskAuditTest).join("")}</ul>` : ""}
      ${r.reason ? `<div class="small faint">The AI's rule, in its words: ${esc(r.reason)} · ${esc(r.model || "")}</div>` : ""}</li>`;
  }).join("");
  const seg = [["invalid", "Invalid"], ["flagged", "AI contradicted itself"], ["unsure", "Unsure"], ["AI misread", "Misread"], ["valid", "Valid"], ["all", "All"]]
    .map(([v, n]) => `<button type="button" data-aud-f="${v}" class="${AUD.filter === v ? "on" : ""}">${n}</button>`).join("");
  el.innerHTML = `<div class="panel aud">
    <div class="panel-head"><h3>AI signal check</h3>
      <span class="small muted">Every Charts tab label on closed candles (candle patterns, QQE, S/R breaks, BOS/CHoCH, line breaks and retests, and the line keeper's trend lines) on 1m, 5m, 1h, 4h and 1D, checked by a free AI. It says which comparisons each label needs; code works them out from the candles, so the verdict is code's arithmetic. A second opinion beside the Audit tab.</span></div>
    <div class="aud-bar-row">
      <label class="small"><input type="checkbox" id="aud-on"${d.settings.enabled ? " checked" : ""}> Check new labels every ${d.every_minutes} min of regular hours on</label>
      <input id="aud-syms" class="small" value="${esc(d.settings.symbols.join(", "))}" aria-label="Symbols to check" size="14">
      <span class="small faint">and what you hold</span>
      <button type="button" class="primary" id="aud-run"${st.running ? " disabled" : ""}>Check ${esc(DESK.symbol)} now</button>
    </div>
    <div class="small muted">${st.running ? `<span class="psy-spin"></span> ${esc(st.progress || "checking")}` : last}
      · today ${d.use.calls} of ${d.limits.calls} AI answers, ${Number(d.use.tokens).toLocaleString()} of ${Number(d.limits.tokens).toLocaleString()} tokens</div>
    ${Object.keys(st.passed || {}).length ? `<div class="small warn-text">Passed over on the last answer: ${Object.entries(st.passed).map(([k, v]) => `${esc(k)}: ${esc(v)}`).join(" · ")}</div>` : ""}
    <div class="aud-bars">${bars}</div>
    <div class="seg aud-filter" role="group" aria-label="Show">${seg}</div>
    ${list ? `<ul class="aud-list">${list}</ul>` : `<p class="small muted">${rows.length ? "None of these." : `Nothing checked for ${esc(DESK.symbol)} today yet. Press Check ${esc(DESK.symbol)} now.`}</p>`}
    ${shown.length > 120 ? `<p class="small faint">Showing the newest 120 of ${shown.length}.</p>` : ""}</div>`;
  $("#aud-run").addEventListener("click", async () => {
    try {
      await api("/api/desk/audit/run", { body: { symbol: DESK.symbol } });
      toast(`Checking ${DESK.symbol}'s labels`);
    } catch (e) {
      toast(e.message, true);
    }
    deskAudit();
  });
  $("#aud-on").addEventListener("change", async (e) => {
    await api("/api/desk/audit", { body: { enabled: e.target.checked } }).catch((x) => toast(x.message, true));
    deskAudit();
  });
  $("#aud-syms").addEventListener("change", async (e) => {
    const symbols = e.target.value.split(/[\s,]+/).filter(Boolean);
    await api("/api/desk/audit", { body: { symbols } }).catch((x) => toast(x.message, true));
    deskAudit();
  });
  el.querySelector(".aud-filter").addEventListener("click", (e) => {
    const v = e.target.closest("button")?.dataset.audF;
    if (!v) return;
    AUD.filter = v;
    localStorage.setItem("desk-aud-filter", v);
    deskAuditRender();
  });
}

// last, once every function and setting above exists
loaders.desk = deskStart;
if (activeTab() === "desk") deskStart();
