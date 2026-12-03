"use strict";

// ---------------------------------------------------------------- i18n

const STR = {
  zh: {
    title: "家庭网络", logout: "退出登录", down_now: "下载 · 现在", up_now: "上传 · 现在", latency: "延迟",
    today: "今日用量", month: "本月用量", last_test: "最近测速", live: "实时流量", down: "下载", up: "上传",
    m1: "1 分钟", m5: "5 分钟", m15: "15 分钟", history: "历史", h24: "24 小时", d7: "7 天", d30: "30 天",
    traffic_avg: "平均流量", latency_hist: "延迟", latency_note: "红色竖线：有丢包", speedtests: "测速记录",
    show_table: "查看表格", time: "时间", ping_ms: "延迟 ms", bg: "测前背景流量", server: "测速服务器",
    daily: "每日用量", date: "日期", outages: "断网记录", start: "开始", duration: "持续", kind: "类型",
    outage_note: "「断网」= 所有 ping 都失败；「无数据」= 树莓派或路由器没有上报",
    internet: "断网", nodata: "无数据", ongoing: "进行中", none: "没有记录", no_data: "暂无数据",
    online: "在线", delayed: "数据延迟", down_state: "断网中", connecting: "连接中…",
    peak: "今日峰值", contract: "合同", busy: "测速时家里有其他流量，结果可能偏低",
    every_min: "每点 = 1 分钟", every_10: "每点 = 10 分钟", every_hour: "每点 = 1 小时", loss: "丢包",
    max: "最高", ago: "前", sec: "秒", min: "分钟", hour: "小时", day: "天", failed: "失败",
  },
  ja: {
    title: "自宅ネットワーク", logout: "ログアウト", down_now: "ダウンロード · 現在", up_now: "アップロード · 現在",
    latency: "遅延", today: "今日の使用量", month: "今月の使用量", last_test: "最新の速度テスト",
    live: "リアルタイム", down: "ダウンロード", up: "アップロード", m1: "1 分", m5: "5 分", m15: "15 分",
    history: "履歴", h24: "24 時間", d7: "7 日", d30: "30 日", traffic_avg: "平均トラフィック",
    latency_hist: "遅延", latency_note: "赤い縦線：パケットロスあり", speedtests: "速度テスト",
    show_table: "表で見る", time: "時刻", ping_ms: "遅延 ms", bg: "テスト前の他の通信", server: "サーバー",
    daily: "日別の使用量", date: "日付", outages: "切断の記録", start: "開始", duration: "長さ", kind: "種類",
    outage_note: "「切断」= すべての ping が失敗、「データなし」= Raspberry Pi かルーターから報告なし",
    internet: "切断", nodata: "データなし", ongoing: "継続中", none: "記録なし", no_data: "データがありません",
    online: "オンライン", delayed: "データ遅延", down_state: "切断中", connecting: "接続中…",
    peak: "今日のピーク", contract: "契約", busy: "テスト中に他の通信があり、低めに出ている可能性があります",
    every_min: "1 点 = 1 分", every_10: "1 点 = 10 分", every_hour: "1 点 = 1 時間", loss: "パケットロス",
    max: "最大", ago: "前", sec: "秒", min: "分", hour: "時間", day: "日", failed: "失敗",
  },
  en: {
    title: "Home network", logout: "Sign out", down_now: "Download · now", up_now: "Upload · now", latency: "Latency",
    today: "Today", month: "This month", last_test: "Last speed test", live: "Live", down: "Download", up: "Upload",
    m1: "1 min", m5: "5 min", m15: "15 min", history: "History", h24: "24 hours", d7: "7 days", d30: "30 days",
    traffic_avg: "Average traffic", latency_hist: "Latency", latency_note: "Red lines: packet loss",
    speedtests: "Speed tests", show_table: "Show table", time: "Time", ping_ms: "Ping ms", bg: "Other traffic before test",
    server: "Server", daily: "Daily usage", date: "Date", outages: "Outages", start: "Start", duration: "Duration",
    kind: "Type", outage_note: "\"Offline\" = every ping failed; \"No data\" = nothing from the Pi or router",
    internet: "Offline", nodata: "No data", ongoing: "ongoing", none: "None", no_data: "No data yet",
    online: "Online", delayed: "Data delayed", down_state: "Offline", connecting: "Connecting…",
    peak: "Peak today", contract: "Contract", busy: "Other traffic during the test; result may be low",
    every_min: "1 point = 1 min", every_10: "1 point = 10 min", every_hour: "1 point = 1 hour", loss: "Loss",
    max: "max", ago: "ago", sec: "s", min: "min", hour: "h", day: "d", failed: "failed",
  },
};
function pickLang() {
  const saved = localStorage.getItem("lang");
  if (STR[saved]) return saved;
  const nav = (navigator.language || "en").slice(0, 2);
  return STR[nav] ? nav : "en";
}
const LANG = pickLang();
const T = STR[LANG];
document.documentElement.lang = LANG;
document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = T[el.dataset.i18n]; });
document.title = T.title + " · NetSpeed";

// ---------------------------------------------------------------- units

const pref = {
  unit: localStorage.getItem("unit") || "bits",
  live: +(localStorage.getItem("live") || 300),
  range: +(localStorage.getItem("range") || 24),
};

// Rates arrive in bytes/s. Bits use 1000s (like ISPs); bytes use 1024s (like the Windows app).
function rateScale(maxBytesPerSec) {
  if (pref.unit === "bits") {
    const b = maxBytesPerSec * 8;
    if (b >= 1e9) return {div: 1e9 / 8, unit: "Gbps"};
    if (b >= 1e6) return {div: 1e6 / 8, unit: "Mbps"};
    return {div: 1e3 / 8, unit: "kbps"};
  }
  if (maxBytesPerSec >= 1024 ** 3) return {div: 1024 ** 3, unit: "GB/s"};
  if (maxBytesPerSec >= 1024 ** 2) return {div: 1024 ** 2, unit: "MB/s"};
  return {div: 1024, unit: "KB/s"};
}
function num(v) {
  const a = Math.abs(v);
  return a >= 100 ? v.toFixed(0) : a >= 10 ? v.toFixed(1) : v.toFixed(2);
}
function fmtRate(v) {
  if (v == null) return "–";
  const s = rateScale(v);
  return num(v / s.div) + " " + s.unit;
}
function fmtRateParts(v) {
  const s = rateScale(v || 0);
  return [num((v || 0) / s.div), s.unit];
}
function fmtMbps(mbps) { return mbps == null ? "–" : fmtRate(mbps * 1e6 / 8); }
function fmtBytes(b) {
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
  return [num(b), u[i]];
}
function fmtDur(s) {
  s = Math.round(s);
  if (s < 60) return s + T.sec;
  if (s < 3600) return Math.floor(s / 60) + T.min + (s % 60 ? " " + (s % 60) + T.sec : "");
  if (s < 86400) return Math.floor(s / 3600) + T.hour + " " + Math.floor((s % 3600) / 60) + T.min;
  return Math.floor(s / 86400) + T.day + " " + Math.floor((s % 86400) / 3600) + T.hour;
}
const dtf = (o) => new Intl.DateTimeFormat(LANG, o);
const F_TIME = dtf({hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false});
const F_HM = dtf({hour: "2-digit", minute: "2-digit", hour12: false});
const F_DAY = dtf({month: "numeric", day: "numeric"});
const F_FULL = dtf({month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false});
const F_WD = dtf({month: "numeric", day: "numeric", weekday: "short"});

// ---------------------------------------------------------------- charts

function css(name) { return getComputedStyle(document.body).getPropertyValue(name).trim(); }

function niceMax(v) {
  if (!(v > 0)) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  // Multipliers whose quarters are round numbers (the axis has 4 intervals).
  for (const m of [1, 1.2, 1.6, 2, 2.4, 3, 4, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

const TIME_STEPS = [10, 30, 60, 120, 300, 600, 1800, 3600, 3 * 3600, 6 * 3600, 12 * 3600, 86400, 2 * 86400, 7 * 86400];

const tip = document.getElementById("tip");
function showTip(ev, title, rows) {
  tip.replaceChildren();
  const t = document.createElement("div");
  t.className = "t";
  t.textContent = title;
  tip.append(t);
  for (const r of rows) {
    const row = document.createElement("div");
    row.className = "row";
    const k = document.createElement("span");
    k.className = "key " + (r.key || "");
    if (r.color) k.style.background = r.color;
    const b = document.createElement("b");
    b.textContent = r.value;
    const l = document.createElement("span");
    l.textContent = r.label;
    row.append(k, b, l);
    tip.append(row);
  }
  tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let x = ev.clientX + 14, y = ev.clientY - h - 10;
  if (x + w > innerWidth - 8) x = ev.clientX - w - 14;
  if (y < 8) y = ev.clientY + 16;
  tip.style.left = x + "px";
  tip.style.top = y + "px";
}
function hideTip() { tip.hidden = true; }

/**
 * A small canvas chart.
 *   data = { x: [...unix seconds], series: [{label, color: "--series-1", y: [...]}],
 *            xMin, xMax, kind: "line" | "bars" | "dots", gap: seconds,
 *            yFmt(v) -> axis label for a value in data units, tip(i) -> {title, rows},
 *            refs: [{y, label}], marks: [x...]  (red vertical lines), hollow: [bool per x] }
 */
class Chart {
  constructor(el) {
    this.el = el;
    this.canvas = document.createElement("canvas");
    this.empty = document.createElement("div");
    this.empty.className = "empty";
    el.append(this.canvas, this.empty);
    this.ctx = this.canvas.getContext("2d");
    this.data = null;
    this.hover = null;
    new ResizeObserver(() => this.draw()).observe(el);
    this.canvas.addEventListener("pointermove", (e) => this.onMove(e));
    this.canvas.addEventListener("pointerleave", () => { this.hover = null; hideTip(); this.draw(); });
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => this.draw());
  }

  set(data) { this.data = data; this.el.classList.remove("loading"); this.draw(); }

  geom() {
    const d = this.data, w = this.el.clientWidth, h = this.el.clientHeight;
    let max = 0;
    for (const s of d.series) for (const v of s.y) if (v != null && v > max) max = v;
    for (const r of d.refs || []) if (r.y > max) max = r.y;
    const yMax = niceMax(max * 1.08);
    this.ctx.font = "11px system-ui, sans-serif";
    let left = 0;
    for (let i = 0; i <= 4; i++) left = Math.max(left, this.ctx.measureText(d.yFmt(yMax * i / 4)).width);
    const pad = {l: left + 12, r: 10, t: 8, b: 22};
    let xMin = d.xMin, xMax = d.xMax;
    if (d.kind === "bars") { xMin = -0.5; xMax = d.x.length - 0.5; }
    const X = (v) => pad.l + (v - xMin) / (xMax - xMin || 1) * (w - pad.l - pad.r);
    const Y = (v) => pad.t + (1 - v / yMax) * (h - pad.t - pad.b);
    return {w, h, pad, yMax, xMin, xMax, X, Y};
  }

  draw() {
    const d = this.data, c = this.ctx, dpr = devicePixelRatio || 1;
    const w = this.el.clientWidth, h = this.el.clientHeight;
    this.canvas.width = w * dpr;
    this.canvas.height = h * dpr;
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.clearRect(0, 0, w, h);
    const hasData = d && d.x.length > 0;
    this.empty.textContent = d && !hasData ? T.no_data : "";
    if (!hasData) return;
    const g = this.g = this.geom();
    const ink2 = css("--text-secondary"), grid = css("--grid"), axis = css("--axis"), surface = css("--surface-1");

    // grid + y ticks
    c.font = "11px system-ui, sans-serif";
    c.textBaseline = "middle";
    c.textAlign = "right";
    for (let i = 0; i <= 4; i++) {
      const v = g.yMax * i / 4, y = Math.round(g.Y(v)) + 0.5;
      c.strokeStyle = i === 0 ? axis : grid;
      c.lineWidth = 1;
      c.beginPath(); c.moveTo(g.pad.l, y); c.lineTo(w - g.pad.r, y); c.stroke();
      c.fillStyle = ink2;
      c.fillText(d.yFmt(v), g.pad.l - 8, y);
    }

    // x ticks
    c.textAlign = "center";
    c.textBaseline = "top";
    c.fillStyle = ink2;
    if (d.kind === "bars") {
      const every = Math.max(1, Math.ceil(d.x.length / Math.max(1, Math.floor((w - g.pad.l) / 56))));
      for (let i = d.x.length - 1; i >= 0; i -= every) c.fillText(d.xLabel(i), g.X(i), h - g.pad.b + 6);
    } else {
      const span = g.xMax - g.xMin, want = Math.max(2, Math.floor((w - g.pad.l) / 90));
      const step = TIME_STEPS.find((s) => span / s <= want) || TIME_STEPS[TIME_STEPS.length - 1];
      const off = new Date().getTimezoneOffset() * 60;   // align ticks to local midnight/hours
      let t = Math.ceil((g.xMin - off) / step) * step + off;
      for (; t <= g.xMax; t += step) {
        const x = g.X(t);
        const dt = new Date(t * 1000);
        const lab = step >= 86400 ? F_DAY.format(dt) : step < 60 ? F_TIME.format(dt) : F_HM.format(dt);
        const half = c.measureText(lab).width / 2;
        if (x - half < g.pad.l - 4 || x + half > w - 2) continue;   // don't clip labels at the edges
        c.fillText(lab, x, h - g.pad.b + 6);
      }
    }

    // loss marks
    if (d.marks && d.marks.length) {
      c.strokeStyle = css("--critical");
      c.globalAlpha = 0.55;
      c.lineWidth = 1.5;
      for (const m of d.marks) {
        const x = Math.round(g.X(m)) + 0.5;
        c.beginPath(); c.moveTo(x, g.pad.t); c.lineTo(x, h - g.pad.b); c.stroke();
      }
      c.globalAlpha = 1;
    }

    // reference lines (contract speed)
    for (const r of d.refs || []) {
      const y = Math.round(g.Y(r.y)) + 0.5;
      c.strokeStyle = r.color ? css(r.color) : ink2;
      c.globalAlpha = 0.6;
      c.setLineDash([4, 4]);
      c.lineWidth = 1;
      c.beginPath(); c.moveTo(g.pad.l, y); c.lineTo(w - g.pad.r, y); c.stroke();
      c.setLineDash([]);
      c.globalAlpha = 1;
      c.fillStyle = ink2;
      c.textAlign = "left";
      c.textBaseline = "bottom";
      c.fillText(r.label, g.pad.l + 4, y - 2);
    }

    if (d.kind === "bars") this.drawBars(g, surface);
    else this.drawLines(g, surface);

    // crosshair
    if (this.hover != null && d.kind !== "bars") {
      const x = Math.round(g.X(d.x[this.hover])) + 0.5;
      c.strokeStyle = axis;
      c.lineWidth = 1;
      c.beginPath(); c.moveTo(x, g.pad.t); c.lineTo(x, h - g.pad.b); c.stroke();
      for (const s of d.series) {
        const v = s.y[this.hover];
        if (v == null) continue;
        this.dot(g.X(d.x[this.hover]), g.Y(v), css(s.color), surface, false);
      }
    }
  }

  dot(x, y, color, surface, hollow) {
    const c = this.ctx;
    c.beginPath(); c.arc(x, y, 5, 0, Math.PI * 2);
    c.fillStyle = surface; c.fill();           // 2px surface ring
    c.beginPath(); c.arc(x, y, 4, 0, Math.PI * 2);
    if (hollow) { c.fillStyle = surface; c.fill(); c.strokeStyle = color; c.lineWidth = 2; c.beginPath(); c.arc(x, y, 3, 0, Math.PI * 2); c.stroke(); }
    else { c.fillStyle = color; c.fill(); }
  }

  drawLines(g, surface) {
    const d = this.data, c = this.ctx;
    c.lineWidth = 2;
    c.lineJoin = "round";
    c.lineCap = "round";
    // draw series 1 last so download sits on top
    for (const s of [...d.series].reverse()) {
      c.strokeStyle = css(s.color);
      c.beginPath();
      let pen = false;
      for (let i = 0; i < d.x.length; i++) {
        const v = s.y[i];
        if (v == null || (i > 0 && d.gap && d.x[i] - d.x[i - 1] > d.gap)) pen = false;
        if (v == null) continue;
        const x = g.X(d.x[i]), y = g.Y(v);
        if (pen) c.lineTo(x, y); else c.moveTo(x, y);
        pen = true;
      }
      c.stroke();
      // A point with no neighbour on either side draws nothing as a line: show it as a dot.
      if (d.kind !== "dots") {
        const joined = (i, j) => j >= 0 && j < d.x.length && s.y[j] != null && (!d.gap || Math.abs(d.x[j] - d.x[i]) <= d.gap);
        for (let i = 0; i < d.x.length; i++) {
          if (s.y[i] == null || joined(i, i - 1) || joined(i, i + 1)) continue;
          c.fillStyle = css(s.color);
          c.beginPath(); c.arc(g.X(d.x[i]), g.Y(s.y[i]), 2.5, 0, Math.PI * 2); c.fill();
        }
      }
      if (d.kind === "dots") {
        for (let i = 0; i < d.x.length; i++) {
          if (s.y[i] == null) continue;
          this.dot(g.X(d.x[i]), g.Y(s.y[i]), css(s.color), surface, d.hollow && d.hollow[i]);
        }
      }
    }
  }

  drawBars(g, surface) {
    const d = this.data, c = this.ctx, n = d.series.length;
    const slot = g.X(1) - g.X(0);
    const groupW = Math.min(slot * 0.72, 44);
    const barW = Math.max(1, (groupW - 2 * (n - 1)) / n);
    for (let i = 0; i < d.x.length; i++) {
      d.series.forEach((s, k) => {
        const v = s.y[i];
        if (!v) return;
        const x = g.X(i) - groupW / 2 + k * (barW + 2);
        const y = g.Y(v), y0 = g.Y(0);
        const r = Math.min(4, barW / 2, (y0 - y));
        c.fillStyle = css(s.color);
        c.globalAlpha = this.hover == null || this.hover === i ? 1 : 0.55;
        c.beginPath();
        c.moveTo(x, y0);
        c.lineTo(x, y + r);
        c.quadraticCurveTo(x, y, x + r, y);
        c.lineTo(x + barW - r, y);
        c.quadraticCurveTo(x + barW, y, x + barW, y + r);
        c.lineTo(x + barW, y0);
        c.closePath();
        c.fill();
      });
    }
    c.globalAlpha = 1;
  }

  onMove(e) {
    const d = this.data, g = this.g;
    if (!d || !g || !d.x.length) return;
    const rect = this.canvas.getBoundingClientRect();
    const px = e.clientX - rect.left;
    let best = null;
    if (d.kind === "bars") {
      const i = Math.round((px - g.X(0)) / (g.X(1) - g.X(0)));
      if (i >= 0 && i < d.x.length) best = i;
    } else {
      let bd = Infinity;
      for (let i = 0; i < d.x.length; i++) {
        const dist = Math.abs(g.X(d.x[i]) - px);
        if (dist < bd) { bd = dist; best = i; }
      }
      if (bd > 40) best = null;
    }
    if (best !== this.hover) { this.hover = best; this.draw(); }
    if (best == null) { hideTip(); return; }
    const t = d.tip(best);
    showTip(e, t.title, t.rows);
  }
}

// ---------------------------------------------------------------- state

const charts = {
  live: new Chart(document.getElementById("c-live")),
  hist: new Chart(document.getElementById("c-hist")),
  lat: new Chart(document.getElementById("c-lat")),
  test: new Chart(document.getElementById("c-test")),
  daily: new Chart(document.getElementById("c-daily")),
};
const state = {summary: null, live: [], pings: [], hist: null, tests: [], daily: [], lastMsg: 0};

async function get(path) {
  const r = await fetch(path, {credentials: "same-origin"});
  if (r.status === 401) { location.href = "/login"; throw new Error("auth"); }
  if (!r.ok) throw new Error(path + " " + r.status);
  return r.json();
}

function setSeg(id, value, cb) {
  const seg = document.getElementById(id);
  const mark = () => seg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === String(pref[cb.key]))));
  seg.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    pref[cb.key] = cb.num ? +b.dataset.v : b.dataset.v;
    localStorage.setItem(cb.key, b.dataset.v);
    mark();
    cb.fn();
  });
  mark();
}

function rateAxis(series) {
  let max = 0;
  for (const s of series) for (const v of s) if (v != null && v > max) max = v;
  const sc = rateScale(niceMax(max * 1.08));
  return (v) => (v === 0 ? "0" : num(v / sc.div)) + " " + sc.unit;
}

// ---------------------------------------------------------------- renderers

function renderLive() {
  const now = Date.now() / 1000;
  const since = now - pref.live;
  const rows = state.live.filter((r) => r[0] >= since);
  const x = rows.map((r) => r[0]), rx = rows.map((r) => r[1]), tx = rows.map((r) => r[2]);
  charts.live.set({
    kind: "line", x, xMin: since, xMax: now, gap: 5,
    series: [{label: T.down, color: "--series-1", y: rx}, {label: T.up, color: "--series-2", y: tx}],
    yFmt: rateAxis([rx, tx]),
    tip: (i) => ({title: F_TIME.format(new Date(x[i] * 1000)), rows: [
      {key: "s1", value: fmtRate(rx[i]), label: T.down}, {key: "s2", value: fmtRate(tx[i]), label: T.up}]}),
  });
  const last = rows[rows.length - 1];
  setTile("t-down", last ? fmtRateParts(last[1]) : null);
  setTile("t-up", last ? fmtRateParts(last[2]) : null);
  renderPeaks();
}

function setTile(id, parts, sub) {
  const el = document.getElementById(id);
  el.replaceChildren();
  if (!parts) { el.textContent = "–"; }
  else {
    el.append(parts[0]);
    if (parts[1]) { const s = document.createElement("small"); s.textContent = parts[1]; el.append(s); }
  }
  if (sub !== undefined) document.getElementById(id + "-sub").textContent = sub;
}

function renderSummary() {
  const s = state.summary;
  if (!s) return;
  setTile("t-today", fmtBytes(s.today.rx + s.today.tx),
    `↓ ${fmtBytes(s.today.rx).join(" ")} · ↑ ${fmtBytes(s.today.tx).join(" ")}`);
  setTile("t-month", fmtBytes(s.month.rx + s.month.tx),
    `↓ ${fmtBytes(s.month.rx).join(" ")} · ↑ ${fmtBytes(s.month.tx).join(" ")}`);
  renderPeaks();
  const lt = s.last_test;
  if (lt) {
    const pct = Math.round(lt.down / s.contract.down * 100);
    setTile("t-test", [fmtMbps(lt.down).split(" ")[0], "↓ " + fmtMbps(lt.down).split(" ")[1]],
      `↑ ${fmtMbps(lt.up)} · ${pct}% · ${ago(lt.ts)}${lt.busy ? " ⚠" : ""}`);
  } else setTile("t-test", null, "");
  document.getElementById("contract-note").textContent =
    `${T.contract} ↓ ${fmtMbps(s.contract.down)} · ↑ ${fmtMbps(s.contract.up)}`;
  renderPingTile();
  renderStatus();
}

// Today's peak: the server's figure, raised by anything newer seen live since it was fetched.
function renderPeaks() {
  const s = state.summary;
  if (!s) return;
  const midnight = new Date().setHours(0, 0, 0, 0) / 1000;
  let rx = s.today.rx_peak, tx = s.today.tx_peak;
  for (const r of state.live) if (r[0] >= midnight) { rx = Math.max(rx || 0, r[1]); tx = Math.max(tx || 0, r[2]); }
  document.getElementById("t-down-sub").textContent = rx != null ? `${T.peak} ${fmtRate(rx)}` : "";
  document.getElementById("t-up-sub").textContent = tx != null ? `${T.peak} ${fmtRate(tx)}` : "";
}

function renderPingTile() {
  const p = state.pings[state.pings.length - 1] || (state.summary && state.summary.last_ping && [state.summary.last_ping.ts, state.summary.last_ping.rtt]);
  if (!p) { setTile("t-ping", null, ""); return; }
  const recent = state.pings.filter((r) => r[0] > Date.now() / 1000 - 300);
  const lost = recent.filter((r) => r[1] == null).length;
  setTile("t-ping", p[1] == null ? [T.loss, ""] : [num(p[1]), "ms"],
    recent.length ? `5${T.min}: ${T.loss} ${lost}/${recent.length}` : "");
}

function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  const v = s < 60 ? Math.round(s) + T.sec : s < 3600 ? Math.floor(s / 60) + T.min
    : s < 86400 ? Math.floor(s / 3600) + T.hour : Math.floor(s / 86400) + T.day;
  return v + " " + T.ago;
}

function renderStatus() {
  const el = document.getElementById("status"), txt = document.getElementById("status-text");
  const s = state.summary;
  const lastTs = Math.max(state.live.length ? state.live[state.live.length - 1][0] : 0, (s && s.last_sample) || 0);
  const lastPing = state.pings[state.pings.length - 1];
  const age = Date.now() / 1000 - lastTs;
  let cls = "", label = T.connecting;
  // Live pings win over the summary (refreshed every 30 s), so recovery shows at once.
  const recentPing = lastPing && Date.now() / 1000 - lastPing[0] < 60;
  const pingDown = recentPing ? state.pings.slice(-2).every((r) => r[1] == null) : !!(s && s.outage_open);
  if (pingDown) {
    cls = "bad"; label = T.down_state;
  } else if (lastTs && age < 15) { cls = "ok"; label = T.online; }
  else if (lastTs) { cls = "warn"; label = `${T.delayed} · ${ago(lastTs)}`; }
  el.className = "status " + cls;
  txt.textContent = label;
}

function renderHistory() {
  const h = state.hist;
  if (!h) return;
  const now = Date.now() / 1000;
  const x = h.traffic.map((r) => r[0] + h.bucket / 2);
  const rx = h.traffic.map((r) => r[1]), tx = h.traffic.map((r) => r[2]);
  const pkr = h.traffic.map((r) => r[3]), pkt = h.traffic.map((r) => r[4]);
  document.getElementById("bucket-note").textContent =
    h.bucket === 60 ? T.every_min : h.bucket === 600 ? T.every_10 : T.every_hour;
  const fmtT = (t) => F_FULL.format(new Date(t * 1000));
  charts.hist.set({
    kind: "line", x, xMin: h.since, xMax: now, gap: h.bucket * 2.5,
    series: [{label: T.down, color: "--series-1", y: rx}, {label: T.up, color: "--series-2", y: tx}],
    yFmt: rateAxis([rx, tx]),
    tip: (i) => ({title: fmtT(h.traffic[i][0]), rows: [
      {key: "s1", value: fmtRate(rx[i]), label: `${T.down} (${T.max} ${fmtRate(pkr[i])})`},
      {key: "s2", value: fmtRate(tx[i]), label: `${T.up} (${T.max} ${fmtRate(pkt[i])})`}]}),
  });
  const lx = h.latency.map((r) => r[0] + h.bucket / 2), ly = h.latency.map((r) => r[1]);
  charts.lat.set({
    kind: "line", x: lx, xMin: h.since, xMax: now, gap: h.bucket * 2.5,
    series: [{label: T.latency, color: "--series-1", y: ly}],
    marks: h.latency.filter((r) => r[2] > 0).map((r) => r[0] + h.bucket / 2),
    yFmt: (v) => num(v) + " ms",
    tip: (i) => ({title: fmtT(h.latency[i][0]), rows: [
      {key: "s1", value: ly[i] == null ? "–" : num(ly[i]) + " ms", label: T.latency},
      {value: (h.latency[i][2] * 100).toFixed(1) + "%", label: T.loss}]}),
  });
}

function renderTests() {
  const s = state.summary, tests = state.tests.filter((t) => !t.error);
  const now = Date.now() / 1000, since = now - pref.range * 3600;
  const shown = tests.filter((t) => t.ts >= since);
  const x = shown.map((t) => t.ts);
  const down = shown.map((t) => t.down * 1e6 / 8), up = shown.map((t) => t.up * 1e6 / 8);
  const refs = s ? [{y: s.contract.down * 1e6 / 8, label: `${T.contract} ${fmtMbps(s.contract.down)}`}] : [];
  charts.test.set({
    kind: "dots", x, xMin: since, xMax: now, gap: 4 * 3600, hollow: shown.map((t) => !!t.busy),
    series: [{label: T.down, color: "--series-1", y: down}, {label: T.up, color: "--series-2", y: up}],
    refs, yFmt: rateAxis([down, up, refs.map((r) => r.y)]),
    tip: (i) => {
      const t = shown[i];
      const rows = [{key: "s1", value: fmtMbps(t.down), label: T.down}, {key: "s2", value: fmtMbps(t.up), label: T.up},
        {value: num(t.ping) + " ms", label: T.latency}];
      if (t.busy) rows.push({value: "⚠", label: T.busy});
      return {title: F_FULL.format(new Date(t.ts * 1000)), rows};
    },
  });
  const tb = document.querySelector("#tbl-test tbody");
  tb.replaceChildren();
  for (const t of [...state.tests].reverse()) {
    const tr = tb.insertRow();
    const cell = (text, cls) => { const td = tr.insertCell(); td.textContent = text; if (cls) td.className = cls; };
    cell(F_FULL.format(new Date(t.ts * 1000)) + (t.busy ? " ⚠" : ""));
    if (t.error) { cell(T.failed, "num"); cell("", "num"); cell("", "num"); cell("", "num"); cell(t.error); continue; }
    cell(fmtMbps(t.down), "num"); cell(fmtMbps(t.up), "num"); cell(num(t.ping), "num");
    cell(t.bg_down == null ? "–" : `↓ ${fmtMbps(t.bg_down)} ↑ ${fmtMbps(t.bg_up)}`, "num");
    cell(t.server || "");
  }
}

function renderDaily() {
  const d = state.daily;
  const x = d.map((r) => r[0]), rx = d.map((r) => r[1]), tx = d.map((r) => r[2]);
  let max = 0;
  for (const v of [...rx, ...tx]) if (v > max) max = v;
  const unit = fmtBytes(niceMax(max * 1.08))[1];
  const div = 1024 ** ["B", "KB", "MB", "GB", "TB"].indexOf(unit);
  const date = (i) => new Date(x[i] + "T00:00:00");
  charts.daily.set({
    kind: "bars", x,
    series: [{label: T.down, color: "--series-1", y: rx}, {label: T.up, color: "--series-2", y: tx}],
    yFmt: (v) => (v === 0 ? "0" : num(v / div)) + " " + unit,
    xLabel: (i) => F_DAY.format(date(i)),
    tip: (i) => ({title: F_WD.format(date(i)), rows: [
      {key: "s1", value: fmtBytes(rx[i]).join(" "), label: T.down},
      {key: "s2", value: fmtBytes(tx[i]).join(" "), label: T.up}]}),
  });
  const tb = document.querySelector("#tbl-daily tbody");
  tb.replaceChildren();
  for (let i = d.length - 1; i >= 0; i--) {
    const tr = tb.insertRow();
    tr.insertCell().textContent = F_WD.format(date(i));
    const a = tr.insertCell(); a.className = "num"; a.textContent = fmtBytes(rx[i]).join(" ");
    const b = tr.insertCell(); b.className = "num"; b.textContent = fmtBytes(tx[i]).join(" ");
  }
}

function renderOutages(list) {
  const tb = document.querySelector("#tbl-out tbody");
  tb.replaceChildren();
  if (!list.length) { const td = tb.insertRow().insertCell(); td.colSpan = 3; td.textContent = T.none; return; }
  for (const o of list) {
    const tr = tb.insertRow();
    tr.insertCell().textContent = F_FULL.format(new Date(o.start * 1000));
    tr.insertCell().textContent = o.end ? fmtDur(o.end - o.start) : `${fmtDur(Date.now() / 1000 - o.start)} (${T.ongoing})`;
    const k = document.createElement("span");
    k.className = "badge " + (o.kind === "internet" ? "bad" : "warn");
    k.textContent = T[o.kind] || o.kind;
    tr.insertCell().append(k);
  }
}

// ---------------------------------------------------------------- loading

async function loadSummary() { state.summary = await get("/api/summary"); renderSummary(); }
async function loadLive() {
  const d = await get("/api/live?seconds=900");
  // Keep anything the WebSocket delivered after the server built this snapshot.
  const merge = (snap, cur) => {
    const last = snap.length ? snap[snap.length - 1][0] : 0;
    return snap.concat(cur.filter((r) => r[0] > last));
  };
  state.live = merge(d.samples, state.live);
  state.pings = merge(d.pings, state.pings);
  renderLive(); renderPingTile(); renderStatus();
}
async function loadHistory() {
  charts.hist.el.classList.add("loading");
  charts.lat.el.classList.add("loading");
  state.hist = await get("/api/history?hours=" + pref.range);
  renderHistory();
}
async function loadTests() { state.tests = await get("/api/speedtests?days=30"); renderTests(); }
async function loadDaily() { state.daily = await get("/api/daily?days=30"); renderDaily(); }
async function loadOutages() { renderOutages(await get("/api/outages?days=90")); }

const safe = (fn) => () => fn().catch((e) => console.warn(e));

function connect() {
  const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
  let opened = false;
  ws.onopen = () => { opened = true; safe(loadLive)(); };   // backfill anything missed while away
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    const cut = Date.now() / 1000 - 900;
    if (m.s && m.s.length) {
      const last = state.live.length ? state.live[state.live.length - 1][0] : 0;
      for (const r of m.s) if (r[0] > last) state.live.push(r);
      state.live = state.live.filter((r) => r[0] >= cut);
      renderLive();
    }
    if (m.p && m.p.length) {
      const last = state.pings.length ? state.pings[state.pings.length - 1][0] : 0;
      for (const r of m.p) if (r[0] > last) state.pings.push(r);
      state.pings = state.pings.filter((r) => r[0] >= cut);
      renderPingTile();
    }
    if (m.t) { safe(loadTests)(); safe(loadSummary)(); }
    renderStatus();
  };
  ws.onclose = () => setTimeout(connect, opened ? 1000 : 5000);
}

// Language: saved per browser; a reload re-renders every label and date format.
pref.lang = LANG;
setSeg("lang", LANG, {key: "lang", fn: () => location.reload()});
setSeg("unit", pref.unit, {key: "unit", fn: () => { renderLive(); renderSummary(); renderHistory(); renderTests(); renderDaily(); }});
setSeg("live-win", pref.live, {key: "live", num: true, fn: renderLive});
setSeg("range", pref.range, {key: "range", num: true, fn: () => { safe(loadHistory)(); renderTests(); }});

safe(loadSummary)().then(() => { safe(loadTests)(); });
safe(loadHistory)();
safe(loadDaily)();
safe(loadOutages)();
connect();
setInterval(safe(loadSummary), 30000);
setInterval(safe(loadHistory), 60000);
setInterval(safe(loadOutages), 60000);
setInterval(safe(loadDaily), 300000);
setInterval(() => { renderLive(); renderStatus(); }, 1000);   // keep the live axis moving
