/* StreamSight UI — no build step, no dependencies. */
"use strict";
const $ = (s) => document.querySelector(s);
const S = { settings: null, status: null, meter: null, alarms: [], history: [], transcript: [],
  partial: "", ws: null, rid: 0, peakHold: [{v: -90, t: 0}, {v: -90, t: 0}], clipLatch: [0, 0],
  smooth: [-90, -90, -90, -90], lastFinalAt: 0, listen: null };
const local = JSON.parse(localStorage.getItem("ss_ui") || "{}");
const UI = Object.assign({ mode: "simple", capSize: 30, captions: true, hc: false, cb: false,
  meterFloor: -60, lowConf: 0.5 }, local);
const saveUI = () => localStorage.setItem("ss_ui", JSON.stringify(UI));
const css = (v) => getComputedStyle(document.body).getPropertyValue(v).trim();

/* ------------------------------------------------------------ websocket */
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  S.ws = ws;
  ws.onopen = () => { $("#disconnected").hidden = true; };
  ws.onclose = () => { $("#disconnected").hidden = false; setTimeout(connect, 1500); };
  ws.onmessage = (ev) => handle(JSON.parse(ev.data));
}
function cmd(name, args) {
  if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify({ cmd: name, args: args || {}, rid: ++S.rid }));
}

function handle(m) {
  switch (m.t) {
    case "hello":
      S.settings = m.settings; S.alarms = m.alarms; S.lanIp = m.lan_ip; S.history = m.history || [];
      S.transcript = []; $("#tList").innerHTML = ""; $("#logList").innerHTML = "";
      (m.transcript || []).forEach(addFinal);
      (m.events || []).forEach(addEvent);
      onStatus(m); renderAlarms(); drawHistory(); applyDisplay();
      break;
    case "m": onMeter(m); break;
    case "hist": S.history.push(m.h); if (S.history.length > 900) S.history.shift(); drawHistory(); break;
    case "status": onStatus(m); break;
    case "alarms": {
      const before = new Set(S.alarms.map(a => a.id));
      S.alarms = m.list; renderAlarms();
      m.list.filter(a => !before.has(a.id)).forEach(notifyAlarm);
      break;
    }
    case "caption": onCaption(m); break;
    case "vad": S.vad = m.p; break;
    case "asr_status": setAsr(m.status, m.detail); break;
    case "event": addEvent(m.e); break;
    case "rec": if (S.status) { S.status.rec = m.status; renderRec(); } break;
    case "settings": S.settings = m.settings; break;
    case "transcript_cleared": S.transcript = []; $("#tList").innerHTML = ""; break;
  }
}

/* ------------------------------------------------------------ status */
function onStatus(m) {
  S.status = Object.assign(S.status || {}, m);
  const pill = $("#statusPill");
  const st = m.state || "idle";
  const names = { idle: "OFFLINE", waiting: "WAITING", connecting: "CONNECTING", live: "LIVE",
    stalled: "STALLED", reconnecting: "RECONNECTING", error: "ERROR" };
  pill.textContent = names[st] || st.toUpperCase();
  pill.className = "pill " + (st === "idle" ? "off" : st);
  pill.title = m.detail || "";
  $("#srcText").textContent = m.detail && st !== "live" ? m.detail : (m.source ? m.source.full : "");
  $("#btnStart").textContent = m.running ? "■ Stop" : "▶ Start";
  $("#btnStart").classList.toggle("primary", !m.running);
  const info = m.info || {};
  const parts = [];
  if (info.format) parts.push(info.format);
  if (info.video) parts.push("🎬 " + info.video.split(",").slice(0, 3).join(","));
  if (info.audio) parts.push("🔊 " + info.audio.split(",").slice(0, 3).join(","));
  $("#streamInfo").textContent = parts.join("   ·   ");
  const s = m.stats || {};
  $("#statsLine").textContent = st === "live" ?
    `${s.kbps || 0} kb/s · ${s.fps || 0} fps preview · up ${fmtDur(s.uptime || 0)} · reconnects ${s.reconnects || 0}` : "";
  if (m.asr) setAsr(m.asr.status, m.asr.detail);
  const hasVid = st === "live" && info.outputs && info.outputs.includes("video") && info.video;
  const img = $("#video");
  if (hasVid && !img.dataset.on) { img.src = "/video.mjpg?" + Date.now(); img.dataset.on = 1; }
  if (!hasVid && img.dataset.on && st !== "stalled") { img.removeAttribute("src"); delete img.dataset.on; }
  $("#noVideo").hidden = !!hasVid;
  $("#noVideo").textContent = st === "live" ? "Audio only — no video track" :
    st === "waiting" ? "Waiting for encoder…" : st === "idle" ? "Press ▶ Start" : (m.detail || "No video");
  renderRec();
}
function setAsr(status, detail) {
  const el = $("#asrStatus");
  el.textContent = { off: "AI captions off", loading: "⏳ " + detail, ready: "AI: " + detail,
    error: "⚠ " + detail }[status] || detail;
  el.style.color = status === "error" ? css("--crit") : "";
}
function renderRec() {
  const r = S.status && S.status.rec; if (!r) return;
  const b = $("#btnRec");
  b.classList.toggle("on", r.active);
  $("#recLabel").textContent = r.active ? `REC ${fmtDur(r.elapsed)} · ${(r.bytes / 1e6).toFixed(0)} MB` : "REC";
  b.title = r.active ? r.path : `Record to ${r.folder}` + (r.free ? ` (${(r.free / 1e9).toFixed(0)} GB free)` : "");
}
const fmtDur = (s) => { s = Math.floor(s); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0"); };
const fmtClock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour12: false });

/* ------------------------------------------------------------ meters */
function onMeter(m) {
  S.meter = m;
  const now = performance.now();
  for (let i = 0; i < 2; i++) {
    if (m.pk[i] >= S.peakHold[i].v || now - S.peakHold[i].t > 1500) S.peakHold[i] = { v: m.pk[i], t: now };
    if (m.pk[i] >= -0.1) S.clipLatch[i] = now;
  }
  pushSpectro(m.spec);
  S.dirty = true;
}
function txt(id, v, d = 1) { $(id).textContent = (v === null || v === undefined || v < -99) ? "—" : (+v).toFixed(d); }

function render() {
  requestAnimationFrame(render);
  if (!S.dirty) return; S.dirty = false;
  const m = S.meter; if (!m) return;
  const live = S.status && (S.status.state === "live" || S.status.state === "stalled");
  drawMeters(m);
  txt("#roS", m.s); txt("#roM", m.m); txt("#roI", m.i); txt("#roPk", Math.max(...m.pk));
  txt("#roTp", m.tpmax); txt("#roLra", m.lra); txt("#roNf", m.nf, 0);
  $("#roClip").textContent = m.clips;
  drawLoudBar(m);
  drawCorr(m);
  drawSpectro();
  // activity badge
  const sil = S.settings ? S.settings.alarms.silence.threshold_db : -50;
  const pk = Math.max(...m.pk);
  const act = $("#activity");
  let cls = "silence", label = "SILENCE";
  if (pk > sil) { if (m.sp >= 0.5) { cls = "speech"; label = "SPEECH"; } else { cls = "sound"; label = "SOUND / MUSIC"; } }
  if (!live) { cls = "silence"; label = "NO AUDIO"; }
  act.className = "activity " + cls; $("#activityText").textContent = label;
  $("#speechBar i").style.width = Math.round((m.sp || 0) * 100) + "%";
  // glow around the picture follows momentary loudness
  const g = Math.max(0, Math.min(1, (m.m + 50) / 45));
  const col = m.m > (S.settings ? S.settings.loudness.target_lufs + S.settings.loudness.tolerance : -12) ? css("--m-high") : css("--ok");
  $("#levelRing").style.boxShadow = `inset 0 0 ${4 + g * 40}px ${g * 10}px ${col}`;
}

function dbToY(db, top, h, floor) { const f = Math.max(0, Math.min(1, (db - floor) / (0 - floor))); return top + h * (1 - f); }

function drawMeters(m) {
  const c = $("#meters"), dpr = devicePixelRatio || 1;
  const W = c.clientWidth, H = c.clientHeight;
  if (c.width !== W * dpr) { c.width = W * dpr; c.height = H * dpr; }
  const x = c.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H);
  const floor = UI.meterFloor, top = 22, bot = H - 22, h = bot - top;
  const bw = (W - 50) / 2 - 6;
  const lo = css("--m-low"), mid = css("--m-mid"), hi = css("--m-high");
  const now = performance.now();
  const dt = Math.min(0.5, (now - (S.lastDraw || now)) / 1000); S.lastDraw = now;
  // scale
  x.fillStyle = css("--muted"); x.font = "11px Segoe UI"; x.textAlign = "right";
  for (let d = 0; d >= floor; d -= (floor < -48 ? 6 : 3)) {
    const y = dbToY(d, top, h, floor); x.fillText(d, 30, y + 4);
    x.fillStyle = "#263042"; x.fillRect(34, y, W - 34, 1); x.fillStyle = css("--muted");
  }
  for (let i = 0; i < 2; i++) {
    const bx = 40 + i * (bw + 10);
    x.fillStyle = "#0a0d12"; x.fillRect(bx, top, bw, h);
    // smoothed bars (fast attack, slow release)
    const pkv = m.pk[i], rmv = m.rms[i];
    S.smooth[i] = pkv > S.smooth[i] ? pkv : Math.max(pkv, S.smooth[i] - 26 * dt);
    S.smooth[i + 2] = rmv > S.smooth[i + 2] ? rmv : Math.max(rmv, S.smooth[i + 2] - 20 * dt);
    const grad = x.createLinearGradient(0, bot, 0, top);
    const st = (d) => (d - floor) / -floor;
    grad.addColorStop(0, lo); grad.addColorStop(st(-18), lo); grad.addColorStop(st(-12), mid);
    grad.addColorStop(st(-6), mid); grad.addColorStop(st(-3), hi); grad.addColorStop(1, hi);
    const yp = dbToY(S.smooth[i], top, h, floor), yr = dbToY(S.smooth[i + 2], top, h, floor);
    x.globalAlpha = 0.45; x.fillStyle = grad; x.fillRect(bx, yp, bw, bot - yp);
    x.globalAlpha = 1; x.fillRect(bx + bw * 0.2, yr, bw * 0.6, bot - yr);
    const yh = dbToY(S.peakHold[i].v, top, h, floor);
    x.fillStyle = "#fff"; x.fillRect(bx, yh - 1, bw, 3);
    // clip LED
    const clip = now - S.clipLatch[i] < 3000;
    x.fillStyle = clip ? hi : "#2a1418"; x.fillRect(bx, 2, bw, 16);
    x.fillStyle = clip ? "#fff" : "#6b3a40"; x.textAlign = "center"; x.font = "bold 11px Segoe UI";
    x.fillText("CLIP", bx + bw / 2, 14);
    x.fillStyle = css("--text"); x.font = "bold 13px Segoe UI"; x.fillText(i ? "R" : "L", bx + bw / 2, H - 6);
  }
}

function drawLoudBar(m) {
  const c = $("#loudBar"), dpr = devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
  if (c.width !== W * dpr) { c.width = W * dpr; c.height = H * dpr; }
  const x = c.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H);
  const L = S.settings ? S.settings.loudness : { target_lufs: -16, tolerance: 4 };
  const lo = -45, hi = 0, X = (v) => 8 + (W - 16) * Math.max(0, Math.min(1, (v - lo) / (hi - lo)));
  x.fillStyle = "#0a0d12"; x.fillRect(8, 8, W - 16, 26);
  x.fillStyle = css("--m-high"); x.globalAlpha = .25; x.fillRect(X(L.target_lufs + L.tolerance), 8, W - 8 - X(L.target_lufs + L.tolerance), 26);
  x.fillStyle = css("--ok"); x.globalAlpha = .35; x.fillRect(X(L.target_lufs - L.tolerance), 8, X(L.target_lufs + L.tolerance) - X(L.target_lufs - L.tolerance), 26);
  x.globalAlpha = 1; x.fillStyle = css("--ok"); x.fillRect(X(L.target_lufs) - 1, 4, 2, 34);
  // momentary thin, short-term thick arrow
  x.fillStyle = "#9fb3cc"; x.fillRect(X(m.m) - 1, 10, 2, 22);
  const sx = X(m.s);
  const inZone = Math.abs(m.s - L.target_lufs) <= L.tolerance;
  x.fillStyle = inZone ? css("--ok") : (m.s > L.target_lufs ? css("--m-high") : css("--warn"));
  x.fillRect(sx - 4, 8, 8, 26);
  x.beginPath(); x.moveTo(sx - 8, 44); x.lineTo(sx + 8, 44); x.lineTo(sx, 34); x.fill();
  x.fillStyle = css("--muted"); x.font = "11px Segoe UI"; x.textAlign = "center";
  for (let v = -40; v <= 0; v += 10) x.fillText(v, X(v), 55);
  const vd = $("#loudVerdict");
  const live = S.status && S.status.state === "live";
  const sil = S.settings ? S.settings.alarms.silence.threshold_db : -50;
  if (!live) { vd.textContent = "NO SIGNAL"; vd.className = "verdict"; }
  else if (Math.max(...m.pk) < sil) { vd.textContent = "SILENT"; vd.className = "verdict crit"; }
  else if (inZone) { vd.textContent = "✓ LEVEL GOOD"; vd.className = "verdict ok"; }
  else if (m.s > L.target_lufs) { vd.textContent = `▲ TOO LOUD  +${(m.s - L.target_lufs).toFixed(0)} LU`; vd.className = "verdict crit"; }
  else { vd.textContent = `▼ TOO QUIET  ${(m.s - L.target_lufs).toFixed(0)} LU`; vd.className = "verdict warn"; }
}

function drawBipolar(c, v, lo, hi, goodPositive) {
  const dpr = devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
  if (c.width !== W * dpr) { c.width = W * dpr; c.height = H * dpr; }
  const x = c.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H);
  x.fillStyle = "#0a0d12"; x.fillRect(0, 0, W, H);
  const mid = W / 2, px = W * (v - lo) / (hi - lo);
  x.fillStyle = "#334"; x.fillRect(mid - 1, 0, 2, H);
  x.fillStyle = goodPositive ? (v < 0 ? css("--m-high") : css("--ok")) : (Math.abs(v) > 6 ? css("--warn") : css("--ok"));
  x.fillRect(Math.min(mid, px), 3, Math.abs(px - mid) || 2, H - 6);
}
function drawCorr(m) {
  if (UI.mode !== "advanced") return;
  drawBipolar($("#corrBar"), m.corr, -1, 1, true); $("#roCorr").textContent = (m.corr > 0 ? "+" : "") + m.corr.toFixed(2);
  drawBipolar($("#balBar"), m.bal, -12, 12, false);
  $("#roBal").textContent = Math.abs(m.bal) < 0.5 ? "C" : (m.bal > 0 ? "R " : "L ") + Math.abs(m.bal).toFixed(1);
}

/* ------------------------------------------------------------ spectrogram */
const spec = { cols: [], lut: null };
function pushSpectro(arr) { spec.cols.push(arr); if (spec.cols.length > 64) spec.cols.shift(); }
function lut() {
  if (spec.lut) return spec.lut;
  const stops = [[0, 0, 0, 0], [0.25, 30, 10, 80], [0.5, 150, 30, 120], [0.7, 240, 90, 40], [0.88, 255, 200, 40], [1, 255, 255, 230]];
  const out = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++) {
    const f = i / 255; let k = 0; while (k < stops.length - 2 && f > stops[k + 1][0]) k++;
    const a = stops[k], b = stops[k + 1], t = (f - a[0]) / (b[0] - a[0]);
    for (let j = 0; j < 3; j++) out[i * 3 + j] = a[j + 1] + (b[j + 1] - a[j + 1]) * t;
  }
  return (spec.lut = out);
}
function drawSpectro() {
  if (UI.mode !== "advanced" || !spec.cols.length) { spec.cols.length = 0; return; }
  const c = $("#spectro"), W = c.width, H = c.height, x = c.getContext("2d");
  const n = spec.cols.length;
  x.drawImage(c, -n, 0);
  const img = x.createImageData(n, H), L = lut();
  for (let ci = 0; ci < n; ci++) {
    const col = spec.cols[ci], nb = col.length;
    for (let y = 0; y < H; y++) {
      const b = Math.min(nb - 1, Math.floor((1 - y / H) * nb));
      const v = Math.max(0, Math.min(255, (col[b] - 64) * 1.6)) | 0; // -75..0 dB range
      const o = (y * n + ci) * 4;
      img.data[o] = L[v * 3]; img.data[o + 1] = L[v * 3 + 1]; img.data[o + 2] = L[v * 3 + 2]; img.data[o + 3] = 255;
    }
  }
  x.putImageData(img, W - n, 0);
  spec.cols.length = 0;
  // frequency labels
  x.fillStyle = "rgba(0,0,0,.55)"; x.fillRect(0, 0, 40, H);
  x.fillStyle = "#9aa"; x.font = "10px Segoe UI";
  [[100, "100"], [1000, "1k"], [5000, "5k"], [15000, "15k"]].forEach(([f, t]) => {
    const fr = Math.log(f / 25) / Math.log(20000 / 25); x.fillText(t, 4, H * (1 - fr) + 3);
  });
}

/* ------------------------------------------------------------ history */
function drawHistory() {
  if (UI.mode !== "advanced") return;
  const c = $("#history"), dpr = devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
  if (!W) return;
  if (c.width !== W * dpr) { c.width = W * dpr; c.height = H * dpr; }
  const x = c.getContext("2d"); x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H);
  const span = 900, now = Date.now() / 1000, lo = -60, hi = 0;
  const X = (ts) => W - (now - ts) / span * W, Y = (v) => H - (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo) * H;
  const L = S.settings ? S.settings.loudness : { target_lufs: -16, tolerance: 4 };
  x.fillStyle = "rgba(47,210,122,.12)"; x.fillRect(0, Y(L.target_lufs + L.tolerance), W, Y(L.target_lufs - L.tolerance) - Y(L.target_lufs + L.tolerance));
  x.fillStyle = "#263042"; for (let v = -50; v < 0; v += 10) x.fillRect(0, Y(v), W, 1);
  x.fillStyle = css("--speech"); x.globalAlpha = 0.18;
  S.history.forEach(h => { if (h.sp >= 0.5) x.fillRect(X(h.ts), 0, Math.max(1, W / span) + .5, H); });
  x.globalAlpha = 1;
  const line = (key, color, w) => { x.strokeStyle = color; x.lineWidth = w; x.beginPath(); let first = true;
    S.history.forEach(h => { const px = X(h.ts); if (px < 0) return; const py = Y(h[key]);
      if (first) { x.moveTo(px, py); first = false; } else x.lineTo(px, py); }); x.stroke(); };
  line("pk", "rgba(255,210,63,.55)", 1); line("s", css("--ok"), 2);
  // event ticks
  (S.evMarks || []).forEach(e => { const px = X(e.ts); if (px < 0) return;
    x.fillStyle = e.kind === "marker" ? css("--accent") : (e.severity === "critical" ? css("--crit") : css("--warn"));
    x.fillRect(px - 1, 0, 2, H); });
  x.fillStyle = "#9aa"; x.font = "10px Segoe UI";
  [-10, -20, -30, -40, -50].forEach(v => x.fillText(v, 3, Y(v) - 2));
  ["-15m", "-10m", "-5m"].forEach((t, i) => x.fillText(t, W * (i / 3) + 3, H - 3));
}

/* ------------------------------------------------------------ alarms */
const ALARM_HELP = {
  no_signal: "Stream is not arriving", no_audio: "Stream has no sound track", silence: "Nothing audible",
  clip: "Audio is distorting", too_loud: "Turn the source down", too_quiet: "Turn the source up",
  channel_dead: "Left or right is missing", phase: "L/R cancel out in mono", hum: "Electrical buzz (ground loop?)",
  dc_offset: "Faulty input / converter", no_video: "Picture missing", video_frozen: "Picture not changing" };
function renderAlarms() {
  const bar = $("#alarmBar"), chips = $("#alarmChips");
  chips.innerHTML = "";
  S.alarms.forEach(a => {
    const d = document.createElement("div");
    d.className = `chip ${a.severity} ${!a.acked && a.severity === "critical" ? "unacked" : ""}`;
    d.innerHTML = `<span>${esc(a.label)}</span><small>${esc(a.detail || ALARM_HELP[a.id] || "")}</small>`;
    d.title = ALARM_HELP[a.id] || "";
    chips.appendChild(d);
  });
  bar.hidden = S.alarms.length === 0;
  const un = S.alarms.filter(a => !a.acked && a.severity !== "info");
  const flash = $("#flash");
  const flashOn = !S.settings || S.settings.alarms.flash_screen;
  // only critical, unacknowledged alarms pulse the screen edge; warnings stay as chips
  flash.className = flashOn && un.some(a => a.severity === "critical") ? "critical" : "";
  document.title = (S.alarms.length ? `⚠ ${S.alarms.map(a => a.label).join(", ")} — ` : "") + "StreamSight";
}
function notifyAlarm(a) {
  const st = S.settings ? S.settings.alarms : {};
  if (st.vibrate && navigator.vibrate) navigator.vibrate(a.severity === "critical" ? [400, 150, 400, 150, 400] : [250]);
  if (st.notifications && "Notification" in window && Notification.permission === "granted" && document.hidden)
    new Notification("StreamSight: " + a.label, { body: a.detail || ALARM_HELP[a.id] || "", tag: a.id });
}

/* ------------------------------------------------------------ transcript */
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function onCaption(m) {
  if (!m.final) { S.partial = m.text; $("#tPartial").textContent = m.text; renderOverlay(); return; }
  S.partial = ""; $("#tPartial").textContent = "";
  if (m.text) addFinal(m);
  renderOverlay();
}
function addFinal(m) {
  S.transcript.push(m);
  S.lastFinal = m.text; S.lastFinalAt = Date.now();
  const d = document.createElement("div"); d.className = "seg";
  let body;
  if (m.words && m.words.length) {
    body = m.words.map(w => {
      const c = w.p < UI.lowConf * 0.6 ? "w vlow" : w.p < UI.lowConf ? "w low" : "w";
      return `<span class="${c}" title="${Math.round(w.p * 100)}% sure">${esc(w.w)}</span>`; }).join("");
  } else body = esc(m.text);
  const lang = m.lang && S.settings && S.settings.transcription.language === "auto" ? `<span class="lang">${esc(m.lang)}</span>` : "";
  d.innerHTML = `<time>${m.wall ? fmtClock(m.wall) : ""}</time><div>${body}${lang}</div>`;
  d.dataset.text = m.text.toLowerCase();
  appendT(d);
}
function appendT(d) {
  const list = $("#tList");
  list.appendChild(d);
  while (list.children.length > 2000) list.firstChild.remove();
  applySearch(d);
  if ($("#tAuto").checked) list.scrollTop = list.scrollHeight;
}
function renderOverlay() {
  const ov = $("#captionOverlay");
  ov.classList.toggle("off", !UI.captions);
  const recent = Date.now() - S.lastFinalAt < 6000;
  let fin = recent ? S.lastFinal || "" : "";
  if (fin.length > 140) fin = "…" + fin.slice(-140);
  $("#capFinal").textContent = fin;
  $("#capFinal").hidden = !fin;
  $("#capPartial").textContent = S.partial ? (fin ? " " : "") + S.partial : "";
  $("#capPartial").hidden = !S.partial;
}
setInterval(renderOverlay, 1000);
function applySearch(el) {
  const q = $("#tSearch").value.trim().toLowerCase();
  const els = el ? [el] : [...$("#tList").children];
  els.forEach(e => {
    if (!e.dataset.text) return;
    e.classList.toggle("hidden", !!q && !e.dataset.text.includes(q));
  });
}

/* ------------------------------------------------------------ events */
function addEvent(e) {
  const d = document.createElement("div");
  d.className = `ev ${e.severity} ${e.kind}`;
  d.innerHTML = `<span>${fmtClock(e.ts)}</span><span>${esc(e.text)}</span>`;
  const list = $("#logList"); list.appendChild(d);
  while (list.children.length > 1000) list.firstChild.remove();
  list.scrollTop = list.scrollHeight;
  if (e.kind === "marker" || e.kind === "alarm_on") {
    (S.evMarks = S.evMarks || []).push(e);
    if (S.evMarks.length > 300) S.evMarks.shift();
    const t = document.createElement("div");
    t.className = "seg " + (e.kind === "marker" ? "marker" : "alarm");
    t.innerHTML = `<time>${fmtClock(e.ts)}</time><div>${e.kind === "marker" ? "⚑ " : "⚠ "}${esc(e.text)}</div>`;
    appendT(t);
  }
}

/* ------------------------------------------------------------ listen-in */
async function toggleListen() {
  const b = $("#btnListen");
  if (S.listen) { S.listen.ws.close(); S.listen.ctx.close(); S.listen = null; b.classList.remove("on"); return; }
  const ctx = new AudioContext({ sampleRate: 48000 });
  const code = `class P extends AudioWorkletProcessor{constructor(){super();this.q=[];this.o=0;this.port.onmessage=e=>{this.q.push(e.data);if(this.q.length>40)this.q.splice(0,this.q.length-10)}}
  process(_,outs){const L=outs[0][0],R=outs[0][1];for(let i=0;i<L.length;i++){if(!this.q.length){L[i]=R[i]=0;continue}const b=this.q[0];L[i]=b[this.o]/32768;R[i]=b[this.o+1]/32768;this.o+=2;if(this.o>=b.length){this.q.shift();this.o=0}}return true}}
  registerProcessor("p",P)`;
  await ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([code], { type: "application/javascript" })));
  const node = new AudioWorkletNode(ctx, "p", { outputChannelCount: [2] });
  node.connect(ctx.destination);
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/audio`);
  ws.binaryType = "arraybuffer";
  ws.onmessage = (e) => node.port.postMessage(new Int16Array(e.data));
  S.listen = { ctx, ws }; b.classList.add("on");
}

/* ------------------------------------------------------------ source dialog */
async function openSource() {
  const f = $("#formSource"), s = S.settings.source;
  for (const [k, v] of Object.entries(s)) {
    const el = f.elements[k]; if (!el) continue;
    if (el instanceof RadioNodeList) { [...el].forEach(r => r.checked = r.value === v); }
    else if (el.type === "checkbox") el.checked = !!v; else el.value = v;
  }
  showMode(); $("#dlgSource").showModal();
  if (s.mode === "device") scanDevices();
}
function showMode() {
  const f = $("#formSource"), mode = f.elements.mode.value;
  document.querySelectorAll("#formSource .mode").forEach(d => d.hidden = d.dataset.mode !== mode);
  const proto = f.elements.protocol.value;
  document.querySelectorAll(".rtmpOnly").forEach(e => e.hidden = !(proto === "rtmp" || proto === "rtsp"));
  const ip = S.lanIp || location.hostname, port = f.elements.port.value;
  const app = f.elements.app.value, key = f.elements.key.value;
  const how = {
    rtmp: `Point any encoder's RTMP push here (e.g. Epiphan Pearl: Channel → Streaming → new RTMP stream):<br>URL: <code>rtmp://${ip}:${port}/${esc(app)}</code><br>Stream key / name: <code>${esc(key)}</code><br><span class="muted small">Full URL if the encoder wants one field: <code>rtmp://${ip}:${port}/${esc(app)}/${esc(key)}</code></span>`,
    srt: `Set the encoder's SRT output to <b>caller</b> mode, destination <code>${ip}</code> port <code>${port}</code><br><span class="muted small">If your encoder is the SRT listener instead, use “Open a URL” with <code>srt://ENCODER-IP:PORT?mode=caller</code></span>`,
    rtsp: `Publish to: <code>rtsp://${ip}:${port}/${esc(app)}</code>`,
    udp: `Send MPEG-TS to: <code>udp://${ip}:${port}</code><br><span class="muted small">e.g. ffmpeg … -f mpegts udp://${ip}:${port}</span>`,
  }[proto];
  $("#pushHow").innerHTML = how;
}
async function scanDevices() {
  const f = $("#formSource");
  for (const n of ["device_video", "device_audio"]) f.elements[n].innerHTML = "<option value=''>Scanning devices…</option>";
  const d = await (await fetch("/api/devices")).json();
  for (const [kind, name] of [["video", "device_video"], ["audio", "device_audio"]]) {
    const sel = f.elements[name], cur = S.settings.source[name];
    sel.innerHTML = `<option value="">(none)</option>` + d[kind].map(n => `<option ${n === cur ? "selected" : ""}>${esc(n)}</option>`).join("");
  }
}
$("#formSource").addEventListener("change", (e) => {
  if (e.target.name === "mode" && e.target.value === "device") scanDevices();
  if (e.target.name === "protocol") {
    const p = { rtmp: 1935, srt: 9000, rtsp: 8554, udp: 5000 }[e.target.value];
    $("#formSource").elements.port.value = p;
  }
  showMode();
});
$("#formSource").addEventListener("input", showMode);
$("#btnScanDev").onclick = scanDevices;
$("#dlgSource").addEventListener("close", () => {
  const rv = $("#dlgSource").returnValue; if (rv !== "save" && rv !== "start") return;
  const f = $("#formSource"), src = {};
  for (const k of Object.keys(S.settings.source)) {
    const el = f.elements[k]; if (!el) continue;
    src[k] = el instanceof RadioNodeList ? el.value : el.type === "checkbox" ? el.checked : el.type === "number" ? +el.value : el.value;
  }
  S.settings.source = Object.assign(S.settings.source, src);
  if (rv === "start") cmd("start", { source: src }); else cmd("settings", { patch: { source: src }, restart: false });
});

/* ------------------------------------------------------------ settings dialog */
const FIELDS = [
  ["AI transcription"],
  ["transcription.enabled", "Enable live captions", "bool"],
  ["transcription.model", "Model", ["large-v3-turbo", "large-v3", "distil-large-v3.5", "medium", "small", "base", "tiny", "small.en", "medium.en"], "turbo = best speed/accuracy on GPU"],
  ["transcription.device", "Run on", ["auto", "cuda", "cpu"]],
  ["transcription.language", "Language", ["auto", "en", "ar", "es", "fr", "de", "it", "pt", "nl", "ru", "tr", "zh", "ja", "ko", "hi", "ur", "fa", "he", "pl", "uk", "sv", "id"]],
  ["transcription.task", "Output", ["transcribe", "translate"], "translate = always English"],
  ["transcription.vocabulary", "Names & jargon", "text", "Comma-separated words to recognise better"],
  ["transcription.endpoint_ms", "Pause that ends a line (ms)", "num"],
  ["transcription.max_segment_s", "Max line length (s)", "num"],
  ["transcription.partials", "Show words while still speaking", "bool"],
  ["transcription.beam_size", "Accuracy (beam size 1–8)", "num"],
  ["transcription.vad_threshold", "Speech detector sensitivity (0.2–0.8)", "num", "lower = catches quieter speech"],
  ["Loudness target"],
  ["loudness.target_lufs", "Target (LUFS)", [-14, -16, -18, -23, -24], "-14 YouTube/Spotify · -16 podcasts/streams · -23 EBU R128 · -24 ATSC"],
  ["loudness.tolerance", "Tolerance (± LU)", "num"],
  ["Alarms"],
  ["alarms.silence.enabled", "Silence alarm", "bool"],
  ["alarms.silence.threshold_db", "Silence below (dBFS)", "num"],
  ["alarms.silence.seconds", "Silence for (s)", "num"],
  ["alarms.clip.enabled", "Clipping alarm", "bool"],
  ["alarms.clip.threshold_db", "Clip at true-peak ≥ (dBTP)", "num"],
  ["alarms.too_loud.enabled", "Too-loud alarm", "bool"],
  ["alarms.too_quiet.enabled", "Too-quiet alarm", "bool"],
  ["alarms.channel_dead.enabled", "Dead channel alarm", "bool"],
  ["alarms.phase.enabled", "Phase alarm", "bool"],
  ["alarms.hum.enabled", "Hum alarm (50/60 Hz)", "bool"],
  ["alarms.dc_offset.enabled", "DC offset alarm", "bool"],
  ["alarms.no_video.enabled", "No-video alarm", "bool"],
  ["alarms.video_frozen.enabled", "Frozen-picture alarm", "bool"],
  ["alarms.flash_screen", "Flash screen border on alarm", "bool"],
  ["alarms.notifications", "Desktop notifications when tab hidden", "bool"],
  ["alarms.vibrate", "Vibrate (phones/tablets)", "bool"],
  ["Recording"],
  ["recording.folder", "Folder", "text"],
  ["recording.auto_record", "Start recording automatically when stream goes live", "bool"],
  ["recording.remux_mp4", "Convert to MP4 when stopped", "bool"],
  ["recording.save_transcript", "Save .srt + event log next to recording", "bool"],
  ["Video preview"],
  ["video.enabled", "Show video", "bool"],
  ["video.max_height", "Preview height (px)", [360, 540, 720, 1080]],
  ["video.fps", "Preview fps", [5, 10, 15, 25, 30]],
  ["Display (this device)"],
  ["ui.capSize", "Caption size (px)", [20, 24, 30, 36, 44, 56, 72]],
  ["ui.captions", "Captions over video", "bool"],
  ["ui.lowConf", "Mark words below confidence", [0.3, 0.4, 0.5, 0.6, 0.7]],
  ["ui.meterFloor", "Meter range (dB)", [-48, -60, -72]],
  ["ui.cb", "Colour-blind safe colours", "bool"],
  ["ui.hc", "High contrast", "bool"],
];
const getPath = (o, p) => p.split(".").reduce((a, k) => a && a[k], o);
function openSettings() {
  const body = $("#settingsBody"); body.innerHTML = "";
  let grid;
  const all = Object.assign({}, S.settings, { ui: UI });
  FIELDS.forEach(f => {
    if (f.length === 1) { const h = document.createElement("h3"); h.textContent = f[0]; body.appendChild(h);
      grid = document.createElement("div"); grid.className = "setGrid"; body.appendChild(grid); return; }
    const [path, label, type, hint] = f, val = getPath(all, path);
    const l = document.createElement("label");
    if (type === "bool") { l.className = "chk"; l.innerHTML = `<input type="checkbox" data-p="${path}" ${val ? "checked" : ""}> ${label}`; }
    else if (Array.isArray(type)) l.innerHTML = `${label}<select data-p="${path}">${type.map(o => `<option ${String(o) === String(val) ? "selected" : ""}>${o}</option>`).join("")}</select>`;
    else l.innerHTML = `${label}<input data-p="${path}" type="${type === "num" ? "number" : "text"}" step="any" value="${esc(val)}">`;
    if (hint) l.innerHTML += `<div class="hint">${hint}</div>`;
    grid.appendChild(l);
  });
  $("#dlgSettings").showModal();
}
$("#dlgSettings").addEventListener("close", () => {
  if ($("#dlgSettings").returnValue !== "save") return;
  const patch = {};
  document.querySelectorAll("#settingsBody [data-p]").forEach(el => {
    const path = el.dataset.p.split(".");
    let v = el.type === "checkbox" ? el.checked : el.value;
    if (typeof v === "string" && v.trim() !== "" && !isNaN(+v) && !["transcription.vocabulary", "recording.folder"].includes(el.dataset.p)) v = +v;
    if (path[0] === "ui") { UI[path[1]] = v; return; }
    let o = patch; path.slice(0, -1).forEach(k => o = o[k] = o[k] || {}); o[path.at(-1)] = v;
  });
  saveUI(); applyDisplay();
  cmd("settings", { patch });
  if ("Notification" in window && patch.alarms && patch.alarms.notifications && Notification.permission === "default") Notification.requestPermission();
});
function applyDisplay() {
  document.body.classList.toggle("advanced", UI.mode === "advanced");
  document.body.classList.toggle("simple", UI.mode !== "advanced");
  document.body.classList.toggle("cb", !!UI.cb);
  document.body.classList.toggle("hc", !!UI.hc);
  document.documentElement.style.setProperty("--cap", UI.capSize + "px");
  $("#btnMode").textContent = UI.mode === "advanced" ? "Simple" : "Advanced";
  $("#btnMode").title = UI.mode === "advanced" ? "Switch to simple view (V)" : "Show spectrogram, history, log (V)";
  renderOverlay(); setTimeout(drawHistory, 50);
}

/* ------------------------------------------------------------ controls */
$("#btnStart").onclick = () => cmd(S.status && S.status.running ? "stop" : "start");
$("#btnSource").onclick = openSource;
$("#btnSettings").onclick = openSettings;
$("#btnRec").onclick = () => cmd(S.status && S.status.rec && S.status.rec.active ? "rec_stop" : "rec_start");
$("#btnMarker").onclick = (e) => { if (e.shiftKey) { $("#markerLabel").value = ""; $("#dlgMarker").showModal(); } else cmd("marker"); };
$("#btnMarker").oncontextmenu = (e) => { e.preventDefault(); $("#markerLabel").value = ""; $("#dlgMarker").showModal(); };
$("#dlgMarker").addEventListener("close", () => { if ($("#dlgMarker").returnValue === "ok") cmd("marker", { label: $("#markerLabel").value }); });
$("#btnAck").onclick = () => cmd("ack");
$("#btnMode").onclick = () => { UI.mode = UI.mode === "advanced" ? "simple" : "advanced"; saveUI(); applyDisplay(); };
$("#btnListen").onclick = toggleListen;
$("#btnResetLoud").onclick = () => cmd("reset_loudness");
$("#btnClearT").onclick = () => { if (confirm("Clear the on-screen transcript? (Recordings keep their own .srt)")) cmd("clear_transcript"); };
$("#btnExport").onclick = () => { $("#exportMenu").hidden = !$("#exportMenu").hidden; };
document.addEventListener("click", (e) => { if (!e.target.closest(".menuWrap")) $("#exportMenu").hidden = true; });
$("#tSearch").oninput = () => applySearch();
$("#videoBox").ondblclick = () => document.fullscreenElement ? document.exitFullscreen() : $("#videoBox").requestFullscreen();
document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, select, textarea, dialog") || e.ctrlKey || e.metaKey || e.altKey) return;
  const k = e.key.toLowerCase();
  if (k === "r") $("#btnRec").click();
  else if (k === "m") $("#btnMarker").click();
  else if (k === "a") cmd("ack");
  else if (k === "s") $("#btnStart").click();
  else if (k === "v") $("#btnMode").click();
  else if (k === "l") toggleListen();
  else if (k === "c") { UI.captions = !UI.captions; saveUI(); renderOverlay(); }
  else if (k === "f") $("#videoBox").ondblclick();
  else return;
  e.preventDefault();
});
window.addEventListener("resize", () => drawHistory());
setInterval(() => { if (S.status && S.status.rec && S.status.rec.active) { S.status.rec.elapsed += 1; renderRec(); } }, 1000);
fetch("/api/state").catch(() => {});
connect(); applyDisplay(); requestAnimationFrame(render);
