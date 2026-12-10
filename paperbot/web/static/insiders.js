"use strict";

// The Insider sells tab: company insiders' sales and purchases from their SEC Form 4 filings, by filing day
// (paperbot/insiders.py). Totals are of lines whose price falls within that day's candle. Information only.

const INS = { data: null, timer: null, wired: false, day: null, filter: "", all: false };

function insStart() {
  insWire();
  insLoad();
}

function insWire() {
  if (INS.wired) return;
  INS.wired = true;
  $("#ins-day").addEventListener("change", (e) => { INS.day = e.target.value; INS.all = false; insLoad(); });
  $("#ins-refresh").addEventListener("click", async () => {
    try {
      await api("/api/insiders/refresh", { method: "POST", body: JSON.stringify({ day: INS.day || INS.data?.day }) });
    } catch (e) {
      $("#ins-status").textContent = e.message;
    }
    insLoad();
  });
}

async function insLoad() {
  clearTimeout(INS.timer);
  try {
    INS.data = await api("/api/insiders" + (INS.day ? `?day=${INS.day}` : ""));
    INS.day = INS.data.day;
    insRender();
  } catch (e) {
    $("#ins-status").textContent = "Couldn't load: " + e.message;
  }
  if (activeTab() === "insiders") INS.timer = setTimeout(insLoad, INS.data?.busy ? 2000 : 60000);
}

const insUsd = (x) => {
  if (x == null) return "–";
  for (const [size, unit] of [[1e9, "B"], [1e6, "M"], [1e3, "K"]]) {
    if (x >= size) {
      const v = x / size;
      return "$" + (v < 100 ? v.toPrecision(3) : Math.round(v)) + unit;
    }
  }
  return "$" + Math.round(x).toLocaleString("en-US");
};
const insNum = (x) => (x == null ? "–" : Math.round(x).toLocaleString("en-US"));
const insDate = (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString("en-GB", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });
const insDayName = (iso) => new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", { timeZone: "UTC", weekday: "short", month: "short", day: "numeric" });

function insDays(d) {
  const sel = $("#ins-day");
  sel.innerHTML = d.days.map((x) => {
    const sums = x.read ? ` · sold ${insUsd(x.sold)} · bought ${insUsd(x.bought)}${x.complete ? "" : " so far"}` : " · not read yet";
    return `<option value="${x.day}" ${x.day === d.day ? "selected" : ""}>${insDayName(x.day)}${sums}</option>`;
  }).join("");
}

function insStatus(d) {
  const st = $("#ins-status");
  const btn = $("#ins-refresh");
  btn.disabled = !!d.busy || d.complete;
  btn.title = d.complete ? "Read in full: EDGAR closed for this day at 22:00 ET" : "Read the day's new filings now";
  if (d.busy) {
    st.innerHTML = `<span class="psy-spin"></span> ${d.busy.of == null ? "Listing the day's filings…"
      : `Reading ${insNum(d.busy.done)} of ${insNum(d.busy.of)} new filings…`}`;
  } else if (d.error) {
    st.innerHTML = `<span class="down">Last read failed: ${esc(d.error)}</span>`;
  } else st.textContent = "";
  const read = d.read ? new Date(d.read) : null;
  const when = read ? `Read ${etDay(read)} ${etTime(read)} ET` : "Not read yet";
  const final = d.complete ? "complete (read after EDGAR closed for the day at 22:00 ET)"
    : d.read ? "read again every 10 minutes while this tab is open, until a read after 22:30 ET (EDGAR takes the day's filings until 22:00 ET)" : "";
  $("#ins-meta").innerHTML = `SEC EDGAR, Form 4s filed ${esc(insDate(d.day))}: ${insNum(d.listed)} listed${d.amended ? `, ${d.amended} amendments (4/A) not counted` : ""}${d.failed ? `, <span class="down">${d.failed} couldn't be read (tried again next read)</span>` : ""}. ${esc(when)}${final ? "; " + esc(final) : ""}.`
    + (d.prices ? " Prices checked against Alpaca's daily candles." : ` <span class="down">No Alpaca keys: no price is checked, so the totals are empty.</span>`);
}

function insTags(g, counted) {
  const out = [];
  if (g.plan === "all") out.push(`<span class="tag" title="Under a Rule 10b5-1 trading plan: set up in advance, often months before">10b5-1 plan</span>`);
  else if (g.plan === "some") out.push(`<span class="tag" title="Some of these lines are under a Rule 10b5-1 trading plan">partly 10b5-1</span>`);
  if (!g.direct) out.push(`<span class="tag" title="Held through a trust, fund, family member or company, not in the insider's own name">indirect</span>`);
  if (counted) {
    if (g.unchecked_lines) out.push(`<span class="tag against" title="${g.unchecked_lines} more line(s), ${insUsd(g.unchecked_value)} as filed, couldn't be checked: not in the totals (listed under Not in the totals)">+${insUsd(g.unchecked_value)} not counted</span>`);
  } else if (g.outside) {
    out.push(`<span class="tag against" title="${g.outside} line(s) priced more than 1% outside that day's low to high: often an offering or a private sale at a set price">price outside the day's range</span>`);
  } else out.push(`<span class="tag against" title="No daily candle to check the price against (not on Alpaca), or no price filed">price not checked</span>`);
  return out.join(" ");
}

function insRow(g, counted) {
  const owners = g.owner.split(" / ");
  const who = esc(owners[0]) + (owners.length > 1 ? ` <span class="faint">+${owners.length - 1}</span>` : "");
  const traded = g.first === g.last ? insDate(g.first) : `${insDate(g.first)}–${insDate(g.last)}`;
  const priced = g.price == null ? "no price filed" : g.low !== g.high
    ? `avg $${g.price.toFixed(2)} ($${g.low.toFixed(2)}–$${g.high.toFixed(2)})` : `at $${g.price.toFixed(2)}`;
  const hover = `${g.owner}${g.role ? " (" + g.role + ")" : ""}\n${insNum(g.shares)} shares, ${priced}, ${g.lines} line(s)`
    + (g.owned_after != null ? `\nOwns ${insNum(g.owned_after)} shares after` : "");
  const sym = g.symbol ? `<a class="ins-sym" href="#chart/${encodeURIComponent(g.symbol)}" title="Open the chart">${esc(g.symbol)}</a>`
    : `<span class="ins-sym faint">—</span>`;
  return `<div class="ins-row" title="${esc(hover)}">
    <div class="ins-l"><div>${sym} <span class="muted">${esc(g.company)}</span> ${insTags(g, counted)}</div>
      <div class="small muted">${who}${g.role ? " · " + esc(g.role) : ""} · traded ${esc(traded)} · filed ${esc(insDate(INS.data.day))}${g.filings > 1 ? ` · ${g.filings} filings` : ""}
        · <a href="${esc(g.link)}" target="_blank" rel="noopener noreferrer">filing ↗</a></div></div>
    <div class="ins-r"><b class="${counted ? (g.side === "sell" ? "down" : "up") : "muted"}">${insUsd(counted ? g.checked_value : g.unchecked_value)}</b>
      <div class="small muted">${insNum(counted ? g.checked_shares : g.unchecked_shares)} sh</div></div>
  </div>`;
}

function insCard(side, x) {
  const word = side === "sell" ? "Sales" : "Buys";
  const rest = x.unchecked ? `<div class="small muted" title="Listed below with a mark; their dollar values aren't in the total">+ ${x.unchecked} line(s) not checked (${insUsd(x.unchecked_value)} as filed)</div>` : "";
  const plan = x.value && x.plan_value ? `<div class="small muted">${Math.round((100 * x.plan_value) / x.value)}% of it under 10b5-1 plans</div>` : "";
  return `<div class="panel ins-card ${side}"><h3>${word}</h3><div class="ins-big ${side === "sell" ? "down" : "up"}">${insUsd(x.value)}</div>
    <div class="small">${insNum(x.lines)} lines · ${insNum(x.insiders)} insiders · ${insNum(x.companies)} companies · ${insNum(x.shares)} shares</div>${plan}${rest}</div>`;
}

function insVersus(d) {
  const s = d.sell.value, b = d.buy.value;
  if (!s && !b) return `<div class="panel ins-card"><h3>Sells vs buys</h3><div class="muted">Nothing checked yet.</div></div>`;
  const pct = (100 * s) / (s + b);
  const words = b && s ? (s >= b ? `$${(s / b).toFixed(1)} sold for every $1 bought` : `$${(b / s).toFixed(1)} bought for every $1 sold`)
    : s ? "Sales only" : "Buys only";
  return `<div class="panel ins-card"><h3>Sells vs buys</h3><div class="ins-big">${esc(words)}</div>
    <div class="psy-split ins-split" title="Checked dollars: ${insUsd(s)} sold, ${insUsd(b)} bought"><i class="down" style="width:${pct}%"></i><i class="up" style="width:${100 - pct}%"></i></div>
    <div class="small muted">${d.sell.lines} sale lines, ${d.buy.lines} purchase lines. Most days insiders sell far more than they buy: pay is in shares.</div></div>`;
}

function insCompanies(d) {
  const q = INS.filter.trim().toUpperCase();
  const rows = d.companies.filter((c) => !q || c.symbol.includes(q) || c.company.toUpperCase().includes(q));
  const shown = INS.all ? rows : rows.slice(0, 40);
  const cell = (v, sh, cls) => (sh ? `<b class="${cls}">${insUsd(v)}</b> <span class="small muted">${insNum(sh)} sh</span>` : `<span class="faint">–</span>`);
  const body = shown.map((c) => `<tr><td>${c.symbol ? `<a href="#chart/${encodeURIComponent(c.symbol)}">${esc(c.symbol)}</a>` : "—"}</td>
    <td>${esc(c.company)}</td><td>${cell(c.sold, c.sold_shares, "down")}</td><td>${cell(c.bought, c.bought_shares, "up")}</td>
    <td>${c.sellers || ""}</td><td>${c.buyers || ""}</td><td>${c.unchecked ? `<span class="tag against" title="Insiders here with lines not checked: their dollars aren't counted">${c.unchecked}</span>` : ""}</td></tr>`).join("");
  return `<div class="panel"><div class="ins-head"><h3>By company: sold vs bought</h3>
      <input type="search" id="ins-filter" placeholder="Symbol or name" value="${esc(INS.filter)}" autocomplete="off"></div>
    <div class="table-wrap"><table class="grid"><thead><tr><th>Symbol</th><th>Company</th><th>Sold (checked $)</th><th>Bought (checked $)</th>
      <th>Sellers</th><th>Buyers</th><th>Not checked</th></tr></thead><tbody>${body || `<tr><td colspan="7" class="muted">None</td></tr>`}</tbody></table></div>
    ${rows.length > shown.length ? `<button id="ins-all">Show all ${rows.length}</button>` : ""}</div>`;
}

function insRender() {
  const d = INS.data;
  insDays(d);
  insStatus(d);
  if (!d.read) {
    $("#ins-main").innerHTML = `<div class="panel muted">${d.busy ? "Reading the day's filings for the first time (about 2 minutes); the totals show when it's done."
      : "Not read yet."}</div>`;
    return;
  }
  if (!d.filings && !d.busy) {
    $("#ins-main").innerHTML = `<div class="panel muted">No Form 4s filed this day (a market holiday?).</div>`;
    return;
  }
  const others = Object.entries(d.others).map(([k, n]) => `${insNum(n)} ${esc(k)}`).join(", ");
  const list = (side) => {
    const x = d[side];
    return `<div class="panel"><h3>Largest reported ${side === "sell" ? "sales" : "buys"}</h3>
      <p class="small">${esc(x.headline)}</p>${x.top.map((g) => insRow(g, true)).join("") || `<div class="muted small">None</div>`}
      ${x.held_out.length ? `<h3 class="ins-sub" title="Lines whose price couldn't be checked or was outside that day's low to high: as filed, not in the totals">Not in the totals</h3>
        ${x.held_out.map((g) => insRow(g, false)).join("")}` : ""}</div>`;
  };
  const focus = document.activeElement?.id === "ins-filter";
  $("#ins-main").innerHTML = `<div class="ins-cards">${insCard("sell", d.sell)}${insCard("buy", d.buy)}${insVersus(d)}</div>
    <div class="ins-lists">${list("sell")}${list("buy")}</div>
    ${insCompanies(d)}
    <div class="panel small muted">Each row is one insider at one company that day (several lines or filings added up). The totals count a line only if its
      price is within that day's low to high (1% either way, for trades outside 9:30–16:00): the filing is the insider's own typing.
      Not counted as sales or buys: ${others || "nothing else filed"}. Dollars are shares × the price filed (often an average of several fills).
      Who decides why they sold isn't on the form: a 10b5-1 plan means the sale was scheduled in advance.</div>`;
  const f = $("#ins-filter");
  f.addEventListener("input", (e) => {
    INS.filter = e.target.value;
    insRender();
  });
  if (focus) { f.focus(); f.setSelectionRange(f.value.length, f.value.length); }
  $("#ins-all")?.addEventListener("click", () => { INS.all = true; insRender(); });
}

loaders.insiders = insStart;
if (activeTab() === "insiders") insStart(); // app.js opened this tab before this file loaded
