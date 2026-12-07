/* The desktop app's home page: paste a link, watch the runs, open charts.
 * Talks to /app/api/* with the token the server put in window.APP_TOKEN
 * (see desktop/server.py for why). No build step: plain DOM. */
"use strict";

const PHASES = {
  download: "Downloading the video",
  calibrate: "Finding the cameras",
  proxy: "Preparing the overhead view",
  profile: "Finding games and ends",
  detect: "Reading the stones",
  scoreboard: "Reading the scoreboard",
  rules: "Putting the game together",
  done: "Done",
};
const STATE_LABEL = { queued: "waiting", running: "working", done: "ready",
                      failed: "failed", cancelled: "stopped" };

const $ = id => document.getElementById(id);

async function api(path, body) {
  const opts = { headers: { "X-App-Token": window.APP_TOKEN } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(`/app/api/${path}`, opts);
  const data = r.headers.get("Content-Type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.error) || `request failed (${r.status})`);
  return data;
}

function fmtBytes(n) {
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(1)} GB`;
  if (n >= 1024 ** 2) return `${Math.round(n / 1024 ** 2)} MB`;
  return `${Math.round(n / 1024)} KB`;
}

function fmtTime(s) {
  if (s === null || s === undefined) return "";
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v);
  }
  for (const c of children) if (c !== null && c !== undefined) node.append(c);
  return node;
}

/* The start-time box a person is typing in must survive the 2 s refresh. */
const editing = {};

function runCard(run) {
  const active = run.state === "queued" || run.state === "running";
  const title = run.title || run.id;
  const card = el("li", { class: "run", "data-id": run.id },
    el("div", { class: "top" },
      el("span", { class: "title" }, title),
      el("span", { class: `state ${run.state}` }, STATE_LABEL[run.state] || run.state)));

  if (run.state === "running") {
    const pct = Math.max(2, Math.round((run.fraction || 0) * 100));
    card.append(el("div", { class: "bar" }, el("div", { style: `width:${pct}%` })));
    card.append(el("p", { class: "msg" },
      `${PHASES[run.phase] || run.phase || "Starting"}${run.message ? ` — ${run.message}` : ""}`));
  } else if (run.state === "failed") {
    card.append(el("p", { class: "error" }, run.error || "failed"));
  } else if (run.state === "done") {
    const games = run.games || [];
    const desc = games.length
      ? games.map(g => `${g.practice ? "practice" : "game"} at ${fmtTime(g.start_s)}, ${g.ends} ends`).join(" · ")
      : "No games were found in this video.";
    card.append(el("p", { class: "msg" }, desc));
  } else if (run.state === "queued") {
    card.append(el("p", { class: "msg" }, "Waiting for the game before it to finish."));
  }

  if (run.club_used && run.state !== "queued") {
    const label = clubLabel(run.club_used);
    const how = { channel: "from its YouTube channel", video: "worked out from the video",
                  chosen: "as chosen" }[run.club_how] || "";
    card.append(el("p", { class: "hint" }, `Club: ${label}${how ? ` (${how})` : ""}`));
  }

  const actions = el("div", { class: "actions" });
  if (run.state === "done") {
    actions.append(el("button", { onclick: () => window.open(`/runs/${run.id}/index.html`, "_blank") },
                      "Open chart"));
    const box = el("input", { "aria-label": "Game starts at", placeholder: "start 0:00:00",
                              value: editing[run.id] ?? fmtTime(run.start_s),
                              oninput: e => { editing[run.id] = e.target.value; } });
    actions.append(box, el("button", { class: "secondary", onclick: async () => {
      try {
        await api(`runs/${run.id}/start`, { start: box.value });
        delete editing[run.id];
        refresh();
      } catch (err) { alert(err.message); }
    } }, "Set start"));
  }
  if (active) {
    actions.append(el("button", { class: "secondary",
      onclick: () => api(`runs/${run.id}/cancel`, {}).then(refresh) }, "Stop"));
  } else {
    actions.append(el("button", { class: "secondary",
      onclick: () => api(`runs/${run.id}/rerun`, {}).then(refresh) }, "Run again"));
    actions.append(el("button", { class: "secondary", onclick: async () => {
      if (!confirm(`Delete "${title}" and its chart (including any corrections)?`)) return;
      await api(`runs/${run.id}/delete`, {});
      refresh();
    } }, "Delete"));
  }
  actions.append(el("a", { href: `https://www.youtube.com/watch?v=${run.id}`, target: "_blank",
                           rel: "noopener", class: "hint" }, "YouTube"));
  card.append(actions);
  return card;
}

let lastSettings = null;
let clubList = [];

function clubLabel(name) {
  const c = clubList.find(c => c.name === name);
  return c ? c.label : name;
}

function fillClubs(clubs) {
  if (!clubs || clubList.length) return;
  clubList = clubs;
  const box = $("club");
  for (const c of clubs) box.append(el("option", { value: c.name }, c.label));
}

function render(state) {
  fillClubs(state.clubs);
  $("device").textContent = state.device ? `Models on: ${state.device}` : "";
  $("version").textContent = state.version;
  $("cache-size").textContent = fmtBytes(state.cache_bytes || 0);
  $("low-ram").hidden = !state.low_ram;
  if (state.low_ram) {
    $("low-ram").textContent = `This computer has ${fmtBytes(state.ram_bytes)} of memory; the app `
      + "needs 16 GB. A game may run very slowly or fail. Close other large programs while it works.";
  }
  const upd = state.update && state.update.app;
  const safe = upd && /^https:\/\/github\.com\//.test(upd.url || "");
  $("update").hidden = !safe;
  if (safe) {
    $("update").replaceChildren("A newer version (", upd.version, ") is available: ",
      el("a", { href: upd.url, target: "_blank", rel: "noopener" }, "download it"), ".");
  }
  if (JSON.stringify(state.settings) !== lastSettings) {
    lastSettings = JSON.stringify(state.settings);
    if (document.activeElement !== $("cookies")) $("cookies").value = state.settings.cookies || "";
  }
  const focused = document.activeElement?.closest?.(".run")?.dataset.id;
  if (focused && editing[focused] !== undefined) return;   // don't redraw under the typist
  $("runs").replaceChildren(...state.runs.map(runCard));
  $("empty").hidden = state.runs.length > 0;
}

async function refresh() {
  try {
    render(await api("state"));
  } catch (err) {
    $("device").textContent = "Curling Score has stopped — start it again from the Start menu.";
  }
}

$("submit").addEventListener("submit", async e => {
  e.preventDefault();
  $("submit-error").hidden = true;
  try {
    await api("runs", { url: $("url").value, start: $("start").value, format: $("format").value,
                        club: $("club").value });
    $("url").value = "";
    $("start").value = "";
    refresh();
  } catch (err) {
    $("submit-error").textContent = err.message;
    $("submit-error").hidden = false;
  }
});

/* A link with &t= already says where the game starts: show it. */
$("url").addEventListener("input", () => {
  try {
    const u = new URL($("url").value);
    const t = u.searchParams.get("t") || u.searchParams.get("start");
    if (t && !$("start").value) {
      const m = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?$/.exec(t);
      if (m) $("start").value = fmtTime((+m[1] || 0) * 3600 + (+m[2] || 0) * 60 + (+m[3] || 0));
    }
  } catch { /* not a URL yet */ }
});

const say = text => { $("settings-msg").textContent = text; };

$("save-cookies").addEventListener("click", async () => {
  try {
    await api("settings", { cookies: $("cookies").value });
    say("Saved.");
  } catch (err) { say(err.message); }
});

$("free-space").addEventListener("click", async () => {
  const r = await api("free-space", {});
  say(`Freed ${fmtBytes(r.freed_bytes)}.`);
  refresh();
});

$("diagnostics").addEventListener("click", async () => {
  const text = await api("diagnostics");
  try {
    await navigator.clipboard.writeText(text);
    say("Copied. Paste it into an email or an issue on GitHub.");
  } catch {
    const w = window.open("", "_blank");
    w.document.body.append(el("pre", {}, text));
  }
});

$("quit").addEventListener("click", async () => {
  if (!confirm("Quit Curling Score? A game being analysed will stop.")) return;
  clearInterval(ticker);
  await api("quit", {});
  document.body.replaceChildren(el("main", {}, el("p", {}, "Curling Score has quit. You can close this tab.")));
});

refresh();
const ticker = setInterval(refresh, 2000);
