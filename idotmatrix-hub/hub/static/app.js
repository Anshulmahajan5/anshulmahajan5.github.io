"use strict";
/* Pixel Hub control panel. Talks to the local Python app on 127.0.0.1. */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let META = null, CFG = null, ST = null, logSince = 0, cpuHist = [], saveTimer = null;

// ------------------------------------------------------------------ api
async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": typeof body === "string" ? "text/plain" : "application/json" },
    body: typeof body === "string" ? body : JSON.stringify(body),
  };
  const r = await fetch(path, opt);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "show" + (err ? " err" : "");
  clearTimeout(t._h);
  t._h = setTimeout(() => (t.className = ""), 2200);
}
async function act(action, extra = {}) {
  try {
    const r = await api("/api/action", { action, ...extra });
    if (r.ok === false) throw new Error(r.error);
    return r;
  } catch (e) { toast(e.message, true); }
}

// ------------------------------------------------------------------ config binding
const getPath = (o, p) => p.split(".").reduce((a, k) => (a == null ? undefined : a[k]), o);
function setPath(o, p, v) {
  const ks = p.split(".");
  let a = o;
  ks.slice(0, -1).forEach((k) => { if (a[k] == null) a[k] = {}; a = a[k]; });
  a[ks[ks.length - 1]] = v;
}
function scheduleSave(msg = "Saved") {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    try { await api("/api/config", CFG); toast(msg); refreshGallery(); }
    catch (e) { toast("Could not save: " + e.message, true); }
  }, 350);
}
function readInput(el) {
  if (el.type === "checkbox") return el.checked;
  if (el.dataset.list !== undefined) return el.value.split(",").map((s) => s.trim()).filter(Boolean);
  if (el.dataset.num !== undefined) {
    if (el.value === "" && el.dataset.nullable !== undefined) return null;
    const n = Number(el.value);
    return Number.isFinite(n) ? n : 0;
  }
  return el.value;
}
function writeInput(el, v) {
  if (el.type === "checkbox") el.checked = !!v;
  else if (Array.isArray(v)) el.value = v.join(", ");
  else el.value = v ?? "";
}
function bindAll(root = document) {
  $$("[data-path]", root).forEach((el) => {
    if (el._bound) return;
    el._bound = true;
    const path = el.dataset.path;
    let v = getPath(CFG, path);
    if (v === undefined && el.dataset.default !== undefined) v = el.dataset.default;
    writeInput(el, v);
    const ev = el.type === "range" ? "change" : (el.tagName === "SELECT" || el.type === "checkbox" || el.type === "color") ? "change" : "input";
    el.addEventListener(ev, () => {
      setPath(CFG, path, readInput(el));
      scheduleSave();
      if (el.dataset.rerender) RERENDER[el.dataset.rerender]?.();
    });
  });
}

// ------------------------------------------------------------------ form builders
function field(path, label, type = "text", o = {}) {
  const help = o.help ? `<small>${o.help}</small>` : "";
  const extra = (o.rerender ? ` data-rerender="${o.rerender}"` : "");
  let input;
  switch (type) {
    case "bool":
      input = `<span class="switch"><input type="checkbox" data-path="${path}"${extra}><b></b></span>`;
      break;
    case "num":
      input = `<input type="number" data-path="${path}" data-num ${o.nullable ? "data-nullable" : ""}
        ${o.min != null ? `min="${o.min}"` : ""} ${o.max != null ? `max="${o.max}"` : ""} step="${o.step || 1}" placeholder="${o.placeholder || ""}"${extra}>`;
      break;
    case "select":
      input = `<select data-path="${path}" ${o.num ? "data-num" : ""}${extra}>${o.options.map(([v, l]) =>
        `<option value="${esc(v)}">${esc(l)}</option>`).join("")}</select>`;
      break;
    case "list":
      input = `<input data-path="${path}" data-list placeholder="${esc(o.placeholder || "comma, separated")}"${extra}>`;
      break;
    case "password":
      input = `<input type="password" data-path="${path}" autocomplete="off" placeholder="${esc(o.placeholder || "")}"${extra}>`;
      break;
    default:
      input = `<input type="${type}" data-path="${path}" placeholder="${esc(o.placeholder || "")}"${extra}>`;
  }
  return `<label class="f${o.wide ? " wide" : ""}"><span>${label}${help}</span>${input}</label>`;
}
function fillForm(id, html) {
  const el = $(id);
  const h3 = el.querySelector("h3");
  el.innerHTML = "";
  if (h3) el.appendChild(h3);
  el.insertAdjacentHTML("beforeend", html);
  bindAll(el);
}

// ------------------------------------------------------------------ tabs
function showTab(name) {
  $$("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$("section.tab").forEach((s) => s.classList.toggle("active", s.id === "tab-" + name));
  history.replaceState(null, "", "#" + name);
  if (name === "screens") refreshGallery();
}

// ------------------------------------------------------------------ formatting
const pad = (n) => String(n).padStart(2, "0");
function fmtClock(d, h24 = CFG?.device?.hour24) {
  if (h24) return [`${pad(d.getHours())}:${pad(d.getMinutes())}`, ""];
  return [`${d.getHours() % 12 || 12}:${pad(d.getMinutes())}`, d.getHours() < 12 ? "AM" : "PM"];
}
const fmtTime = (iso) => { if (!iso) return "-"; const [t, ap] = fmtClock(new Date(iso)); return `${t} ${ap}`.trim(); };
function fmtDateTime(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }) + ", " + fmtTime(iso);
}
function mmss(s) {
  s = Math.max(0, Math.floor(s));
  if (s >= 3600) return `${Math.floor(s / 3600)}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
  return `${Math.floor(s / 60)}:${pad(s % 60)}`;
}
function ago(t) {
  const m = Math.floor((Date.now() / 1000 - t) / 60);
  if (m < 1) return "now";
  if (m < 60) return m + "m";
  return Math.floor(m / 60) + "h";
}
function rate(b) {
  if (b >= 1e6) return (b / 1e6).toFixed(1) + " MB/s";
  if (b >= 1e3) return Math.round(b / 1e3) + " KB/s";
  return Math.round(b || 0) + " B/s";
}
function weatherIcon(code, day) {
  if (code == null) return "cloud";
  if (code === 0) return day ? "sun" : "moon";
  if (code === 1 || code === 2) return day ? "partly" : "moon";
  if (code === 3) return "cloud";
  if (code === 45 || code === 48) return "fog";
  if ([71, 73, 75, 77, 85, 86].includes(code)) return "snow";
  if (code >= 95) return "storm";
  if (code >= 51 && code <= 82) return "rain";
  return "cloud";
}
const WEATHER_WORD = { sun: "Clear", moon: "Clear night", partly: "Partly Cloudy", cloud: "Cloudy",
  fog: "Fog", snow: "Snow", storm: "Thunderstorm", rain: "Rain" };

// ------------------------------------------------------------------ dashboard
function setDot(el, kind) { el.className = "dot" + (kind ? " " + kind : ""); }

function renderDashboard() {
  const now = new Date(ST.now);
  const [t, ap] = fmtClock(now);
  $("#d-time").textContent = t;
  $("#d-ampm").textContent = ap;
  $("#d-date").textContent = now.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
  setDot($("#d-online"), ["connected", "preview"].includes(ST.device.status) ? "ok" : "bad");

  const w = ST.weather;
  if (w && w.temp != null) {
    const ic = weatherIcon(w.code, w.is_day);
    const src = `/api/icon/${ic}.png`;
    if (!$("#d-wicon").src.endsWith(src)) $("#d-wicon").src = src;
    $("#d-temp").textContent = `${Math.round(w.temp)}°${w.unit || "C"}`;
    $("#d-cond").textContent = WEATHER_WORD[ic];
  } else {
    const ws = (ST.source_status || {}).weather;
    $("#d-cond").textContent = !CFG.weather.enabled ? "Weather off" : ws && !ws.ok ? "Weather problem: see Connections" : "Getting weather…";
  }

  // alarm
  $("#d-alarm").hidden = !ST.alarm.ringing;
  if (ST.calendar.first) $("#d-alarm-t").textContent = `${ST.calendar.first.title} at ${fmtTime(ST.calendar.first.start)}`;

  // slack
  const sl = ST.recent_alerts.find((a) => a.kind === "slack");
  const sn = ST.unread.filter((r) => r.key === "slack").reduce((a, r) => a + Number(r.value), 0);
  $("#d-slack").classList.toggle("muted", !CFG.slack.enabled);
  $("#d-slack-m").textContent = sl ? "• " + ago(sl.time) : (CFG.slack.enabled ? "" : "• off");
  const sst = (ST.source_status || {}).slack;
  $("#d-slack-t").innerHTML = sl ? `<b style="color:#fff">${esc(sl.sender)}</b>&nbsp; ${esc(sl.text)}`
    : (CFG.slack.enabled && sst && !sst.ok ? "Not connected: see Connections → Slack" : "No new messages");
  $("#d-slack-n").hidden = !sn;
  $("#d-slack-n").textContent = sn;

  // mail
  const ml = ST.recent_alerts.find((a) => a.kind === "mail");
  const mn = ST.unread.filter((r) => (r.key || "").startsWith("mail")).reduce((a, r) => a + Number(r.value), 0);
  $("#d-mail").classList.toggle("muted", !CFG.mail.enabled);
  $("#d-mail-m").textContent = ml ? "• " + ago(ml.time) : (CFG.mail.enabled ? "" : "• off");
  $("#d-mail-t").innerHTML = ml ? `<b style="color:#fff">${esc(ml.sender)}</b>&nbsp; ${esc(ml.text)}` : "No new mail";
  $("#d-mail-n").textContent = mn ? `${mn} unread` : "";

  // meeting
  const next = ST.meetings.find((m) => new Date(m.end) > now);
  $("#d-meet").classList.toggle("muted", !CFG.calendar.enabled);
  if (next) {
    const until = (new Date(next.start) - now) / 1000;
    $("#d-meet-m").textContent = until > 0 ? "• in " + mmss(until) : "• now";
    $("#d-meet-t").textContent = next.title;
    $("#d-meet-n").textContent = fmtTime(next.start);
    $("#d-meet-b").style.width = Math.max(0, Math.min(100, 100 - until / 36)) + "%";
  } else {
    $("#d-meet-m").textContent = CFG.calendar.enabled ? "" : "• off";
    $("#d-meet-t").textContent = "No upcoming meetings";
    $("#d-meet-n").textContent = "";
    $("#d-meet-b").style.width = "0";
  }

  // music
  const mu = ST.music;
  $("#d-music").hidden = !mu;
  if (mu) {
    $("#d-music-t").textContent = mu.title + (mu.artist ? " - " + mu.artist : "");
    $("#d-music-n").textContent = mu.duration ? `${mmss(mu.position)} / ${mmss(mu.duration)}` : "";
    $("#d-music-b").style.width = mu.duration ? (100 * mu.position / mu.duration) + "%" : "0";
    $("#d-music-m").textContent = mu.playing ? "" : "• paused";
  }

  // render
  const re = ST.render;
  $("#d-render").hidden = !re;
  if (re) {
    $("#d-render-t").textContent = re.name + (re.jobs > 1 ? ` + ${re.jobs - 1} more in queue` : "") +
      (re.frames ? ` · frame ${Math.round(re.frame || 0)}/${Math.round(re.frames)}` : "") +
      (re.source === "detected" ? " (detected by CPU use)" : "");
    $("#d-render-n").textContent = re.progress != null ? Math.round(re.progress * 100) + "%" : "…";
    $("#d-render-m").textContent = re.eta ? "• ETA " + mmss(re.eta) : "• " + mmss(Date.now() / 1000 - re.started);
    $("#d-render-b").style.width = re.progress != null ? re.progress * 100 + "%" : "100%";
  }

  // pc
  const pc = ST.pc || {};
  if (pc.cpu != null) {
    cpuHist.push(pc.cpu);
    cpuHist = cpuHist.slice(-8);
    $("#d-cpu").textContent = Math.round(pc.cpu) + "%";
    $("#d-spark").innerHTML = cpuHist.map((v) => `<i style="height:${Math.max(6, v)}%"></i>`).join("");
    $("#d-down").textContent = "↓ " + rate(pc.net_down);
    $("#d-up").textContent = "↑ " + rate(pc.net_up);
    $("#d-ram").textContent = `RAM ${Math.round(pc.ram)}%`;
    $("#d-gpu").textContent = pc.gpu != null ? `GPU ${Math.round(pc.gpu)}%` + (pc.gpu_temp != null ? ` · ${Math.round(pc.gpu_temp)}°C` : "") : "";
  }
  $("#d-apps").innerHTML = (ST.apps || []).map((a) =>
    `<div class="a"><span><span class="sw" style="background:${a.color}"></span>${esc(a.label)}</span>
      <span class="dot ${a.running ? "ok" : ""}"></span></div>`).join("") ||
    `<div class="help">Add apps to watch in Connections → PC usage.</div>`;

  $("#screen-name").textContent = (ST.screen || "-").replace("_", " + ").toUpperCase();
}

function renderSourceStatus() {
  const st = ST.source_status || {};
  $$("[data-src]").forEach((el) => {
    const key = el.dataset.src;
    const rows = Object.entries(st).filter(([k]) => k === key || k.startsWith(key + ":"));
    const enabled = getPath(CFG, key + ".enabled");
    if (!enabled) { el.innerHTML = `<span class="srcoff">Turned off</span>`; return; }
    el.innerHTML = rows.length ? rows.map(([, v]) =>
      `<div class="${v.ok ? "srcok" : "srcbad"}">${v.ok ? "✅" : "⚠️"} ${esc(v.message)}</div>`).join("")
      : `<span class="srcoff">Starting…</span>`;
  });
}
function renderCare() {
  const w = ST.writes || {};
  $("#cs-hour").textContent = w.hour ?? "-";
  $("#cs-day").textContent = w.day ?? "-";
  const fm = ST.frame_mode || {};
  $("#cs-bright").textContent = fm.off ? "OFF" : (fm.brightness != null ? fm.brightness + "%" : "-");
  const why = fm.off ? (fm.away ? "Screen is off because you're away." : "Screen is off for the night.")
    : fm.away ? "Dimmed because you're away." : fm.quiet ? "Dimmed for quiet hours." : "";
  $("#cs-mode").textContent = why;
  $("#frame-mode").textContent = why;
  const su = ST.self_usage || {};
  $("#su-cpu").textContent = su.cpu != null ? su.cpu.toFixed(1) + "%" : "-";
  $("#su-ram").textContent = su.ram_mb != null ? Math.round(su.ram_mb) + " MB" : "-";
  $("#su-prio").textContent = ST.priority || "-";
}
function renderPcnLog() {
  const box = $("#pcn-log");
  if (!box) return;
  const rows = ST.pcn_log || [];
  box.innerHTML = rows.length ? rows.map((r) => `<div class="${r.shown ? "ok" : "no"}">
      <span>${new Date(r.time * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
      <b>${esc(r.app)}</b><span class="t">${esc(r.title)}</span>
      <span>${r.shown ? "shown" : esc(r.why)}</span></div>`).join("")
    : `<span class="help">Nothing new from Windows since Pixel Hub started.</span>`;
}
function renderShare() {
  const p = ST.paused_until;
  $("#share-idle").hidden = !!p;
  $("#share-on").hidden = !p;
  if (p) {
    $("#share-until").textContent = p === "forever"
      ? "Open the iDotMatrix app on your phone now. Pixel Hub stays off the frame until you resume."
      : `Open the iDotMatrix app on your phone now. Pixel Hub takes the frame back at ${fmtTime(new Date(p * 1000).toISOString())}.`;
  }
}
function renderPower() {
  const b = $("#frame-power");
  b.textContent = ST.manual_off ? "Turn frame on" : "Turn frame off";
  b.classList.toggle("primary", !!ST.manual_off);
}
function renderStatus() {
  const dev = ST.device || {};
  const dk = { connected: "ok", preview: "ok", searching: "warn", connecting: "warn" }[dev.status] || "bad";
  setDot($("#p-dev"), dk); setDot($("#r-dev"), dk);
  const label = dev.status === "connected" ? "Frame connected" : dev.status === "preview" ? "Preview mode" : `Frame ${dev.status || "?"}`;
  $("#p-dev-t").textContent = label; $("#r-dev-t").textContent = label;
  $("#f-status").textContent = dev.message || dev.status;
  $("#f-addr").textContent = dev.address || "-";

  const c = ST.calendar;
  if (ST.alarm.ringing) { setDot($("#p-alarm"), "bad"); $("#p-alarm-t").textContent = "Alarm ringing!"; }
  else if (c.alarm_at) { setDot($("#p-alarm"), "ok"); $("#p-alarm-t").textContent = "Alarm " + fmtTime(c.alarm_at); }
  else { setDot($("#p-alarm"), ""); $("#p-alarm-t").textContent = "Alarm off"; }

  setDot($("#r-awake"), ST.keep_awake === "on" ? "ok" : "warn");
  $("#r-awake-t").textContent = ST.keep_awake;
  const ph = ST.sources.phone;
  setDot($("#r-phone"), ph ? "ok" : "");
  $("#r-phone-t").textContent = ph ? `${META.lan_ip}:${CFG.phone.port}` : "off";
}

// ------------------------------------------------------------------ calendar tab
function renderCalendar() {
  const c = ST.calendar;
  $("#c-alarm").textContent = c.alarm_at ? fmtTime(c.alarm_at) : "OFF";
  $("#c-alarm").classList.toggle("off", !c.alarm_at);
  $("#c-msg").textContent = c.error ? "⚠ " + c.error : (c.message || "-");
  $("#c-target").textContent = c.target ? new Date(c.target + "T12:00").toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }) : "-";
  $("#c-first").textContent = c.first ? `${c.first.title} at ${fmtTime(c.first.start)}` : "None";
  $("#c-last").textContent = c.last_check ? fmtDateTime(c.last_check) : "-";
  $("#c-next").textContent = c.next_check ? fmtDateTime(c.next_check) : "-";
  $("#c-snooze").hidden = $("#c-dismiss").hidden = !ST.alarm.ringing;
  $("#alarm-card").classList.toggle("ringing", !!ST.alarm.ringing);
  $("#c-history").innerHTML = (c.history || []).map((h) => `<li>${esc(h)}</li>`).join("") || "<li>No checks yet</li>";
  $("#c-meetings").innerHTML = ST.meetings.length ? ST.meetings.map((m) =>
    `<div>${fmtDateTime(m.start)} · <b>${esc(m.title)}</b></div>`).join("") : "No upcoming meetings found.";

  const steps = $$("#g-steps li");
  steps.slice(0, 5).forEach((li) => li.classList.toggle("done", !!c.has_client));
  steps[5].classList.toggle("done", !!c.connected);
  steps[6].classList.toggle("done", !!c.connected && CFG.calendar.enabled);
  $("#g-connect").disabled = !c.has_client || c.connecting;
  $("#g-connect").textContent = c.connected ? "Reconnect" : (c.connecting ? "Waiting for Google…" : "Connect Google Calendar");
  $("#g-disconnect").hidden = !c.connected;
  $("#g-status").innerHTML = c.connected
    ? `✅ Connected${c.account ? " as <b>" + esc(c.account) + "</b>" : ""}.${CFG.calendar.enabled ? "" : " Turn on <i>Use Google Calendar</i> in Alarm settings."}`
    : (c.connecting ? "A Google sign-in tab should have opened in your browser." : "");
}

// ------------------------------------------------------------------ screens tab
const SCREEN_TOGGLE = {
  clock: "display.idle_screens.clock", weather_pc: "display.idle_screens.weather_pc", pc: "display.idle_screens.pc",
  apps: "display.idle_screens.apps", notifications: "display.idle_screens.notifications", unread: "display.idle_screens.unread",
  music: "music.enabled", mail: "mail.enabled", slack: "slack.enabled", phone: "phone.enabled",
  meeting: "calendar.enabled", render: "render.enabled", alarm: "calendar.alarm_enabled",
};
function buildGallery() {
  $("#gallery").innerHTML = META.screens.map((s) => `
    <div class="tile" data-screen="${s.id}">
      <div class="pv"><img class="px" data-src="/api/screen/${s.id}.png" alt=""></div>
      <div class="hd"><b>${esc(s.label)}</b>
        <span class="switch"><input type="checkbox" data-path="${SCREEN_TOGGLE[s.id]}" data-rerender="tiles"><b></b></span></div>
      <div class="desc">${esc(s.desc)}</div>
      <div class="ft"><input type="color" data-path="display.colors.${s.id}" data-default="${META.default_colors[s.id] || "#cccccc"}">
        <span>${(META.screen_options[s.id] || []).length ? `<button class="btn small" data-custom="${s.id}">Customize</button>` : ""}
        <button class="btn small" data-show="${s.id}">Show</button></span></div>
      <div class="opts" id="opts-${s.id}" hidden>${screenOptionFields(s.id)}</div>
    </div>`).join("");
  bindAll($("#gallery"));
  $$("[data-custom]").forEach((b) => b.addEventListener("click", () => {
    const el = $("#opts-" + b.dataset.custom);
    el.hidden = !el.hidden;
    b.textContent = el.hidden ? "Customize" : "Done";
  }));
  $$("[data-show]").forEach((b) => b.addEventListener("click", () => {
    act("show", { screen: b.dataset.show }); toast("Showing on the frame for 15 s");
  }));
  RERENDER.tiles();
}
function screenOptionFields(id) {
  const opts = META.screen_options[id] || [];
  return opts.map((o) => {
    const path = `display.screen_opts.${id}.${o.key}`;
    if (o.type === "bool") return field(path, o.label, "bool", { help: o.help });
    if (o.type === "num") return field(path, o.label, "num", { min: 1, max: 3600, help: o.help });
    return field(path, o.label, "select", { options: o.choices, num: typeof o.default === "number", help: o.help });
  }).join("");
}
function refreshGallery() {
  const t = Date.now();
  $$("#gallery img[data-src]").forEach((img) => (img.src = img.dataset.src + "?t=" + t));
}
function buildPriority() {
  const pr = CFG.display.priority;
  $("#prio").innerHTML = pr.map((p, i) => `
    <li class="${p.on ? "" : "off"}"><span class="n">${i + 1}</span>
      <span class="switch"><input type="checkbox" ${p.on ? "checked" : ""} data-i="${i}"><b></b></span>
      <span class="l">${esc(META.priority_labels[p.id] || p.id)}</span>
      <button class="btn small" data-up="${i}" ${i === 0 ? "disabled" : ""}>↑</button>
      <button class="btn small" data-down="${i}" ${i === pr.length - 1 ? "disabled" : ""}>↓</button></li>`).join("");
  $$("#prio input").forEach((el) => el.addEventListener("change", () => { pr[+el.dataset.i].on = el.checked; scheduleSave(); buildPriority(); }));
  const move = (i, j) => { [pr[i], pr[j]] = [pr[j], pr[i]]; scheduleSave(); buildPriority(); };
  $$("[data-up]").forEach((b) => b.addEventListener("click", () => move(+b.dataset.up, +b.dataset.up - 1)));
  $$("[data-down]").forEach((b) => b.addEventListener("click", () => move(+b.dataset.down, +b.dataset.down + 1)));
}

// ------------------------------------------------------------------ list editors
const MAIL_HOSTS = [["imap.gmail.com", "Gmail"], ["outlook.office365.com", "Outlook / Hotmail"],
  ["imap.mail.yahoo.com", "Yahoo"], ["imap.mail.me.com", "iCloud"], ["imap.zoho.in", "Zoho (India)"], ["imap.zoho.com", "Zoho"]];
function buildMailAccounts() {
  const accts = CFG.mail.accounts;
  $("#mail-accounts").innerHTML = `<div class="listrow mail hdr"><span>Label</span><span>Provider</span><span>Server</span><span>Email</span><span>App password</span><span>Color</span><span></span></div>` +
    accts.map((a, i) => `<div class="listrow mail">
      <input data-path="mail.accounts.${i}.label" placeholder="MAIL">
      <select data-preset="${i}"><option value="">Other…</option>${MAIL_HOSTS.map(([h, l]) => `<option value="${h}" ${a.host === h ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input data-path="mail.accounts.${i}.host" placeholder="imap.example.com">
      <input data-path="mail.accounts.${i}.username" placeholder="you@gmail.com">
      <input type="password" data-path="mail.accounts.${i}.password" placeholder="app password" autocomplete="off">
      <input type="color" data-path="mail.accounts.${i}.color">
      <button class="btn small danger" data-del-mail="${i}" title="Remove">✕</button></div>
      <div class="mailopts">
        ${/gmail|googlemail/i.test(a.host || "") ? `<label><span class="switch"><input type="checkbox" data-path="mail.accounts.${i}.primary_only" data-default="true"><b></b></span>
          Count only the <b>Primary</b> tab (ignore Promotions / Social / Updates)</label>` : ""}
        <label>Only mail from the last <input type="number" min="0" max="365" style="width:70px" data-path="mail.accounts.${i}.recent_days" data-num data-default="0"> days <small>(0 = all)</small></label>
      </div>`).join("") +
    (accts.length ? "" : `<p class="help">No accounts yet.</p>`);
  bindAll($("#mail-accounts"));
  $$("[data-preset]").forEach((s) => s.addEventListener("change", () => {
    const i = +s.dataset.preset;
    if (s.value) { accts[i].host = s.value; accts[i].port = 993; scheduleSave(); buildMailAccounts(); }
  }));
  $$("[data-del-mail]").forEach((b) => b.addEventListener("click", () => {
    accts.splice(+b.dataset.delMail, 1); scheduleSave(); buildMailAccounts();
  }));
}
function buildApps() {
  const apps = CFG.pc.apps;
  $("#app-list").innerHTML = `<div class="listrow app hdr"><span>Show as</span><span>Process name contains</span><span>Color</span><span></span></div>` +
    apps.map((a, i) => `<div class="listrow app">
      <input data-path="pc.apps.${i}.label" placeholder="Spotify">
      <input data-path="pc.apps.${i}.match" placeholder="spotify">
      <input type="color" data-path="pc.apps.${i}.color">
      <button class="btn small danger" data-del-app="${i}">✕</button></div>`).join("");
  bindAll($("#app-list"));
  $$("[data-del-app]").forEach((b) => b.addEventListener("click", () => {
    apps.splice(+b.dataset.delApp, 1); scheduleSave(); buildApps();
  }));
}
function buildFxGrid() {
  const picks = new Set((CFG.display.idle_animation.effects || [CFG.display.idle_animation.effect ?? 1]).map(Number));
  $("#fx-grid").innerHTML = META.effects.map(([id, label]) => `
    <label class="fx ${picks.has(id) ? "on" : ""}">
      <input type="checkbox" data-fx="${id}" ${picks.has(id) ? "checked" : ""}>
      <img class="px" data-fxsrc="/api/effect/${id}.png" src="/api/effect/${id}.png" alt="">
      <span>${esc(label)}</span></label>`).join("");
  $$("[data-fx]").forEach((cb) => cb.addEventListener("change", () => {
    const ids = $$("[data-fx]").filter((c) => c.checked).map((c) => Number(c.dataset.fx));
    if (!ids.length) { cb.checked = true; toast("Keep at least one animation ticked", true); return; }
    CFG.display.idle_animation.effects = ids;
    cb.closest(".fx").classList.toggle("on", cb.checked);
    scheduleSave();
  }));
}
let fxStep = 0;
let animPrevAt = 0;
function renderAnimPreview(force = false) {
  if (!$("#tab-screens").classList.contains("active") && !force) return;
  if (!force && Date.now() - animPrevAt < 2500) return;
  animPrevAt = Date.now();
  const a = CFG.display.idle_animation || {};
  const img = $("#anim-preview");
  $("#gif-box").style.display = a.source === "gif" ? "" : "none";
  const fxOn = a.source === "effect";
  $("#fx-grid").style.display = fxOn ? "" : "none";
  $("#fx-grid").previousElementSibling.style.display = fxOn ? "" : "none";
  $("#fx-grid").previousElementSibling.previousElementSibling.style.display = fxOn ? "" : "none";
  if (a.source === "own" || a.source === "off") { img.src = "/api/own.png?t=" + Date.now(); img.style.opacity = a.source === "off" ? .2 : .55; return; }
  img.style.opacity = 1;
  if (a.source === "gif") {
    if (ST && ST.has_idle_gif) { if (!img.src.includes("idle_gif")) img.src = "/api/idle_gif.gif?t=" + Date.now(); }
    else img.removeAttribute("src");
  } else {
    const picks = a.effects && a.effects.length ? a.effects : [a.effect ?? 1];
    img.src = `/api/effect/${picks[fxStep++ % picks.length]}.png?t=` + Date.now();
    $$("[data-fxsrc]").forEach((im) => (im.src = im.dataset.fxsrc + "?t=" + Date.now()));
  }
}
const RERENDER = {
  anim() { setTimeout(() => renderAnimPreview(true), 500); },
  tiles() {
    $$("#gallery .tile").forEach((t) => {
      const on = !!getPath(CFG, SCREEN_TOGGLE[t.dataset.screen]);
      t.classList.toggle("off", !on);
    });
  },
};

// ------------------------------------------------------------------ static forms
const SLACK_MANIFEST = `display_information:
  name: LED Frame Hub
oauth_config:
  scopes:
    user:
      - im:history
      - mpim:history
      - channels:history
      - groups:history
      - users:read
settings:
  event_subscriptions:
    user_events:
      - message.im
      - message.mpim
      - message.channels
      - message.groups
  socket_mode_enabled: true
  token_rotation_enabled: false`;

function slackCreateUrl() {
  const manifest = {
    display_information: { name: "LED Frame Hub" },
    oauth_config: { scopes: { user: ["im:history", "mpim:history", "channels:history", "groups:history", "users:read"] } },
    settings: {
      event_subscriptions: { user_events: ["message.im", "message.mpim", "message.channels", "message.groups"] },
      socket_mode_enabled: true, token_rotation_enabled: false,
    },
  };
  return "https://api.slack.com/apps?new_app=1&manifest_json=" + encodeURIComponent(JSON.stringify(manifest));
}
function copyBtn(text) {
  return `<button class="btn small" data-copy="${esc(text)}">Copy</button>`;
}

function buildForms() {
  fillForm("#timing-form", [
    field("device.hour24", "24-hour clock", "bool", { rerender: "tiles" }),
    field("display.idle_seconds", "Idle screen time", "num", { min: 3, max: 120, help: "Seconds per idle screen (clock, weather…)" }),
    field("display.alert_seconds", "Alert time", "num", { min: 5, max: 120, help: "Seconds a new mail / message stays up" }),
    field("display.meeting_window_minutes", "Meeting countdown starts", "select", { num: true, options: [[5, "5 min before"], [10, "10 min before"], [15, "15 min before"], [30, "30 min before"], [60, "1 hour before"]] }),
    field("display.refresh_seconds", "Refresh every", "select", { num: true, options: [[1, "1 second"], [2, "2 seconds"], [3, "3 seconds"], [5, "5 seconds"]], help: "Faster = smoother countdowns, more Bluetooth traffic" }),
    field("display.quiet.enabled", "Quiet hours", "bool", { help: "Dim the frame at night" }),
    field("display.quiet.start", "Quiet from", "time"),
    field("display.quiet.end", "Quiet until", "time"),
    field("display.quiet.brightness", "Quiet brightness", "num", { min: 5, max: 100 }),
    field("display.quiet.alerts", "Show alerts during quiet hours", "bool"),
  ].join(""));

  fillForm("#alarm-form", [
    field("calendar.enabled", "Use Google Calendar", "bool", { help: "Meeting countdown + wake-up alarm" }),
    field("calendar.alarm_enabled", "Wake-up alarm", "bool"),
    field("calendar.lead_minutes", "Wake me up", "select", { num: true, options: META.lead_options.map(([v, l]) => [v, l + " before"]), help: "…before my first meeting of the day" }),
    field("calendar.check_time", "Plan tomorrow's alarm at", "time", { help: "Then re-checks hourly overnight" }),
    field("calendar.close_window_minutes", "Check more often from", "select", { num: true, options: [[60, "1 hour before alarm"], [90, "1.5 hours before"], [120, "2 hours before"], [180, "3 hours before"]] }),
    field("calendar.close_interval_minutes", "…checking every", "select", { num: true, options: [5, 6, 7, 8, 9, 10].map((m) => [m, m + " minutes"]) }),
    field("calendar.ring_minutes", "Ring for", "select", { num: true, options: [[2, "2 minutes"], [5, "5 minutes"], [10, "10 minutes"], [15, "15 minutes"], [30, "30 minutes"]] }),
    field("calendar.snooze_minutes", "Snooze length", "select", { num: true, options: [[5, "5 minutes"], [9, "9 minutes"], [10, "10 minutes"], [15, "15 minutes"]] }),
    field("calendar.sound", "Play a sound on this computer", "bool"),
    field("calendar.only_with_attendees", "Only meetings with other people", "bool", { help: "Ignore events you created just for yourself" }),
    field("calendar.ignore_words", "Ignore events containing", "list", { placeholder: "focus time, lunch" }),
    field("calendar.calendar_ids", "Calendars to check", "list", { placeholder: "primary", help: "'primary' = your main calendar. Add others by Calendar ID." }),
  ].join(""));

  fillForm("#weather-form", [
    `<div class="srcstatus" data-src="weather"></div>`,
    field("weather.enabled", "Show weather", "bool"),
    field("weather.city", "City", "text", { placeholder: "Mumbai" }),
    field("weather.latitude", "Latitude (optional)", "num", { nullable: true, step: "any", help: "Overrides city" }),
    field("weather.longitude", "Longitude (optional)", "num", { nullable: true, step: "any" }),
    field("weather.unit", "Unit", "select", { options: [["C", "°C"], ["F", "°F"]] }),
    field("weather.refresh_minutes", "Refresh every (min)", "num", { min: 5, max: 120 }),
  ].join("") + `<p class="help">Free weather from Open-Meteo. No account needed.</p>`);

  fillForm("#pc-form", [
    field("pc.enabled", "Show PC usage", "bool"),
    field("pc.gpu", "Show NVIDIA GPU usage", "bool", { help: "Needs an NVIDIA card (uses nvidia-smi)" }),
  ].join("") + `<h3 style="margin-top:14px">Apps to watch</h3><p class="help">A green dot shows when the app is running
    (e.g. Teams, Chrome, Spotify, KeyShot).</p><div id="app-list"></div>
    <button class="btn small" id="add-app" style="margin-top:8px">+ Add app</button>`);
  buildApps();
  $("#add-app").addEventListener("click", () => { CFG.pc.apps.push({ label: "", match: "", color: "#28d75a" }); buildApps(); });

  const musicHelp = { win32: "Works with Spotify, YouTube in Chrome/Edge, and anything that shows in the Windows volume pop-up.",
    darwin: "Works with Spotify and Apple Music. macOS will ask to allow control the first time, so click OK.",
    linux: "Works with any MPRIS player. Install <code>playerctl</code>." }[META.platform] || "";
  fillForm("#music-form", [
    field("music.enabled", "Show what's playing", "bool"),
    field("music.show_paused", "Also show when paused", "bool"),
  ].join("") + `<p class="help">${musicHelp}</p>`);

  fillForm("#render-form", [
    field("render.enabled", "Show render status", "bool"),
    field("render.detect_blender_background", "Detect render-queue jobs", "bool", { help: "Background Blender renders from B-Renderon, Blender Render Queue, command line… Shows the job name, frame range and number of jobs." }),
    field("render.notify_done", "Alert when all renders finish", "bool"),
    field("render.watch_processes", "Detect other render apps by CPU use", "bool", { help: "KeyShot, After Effects… (no exact %)" }),
    field("render.processes", "Other render apps", "list"),
    field("render.cpu_threshold", "CPU % that counts as rendering", "num", { min: 10, max: 100 }),
  ].join("") + `<details open><summary>Exact % for your render queue (recommended)</summary>
    <div class="controls" style="justify-content:flex-start;margin:6px 0">
      <button class="btn primary" id="bl-install">Install into Blender for me</button>
      <button class="btn" id="bl-save">Save the file to Downloads</button>
    </div>
    <p class="help" id="bl-result"></p>
    <p class="help">1. Click <b>Install into Blender for me</b>. Pixel Hub copies the add-on into every Blender version on this PC
         (Blender must have been opened once).<br>
      2. Open Blender → <i>Edit → Preferences → Add-ons</i>, search <b>Pixel Hub</b>, tick it, and click <b>Save Preferences</b>.<br>
      3. Do step 2 in <b>each Blender version</b> your queue app uses. Queue jobs then report frame + sample progress,
         so even single-frame stills show a real % and ETA.<br>
      Manual way: <i>Save the file to Downloads</i>, then in Blender <i>Add-ons → Install…</i> (in Blender 4.2+: the ⌄ menu →
      <i>Install from Disk…</i>) and pick <code>blender_pixelhub.py</code>.<br>
      If your queue app starts jobs with <code>--factory-startup</code>, add-ons are skipped. The job still shows, just without a %.</p></details>
    <details><summary>Any other app or script</summary>
    <pre class="code">curl -X POST http://127.0.0.1:${CFG.system.ui_port}/api/render \\
  -H "Content-Type: application/json" \\
  -d '{"name":"KeyShot","progress":0.42,"eta":600}'
# finished:
  -d '{"name":"KeyShot","status":"done"}'</pre></details>`);

  fillForm("#mail-form", [
    `<div class="srcstatus" data-src="mail"></div>`,
    field("mail.enabled", "Watch email", "bool"),
    field("mail.poll_seconds", "Check every (seconds)", "num", { min: 20, max: 900 }),
  ].join("") + `<div id="mail-accounts" style="margin-top:10px"></div>
    <button class="btn small" id="add-mail" style="margin-top:8px">+ Add account</button>
    <details><summary>Gmail: how to get an app password</summary><p class="help">
      1. Turn on <a href="https://myaccount.google.com/signinoptions/two-step-verification" target="_blank" rel="noopener">2-Step Verification</a>.<br>
      2. Open <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">App passwords</a>, name it <code>Pixel Hub</code>, and copy the 16-letter password.<br>
      3. Paste it above (not your normal Google password). Pixel Hub only reads, and never marks mail as read.</p></details>`);
  buildMailAccounts();
  $("#add-mail").addEventListener("click", () => {
    CFG.mail.accounts.push({ label: "MAIL", host: "imap.gmail.com", port: 993, username: "", password: "", color: "#1e96f5", folder: "INBOX" });
    buildMailAccounts();
  });

  buildPhoneForm();

  fillForm("#pcn-form", [
    `<p class="help">Shows the notification pop-ups from this PC on the frame: Slack, Teams, WhatsApp, Outlook,
      Discord and more, including web versions open in Brave/Chrome/Edge. <b>No Slack app or tokens needed.</b></p>
     <div class="srcstatus" data-src="pc_notify"></div>`,
    field("pc_notify.enabled", "Use this PC's notifications", "bool"),
    field("pc_notify.all_apps", "From every app", "bool", { help: "Off = only the apps listed below" }),
    field("pc_notify.apps", "Apps", "list", { placeholder: "Slack, Teams, WhatsApp, Outlook" }),
    field("pc_notify.ignore", "Never show (when 'every app' is on)", "list", { placeholder: "Windows Security, OneDrive" }),
    field("pc_notify.clear_after_minutes", "Count as unread for (min)", "num", { min: 1, max: 600 }),
  ].join("") + `<h3 style="margin-top:12px">What Windows sent recently</h3>
    <div id="pcn-log" class="pcn-log"><span class="help">Nothing yet.</span></div>
    <details><summary>Slack not showing?</summary><p class="help">
    1. In <b>Slack → Preferences → Notifications</b>, make sure notifications are on, and on Windows choose
       <i>Deliver notifications via: Windows notification center</i> (not Slack's built-in pop-ups, which Windows can't share).<br>
    2. In <b>Windows Settings → System → Notifications</b>, make sure <i>Slack</i> is allowed and <i>Show notifications in notification centre</i> is on.
       Turn off <i>Do not disturb</i> while testing.<br>
    3. Ask someone to DM you, then look at "What Windows sent recently" above. If Slack appears there, Pixel Hub is
       receiving it. If nothing appears at all, Windows isn't sharing notifications with Pixel Hub (see next section),
       and the direct Slack connection below will work instead.</p></details>
    <details><summary>First time: allow notification access</summary><p class="help">
    Windows asks once. If the status above says access isn't allowed, open <b>Settings → Privacy &amp; security →
    Notifications</b>, turn on notification access for apps (and for Python if it's listed), then switch
    <i>Use this PC's notifications</i> off and on.<br><br>
    Good to know: you'll only see what the app pops up. Slack doesn't pop up for the conversation you're looking at,
    and Slack's <i>Preferences → Notifications → Show message preview</i> decides whether the text is included.
    Make sure Windows "Do not disturb" is off. macOS doesn't allow this, so use the Slack connection below instead.</p></details>`);

  fillForm("#slack-form", [
    `<p class="help">Using <b>PC notifications</b> above? Then you don't need this. Leave it off to avoid seeing each message twice.
      This direct connection is for Macs, or if you want Slack to work even when the Slack app is closed.</p>
     <div class="srcstatus" data-src="slack"></div>
     <div class="slack-steps">
       <p><b>1.</b> <a class="btn small primary" target="_blank" rel="noopener" href="${slackCreateUrl()}">Create my Slack app</a>
         &nbsp;choose your workspace → <i>Next</i> → <i>Create</i>.</p>
       <p><b>2.</b> In the app page: <i>Basic Information → App-Level Tokens → Generate Token and Scopes</i>,
         name it <code>hub</code>, add scope <code>connections:write</code> → <i>Generate</i> → copy the <code>xapp-…</code> token into <b>App token</b> below.</p>
       <p><b>3.</b> <i>Install App</i> (left menu) → <i>Install to Workspace</i> → <i>Allow</i> → copy the
         <b>User OAuth Token</b> (<code>xoxp-…</code>, not the Bot token) into <b>User token</b> below.</p>
       <p><b>4.</b> Switch on <b>Watch Slack</b>. The line above turns green when it's connected.</p>
     </div>`,
    field("slack.enabled", "Watch Slack", "bool"),
    field("slack.user_token", "User token", "password", { placeholder: "xoxp-…" }),
    field("slack.app_token", "App token", "password", { placeholder: "xapp-…" }),
    field("slack.notify_dms", "Direct messages", "bool"),
    field("slack.notify_mentions", "@mentions", "bool"),
    field("slack.notify_here_channel", "@here / @channel", "bool"),
    field("slack.keywords", "Keywords", "list", { placeholder: "urgent, prod down" }),
    field("slack.muted_channel_ids", "Muted channel IDs", "list", { placeholder: "C0123…" }),
    field("slack.clear_after_minutes", "Count as unread for (min)", "num", { min: 1, max: 600, help: "Or until you reply" }),
  ].join("") + `<details><summary>If the "Create my Slack app" button doesn't fill in the settings</summary><p class="help">
    Open <a href="https://api.slack.com/apps?new_app=1" target="_blank" rel="noopener">api.slack.com/apps</a> → <i>Create New App → From a manifest</i>
    → choose your workspace → paste this ${copyBtn(SLACK_MANIFEST)}, then continue with step 2.</p>
    <pre class="code">${esc(SLACK_MANIFEST)}</pre>
    <p class="help">Some company workspaces need an admin to approve new apps.</p></details>`);

  fillForm("#care-form", [
    field("care.update_mode", "Routine updates", "select", { options: [["gentle", "Gentle - at most every 15 s (recommended)"],
      ["balanced", "Balanced - at most every 6 s"], ["live", "Live - every 2 s (most wear)"]],
      help: "Clock, weather, PC, music progress, render %. Alerts are always instant." }),
    field("care.max_brightness", "Brightness limit (%)", "num", { min: 5, max: 100, help: "Nothing can go brighter than this" }),
    field("care.border_brightness", "Border brightness (%)", "num", { min: 20, max: 100, help: "Border pixels are lit on every screen, so they're dimmed to wear evenly" }),
    field("care.away_action", "When I'm away from the PC", "select", { options: [["off", "Turn the screen off"], ["dim", "Dim it"], ["none", "Do nothing"]] }),
    field("care.away_minutes", "Away after (minutes without mouse/keyboard)", "num", { min: 1, max: 240 }),
    field("care.away_brightness", "Dimmed brightness (%)", "num", { min: 5, max: 100 }),
    field("care.night_action", "During quiet hours", "select", { options: [["dim", "Dim (quiet brightness)"], ["off", "Turn the screen off"]] }),
    field("care.wake_for_alerts", "Wake up for new mail / messages", "bool", { help: "Lights up for the alert, then goes back to sleep" }),
  ].join(""));

  fillForm("#anim-form", [
    field("display.idle_animation.source", "Animation", "select", { options: [["own", "The frame's own GIF (set in the iDotMatrix app)"], ["effect", "Frame's built-in animations"], ["gif", "My GIF file"], ["off", "No animation"]], rerender: "anim" }),
  ].join(""));
  buildFxGrid();
  fillForm("#anim-form2", [
    field("display.idle_animation.cycle_minutes", "Switch animation every (minutes)", "num", { min: 1, max: 120 }),
    field("display.idle_animation.colors.0", "Color 1", "color", { rerender: "anim" }),
    field("display.idle_animation.colors.1", "Color 2", "color", { rerender: "anim" }),
    field("display.idle_animation.colors.2", "Color 3", "color", { rerender: "anim" }),
    field("display.idle_animation.colors.3", "Color 4", "color", { rerender: "anim" }),
    field("display.idle_animation.when", "Show", "select", { options: [["mix", "Animation, then clock / weather / PC, repeat"], ["only", "Only the animation"]] }),
    field("display.idle_animation.anim_minutes", "Animation length (minutes, when mixing)", "num", { min: 1, max: 120 }),
    field("display.idle_animation.trigger", "Play the animation", "select", { options: [
      ["away", "When I'm away from the PC (no mouse / keyboard)"], ["quiet", "When nothing is happening (even if I'm at the PC)"]] }),
    field("display.idle_animation.start_after_minutes", "Start after (minutes)", "num", { min: 1, max: 120, help: "While you're at the PC you see the clock / weather / PC screens" }),
  ].join(""));

  fillForm("#handback-form", [
    field("system.handback", "When Pixel Hub closes or steps aside, the frame shows", "select", { options: [
      ["own", "Its own content (GIF from the iDotMatrix app)"], ["animation", "A built-in animation"],
      ["clock", "Its built-in clock"], ["off", "Nothing (screen off)"], ["none", "Pixel Hub's last screen"]] }),
  ].join(""));

  fillForm("#perf-form", [
    field("system.performance", "Pixel Hub activity", "select", { options: [["eco", "Eco - lightest on your PC (recommended)"], ["balanced", "Balanced - faster PC stats"]] }),
    field("system.low_priority", "Run at low priority", "bool", { help: "Renders and games always get the CPU first" }),
  ].join(""));

  fillForm("#system-form", [
    field("system.autostart", "Start Pixel Hub with Windows", "bool", { help: "Starts in the tray when you sign in" }),
    field("system.start_minimized", "Start hidden in the tray", "bool", { help: "Only the tray icon; click it to open" }),
    field("system.keep_awake", "Prevent this computer from sleeping", "bool", { help: "Needed for the alarm and live updates" }),
    field("system.open_browser", "Open this control panel on start", "bool"),
    field("system.ui_port", "Control panel port", "num", { min: 1024, max: 65535, help: "Takes effect after restart" }),
  ].join(""));
}

function buildPhoneForm() {
  const url = `http://${META.lan_ip}:${CFG.phone.port}/notify`;
  fillForm("#phone-form", [
    field("phone.enabled", "Receive phone notifications", "bool"),
    field("phone.port", "Port", "num", { min: 1024, max: 65535 }),
    field("phone.clear_after_minutes", "Count as unread for (min)", "num", { min: 1, max: 600 }),
  ].join("") + `
    <p class="help" style="margin-top:10px">Your phone sends notifications to this address (same Wi-Fi only):</p>
    <div class="copybox"><input readonly value="${esc(url)}">${copyBtn(url)}</div>
    <p class="help" style="margin-top:8px">Secret key (header <code>X-Hub-Key</code>):</p>
    <div class="copybox"><input readonly value="${esc(CFG.phone.key)}">${copyBtn(CFG.phone.key)}
      <button class="btn small" id="new-key">New key</button></div>
    <details><summary>Android: forward notifications with MacroDroid (free)</summary><p class="help">
      1. Install <b>MacroDroid</b> → <i>Add Macro</i>.<br>
      2. <b>Trigger:</b> Notification → <i>Notification Received</i> → select apps (WhatsApp, Instagram, Teams…).<br>
      3. <b>Action:</b> Connectivity → <i>HTTP Request</i>: method <b>POST</b>, URL above, add header <code>X-Hub-Key</code> = the key,
         body type JSON:<br><code>{"app":"[app_name]","title":"[notification_title]","text":"[notification]"}</code><br>
         (insert the bracketed values with MacroDroid's <i>…</i> magic-text button).<br>
      4. Save, then send yourself a message to test.</p></details>
    <details><summary>iPhone</summary><p class="help">iOS doesn't let apps read other apps' notifications, so full forwarding isn't
      possible. Shortcuts → Automation → <i>Message</i> can forward iMessages with <i>Get Contents of URL</i> (POST, JSON body as above).
      Mail and Slack work without the phone.</p></details>
    <details><summary>Test from this computer</summary><pre class="code">curl -X POST ${esc(url)} -H "X-Hub-Key: ${esc(CFG.phone.key)}" \\
  -H "Content-Type: application/json" -d '{"app":"WhatsApp","title":"Mom","text":"Call me"}'</pre></details>`);
  $("#new-key").addEventListener("click", async () => {
    if (!confirm("Make a new key? Your phone automation will need the new one.")) return;
    await act("new_phone_key");
    CFG = await api("/api/config");
    buildPhoneForm();
  });
}

// ------------------------------------------------------------------ logs
function renderLogs() {
  if (!ST.logs.length) return;
  const box = $("#logs");
  const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 20;
  box.insertAdjacentHTML("beforeend", ST.logs.map((l) => {
    const d = new Date(l.t * 1000);
    return `<div class="${l.level}">${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())} ${esc(l.name.replace("hub.", ""))}: ${esc(l.msg)}</div>`;
  }).join(""));
  logSince = ST.logs[ST.logs.length - 1].t;
  if (atBottom) box.scrollTop = box.scrollHeight;
}

// ------------------------------------------------------------------ polling
async function poll() {
  try {
    ST = await api("/api/state?log_since=" + logSince);
    renderStatus();
    renderDashboard();
    renderCalendar();
    renderCare();
    renderPower();
    renderShare();
    renderPcnLog();
    renderSourceStatus();
    renderAnimPreview();
    renderLogs();
    const img = new Image();
    img.onload = () => { $("#frame").src = img.src; };
    img.src = "/api/frame.png?t=" + Date.now();
  } catch (e) {
    $("#p-dev-t").textContent = "Pixel Hub not running";
    setDot($("#p-dev"), "bad");
  }
}

// ------------------------------------------------------------------ init
async function init() {
  [META, CFG] = await Promise.all([api("/api/meta"), api("/api/config")]);
  CFG.display.colors = CFG.display.colors || {};
  $("#build").textContent = "Build " + (META.build || "?");
  buildForms();
  buildGallery();
  buildPriority();
  bindAll();

  $$("#nav button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  document.addEventListener("click", (e) => {
    const a = e.target.closest("[data-action]");
    if (a) { act(a.dataset.action).then((r) => r && toast("Done")); }
    const c = e.target.closest("[data-copy]");
    if (c) { navigator.clipboard.writeText(c.dataset.copy).then(() => toast("Copied")); }
  });

  $("#share-go").addEventListener("click", async () => {
    await act("pause", { minutes: Number($("#share-min").value) });
    toast("Pixel Hub let go of the frame - open the iDotMatrix app");
  });
  $("#share-resume").addEventListener("click", async () => { await act("resume"); toast("Pixel Hub has the frame again"); });
  $("#handback-test").addEventListener("click", async () => {
    await act("handback_test");
    toast("Handing the frame back for 20 s - watch the frame");
  });
  $("#bl-install").addEventListener("click", async () => {
    const r = await act("install_blender_addon");
    if (!r) return;
    $("#bl-result").innerHTML = r.ok
      ? `✅ Copied into Blender ${r.versions.map(esc).join(", ")}. Now open Blender → Edit → Preferences → Add-ons, search <b>Pixel Hub</b> and tick it.`
        + (r.failed.length ? `<br>⚠️ Couldn't copy into: ${esc(r.failed.join(", "))}` : "")
      : `⚠️ ${esc(r.error)}`;
  });
  $("#bl-save").addEventListener("click", async () => {
    const r = await act("save_blender_addon");
    if (r && r.ok) $("#bl-result").innerHTML = `✅ Saved to <code>${esc(r.path)}</code> (a folder window should open).`;
    else if (r) $("#bl-result").textContent = "⚠️ " + (r.error || "Couldn't save the file");
  });
  $("#frame-power").addEventListener("click", async () => {
    await act(ST && ST.manual_off ? "frame_on" : "frame_off");
    toast(ST && ST.manual_off ? "Frame on" : "Frame off");
  });
  if (new URLSearchParams(location.search).get("app")) document.body.classList.add("app");
  $("#gif-file").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const r = await fetch("/api/idle_gif", { method: "POST", body: f, headers: { "Content-Type": "application/octet-stream" } });
    const d = await r.json().catch(() => ({}));
    if (d.ok) { toast(`GIF saved (${d.frames} frames)`); $("#anim-preview").src = "/api/idle_gif.gif?t=" + Date.now(); }
    else toast(d.error || "Upload failed", true);
    e.target.value = "";
  });
  $("#gif-clear").addEventListener("click", async () => {
    await api("/api/idle_gif/clear", {}); $("#anim-preview").removeAttribute("src"); toast("GIF removed");
  });
  $("#anim-play").addEventListener("click", () => { act("show", { screen: "animation" }); toast("Playing on the frame for 15 s"); });
  $("#g-file").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    try { await api("/api/calendar/client", await f.text()); toast("Client file saved. Now click Connect."); }
    catch (err) { toast(err.message, true); }
    e.target.value = "";
  });
  $("#g-connect").addEventListener("click", async () => {
    await api("/api/calendar/connect", {});
    toast("Opening Google sign-in in your browser…");
    if (!CFG.calendar.enabled) { CFG.calendar.enabled = true; bindRefresh("calendar.enabled"); scheduleSave(); }
  });
  $("#g-disconnect").addEventListener("click", async () => {
    if (confirm("Disconnect Google Calendar?")) { await api("/api/calendar/disconnect", {}); toast("Disconnected"); }
  });
  $("#f-scan").addEventListener("click", async () => {
    $("#f-results").innerHTML = `<p class="help">Scanning for 8 seconds…</p>`;
    const r = await act("scan");
    const devs = r?.devices || [];
    $("#f-results").innerHTML = devs.length ? devs.map((d) => `<div class="d"><span><b>${esc(d.name)}</b>
        <span class="help">${esc(d.address)} · signal ${d.rssi ?? "?"}</span></span>
        <button class="btn small primary" data-use="${esc(d.address)}">Use this frame</button></div>`).join("")
      : `<p class="help">${esc(r?.error || "No frames found. Turn the frame on, close the iDotMatrix app and try again.")}</p>`;
    $$("[data-use]").forEach((b) => b.addEventListener("click", () => {
      CFG.device.address = b.dataset.use; bindRefresh("device.address"); scheduleSave("Frame selected");
    }));
  });

  showTab((location.hash || "#dashboard").slice(1));
  poll();
  setInterval(() => { if (!document.hidden) poll(); }, 1000);  // no work while the tab is hidden
  setInterval(() => { if (!document.hidden && $("#tab-screens").classList.contains("active")) refreshGallery(); }, 2000);
}
function bindRefresh(path) {
  $$(`[data-path="${path}"]`).forEach((el) => writeInput(el, getPath(CFG, path)));
}
init().catch((e) => { document.body.insertAdjacentHTML("afterbegin", `<p style="color:#f66;padding:20px">Could not load: ${esc(e.message)}</p>`); });
