"use strict";

// The Market psychology tab: what traders online are saying (paperbot/psychology.py), read twice a day. The numbers
// are counted by code; the words are Claude's, checked against the text it read. Information only.

const PSY = { data: null, timer: null, wired: false };
const PSY_STATE = {
  ok: ["ok", "read"], pasted: ["ok", "pasted"], paste: ["", "paste only"], needs_keys: ["warn", "needs API keys"],
  error: ["bad", "error"], muse: ["ok", "via Muse"], setup: ["warn", "needs setup"], none: ["warn", "no email yet"],
};
const PSY_MOOD = { "very bearish": "down", bearish: "down", mixed: "", bullish: "up", "very bullish": "up" };

function psyStart() {
  psyWire();
  psyLoad();
}

async function psyLoad() {
  clearTimeout(PSY.timer);
  try {
    PSY.data = await api("/api/psychology");
    psyRender();
  } catch (e) {
    $("#psy-status").textContent = "Couldn't load: " + e.message;
  }
  if (activeTab() === "psychology") PSY.timer = setTimeout(psyLoad, PSY.data?.status?.running ? 3000 : 60000);
}

const psyWhen = (iso) => {
  if (!iso) return "–";
  const d = new Date(iso);
  return `${etDay(d)} ${d.toLocaleDateString("en-US", { timeZone: ET, month: "short", day: "numeric" })} ${etTime(d)} ET`;
};
const psySigned = (x) => (x == null ? "–" : (x > 0 ? "+" : "") + Math.round(x));
const psyName = (id) => (PSY.data?.sources || []).find((s) => s.id === id)?.name || id;

function psyGauge(lean, caption) {
  if (lean == null) return `<div class="psy-gauge empty"><span class="muted">${esc(caption || "Not enough text that leans either way")}</span></div>`;
  const x = (lean + 100) / 2;
  return `<div class="psy-gauge"><div class="psy-track"><i style="left:${x}%"></i></div>
    <div class="psy-ends"><span>all bearish −100</span><b class="${tone(lean)}">${psySigned(lean)}</b><span>+100 all bullish</span></div>
    ${caption ? `<div class="muted psy-cap">${esc(caption)}</div>` : ""}</div>`;
}

function psyRender() {
  const d = PSY.data;
  const L = d.latest;
  const st = d.status || {};
  const tzName = d.timezone === "America/Chicago" ? "Central" : d.timezone;
  $("#psy-meta").innerHTML = (L ? `Last read ${psyWhen(L.at)}` : "No read yet")
    + (d.next ? ` · next ${psyWhen(d.next)} (reads at ${d.times.join(" and ")} ${esc(tzName)})` : " · scheduled reads are off (psychology.enabled)")
    + (L && L.model ? ` · summary by ${esc(L.model)}, $${num(L.usd, 3)}` : "");
  $("#psy-refresh").disabled = !!st.running;
  $("#psy-status").innerHTML = st.running ? `<span class="psy-spin"></span> ${esc(st.step || "Reading")}…`
    : st.error ? `<span class="down">${esc(st.error)}</span>` : "";

  if (!L) {
    $("#psy-main").innerHTML = `<div class="panel muted">The first read starts on its own and takes a minute or two. You can paste text from Reddit or Facebook meanwhile.</div>`;
    psySide();
    return;
  }
  const S = L.summary;
  const ov = L.overall || {};
  const used = (ov.used || []).map((u) => `${psyName(u.source)} ${psySigned(u.lean)}${u.weight > 1 ? " ×2" : ""}`).join(", ");
  let h = `<div class="panel psy-mood">
    <div class="psy-mood-top"><h3>Crowd mood</h3>${S ? `<span class="psy-badge ${PSY_MOOD[S.mood] || ""}">${esc(S.mood)}</span>` : ""}</div>
    ${S ? `<div class="psy-headline">${esc(S.headline)}</div><p>${esc(S.summary)}</p>`
      : `<p class="psy-warn">${esc(L.summary_error || "No summary this time.")}</p>`}
    <div class="psy-sub">Crowd lean, counted by code</div>
    ${psyGauge(ov.lean, used ? `From ${used}. News headlines don't count; WSB and the Facebook group count double. A line leans bullish when it has more bullish words than bearish ones (calls, moon, 600c… against puts, crash, 590p…).` : "")}
    ${S && L.dropped ? `<div class="muted psy-cap">${L.dropped} thing${L.dropped > 1 ? "s" : ""} Claude wrote ${L.dropped > 1 ? "were" : "was"} left out: a quote not word for word in what it read, a source it wasn't given, or a percentage not in its data.</div>` : ""}
  </div>`;

  // Muse's own summary from its emailed digest (paperbot/musemail.py): an AI's view, shown apart and never counted
  const M = L.muse;
  if (M && M.summary) {
    h += `<div class="panel"><h3>Muse's own summary</h3><p class="psy-muse">${esc(M.summary)}</p>
      <div class="muted psy-cap">From Muse's email of ${esc(M.at_et)} ET (${M.posts.toLocaleString()} posts). An AI's summary of what it read, second-hand: it doesn't count in the crowd lean; the posts themselves do.</div></div>`;
  }

  // calls against puts: the crowd's words, and the money (Cboe)
  const cs = ov.calls_share;
  const cb = L.cboe || [];
  h += `<div class="panel"><h3>Calls or puts?</h3>
    <div class="psy-cp">
      <div><div class="psy-sub">What the crowd says</div>
        ${cs == null ? `<div class="muted">No calls or puts mentioned.</div>` : `<div class="psy-split"><i class="up" style="width:${cs}%"></i><i class="down" style="width:${100 - cs}%"></i></div>
        <div class="psy-ends"><span class="up">calls ${ov.calls}</span><span class="down">puts ${ov.puts}</span></div>
        <div class="muted psy-cap">Mentions of "calls", "puts" and strikes like 600c / 590p, news left out.</div>`}
      </div>
      <div><div class="psy-sub">Where the money went (Cboe put/call, puts ÷ calls)</div>
        ${cb.length ? `<table class="psy-table"><tr><th>Day</th><th>Total</th><th>Equity</th><th>Index</th><th>SPX</th></tr>
          ${cb.map((r) => `<tr><td>${esc(r.date)}</td><td>${num(r.total)}</td><td>${num(r.equity)}</td><td>${num(r.index)}</td><td>${num(r.spx)}</td></tr>`).join("")}</table>
          <div class="muted psy-cap">Above 1: more puts traded than calls. Equity: single stocks only. Index: options on indexes such as SPX.</div>`
        : `<div class="muted">${esc(L.status?.cboe?.note || "Not read.")}</div>`}
      </div>
    </div>
    ${S ? `<p>${esc(S.calls_vs_puts)}</p>` : ""}</div>`;

  if (S && S.psychology?.length) {
    h += `<div class="panel"><h3>What the crowd is feeling</h3><div class="psy-cards">${S.psychology.map((p) => `
      <div class="psy-card"><b>${esc(p.name)}</b><p>${esc(p.text)}</p>
      ${p.quote ? `<blockquote>“${esc(p.quote)}”${p.source ? `<cite>${esc(psyName(p.source))}</cite>` : ""}</blockquote>` : ""}</div>`).join("")}</div></div>`;
  }
  if (S && (S.themes?.length || S.contrarian)) {
    h += `<div class="panel"><h3>What they keep talking about</h3>
      ${(S.themes || []).map((t) => `<div class="psy-theme"><b>${esc(t.topic)}</b> ${esc(t.text)}</div>`).join("")}
      ${S.contrarian ? `<div class="psy-contra"><span class="psy-sub">The contrarian view</span><p>${esc(S.contrarian)}</p></div>` : ""}</div>`;
  }
  const hist = (d.history || []).slice().reverse();
  if (hist.length) {
    h += `<div class="panel"><h3>Earlier reads</h3><table class="psy-table"><tr><th>Read</th><th>Mood</th><th>Crowd lean</th><th>Calls share</th><th>Cboe total / equity</th><th>Items</th></tr>
      ${hist.slice(0, 30).map((r) => `<tr><td>${psyWhen(r.at)}</td><td class="${PSY_MOOD[r.mood] || ""}">${esc(r.mood || "–")}</td>
        <td class="${tone(r.lean)}">${psySigned(r.lean)}</td><td>${r.calls_share == null ? "–" : Math.round(r.calls_share) + "%"}</td>
        <td>${r.cboe_total == null ? "–" : `${num(r.cboe_total)} / ${num(r.cboe_equity)} <span class="muted">(${esc(r.cboe_date)})</span>`}</td><td>${(r.items || 0).toLocaleString()}</td></tr>`).join("")}</table></div>`;
  }
  $("#psy-main").innerHTML = h;
  psySide();
}

function psySide() {
  const d = PSY.data;
  const L = d.latest || {};
  const notes = Object.fromEntries(((L.summary || {}).sources || []).map((s) => [s.source, s]));
  const rows = d.sources.map((s) => {
    const st = (L.status || {})[s.id] || { state: s.kind === "paste" ? "paste" : "", note: "Not read yet." };
    const [cls, label] = PSY_STATE[st.state] || ["", st.state || "–"];
    const t = (L.tallies || {})[s.id];
    const lean = t ? (t.tagged_bull + t.tagged_bear >= 20 ? t.tagged_lean : t.bullish + t.bearish >= 20 ? t.lean : null) : null;
    const n = notes[s.id];
    return `<div class="psy-src">
      <div class="psy-src-top"><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name)}</a>${s.weight > 1 ? `<span class="psy-first">first</span>` : ""}
        <span class="pill ${cls}">${esc(label)}</span></div>
      ${t ? `<div class="psy-src-nums">${t.items.toLocaleString()} items · ${t.bullish} bullish · ${t.bearish} bearish${t.tagged_bull + t.tagged_bear ? ` · tags ${t.tagged_bull} Bullish / ${t.tagged_bear} Bearish` : ""}${lean != null ? ` · lean <b class="${tone(lean)}">${psySigned(lean)}</b>` : ""}</div>` : ""}
      ${n ? `<div class="psy-src-claude"><span class="${n.lean === "bullish" ? "up" : n.lean === "bearish" ? "down" : ""}">${esc(n.lean)}</span> ${esc(n.note)}</div>` : ""}
      <div class="muted psy-src-note">${esc(st.note)}</div></div>`;
  }).join("");
  if (!$("#psy-paste-src").options.length) {
    $("#psy-paste-src").innerHTML = d.sources.filter((s) => s.kind === "paste" || s.kind === "reddit")
      .map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("");
  }
  $("#psy-paste-hours").textContent = d.paste_hours;
  $("#psy-pastes").innerHTML = (d.pastes || []).map((p) => `<div class="psy-paste ${p.counts ? "" : "old"}">
      <div class="psy-paste-top"><b>${esc(psyName(p.source))}</b><button class="ghost small" data-del="${esc(p.id)}">Remove</button></div>
      <div class="muted small">${psyWhen(p.at)} · ${p.lines.toLocaleString()} lines${p.counts ? "" : " · older than " + d.paste_hours + " h, no longer counted"}</div>
      <div class="muted psy-prev">${esc(p.preview)}</div></div>`).join("");
  const tick = (L.overall || {}).tickers || [];
  $("#psy-side").innerHTML = `<div class="panel"><h3>Sources</h3>${rows}</div>
    ${tick.length ? `<div class="panel"><h3>Most named tickers</h3><div class="psy-ticks">${tick.map(([s, n]) => `<span>${esc(s)} <b>${n}</b></span>`).join("")}</div>
      <div class="muted psy-cap">Items naming each ticker ($TSLA, or a common ticker in capitals), news left out.</div></div>` : ""}`;
}

function psyLen() {
  const n = $("#psy-paste-text")?.value.length || 0;
  $("#psy-paste-len").textContent = n ? `${n.toLocaleString()} characters` : "";
}

async function psyAdd() {
  const text = $("#psy-paste-text").value;
  const b = $("#psy-paste-add");
  b.disabled = true;
  try {
    const p = await api("/api/psychology/paste", { body: { source: $("#psy-paste-src").value, text } });
    $("#psy-paste-text").value = "";
    psyLen();
    toast(`Added ${p.lines.toLocaleString()} lines. Press Read now to include them, or they count in the next read.`);
    await psyLoad();
  } catch (e) {
    toast(e.message, true);
  } finally {
    b.disabled = false;
  }
}

function psyWire() {
  if (PSY.wired) return;
  PSY.wired = true;
  $("#psy-refresh").addEventListener("click", async () => {
    $("#psy-refresh").disabled = true;
    try {
      await api("/api/psychology/refresh", { body: {} });
      toast("Reading every source; this takes a minute or two.");
    } catch (e) {
      toast(e.message, true);
    }
    psyLoad();
  });
  $("#tab-psychology").addEventListener("click", async (ev) => {
    const t = ev.target;
    if (!(t instanceof Element)) return;
    if (t.id === "psy-paste-add") return psyAdd();
    const del = t.closest("[data-del]");
    if (del) {
      try {
        await api(`/api/psychology/paste/${encodeURIComponent(del.dataset.del)}/delete`, { body: {} });
        psyLoad();
      } catch (e) {
        toast(e.message, true);
      }
    }
  });
  $("#tab-psychology").addEventListener("input", (ev) => {
    if (ev.target instanceof Element && ev.target.id === "psy-paste-text") psyLen();
  });
}

loaders.psychology = psyStart;
if (activeTab() === "psychology") psyStart();
