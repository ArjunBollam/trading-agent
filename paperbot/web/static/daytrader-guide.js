"use strict";

// The Day trader tab's guide: a step-by-step tour that pops up when the tab opens (unless switched off), highlights
// each part of the page and explains how to use it, in trade order: find a setup, check the news, time the entry,
// plan the exit, check the odds, size it, check the limits, buy, then sell at the target, the stop or the close.
// The switch is kept in this browser (localStorage "dt-guide": "on"/"off"; on until you switch it off).

const DT_GUIDE = [
  { title: "Welcome to the Day trader page", body: `
      <p>This page runs the ten day-trader-skill tools. This guide walks you through one trade from start to finish:
      <b>find it, time the entry, plan the exit, size it, check it, buy it, sell it.</b></p>
      <p>Three things to know first:</p>
      <ul><li><b>Paper only.</b> Nothing here places an order. You buy and sell yourself, on Robinhood.</li>
      <li>The tools look at <b>stocks, long side only</b> (breakouts up). For SPY calls, use SPY's levels to time the option.</li>
      <li>No tool can promise a profit. What makes money over time is <b>small, planned losses and full-size winners</b>.
      That is what this page is built to help with.</li></ul>
      <p class="muted small">Use Next and Back, or the arrow keys. Esc closes the guide.</p>` },
  { el: "#dt-flow", title: "The trade, in order", body: `
      <p>One trade runs left to right: <b>Chart scanner → News → Entry timer → Exit planner → Time machine → Budget → Risk</b>.
      After you buy, <b>Price alerts</b> watch it until you sell.</p>
      <p>Each tool saves its result in <code>trader/</code> for the next one. A step gets a <b>✓</b> once its file exists.
      Click any step to open it.</p>` },
  { el: "#dt-config", title: "Step 0: your limits (set once)", body: () => `
      <p>Set these before the open. They protect your profits by keeping each loss small:</p>
      <ul><li><b>Max loss per trade</b> (${dtGuideLimit("max_loss_per_trade_usd")}): the most one trade may lose at its stop.</li>
      <li><b>Max loss per day</b> (${dtGuideLimit("max_daily_loss_usd")}): once today's losses reach this, the risk check blocks new trades.</li>
      <li><b>Trades per day</b>, and <b>No entries before / after</b> and <b>Flat by</b>, in New York time.
      Central is an hour earlier: 09:45 ET is 8:45 CT.</li></ul>
      <p>Change a number, then <b>Save limits</b>.</p>` },
  { el: "#dt-skills", title: "All ten tools", body: `
      <p>The same tools, grouped as <b>one trade, in order</b>; <b>while it is open</b>; and <b>research</b>.
      A <span class="tag live">running</span> tag means one of its commands is running now.</p>
      <p>The order executor (<code>trader-broker</code>) is not installed. Paper only.</p>` },
  { el: "#dt-skill", skill: "scanner", cmd: "daily", title: "1. Find a setup: Chart scanner", body: `
      <p><b>Before the open (7:00–8:15 CT):</b> choose <b>daily</b>, type your symbols in <b>Symbols</b>
      (e.g. <code>SPY,QQQ,NVDA</code>) and click Run. It lists charts that set up on the daily closes.</p>
      <p><b>After 8:50 CT:</b> choose <b>orb</b> to find opening-range breakouts so far today.</p>
      <p>A scan is a list of charts worth watching, not a buy list.</p>` },
  { el: "#dt-skill", skill: "news", title: "2. Check the news", body: `
      <p>Type the ticker in <b>Tickers</b> and Run. You get today's headlines, SEC filings and how far it has moved.</p>
      <p>A big headline or an earnings report can blow through any stop. <b>If something is pending, waiting is often the
      better trade.</b> Fed days, CPI mornings and earnings are the usual ones.</p>
      <p class="muted small">SEC filings need your name and email in Your limits.</p>` },
  { el: "#dt-skill", skill: "entry", cmd: "check", title: "3. Time the entry: Entry timer (buying)", body: `
      <p>The first 15 minutes (8:30–8:45 CT) set the <b>opening range</b>. Type the symbol, then Run <b>check</b>:</p>
      <ul><li><b>WAITING</b>: no 5-minute candle has <i>closed</i> above the range high yet. Don't buy.</li>
      <li><b>TRIGGERED</b>: a candle closed above it. That is the moment to consider buying.</li>
      <li><b>EXPIRED</b>: past the entry window. No trade from this setup today.</li></ul>
      <p>To be told when it happens, use <b>watch</b> (it checks bar by bar), or tick <b>Repeat every 1 min</b> on
      check. A notification pops up on TRIGGERED. Keep the Mac awake.</p>` },
  { el: "#dt-skill", skill: "exit", cmd: "plan", title: "4. Plan the exit before you buy (selling)", body: `
      <p>Run <b>plan</b> after the entry triggers. It writes your sell plan to <code>trader/plan.json</code>
      (tick <b>Write</b>):</p>
      <ul><li><b>Stop</b>: where you sell if it fails (default: the middle of the opening range).</li>
      <li><b>Target</b>: where you take profit (default 2R, two times the risk).</li>
      <li><b>Flat by</b>: sell whatever is left before the close.</li></ul>
      <p>Deciding this <b>before</b> you buy is what keeps losses small and lets winners reach the target.</p>` },
  { el: "#dt-skill", skill: "timemachine", cmd: "run", title: "5. Check the odds: Time machine", body: `
      <p>Run <b>run</b>. It replays the rest of the day 10,000 times from the stock's own recent days, and shows how
      the same setup did on real past days.</p>
      <p>Read <b>target first %</b> against <b>stop first %</b>. If it leans toward the stop, <b>skipping is a valid
      choice</b>. Passing on low-odds trades is part of making money.</p>
      <p class="muted small">It's built from normal days: news days can move further.</p>` },
  { el: "#dt-skill", skill: "budget", title: "6. Size it: Budget manager", body: `
      <p>Run it, and tick <b>Write</b> to save the proposed order. It works out how many shares fit your
      <b>max loss</b>: shares × (entry − stop) can't go over it.</p>
      <p><b>For options, size it yourself:</b> contracts × (how much the option drops at your SPY stop) × 100 should stay
      under your max loss. These tools count shares, not contracts.</p>` },
  { el: "#dt-skill", skill: "risk", title: "7. Check it: Risk manager", body: `
      <p>Run it. Every limit is checked: loss per trade, loss per day, trades per day, the entry window, reward:risk
      and size.</p>
      <p><b>PASS</b>: it fits your rules. <b>BLOCK</b>: it doesn't, and you're shown why. <b>Never take a blocked trade.</b>
      Fix the size or skip it.</p>` },
  { title: "8. Buy, on Robinhood", body: `
      <p>Nothing on this page places an order. With a TRIGGERED entry, a plan and a PASS, <b>you place the trade yourself
      on Robinhood</b>:</p>
      <ul><li>Use a <b>limit order</b>, especially for options: wide spreads make market orders cost more.</li>
      <li>Set or note your stop and target straight away.</li></ul>` },
  { el: "#dt-skill", skill: "alerts", cmd: "add", title: "9. Sell at the right time: Price alerts", body: `
      <p>Choose <b>add</b>, tick <b>From plan</b> and Run. That creates three alerts: your <b>stop</b>, your
      <b>target</b> and your <b>flat-by</b> time.</p>
      <p>Then choose <b>check</b> and tick <b>Repeat every 1 min</b>. When one rings, you get a notification. <b>That is
      when you sell.</b></p>
      <p>Sell at the stop without moving it, and take the target when it comes.</p>` },
  { el: ".dt-cmdline", skill: "entry", cmd: "check", title: "The command line", body: `
      <p>Every form becomes one command, shown here. You can paste it into a terminal in <code>~/trading-agent</code>,
      or ask Claude to run it.</p>
      <p>If a value isn't allowed (say, a file outside <code>trader/</code>), this box turns red, says why, and
      Run is disabled.</p>` },
  { el: ".dt-actions", title: "Run, Stop and Repeat", body: `
      <p><b>Run</b> starts the command. <b>Stop</b> ends a long one, like <code>entry watch</code>.
      <b>Clear form</b> resets the fields.</p>
      <p><b>Repeat every N min</b> runs it again after each finish, while this page is open. Allow notifications to hear
      about alerts and triggers when you're on another tab.</p>
      <p>Below the form, <b>Files, testing and output</b> holds file paths, a pretend clock (<b>Now</b>) for practising
      on past days, and JSON output.</p>` },
  { el: "#dt-output", title: "Output", body: `
      <p>The result appears here live as the command runs.</p>
      <p>An <b>exit code 1</b> is usually an answer, not an error: "nothing triggered", "nothing rang" or "market
      closed".</p>` },
  { el: "#dt-runs", title: "Runs", body: `
      <p>Everything you've run since the web service started. Click a row to see its output again.</p>` },
  { el: "#dt-files", title: "Files in trader/", body: `
      <p>What the tools hand each other: watchlist, entry, plan, odds, the proposed order, alerts. Click one to read it.</p>
      <p>The proposed order in <code>orders.json</code> goes nowhere. It's a ticket for you to read.</p>` },
  { el: "#dt-skills .dt-group:nth-child(3)", title: "Research (optional)", body: `
      <p><b>Earnings analyst</b>: a company's reported numbers from the SEC. It needs your SEC name and email.</p>
      <p><b>Pelosi tracker</b>: stock trades members of Congress disclose. Background reading, not trade signals.</p>` },
  { title: "You're set", body: `
      <p>The daily routine: <b>Limits → Scanner → News → Entry → Exit → Time machine → Budget → Risk → buy on Robinhood
      → Alerts → sell.</b></p>
      <p>Open this guide again any time with the <b>Guide</b> button at the top of the page.</p>`, last: true },
];

const DTG = { i: 0, open: false, prev: null };
const dtGuideLimit = (k) => {
  const v = (DT.config?.values || {})[k] ?? (DT.config?.example || {})[k];
  return v == null ? "not set" : "$" + Number(v).toLocaleString("en-US") + " now";
};
const dtGuideOn = () => localStorage.getItem("dt-guide") !== "off";

function dtGuideSet(on) {
  localStorage.setItem("dt-guide", on ? "on" : "off");
  $$(".dt-guide-auto").forEach((b) => (b.checked = on));
}

function dtGuideOpen(at = 0) {
  if (!DT.skills.length) return;
  if (!DTG.open) DTG.prev = { skill: DT.sel, cmd: { ...DT.cmd } };
  DTG.open = true;
  let box = $("#dt-guide");
  if (!box) {
    box = document.createElement("div");
    box.id = "dt-guide";
    box.innerHTML = `<div class="dt-guide-spot"></div><div class="dt-guide-card" role="dialog" aria-modal="true" aria-labelledby="dt-guide-title"></div>`;
    document.body.appendChild(box);
    box.addEventListener("click", dtGuideClick);
  }
  box.hidden = false;
  dtGuideShow(at);
}

function dtGuideShow(i) {
  DTG.i = Math.max(0, Math.min(DT_GUIDE.length - 1, i));
  const step = DT_GUIDE[DTG.i];
  if (step.skill) {
    DT.sel = step.skill;
    if (step.cmd !== undefined) DT.cmd[step.skill] = step.cmd;
    dtRenderFlow();
    dtRenderSkills();
    dtRenderSkill();
  }
  const card = $("#dt-guide .dt-guide-card");
  card.innerHTML = `
    <div class="dt-guide-head"><span class="muted small">Day trader guide · ${DTG.i + 1} of ${DT_GUIDE.length}</span>
      <button class="ghost dt-guide-x" data-g="close" aria-label="Close the guide">×</button></div>
    <h3 id="dt-guide-title">${step.title}</h3>
    <div class="dt-guide-body">${typeof step.body === "function" ? step.body() : step.body}</div>
    <div class="dt-guide-dots">${DT_GUIDE.map((_, k) => `<button class="dot${k === DTG.i ? " on" : ""}" data-g="go" data-k="${k}" aria-label="Step ${k + 1}"></button>`).join("")}</div>
    <div class="dt-guide-foot">
      <label class="small"><input type="checkbox" class="dt-guide-auto"${dtGuideOn() ? " checked" : ""}> Show when this page opens</label>
      <span class="spacer"></span>
      <button data-g="close" class="ghost">${step.last ? "Close" : "Skip"}</button>
      ${DTG.i ? '<button data-g="back">Back</button>' : ""}
      <button data-g="${step.last ? "close" : "next"}" class="primary">${step.last ? "Done" : "Next"}</button>
    </div>`;
  const target = step.el ? $(step.el) : null;
  if (target) {  // a tall panel from its top (its title and commands), under the sticky top bar; a short one centred
    const tall = target.getBoundingClientRect().height > window.innerHeight * 0.7;
    target.scrollIntoView({ block: tall ? "start" : "center", behavior: "instant" });
    if (tall) window.scrollBy({ top: -(($(".top")?.offsetHeight || 60) + 10), behavior: "instant" });
  }
  dtGuidePlace();  // now (reading the new card's size lays it out), and again once the page has settled
  requestAnimationFrame(dtGuidePlace);
  card.querySelector('[data-g="next"], [data-g="close"].primary')?.focus({ preventScroll: true });
}

function dtGuidePlace() {
  if (!DTG.open) return;
  const step = DT_GUIDE[DTG.i];
  const spot = $("#dt-guide .dt-guide-spot");
  const card = $("#dt-guide .dt-guide-card");
  const target = step.el ? $(step.el) : null;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const pad = 6;
  if (!target) {
    spot.className = "dt-guide-spot none";
    spot.removeAttribute("style");
    card.style.left = `${Math.max(12, (vw - card.offsetWidth) / 2)}px`;
    card.style.top = `${Math.max(12, (vh - card.offsetHeight) / 2)}px`;
    return;
  }
  const r = target.getBoundingClientRect();
  const top = Math.max(4, r.top - pad);
  const bottom = Math.min(vh - 4, r.bottom + pad);
  spot.className = "dt-guide-spot";
  Object.assign(spot.style, { left: `${r.left - pad}px`, top: `${top}px`, width: `${r.width + pad * 2}px`, height: `${Math.max(0, bottom - top)}px` });
  const cw = card.offsetWidth;
  const ch = card.offsetHeight;
  const gap = 14;
  // beside the highlight if there's room, else below or above it, else over its corner
  let x;
  let y;
  if (r.right + gap + cw <= vw - 8) { x = r.right + gap; y = r.top; }
  else if (r.left - gap - cw >= 8) { x = r.left - gap - cw; y = r.top; }
  else if (bottom + gap + ch <= vh - 8) { x = r.left; y = bottom + gap; }
  else if (top - gap - ch >= 8) { x = r.left; y = top - gap - ch; }
  else { x = r.right - cw - 16; y = vh - ch - 12; }  // over the highlight's lower right, clear of its title
  card.style.left = `${Math.min(Math.max(8, x), vw - cw - 8)}px`;
  card.style.top = `${Math.min(Math.max(8, y), vh - ch - 8)}px`;
}

function dtGuideClose() {
  DTG.open = false;
  const box = $("#dt-guide");
  if (box) box.hidden = true;
  if (DTG.prev && dtSkill(DTG.prev.skill)) {  // back to what you had open before the guide
    DT.sel = DTG.prev.skill;
    DT.cmd = DTG.prev.cmd;
    dtRenderFlow();
    dtRenderSkills();
    dtRenderSkill();
  }
  DTG.prev = null;
}

function dtGuideClick(e) {
  if (e.target.classList.contains("dt-guide-auto")) return dtGuideSet(e.target.checked);
  const b = e.target.closest("[data-g]");
  if (!b) return;
  const g = b.dataset.g;
  if (g === "next") dtGuideShow(DTG.i + 1);
  else if (g === "back") dtGuideShow(DTG.i - 1);
  else if (g === "go") dtGuideShow(Number(b.dataset.k));
  else if (g === "close") dtGuideClose();
}

// Shown each time the tab opens while the switch is on; the Guide button opens it any time.
function dtGuideMaybe() {
  if (dtGuideOn() && !DTG.open && activeTab() === "daytrader") dtGuideOpen(0);
}

document.addEventListener("keydown", (e) => {
  if (!DTG.open || (e.target instanceof Element && e.target.matches("input[type=text], input[type=number], textarea, select"))) return;
  if (e.key === "Escape") dtGuideClose();
  else if (e.key === "ArrowRight" && DTG.i < DT_GUIDE.length - 1) dtGuideShow(DTG.i + 1);
  else if (e.key === "ArrowLeft") dtGuideShow(DTG.i - 1);
});
window.addEventListener("resize", () => requestAnimationFrame(dtGuidePlace));
window.addEventListener("scroll", () => requestAnimationFrame(dtGuidePlace), { passive: true });
window.addEventListener("hashchange", () => { if (DTG.open && activeTab() !== "daytrader") dtGuideClose(); });

$("#dt-guide-btn").addEventListener("click", () => dtGuideOpen(0));
$("#dt-guide-auto-top").addEventListener("change", (e) => dtGuideSet(e.target.checked));
$("#dt-guide-auto-top").checked = dtGuideOn();
$$("#nav button").forEach((b) => b.addEventListener("click", () => { if (b.dataset.tab !== "daytrader" && DTG.open) dtGuideClose(); }));
if (activeTab() === "daytrader" && DT.skills.length) dtGuideMaybe(); // the tab finished loading before this file
