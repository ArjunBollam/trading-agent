"use strict";

// The Day trader tab: every command of the ten day-trader-skill tools (.claude/skills), with every option as a form
// field. The options come from the scripts themselves (/api/daytrader), so nothing is missed or out of date.
// Paper only: nothing on this page places an order (trader-broker is not installed and the server won't run it).

const DT = { skills: [], config: null, files: [], runs: [], sel: null, cmd: {}, run: null, size: 0, timer: null,
  repeat: null, repeatAt: null, started: false, viewing: null };

const DT_FLOW = [
  ["One trade, in order", ["scanner", "news", "entry", "exit", "timemachine", "budget", "risk"]],
  ["While it is open", ["alerts"]],
  ["Research", ["analyst", "pelosi"]],
];
// Options that are file locations, test clocks or output formats: shown under "Files, testing and output".
const DT_MORE = new Set(["offline", "now", "today", "json", "pause", "quiet", "dry_run", "no_write", "config", "portfolio",
  "prices", "plan", "rules", "state", "out", "prices_out", "orders", "pdf_dir", "metrics", "universe", "user_agent"]);
const DT_CONFIG_HELP = {
  budget: ["Budget", "Dollars the skills size trades from"],
  cash_buffer_pct: ["Cash buffer %", "Cash always kept aside"],
  max_position_pct: ["Max position %", "Biggest single position, % of the budget"],
  max_order_usd: ["Max order $", "Biggest single order"],
  min_order_usd: ["Min order $", "Smallest order"],
  max_loss_per_trade_usd: ["Max loss per trade $", "Shares × (entry − stop) may not exceed this"],
  max_daily_loss_usd: ["Max loss per day $", "Today's losses at the stops, plus the new trade"],
  max_trades_per_day: ["Trades per day", "New entries allowed per day"],
  max_orders_per_day: ["Orders per day", "All orders, entries and exits"],
  min_reward_risk: ["Min reward : risk", "Target distance ÷ stop distance"],
  require_stop: ["Every trade needs a stop", ""],
  no_entries_before: ["No entries before (ET)", "HH:MM New York time (Central + 1 h)"],
  no_entries_after: ["No entries after (ET)", "HH:MM New York time"],
  flat_by: ["Flat by (ET)", "Close everything by, New York time"],
  fractional: ["Fractional shares", ""],
  broker: ["Broker", "Not used: trader-broker isn't installed, nothing places orders"],
  paper: ["Paper", "Always on: paperbot is paper trading only"],
  blocked: ["Blocked tickers", "Comma separated; never traded"],
  allow_options: ["Allow options", "Off: trader-risk counts an option's risk per share, not per contract (×100)"],
  allow_margin: ["Allow margin", ""],
  allow_short: ["Allow short selling", ""],
  pdt_guard: ["Pattern day trader guard", "Count day trades against the 3-in-5-days rule"],
  sec_user_agent: ["SEC name and email", "\"Your Name you@example.com\": the SEC asks for it on every request (news filings, analyst)"],
};

const dtSkill = (key) => DT.skills.find((s) => s.key === key);
const dtLabel = (o) => {
  const base = (o.flag || o.dest).replace(/^--/, "").replace(/[-_]/g, " ");
  return base.charAt(0).toUpperCase() + base.slice(1);
};
const dtKey = (skill, cmd) => `dt-form:${skill}:${cmd ?? ""}`;
const dtAgo = (t) => {
  const s = Math.max(0, Date.now() / 1000 - t);
  return s < 60 ? `${Math.round(s)}s ago` : s < 3600 ? `${Math.round(s / 60)}m ago` : s < 86400 ? `${Math.round(s / 3600)}h ago` : `${Math.round(s / 86400)}d ago`;
};
const dtWhen = (t) => etTime(new Date(t * 1000), true) + " ET";

async function dtStart() {
  if (!DT.started) {
    DT.started = true;
    dtWire();
  }
  try {
    const d = await api("/api/daytrader");
    Object.assign(DT, { skills: d.skills, config: d.config, files: d.files, runs: d.runs });
  } catch (e) {
    $("#dt-skill").innerHTML = `<p class="err">Couldn't load the day trader tools: ${esc(e.message)}</p>`;
    return;
  }
  if (!DT.sel) {
    const saved = JSON.parse(localStorage.getItem("dt-sel") || "null");
    DT.sel = saved && dtSkill(saved.skill) ? saved.skill : "scanner";
    if (saved) DT.cmd[saved.skill] = saved.command;
  }
  dtRenderFlow();
  dtRenderSkills();
  dtRenderSkill();
  dtRenderConfig();
  dtRenderRuns();
  dtRenderFiles();
  dtPollRuns();
  if (typeof dtGuideMaybe === "function") dtGuideMaybe(); // the guide (daytrader-guide.js), if it's switched on
}

/* ---------- the workflow strip and the skill list ---------- */

function dtRenderFlow() {
  const have = new Set(DT.files.map((f) => f.path));
  const made = { scanner: "trader/watchlist.json", entry: "trader/entry.json", exit: "trader/plan.json",
    timemachine: "trader/timemachine.json", budget: "trader/orders.json", risk: "trader/state/risk.json", alerts: "trader/alerts.json" };
  $("#dt-flow").innerHTML = DT_FLOW.map(([name, keys]) => `<div class="dt-flow-group"><span class="muted small">${esc(name)}</span>
    <div class="dt-chips">${keys.map((k, i) => {
      const s = dtSkill(k);
      const done = made[k] && have.has(made[k]);
      return `${i ? '<span class="dt-arrow">→</span>' : ""}<button class="dt-chip${DT.sel === k ? " on" : ""}${done ? " done" : ""}" data-skill="${k}"
        title="${done ? esc(made[k]) + " exists" : ""}">${esc(s ? s.title : k)}</button>`;
    }).join("")}</div></div>`).join("");
}

function dtRenderSkills() {
  $("#dt-skills").innerHTML = DT_FLOW.map(([name, keys]) => `<div class="dt-group"><h3>${esc(name)}</h3>${keys.map((k) => {
    const s = dtSkill(k);
    if (!s) return "";
    const running = DT.runs.filter((r) => r.skill === k && r.running).length;
    return `<button class="dt-skill-btn${DT.sel === k ? " on" : ""}" data-skill="${k}">
      <b>${esc(s.title)}</b>${running ? `<span class="tag live">running ${running}</span>` : ""}
      <span>/${esc(s.folder)} · ${s.commands.length} command${s.commands.length === 1 ? "" : "s"}</span></button>`;
  }).join("")}</div>`).join("") +
    `<div class="dt-group"><h3>Not installed</h3><div class="dt-skill-btn off"><b>Order executor</b>
      <span>/trader-broker places orders, so it was left out. Paper only.</span></div></div>`;
}

/* ---------- one skill: its commands and their forms ---------- */

function dtCurrent() {
  const s = dtSkill(DT.sel);
  if (!s) return {};
  const names = s.commands.map((c) => c.name);
  let cmd = DT.cmd[s.key];
  if (!names.includes(cmd)) cmd = names[0];
  DT.cmd[s.key] = cmd;
  return { s, c: s.commands.find((c) => c.name === cmd) };
}

function dtField(o, v) {
  const id = `dt-f-${o.dest}`;
  const label = `<label for="${id}" class="name">${esc(dtLabel(o))}${o.required ? ' <span class="req">required</span>' : ""}</label>`;
  const flag = `<code class="flag">${esc(o.flag || "(" + o.dest + ")")}</code>`;
  const help = [o.help, o.default != null && o.default !== false && o.kind !== "flag" ? `default ${o.default}` : ""].filter(Boolean).join(" · ");
  let input;
  if (o.kind === "flag") {
    input = `<input type="checkbox" id="${id}" data-dest="${o.dest}" data-kind="flag"${v === true ? " checked" : ""}>`;
  } else if (o.nargs === "?" && o.flag) {
    const on = v === true || (typeof v === "string" && v !== "");
    input = `<span class="dt-opt"><input type="checkbox" data-dest="${o.dest}" data-kind="optional"${on ? " checked" : ""} title="Turn on">
      <input type="text" id="${id}" data-for="${o.dest}" placeholder="${esc(o.const ?? "")}" value="${esc(typeof v === "string" ? v : "")}"></span>`;
  } else if (o.kind === "choice") {
    input = `<select id="${id}" data-dest="${o.dest}" data-kind="choice"><option value="">${o.default != null ? "default (" + esc(o.default) + ")" : "—"}</option>
      ${o.choices.map((ch) => `<option value="${esc(ch)}"${v === ch ? " selected" : ""}>${esc(ch)}</option>`).join("")}</select>`;
  } else if (o.kind === "int" || o.kind === "float") {
    input = `<input type="number" id="${id}" data-dest="${o.dest}" data-kind="${o.kind}" step="${o.kind === "int" ? 1 : "any"}"
      placeholder="${esc(o.default ?? "")}" value="${esc(v ?? "")}">`;
  } else {
    const ph = o.kind === "list" ? "space or comma separated" : o.default ?? o.metavar ?? "";
    input = `<input type="text" id="${id}" data-dest="${o.dest}" data-kind="${o.kind}" placeholder="${esc(ph)}" value="${esc(v ?? "")}">`;
  }
  return `<div class="field dt-field${o.kind === "flag" ? " flagrow" : ""}">${label}${input}<div class="help">${flag} ${esc(help)}</div></div>`;
}

function dtRenderSkill() {
  const { s, c } = dtCurrent();
  if (!s) return;
  localStorage.setItem("dt-sel", JSON.stringify({ skill: s.key, command: c ? c.name : null }));
  if (s.error || !c) {
    $("#dt-skill").innerHTML = `<h2>${esc(s.title)}</h2><p class="err">${esc(s.error || "not installed")}</p>`;
    return;
  }
  const saved = JSON.parse(localStorage.getItem(dtKey(s.key, c.name)) || "{}");
  const opts = [...c.options, ...(c.shared || [])];
  const main = opts.filter((o) => !DT_MORE.has(o.dest) || o.required);
  const more = opts.filter((o) => DT_MORE.has(o.dest) && !o.required);
  const about = s.about || "";
  const short = about.split(/(?<=\.)\s/).slice(0, 2).join(" ");
  $("#dt-skill").innerHTML = `
    <div class="dt-skill-head">
      <div><h2>${esc(s.title)} <span class="muted small">/${esc(s.folder)}</span></h2>
        <p class="muted dt-about">${esc(short)}</p>
        ${about.length > short.length ? `<details class="dt-more-about"><summary>Full description</summary><p class="muted">${esc(about)}</p></details>` : ""}</div>
    </div>
    ${s.commands.length > 1 ? `<div class="seg dt-cmds">${s.commands.map((x) => `<button data-cmd="${esc(x.name)}" class="${x.name === c.name ? "on" : ""}"
      title="${esc(x.about)}">${esc(x.name)}</button>`).join("")}</div>` : ""}
    <p class="dt-cmd-about">${esc(c.about)}</p>
    <form id="dt-form" class="dt-form" autocomplete="off">
      <div class="settings">${main.map((o) => dtField(o, saved[o.dest])).join("") || `<p class="muted small">${more.length ? "Its options are files, test clocks and output formats, under the heading below. The defaults work." : "No options: just run it."}</p>`}</div>
      ${more.length ? `<details class="dt-adv"${more.some((o) => saved[o.dest] != null && saved[o.dest] !== "" && saved[o.dest] !== false) ? " open" : ""}>
        <summary>Files, testing and output (${more.length})</summary>
        <div class="settings">${more.map((o) => dtField(o, saved[o.dest])).join("")}</div></details>` : ""}
    </form>
    <div class="dt-cmdline"><span class="muted small">Same command in a terminal (in ~/trading-agent):</span><code id="dt-shown"></code></div>
    <div class="dt-actions">
      <button id="dt-run" class="primary">Run ${esc(c.name || s.title.toLowerCase())}</button>
      <button id="dt-stop" class="danger" hidden>Stop</button>
      <button id="dt-clear" class="ghost">Clear form</button>
      <span class="spacer"></span>
      <label class="dt-repeat" title="Runs again after each run finishes, while this page stays open">
        <input type="checkbox" id="dt-repeat"> Repeat every <input type="number" id="dt-every" min="1" max="240" value="5"> min</label>
      <span class="muted small" id="dt-repeat-note"></span>
    </div>`;
  dtPreview();
  dtShowRunState();
}

function dtValues() {
  const out = {};
  $$("#dt-form [data-dest]").forEach((el) => {
    const dest = el.dataset.dest;
    const kind = el.dataset.kind;
    if (kind === "flag") {
      if (el.checked) out[dest] = true;
    } else if (kind === "optional") {
      if (el.checked) out[dest] = $(`#dt-form [data-for="${dest}"]`).value.trim() || true;
    } else if (el.value.trim() !== "") {
      out[dest] = kind === "int" || kind === "float" ? Number(el.value) : el.value.trim();
    }
  });
  return out;
}

let dtPreviewTimer;
function dtPreview() {
  clearTimeout(dtPreviewTimer);
  dtPreviewTimer = setTimeout(async () => {
    const { s, c } = dtCurrent();
    if (!c) return;
    const values = dtValues();
    localStorage.setItem(dtKey(s.key, c.name), JSON.stringify(values));
    const shown = $("#dt-shown");
    try {
      const r = await api("/api/daytrader/preview", { body: { skill: s.key, command: c.name, values } });
      shown.textContent = r.shown;
      shown.className = "";
      $("#dt-run").disabled = false;
    } catch (e) {
      shown.textContent = e.message;
      shown.className = "err";
      $("#dt-run").disabled = true;
    }
  }, 200);
}

/* ---------- running and watching a command ---------- */

async function dtRun() {
  const { s, c } = dtCurrent();
  const values = dtValues();
  try {
    const r = await api("/api/daytrader/run", { body: { skill: s.key, command: c.name, values } });
    dtWatch(r.id, true);
    DT.runs.unshift(r);
    dtRenderRuns();
    dtRenderSkills();
  } catch (e) {
    toast(e.message, true);
    dtStopRepeat();
  }
}

function dtWatch(id, fresh = false) {
  DT.run = id;
  DT.size = 0;
  DT.viewing = null;
  $("#dt-output").textContent = fresh ? "Starting…\n" : "";
  clearTimeout(DT.timer);
  dtPoll();
}

async function dtPoll() {
  const id = DT.run;
  if (id == null) return;
  let r;
  try {
    r = await api(`/api/daytrader/runs/${id}?since=${DT.size}`);
  } catch (e) {
    $("#dt-out-note").textContent = e.message;
    return;
  }
  if (id !== DT.run) return;
  const out = $("#dt-output");
  if (DT.size === 0) out.textContent = "";
  const stick = out.scrollTop + out.clientHeight >= out.scrollHeight - 30;
  out.textContent += r.output;
  DT.size = r.size;
  if (stick) out.scrollTop = out.scrollHeight;
  $("#dt-out-title").textContent = r.shown;
  $("#dt-out-note").innerHTML = r.running ? `<span class="tag live">running ${Math.round(r.seconds)}s</span>`
    : `${r.stopped ? "stopped" : "finished"} at ${dtWhen(r.ended)} · ${r.seconds}s · exit code ${r.code}
       <span class="muted" title="These tools answer with exit codes: 1 often means nothing triggered or nothing rang, not an error">(?)</span>`;
  dtShowRunState(r);
  if (r.running) {
    DT.timer = setTimeout(dtPoll, 1000);
  } else {
    dtFinished(r, out.textContent);
  }
}

function dtShowRunState(r) {
  const run = r || DT.runs.find((x) => x.id === DT.run);
  const { s, c } = dtCurrent();
  const mine = run && run.skill === s?.key && run.command === c?.name && run.running;
  if ($("#dt-stop")) $("#dt-stop").hidden = !mine;
  if ($("#dt-run")) $("#dt-run").textContent = mine ? "Run again" : `Run ${c?.name || s?.title.toLowerCase() || ""}`;
}

const dtNotified = new Set();
function dtFinished(r, text) {
  const i = DT.runs.findIndex((x) => x.id === r.id);
  if (i >= 0) DT.runs[i] = { ...DT.runs[i], ...r, running: false };
  dtRenderRuns();
  dtRenderSkills();
  dtRefreshFiles();
  if (!dtNotified.has(r.id)) {
    dtNotified.add(r.id);
    const rang = r.skill === "alerts" && r.command === "check" && r.code === 0;
    const triggered = r.skill === "entry" && /\bTRIGGERED\b/.test(text);
    const lines = text.trim().split("\n");
    const hit = lines.filter((l) => /^\s*(ALERT|TRIGGERED)\b/.test(l));
    if (rang || triggered) dtNotify(rang ? "Price alert rang" : "Entry triggered", (hit.length ? hit : lines).slice(0, 3).join("\n"));
  }
  if (DT.repeat && DT.repeat.skill === r.skill && DT.repeat.command === r.command) {
    const mins = Math.max(1, Number($("#dt-every")?.value || DT.repeat.every));
    DT.repeatAt = Date.now() + mins * 60000;
    clearTimeout(DT.repeat.timer);
    DT.repeat.timer = setTimeout(dtRepeatNow, mins * 60000);
    dtRepeatNote();
  }
}

function dtNotify(title, body) {
  toast(`${title}: ${body.split("\n")[0]}`);
  if ("Notification" in window && Notification.permission === "granted") new Notification(title, { body });
}

function dtRepeatNow() {
  const rp = DT.repeat;
  if (!rp) return;
  if (DT.sel !== rp.skill || DT.cmd[rp.skill] !== rp.command) {
    DT.sel = rp.skill;
    DT.cmd[rp.skill] = rp.command;
    dtRenderFlow();
    dtRenderSkills();
    dtRenderSkill();
    $("#dt-repeat").checked = true;
  }
  dtRun();
}

function dtRepeatNote() {
  const n = $("#dt-repeat-note");
  if (!n) return;
  const rp = DT.repeat;
  const here = rp && rp.skill === DT.sel && rp.command === DT.cmd[DT.sel];
  if ($("#dt-repeat")) $("#dt-repeat").checked = !!here;
  n.textContent = !rp ? "" : here ? (DT.repeatAt ? `next run ${etTime(new Date(DT.repeatAt))} ET` : "repeating")
    : `repeating ${dtSkill(rp.skill)?.title} ${rp.command || ""}`;
}

function dtStopRepeat() {
  if (DT.repeat) clearTimeout(DT.repeat.timer);
  DT.repeat = null;
  DT.repeatAt = null;
  dtRepeatNote();
}

/* ---------- runs, files and limits ---------- */

let dtRunsTimer;
async function dtPollRuns() {
  clearTimeout(dtRunsTimer);
  if (activeTab() !== "daytrader" || document.hidden) {
    dtRunsTimer = setTimeout(dtPollRuns, 15000);
    return;
  }
  try {
    DT.runs = await api("/api/daytrader/runs");
    dtRenderRuns();
    dtRenderSkills();
  } catch { /* the server is restarting */ }
  dtRunsTimer = setTimeout(dtPollRuns, DT.runs.some((r) => r.running) ? 3000 : 15000);
}

function dtRenderRuns() {
  const rows = DT.runs.slice(0, 25);
  $("#dt-runs").innerHTML = `<div class="panel-head"><h3>Runs</h3><span class="muted small">this server, newest first</span></div>
    ${rows.length ? `<div class="dt-runs">${rows.map((r) => `<button class="dt-run-row${r.id === DT.run ? " on" : ""}" data-run="${r.id}" title="${esc(r.shown)}">
      <b>${esc(dtSkill(r.skill)?.title || r.skill)}${r.command ? " · " + esc(r.command) : ""}</b>
      <span>${r.running ? '<span class="tag live">running</span>' : r.stopped ? "stopped" : "exit " + r.code} · ${dtWhen(r.started)}</span>
    </button>`).join("")}</div>` : '<p class="muted small">Nothing run yet.</p>'}`;
}

async function dtRefreshFiles() {
  try {
    DT.files = (await api("/api/daytrader")).files;
  } catch { return; }
  dtRenderFiles();
  dtRenderFlow();
}

function dtRenderFiles() {
  $("#dt-files").innerHTML = `<div class="panel-head"><h3>Files in trader/</h3><button class="ghost small" id="dt-files-refresh">Refresh</button></div>
    ${DT.files.length ? `<div class="dt-files">${DT.files.map((f) => `<button class="dt-file${DT.viewing === f.path ? " on" : ""}" data-file="${esc(f.path)}">
      <code>${esc(f.path.replace(/^trader\//, ""))}</code><span>${f.size.toLocaleString()} B · ${dtAgo(f.modified)}</span></button>`).join("")}</div>`
      : '<p class="muted small">Empty. Each skill writes its result here for the next one.</p>'}
    <p class="muted small">How the skills hand work to each other. Click one to read it in the output box.</p>`;
}

async function dtOpenFile(path) {
  try {
    const f = await api(`/api/daytrader/file?path=${encodeURIComponent(path)}`);
    DT.run = null;
    DT.viewing = path;
    clearTimeout(DT.timer);
    $("#dt-out-title").textContent = path;
    $("#dt-out-note").textContent = "file";
    $("#dt-output").textContent = f.json !== undefined ? JSON.stringify(f.json, null, 2) : f.text;
    dtRenderFiles();
    dtRenderRuns();
  } catch (e) {
    toast(e.message, true);
  }
}

function dtRenderConfig() {
  const cf = DT.config || {};
  const ex = cf.example || {};
  const vals = cf.values || {};
  const keys = Object.keys(ex);
  $("#dt-config").innerHTML = `<div class="panel-head"><h3>Your limits</h3><span class="muted small">trader/config.json${cf.exists ? "" : " (not made yet)"}</span></div>
    ${cf.error ? `<p class="err">${esc(cf.error)}</p>` : ""}
    <form id="dt-config-form" class="dt-config">${keys.map((k) => {
      const [label, help] = DT_CONFIG_HELP[k] || [k, ""];
      const v = k in vals ? vals[k] : ex[k];
      const t = typeof ex[k];
      const lock = k === "paper" || k === "broker";
      let input;
      if (t === "boolean") input = `<input type="checkbox" data-key="${k}" data-type="bool"${v ? " checked" : ""}${lock ? " disabled" : ""}>`;
      else if (t === "number") input = `<input type="number" step="any" min="0" data-key="${k}" data-type="num" value="${esc(v)}">`;
      else if (Array.isArray(ex[k])) input = `<input type="text" data-key="${k}" data-type="list" value="${esc((v || []).join(", "))}" placeholder="none">`;
      else input = `<input type="text" data-key="${k}" data-type="text" value="${esc(v)}"${lock ? " disabled" : ""}>`;
      return `<label class="dt-cfg${lock ? " locked" : ""}" title="${esc(k)}"><span><b>${esc(label)}</b>${help ? `<i>${esc(help)}</i>` : ""}</span>${input}</label>`;
    }).join("")}
    <div class="dt-actions"><button class="primary" id="dt-config-save" type="submit">Save limits</button><span class="muted small" id="dt-config-note"></span></div></form>`;
}

async function dtSaveConfig(e) {
  e.preventDefault();
  const values = {};
  $$("#dt-config-form [data-key]").forEach((el) => {
    if (el.disabled) return;
    const k = el.dataset.key;
    const t = el.dataset.type;
    values[k] = t === "bool" ? el.checked : t === "num" ? Number(el.value) : t === "list"
      ? el.value.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean) : el.value.trim();
  });
  try {
    DT.config = await api("/api/daytrader/config", { body: { values } });
    dtRenderConfig();
    $("#dt-config-note").textContent = "Saved.";
    dtRefreshFiles();
  } catch (err) {
    $("#dt-config-note").textContent = err.message;
    $("#dt-config-note").className = "small err";
  }
}

/* ---------- events ---------- */

function dtWire() {
  const pick = (skill, cmd) => {
    DT.sel = skill;
    if (cmd !== undefined) DT.cmd[skill] = cmd;
    dtRenderFlow();
    dtRenderSkills();
    dtRenderSkill();
    dtRepeatNote();
  };
  $("#dt-flow").addEventListener("click", (e) => { const b = e.target.closest("[data-skill]"); if (b) pick(b.dataset.skill); });
  $("#dt-skills").addEventListener("click", (e) => { const b = e.target.closest("[data-skill]"); if (b) pick(b.dataset.skill); });
  $("#dt-skill").addEventListener("click", (e) => {
    const b = e.target.closest("[data-cmd]");
    if (b) return pick(DT.sel, b.dataset.cmd);
    if (e.target.id === "dt-run") dtRun();
    if (e.target.id === "dt-stop" && DT.run != null) {
      api(`/api/daytrader/runs/${DT.run}/stop`, { method: "POST" }).then(dtPoll).catch((x) => toast(x.message, true));
      dtStopRepeat();
    }
    if (e.target.id === "dt-clear") {
      const { s, c } = dtCurrent();
      localStorage.removeItem(dtKey(s.key, c.name));
      dtRenderSkill();
    }
  });
  $("#dt-skill").addEventListener("input", (e) => {
    if (e.target.id === "dt-every") return;
    if (e.target.dataset.for) {  // typing a path turns its option on
      const box = $(`#dt-form [data-dest="${e.target.dataset.for}"]`);
      if (box) box.checked = e.target.value.trim() !== "" || box.checked;
    }
    if (e.target.closest("#dt-form")) dtPreview();
  });
  $("#dt-skill").addEventListener("change", (e) => {
    if (e.target.id !== "dt-repeat") return;
    if (e.target.checked) {
      if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
      DT.repeat = { skill: DT.sel, command: DT.cmd[DT.sel], every: Number($("#dt-every").value) || 5 };
      DT.repeatAt = null;
      dtRun();
    } else {
      dtStopRepeat();
    }
  });
  $("#dt-skill").addEventListener("submit", (e) => { e.preventDefault(); dtRun(); });
  $("#dt-runs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-run]");
    if (!b) return;
    dtWatch(Number(b.dataset.run));
    dtRenderRuns();
  });
  $("#dt-files").addEventListener("click", (e) => {
    if (e.target.id === "dt-files-refresh") return dtRefreshFiles();
    const b = e.target.closest("[data-file]");
    if (b) dtOpenFile(b.dataset.file);
  });
  $("#dt-config").addEventListener("submit", dtSaveConfig);
}

loaders.daytrader = dtStart;
if (activeTab() === "daytrader") dtStart(); // app.js opened this tab before this file loaded
