(function () {
  "use strict";

  const $ = (selector) => document.querySelector(selector);

  const FAULT_TEXT = {
    OVERTEMP: ["Over-temperature", "The motor reached the temperature limit. Let it cool, then reset."],
    OVERCURRENT: ["Over-current", "Motor current stayed above the limit. Check for a jam or stall, then reset."],
    VIBRATION: ["Abnormal vibration", "Vibration stayed above the limit. Inspect the belt and bearings, then reset."],
    ESTOP: ["Emergency stop", "The E-stop button is pressed. Release it, then reset."],
    SENSOR: ["Sensor failure", "A sensor stopped responding. Check the DHT22 and current-sensor wiring, then reset."],
  };

  const SIM_BUTTONS = {
    overtemp: "Overheat motor",
    jam: "Jam motor 1",
    jam2: "Jam motor 2",
    vibration: "High vibration",
    wear: "Wear motor 1",
    wear2: "Wear motor 2",
    estop: "Press E-stop",
    reboot: "Restart ESP32",
    clear: "Clear all",
  };

  const view = {
    info: null,
    status: { device_online: false, mqtt_connected: false },
    telemetry: null,
    windowMin: 10,
    series: { temp: [], current: [], current2: [], vib: [] },
    pending: {},
    ai: { status: null, alerts: [] },
    events: [],
    eventFilter: "all",
    dirty: { speed1: false, speed2: false, limits: false },
    lastTelemetryAt: 0,
    lastTotal: null,
    lastProdFetch: 0,
    liveOk: false,
  };

  let palette = null;

  function readPalette() {
    const css = getComputedStyle(document.documentElement);
    const get = (name) => css.getPropertyValue(name).trim();
    palette = {
      text: get("--text"),
      muted: get("--muted"),
      border: get("--border"),
      accent: get("--accent"),
      ok: get("--ok"),
      warn: get("--warn"),
      bad: get("--bad"),
      panel: get("--panel"),
    };
  }

  function safeStorage(action, key, value) {
    try {
      if (action === "get") return window.sessionStorage.getItem(key);
      window.sessionStorage.setItem(key, value);
    } catch (err) {
      return null;
    }
    return null;
  }

  function fmt(value, digits) {
    if (value === null || value === undefined || Number.isNaN(value)) return "-";
    return Number(value).toFixed(digits);
  }

  function clock(ts) {
    return new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
  }

  function fullTime(ts) {
    const d = new Date(ts * 1000);
    return d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " + clock(ts);
  }

  function uptime(seconds) {
    const s = Math.floor(seconds || 0);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    return h > 0 ? h + "h " + m + "m" : m + "m " + (s % 60) + "s";
  }

  function toast(message, tone) {
    const el = $("#toast");
    el.textContent = message;
    el.dataset.tone = tone || "";
    el.classList.add("show");
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  class LineChart {
    constructor(canvas, options) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.options = options;
      this.points = [];
      this.points2 = [];
      this.limit = null;
      this.windowSec = 600;
      this.hoverX = null;
      canvas.addEventListener("pointermove", (event) => {
        this.hoverX = event.clientX - canvas.getBoundingClientRect().left;
        this.draw();
      });
      canvas.addEventListener("pointerleave", () => {
        this.hoverX = null;
        this.draw();
      });
      new ResizeObserver(() => this.draw()).observe(canvas);
    }

    draw() {
      const canvas = this.canvas;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      if (!w || !h || !palette) return;
      const dpr = window.devicePixelRatio || 1;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      const ctx = this.ctx;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      ctx.font = "11px system-ui, sans-serif";

      const pad = { l: 40, r: 10, t: 10, b: 20 };
      const pw = w - pad.l - pad.r;
      const ph = h - pad.t - pad.b;
      const values = this.points.map((p) => p.v).concat(this.points2.map((p) => p.v));
      const limit = this.limit;
      let lo;
      let hi;
      if (this.options.floor !== undefined) {
        lo = this.options.floor;
        hi = Math.max(this.options.minTop, ...values, limit || 0) * 1.12;
      } else {
        const base = values.length ? Math.min(...values) : 20;
        lo = Math.floor(Math.min(base, limit || base) - 4);
        lo = Math.min(lo, Math.floor(base - 2));
        hi = Math.max(this.options.minTop, ...values, limit || 0) + 3;
      }
      if (hi - lo < 1e-6) hi = lo + 1;

      const lastOf = (arr) => (arr.length ? arr[arr.length - 1].t : 0);
      const xMax = this.points.length || this.points2.length ? Math.max(lastOf(this.points), lastOf(this.points2)) : Date.now() / 1000;
      const xMin = xMax - this.windowSec;
      const xOf = (t) => pad.l + ((t - xMin) / (xMax - xMin)) * pw;
      const yOf = (v) => pad.t + (1 - (v - lo) / (hi - lo)) * ph;

      ctx.strokeStyle = palette.border;
      ctx.fillStyle = palette.muted;
      ctx.lineWidth = 1;
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      for (let i = 0; i <= 4; i++) {
        const v = lo + ((hi - lo) * i) / 4;
        const y = yOf(v);
        ctx.beginPath();
        ctx.moveTo(pad.l, y + 0.5);
        ctx.lineTo(w - pad.r, y + 0.5);
        ctx.stroke();
        ctx.fillText(v.toFixed(this.options.axisDecimals), pad.l - 6, y);
      }
      ctx.textBaseline = "alphabetic";
      ctx.textAlign = "left";
      ctx.fillText(clock(xMin), pad.l, h - 5);
      ctx.textAlign = "center";
      ctx.fillText(clock((xMin + xMax) / 2), pad.l + pw / 2, h - 5);
      ctx.textAlign = "right";
      ctx.fillText(clock(xMax), w - pad.r, h - 5);

      if (limit) {
        const y = yOf(limit);
        ctx.save();
        ctx.setLineDash([6, 4]);
        ctx.strokeStyle = palette.bad;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(pad.l, y);
        ctx.lineTo(w - pad.r, y);
        ctx.stroke();
        ctx.restore();
        ctx.fillStyle = palette.bad;
        ctx.textAlign = "left";
        ctx.fillText("limit " + limit, pad.l + 4, y - 4);
      }

      const visible = this.points.filter((p) => p.t >= xMin);
      const visible2 = this.points2.filter((p) => p.t >= xMin);
      if (!visible.length && !visible2.length) {
        ctx.fillStyle = palette.muted;
        ctx.textAlign = "center";
        ctx.fillText("waiting for data", pad.l + pw / 2, pad.t + ph / 2);
        return;
      }

      const color = palette[this.options.color];
      if (visible2.length) {
        const color2 = palette[this.options.color2];
        ctx.beginPath();
        visible2.forEach((p, i) => {
          if (i === 0) ctx.moveTo(xOf(p.t), yOf(p.v));
          else ctx.lineTo(xOf(p.t), yOf(p.v));
        });
        ctx.strokeStyle = color2;
        ctx.lineWidth = 2;
        ctx.lineJoin = "round";
        ctx.stroke();
        ctx.textAlign = "right";
        ctx.textBaseline = "alphabetic";
        ctx.fillStyle = color2;
        ctx.fillText("M2", w - pad.r, pad.t + 10);
        ctx.fillStyle = color;
        ctx.fillText("M1", w - pad.r - 26, pad.t + 10);
      }
      if (!visible.length) return;
      ctx.beginPath();
      visible.forEach((p, i) => {
        const x = xOf(p.t);
        const y = yOf(p.v);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.lineJoin = "round";
      ctx.stroke();
      ctx.lineTo(xOf(visible[visible.length - 1].t), pad.t + ph);
      ctx.lineTo(xOf(visible[0].t), pad.t + ph);
      ctx.closePath();
      const grad = ctx.createLinearGradient(0, pad.t, 0, pad.t + ph);
      grad.addColorStop(0, color + "55");
      grad.addColorStop(1, color + "00");
      ctx.fillStyle = grad;
      ctx.fill();

      const last = visible[visible.length - 1];
      ctx.beginPath();
      ctx.arc(xOf(last.t), yOf(last.v), 3.5, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();

      if (this.hoverX !== null && this.hoverX >= pad.l && this.hoverX <= w - pad.r) {
        let nearest = visible[0];
        for (const p of visible) {
          if (Math.abs(xOf(p.t) - this.hoverX) < Math.abs(xOf(nearest.t) - this.hoverX)) nearest = p;
        }
        const x = xOf(nearest.t);
        const y = yOf(nearest.v);
        ctx.strokeStyle = palette.muted;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x + 0.5, pad.t);
        ctx.lineTo(x + 0.5, pad.t + ph);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(x, y, 4, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
        let label = nearest.v.toFixed(this.options.decimals) + " " + this.options.unit + "  " + clock(nearest.t);
        if (visible2.length) {
          let other = visible2[0];
          for (const p of visible2) {
            if (Math.abs(p.t - nearest.t) < Math.abs(other.t - nearest.t)) other = p;
          }
          label = "M1 " + nearest.v.toFixed(this.options.decimals) + "  M2 " + other.v.toFixed(this.options.decimals) + " " + this.options.unit + "  " + clock(nearest.t);
        }
        const tw = ctx.measureText(label).width + 12;
        const bx = Math.min(Math.max(x - tw / 2, pad.l), w - pad.r - tw);
        ctx.fillStyle = palette.text;
        ctx.fillRect(bx, pad.t, tw, 20);
        ctx.fillStyle = palette.panel;
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.fillText(label, bx + 6, pad.t + 10);
      }
    }
  }

  class BarChart {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.bars = [];
      new ResizeObserver(() => this.draw()).observe(canvas);
    }

    draw() {
      const canvas = this.canvas;
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      if (!w || !h || !palette) return;
      const dpr = window.devicePixelRatio || 1;
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      const ctx = this.ctx;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      ctx.font = "11px system-ui, sans-serif";
      if (!this.bars.length) return;
      const pad = { t: 16, b: 18, l: 4, r: 4 };
      const max = Math.max(5, ...this.bars.map((b) => b.items));
      const slot = (w - pad.l - pad.r) / this.bars.length;
      const barW = Math.max(4, slot * 0.64);
      this.bars.forEach((bar, i) => {
        const bh = ((h - pad.t - pad.b) * bar.items) / max;
        const x = pad.l + i * slot + (slot - barW) / 2;
        const y = h - pad.b - bh;
        const isLast = i === this.bars.length - 1;
        ctx.fillStyle = isLast ? palette.accent : palette.accent + "88";
        ctx.fillRect(x, y, barW, Math.max(bh, bar.items > 0 ? 2 : 0));
        ctx.textAlign = "center";
        ctx.fillStyle = palette.muted;
        ctx.fillText(String(new Date(bar.hour_ts * 1000).getHours()).padStart(2, "0"), x + barW / 2, h - 5);
        if (bar.items > 0) {
          ctx.fillStyle = palette.text;
          ctx.fillText(String(bar.items), x + barW / 2, y - 4);
        }
      });
    }
  }

  const charts = {
    temp: new LineChart($("#chart-temp"), { unit: "°C", color: "warn", decimals: 1, axisDecimals: 0, minTop: 40 }),
    current: new LineChart($("#chart-current"), { unit: "A", color: "accent", color2: "ok", decimals: 2, axisDecimals: 1, floor: 0, minTop: 1 }),
    vib: new LineChart($("#chart-vib"), { unit: "/s", color: "ok", decimals: 1, axisDecimals: 0, floor: 0, minTop: 5 }),
  };
  const prodChart = new BarChart($("#chart-prod"));

  function drawAll() {
    Object.values(charts).forEach((chart) => chart.draw());
    prodChart.draw();
  }

  function setPill(id, tone, text) {
    const el = $(id);
    el.dataset.tone = tone;
    el.querySelector("span").textContent = text;
  }

  function renderStatus() {
    const info = view.info;
    if (info) setPill("#pill-mode", "neutral", info.mode === "simulation" ? "simulation" : "live hardware");
    const s = view.status;
    setPill("#pill-broker", s.mqtt_connected ? "ok" : "bad", s.mqtt_connected ? "connected" : "down");
    setPill("#pill-device", s.device_online ? "ok" : "bad", s.device_online ? "online" : "offline");
    renderBanner();
    renderControls();
    renderHero();
  }

  function renderBanner() {
    const banner = $("#banner");
    const t = view.telemetry;
    if (t && t.state === "FAULT" && view.status.device_online) {
      const text = FAULT_TEXT[t.fault] || [t.fault, "Reset the fault after checking the machine."];
      banner.dataset.tone = "bad";
      $("#banner-title").textContent = "FAULT: " + text[0] + (t.fault_motor ? " (motor " + t.fault_motor + ")" : "");
      $("#banner-text").textContent = text[1] + " Both motors are stopped and the fault stays latched until you reset it.";
      banner.hidden = false;
    } else if (!view.status.device_online && view.telemetry) {
      banner.dataset.tone = "warn";
      $("#banner-title").textContent = "Controller offline";
      $("#banner-text").textContent = "No data from the ESP32. The motor protection still runs locally on the controller.";
      banner.hidden = false;
    } else if (!view.status.mqtt_connected) {
      banner.dataset.tone = "warn";
      $("#banner-title").textContent = "Broker not connected";
      $("#banner-text").textContent = "The server cannot reach the MQTT broker, so there is no live data and commands are blocked.";
      banner.hidden = false;
    } else {
      banner.hidden = true;
    }
  }

  function effectiveState() {
    if (!view.status.device_online) return "OFFLINE";
    return view.telemetry ? view.telemetry.state : "STOPPED";
  }

  function renderHero() {
    const state = effectiveState();
    const t = view.telemetry;
    $("#state-badge").dataset.state = state;
    $("#state-text").textContent = state;
    $("#hero").dataset.state = state;
    if (t) {
      const ms = motorsOf(t);
      $("#meta-speed").textContent = ms.length > 1 ? ms[0].speed + "% / " + ms[1].speed + "%" : t.speed + "%";
      $("#meta-fault").textContent = t.state === "FAULT" ? (t.fault_motor ? "motor " + t.fault_motor : "system") : "none";
      $("#meta-uptime").textContent = uptime(t.uptime);
      $("#meta-rssi").textContent = t.rssi !== undefined ? t.rssi + " dBm" : "-";
      $("#meta-estop").textContent = t.estop ? "PRESSED" : "released";
      $("#meta-updated").textContent = clock(t.ts);
    }
  }

  function motorsOf(t) {
    return t && Array.isArray(t.motors) ? t.motors : [];
  }

  function setKpi(id, value, digits, limit, unitText) {
    const card = $(id);
    card.querySelector(".value b").textContent = fmt(value, digits);
    if (limit === undefined) return;
    const ratio = value === null || value === undefined ? 0 : value / limit;
    card.dataset.tone = ratio >= 1 ? "bad" : ratio >= 0.7 ? "warn" : "";
    card.querySelector(".meter i").style.width = Math.min(100, ratio * 100) + "%";
    card.querySelector(".sub").textContent = "limit " + limit + " " + unitText;
  }

  function renderKpis() {
    const t = view.telemetry;
    if (!t) return;
    const lim = t.limits || {};
    setKpi("#kpi-temp", t.temp, 1, lim.temp, "°C");
    const ms = motorsOf(t);
    setKpi("#kpi-current", ms.length ? ms[0].current : t.current, 2, lim.current, "A");
    setKpi("#kpi-current2", ms.length > 1 ? ms[1].current : null, 2, lim.current, "A");
    setKpi("#kpi-vib", t.vib, 1, lim.vib, "pulses/s");
    setKpi("#kpi-total", t.total, 0);
    setKpi("#kpi-rate", t.rate, 1);
    setKpi("#kpi-hum", t.hum, 0);
  }

  function renderHealth() {
    const t = view.telemetry;
    if (!t || !t.health) return;
    const h = t.health;
    $("#health-score").textContent = h.score;
    $("#health-status").textContent = h.status;
    const tone = h.status === "healthy" ? "ok" : h.status === "watch" ? "warn" : h.status === "critical" ? "bad" : "";
    document.querySelector(".health").dataset.tone = tone;
    $("#ring-fg").setAttribute("stroke-dashoffset", (213.6 * (1 - h.score / 100)).toFixed(1));
    const list = $("#anomalies");
    list.textContent = "";
    h.anomalies.forEach((a) => {
      const li = document.createElement("li");
      li.textContent = a.message;
      list.appendChild(li);
    });
    const watching = (h.watching || []).map(
      (w) => (w.metric === "current" ? "motor current" : "vibration") + " (" + w.z + " sigma above normal)"
    );
    let hint;
    if (h.status === "learning") {
      hint = "Learning what normal looks like at this speed. Run the belt for about 30 seconds.";
    } else if (h.temp_eta_s !== null) {
      hint = "Temperature trend reaches the limit in about " + h.temp_eta_s + " s.";
    } else if (watching.length) {
      hint = "Watching " + watching.join(" and ") + ". Early drift, no fault yet.";
    } else {
      hint = "Current and vibration match the learned normal for this speed. No upward temperature trend.";
    }
    $("#health-hint").textContent = hint;
    const mh = $("#motor-health");
    mh.textContent = "";
    motorsOf(t).forEach((m) => {
      if (!m.health) return;
      const li = document.createElement("li");
      li.dataset.tone = m.health.status === "healthy" ? "ok" : m.health.status === "watch" ? "warn" : m.health.status === "critical" ? "bad" : "";
      const name = document.createElement("span");
      name.textContent = "Motor " + m.id + " current";
      const val = document.createElement("b");
      val.textContent = m.health.status + " " + m.health.score;
      li.append(name, val);
      mh.appendChild(li);
    });
  }

  function renderControls() {
    const online = view.status.device_online && view.status.mqtt_connected;
    const t = view.telemetry;
    const state = t ? t.state : "STOPPED";
    const ms = motorsOf(t);
    const anyRunning = ms.some((m) => m.state === "RUNNING");
    $("#btn-start").disabled = !online || state === "FAULT" || (ms.length > 0 && ms.every((m) => m.state === "RUNNING"));
    $("#btn-stop").disabled = !online || !anyRunning;
    $("#btn-reset").disabled = !online || state !== "FAULT";
    $("#btn-limits").disabled = !online;
    $("#btn-calibrate").disabled = !online;
    [1, 2].forEach((id) => {
      const m = ms[id - 1];
      const box = $("#motor-" + id);
      box.hidden = !m;
      if (!m) return;
      box.dataset.state = m.state;
      $("#mstate-" + id).textContent = m.state;
      $("#mnow-" + id).textContent = m.state === "RUNNING" ? m.speed + "% applied, " + fmt(m.current, 2) + " A" : fmt(m.current, 2) + " A";
      $("#btn-start-" + id).disabled = !online || state === "FAULT" || m.state === "RUNNING";
      $("#btn-stop-" + id).disabled = !online || m.state !== "RUNNING";
      $("#btn-speed-" + id).disabled = !online;
      if (!view.dirty["speed" + id]) {
        $("#speed-" + id).value = m.speed;
        $("#speed-val-" + id).textContent = m.speed;
      }
    });
    if (t && t.limits && !view.dirty.limits && !document.activeElement.closest(".limits")) {
      $("#lim-temp").value = t.limits.temp;
      $("#lim-current").value = t.limits.current;
      $("#lim-vib").value = t.limits.vib;
    }
  }

  function pushSeries(t) {
    const keep = view.windowMin * 60 + 30;
    const ms = motorsOf(t);
    const c1 = ms.length ? ms[0].current : t.current;
    const c2 = ms.length > 1 ? ms[1].current : null;
    [["temp", t.temp], ["current", c1], ["current2", c2], ["vib", t.vib]].forEach(([key, value]) => {
      const arr = view.series[key];
      if (value !== undefined && value !== null) arr.push({ t: t.ts, v: value });
      while (arr.length && t.ts - arr[0].t > keep) arr.shift();
      if (key === "current2") charts.current.points2 = arr;
      else charts[key].points = arr;
      const target = key === "current2" ? "current" : key;
      charts[target].windowSec = view.windowMin * 60;
    });
    const lim = t.limits || {};
    charts.temp.limit = lim.temp || null;
    charts.current.limit = lim.current || null;
    charts.vib.limit = lim.vib || null;
  }

  function onTelemetry(t) {
    view.telemetry = t;
    view.lastTelemetryAt = Date.now();
    pushSeries(t);
    renderStatus();
    renderKpis();
    renderHealth();
    Object.values(charts).forEach((chart) => chart.draw());
    if (Date.now() - view.lastProdFetch > 10000) loadProduction();
  }

  function eventRow(ev) {
    const tr = document.createElement("tr");
    const time = document.createElement("td");
    time.className = "time";
    time.textContent = fullTime(ev.ts);
    const level = document.createElement("td");
    const tag = document.createElement("span");
    const lv = ["fault", "warning"].includes(ev.level) ? ev.level : "info";
    tag.className = "tag " + lv;
    tag.textContent = lv.toUpperCase();
    level.appendChild(tag);
    const type = document.createElement("td");
    type.textContent = ev.type;
    const msg = document.createElement("td");
    msg.textContent = ev.message;
    tr.append(time, level, type, msg);
    return tr;
  }

  function renderEvents() {
    const body = $("#events-body");
    body.textContent = "";
    const rows = view.events.filter((ev) => view.eventFilter === "all" || ev.level === "fault" || ev.level === "warning");
    rows.slice(0, 100).forEach((ev) => body.appendChild(eventRow(ev)));
    $("#events-empty").hidden = rows.length > 0;
  }

  function addEvent(ev) {
    view.events.unshift(ev);
    if (view.events.length > 200) view.events.length = 200;
    renderEvents();
    if (ev.level === "fault") toast("FAULT: " + ev.message, "bad");
  }

  async function loadHistory() {
    try {
      const res = await fetch("/api/history?minutes=" + view.windowMin);
      const rows = await res.json();
      const live = view.series.temp.length ? view.series.temp[0].t : Infinity;
      const columns = { temp: "temp", current: "current1", current2: "current2", vib: "vib" };
      Object.keys(columns).forEach((key) => {
        const col = columns[key];
        const hist = rows
          .filter((r) => r.ts < live)
          .map((r) => ({ t: r.ts, v: r[col] === null && key === "current" ? r.current : r[col] }))
          .filter((p) => p.v !== null && p.v !== undefined);
        const merged = hist.concat(view.series[key].filter((p) => p.t >= live));
        view.series[key] = merged;
        const target = key === "current2" ? "current" : key;
        if (key === "current2") charts.current.points2 = merged;
        else charts[key].points = merged;
        charts[target].windowSec = view.windowMin * 60;
        charts[target].draw();
      });
    } catch (err) {
      toast("Could not load history", "bad");
    }
  }

  async function loadProduction() {
    view.lastProdFetch = Date.now();
    try {
      const res = await fetch("/api/production?hours=12");
      const data = await res.json();
      prodChart.bars = data.hours;
      $("#prod-today").textContent = data.today;
      $("#prod-shift").textContent = data.shift;
      prodChart.draw();
    } catch (err) {
      return;
    }
  }

  async function loadEvents() {
    try {
      const res = await fetch("/api/events?limit=200");
      view.events = await res.json();
      renderEvents();
    } catch (err) {
      return;
    }
  }

  function buildSim(info) {
    const card = $("#sim-card");
    card.hidden = !info.sim_controls;
    const grid = $("#sim-grid");
    grid.textContent = "";
    if (!info.sim_controls) return;
    info.inject_kinds.forEach((kind) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn" + (kind === "clear" ? " clear" : "");
      btn.textContent = SIM_BUTTONS[kind] || kind;
      btn.addEventListener("click", () => inject(kind));
      grid.appendChild(btn);
    });
  }

  function pinValue() {
    const input = $("#pin");
    const pin = input.value.trim();
    if (!pin) {
      input.classList.add("bad");
      input.focus();
      toast("Enter the operator PIN first", "bad");
      return null;
    }
    input.classList.remove("bad");
    safeStorage("set", "conveyor_pin", pin);
    return pin;
  }

  async function post(url, body, okMessage) {
    const pin = pinValue();
    if (pin === null) return null;
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Control-Pin": pin },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        if (okMessage) toast(okMessage, "ok");
        return data;
      }
      if (res.status === 401) $("#pin").classList.add("bad");
      toast(data.error || "Command failed", "bad");
    } catch (err) {
      toast("Server not reachable", "bad");
    }
    return null;
  }

  function confirmLine(motor) {
    return $(motor === 1 ? "#confirm-1" : motor === 2 ? "#confirm-2" : "#confirm-all");
  }

  function setConfirm(motor, tone, text) {
    const el = confirmLine(motor);
    el.dataset.tone = tone;
    el.textContent = text;
  }

  function describe(cmd, motor, value) {
    const who = motor ? "Motor " + motor : "Both motors";
    if (cmd === "speed") return who + " speed " + value + "%";
    if (cmd === "start") return who + " start";
    if (cmd === "stop") return who + " stop";
    if (cmd === "reset") return "Reset";
    if (cmd === "calibrate") return "Current sensor zero";
    return cmd;
  }

  async function sendCommand(body) {
    const motor = body.motor || 0;
    setConfirm(motor, "", "Sent: " + describe(body.cmd, motor, body.value) + ", waiting for the controller");
    const data = await post("/api/command", body, null);
    if (!data) {
      setConfirm(motor, "bad", "Not sent: " + describe(body.cmd, motor, body.value));
      return false;
    }
    view.pending[data.cid] = { motor, cmd: body.cmd, value: body.value };
    return true;
  }

  function onAck(ack) {
    const known = view.pending[ack.cid];
    delete view.pending[ack.cid];
    const motor = known ? known.motor : ack.motor || 0;
    const text = describe(ack.cmd, motor, ack.value);
    if (ack.timeout) {
      setConfirm(motor, "warn", text + ": no confirmation from the controller");
      toast(text + " not confirmed", "bad");
    } else if (ack.ok) {
      setConfirm(motor, "ok", "Confirmed by controller: " + text + " at " + clock(ack.ts));
      toast(text + " confirmed", "ok");
    } else {
      setConfirm(motor, "bad", "Rejected: " + ack.reason);
      toast(text + " rejected: " + ack.reason, "bad");
    }
  }

  function inject(kind) {
    post("/api/sim/inject", { kind }, "Simulator: " + (SIM_BUTTONS[kind] || kind));
  }

  function wireControls() {
    $("#btn-start").addEventListener("click", () => sendCommand({ cmd: "start" }));
    $("#btn-stop").addEventListener("click", () => sendCommand({ cmd: "stop" }));
    $("#btn-reset").addEventListener("click", () => sendCommand({ cmd: "reset" }));
    $("#btn-calibrate").addEventListener("click", () => sendCommand({ cmd: "calibrate" }));

    [1, 2].forEach((id) => {
      $("#btn-start-" + id).addEventListener("click", () => sendCommand({ cmd: "start", motor: id }));
      $("#btn-stop-" + id).addEventListener("click", () => sendCommand({ cmd: "stop", motor: id }));
      const slider = $("#speed-" + id);
      slider.addEventListener("input", () => {
        view.dirty["speed" + id] = true;
        $("#speed-val-" + id).textContent = slider.value;
      });
      $("#btn-speed-" + id).addEventListener("click", async () => {
        const ok = await sendCommand({ cmd: "speed", motor: id, value: Number(slider.value) });
        if (ok) view.dirty["speed" + id] = false;
      });
    });

    document.querySelectorAll(".limits input").forEach((input) => {
      input.addEventListener("input", () => {
        view.dirty.limits = true;
      });
    });
    $("#btn-limits").addEventListener("click", async () => {
      const body = {
        cmd: "limits",
        temp: $("#lim-temp").value,
        current: $("#lim-current").value,
        vib: $("#lim-vib").value,
      };
      const ok = await sendCommand(body);
      if (ok) view.dirty.limits = false;
    });

    $("#pin").addEventListener("input", () => $("#pin").classList.remove("bad"));
    const saved = safeStorage("get", "conveyor_pin");
    if (saved) $("#pin").value = saved;

    document.querySelectorAll("#window-seg button").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#window-seg button").forEach((b) => b.classList.toggle("on", b === btn));
        view.windowMin = Number(btn.dataset.min);
        $("#export-link").href = "/api/export.csv?minutes=" + Math.max(60, view.windowMin);
        loadHistory();
      });
    });

    document.querySelectorAll("#chart-tabs button").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#chart-tabs button").forEach((b) => b.classList.toggle("on", b === btn));
        document.querySelectorAll(".charts figure").forEach((fig) => {
          fig.hidden = fig.dataset.chart !== btn.dataset.chart;
        });
        charts[btn.dataset.chart].draw();
      });
    });

    document.querySelectorAll("#event-seg button").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#event-seg button").forEach((b) => b.classList.toggle("on", b === btn));
        view.eventFilter = btn.dataset.filter;
        renderEvents();
      });
    });
  }

  function sevClass(value) {
    return ["info", "watch", "warning", "critical"].includes(value) ? value : "none";
  }

  function li(text, className) {
    const item = document.createElement("li");
    const span = document.createElement("span");
    span.textContent = text;
    if (className) span.className = className;
    item.appendChild(span);
    return item;
  }

  function renderAi() {
    const card = $("#ai-card");
    const status = view.ai.status;
    const alerts = view.ai.alerts;
    const latest = alerts.length ? alerts[0] : null;
    const sev = latest ? sevClass(latest.severity) : "none";
    card.dataset.severity = sev;
    $("#ai-sev").textContent = status && !status.enabled ? "off" : latest ? latest.severity : "waiting";
    $("#btn-ai").disabled = !status || !status.enabled || !view.status.device_online;
    let line;
    if (!status) {
      line = "Loading advisor status.";
    } else if (!status.enabled) {
      line = "Gemini is not configured. Set GEMINI_API_KEY on the server and restart it; the rest of the dashboard works without it.";
    } else if (status.last_error) {
      line = "Last Gemini call failed: " + status.last_error.message + (status.backoff_until ? " (waiting before retrying)" : "");
    } else if (status.busy) {
      line = "Gemini is analysing the latest readings.";
    } else if (!latest) {
      line = "Enabled (" + status.model + "). Analyses run about every " + Math.round(status.interval_s / 60) + " min while the belt runs, and when health or faults change.";
    } else {
      line = "Enabled (" + status.model + "). Last analysis " + fullTime(status.last_ok || latest.ts) + ".";
    }
    $("#ai-status").textContent = line;
    const body = $("#ai-body");
    body.hidden = !latest;
    if (latest) {
      $("#ai-headline").textContent = latest.headline;
      $("#ai-summary").textContent = latest.summary;
      $("#ai-trend").textContent = latest.trend_assessment;
      const causes = $("#ai-causes");
      causes.textContent = "";
      (latest.possible_causes || []).forEach((c) => {
        const item = document.createElement("li");
        const head = document.createElement("span");
        head.textContent = c.cause + " ";
        const lik = document.createElement("span");
        lik.className = "lik";
        lik.textContent = "(" + c.likelihood + ")";
        const evid = document.createElement("span");
        evid.className = "evid";
        evid.textContent = c.evidence;
        item.append(head, lik, evid);
        causes.appendChild(item);
      });
      const actions = $("#ai-actions");
      actions.textContent = "";
      (latest.recommended_actions || []).forEach((a) => actions.appendChild(li(a)));
      $("#ai-meta").textContent = fullTime(latest.ts) + " · trigger: " + latest.trigger + " · confidence: " + latest.confidence + " · " + latest.model;
    }
    const wrap = $("#ai-history-wrap");
    wrap.hidden = alerts.length < 2;
    const hist = $("#ai-history");
    hist.textContent = "";
    alerts.slice(1).forEach((a) => {
      const item = document.createElement("li");
      const t = document.createElement("span");
      t.className = "t";
      t.textContent = fullTime(a.ts);
      const h = document.createElement("span");
      h.textContent = "[" + a.severity + "] " + a.headline;
      item.append(t, h);
      hist.appendChild(item);
    });
  }

  function onAiAlert(alert) {
    view.ai.alerts.unshift(alert);
    if (view.ai.alerts.length > 10) view.ai.alerts.length = 10;
    renderAi();
    if (alert.severity === "warning" || alert.severity === "critical") toast("AI advisor: " + alert.headline, "bad");
    refreshAiStatus();
  }

  async function refreshAiStatus() {
    try {
      const res = await fetch("/api/ai/status");
      view.ai.status = await res.json();
      renderAi();
    } catch (err) {
      return;
    }
  }

  function setLive(ok) {
    view.liveOk = ok;
    setPill("#pill-live", ok ? "ok" : "bad", ok ? "streaming" : "reconnecting");
  }

  function connect() {
    const source = new EventSource("/stream");
    source.onopen = () => setLive(true);
    source.onerror = () => setLive(false);
    source.addEventListener("hello", (e) => {
      const data = JSON.parse(e.data);
      view.info = data.info;
      view.status = data.status;
      buildSim(data.info);
      if (data.ai) {
        view.ai.status = data.ai.status;
        view.ai.alerts = (data.ai.alerts || []).map((a) => Object.assign({}, a.body, { id: a.id, ts: a.ts, trigger: a.trigger, model: a.model }));
        renderAi();
      }
      if (data.events && data.events.length && !view.events.length) {
        view.events = data.events;
        renderEvents();
      }
      if (data.telemetry) onTelemetry(data.telemetry);
      renderStatus();
      loadHistory();
      loadProduction();
      loadEvents();
    });
    source.addEventListener("telemetry", (e) => onTelemetry(JSON.parse(e.data)));
    source.addEventListener("status", (e) => {
      view.status = JSON.parse(e.data);
      renderStatus();
    });
    source.addEventListener("event", (e) => addEvent(JSON.parse(e.data)));
    source.addEventListener("ack", (e) => onAck(JSON.parse(e.data)));
    source.addEventListener("ai_alert", (e) => onAiAlert(JSON.parse(e.data)));
  }

  function tickClock() {
    $("#clock").textContent = new Date().toLocaleTimeString([], { hour12: false });
    if (view.liveOk && view.lastTelemetryAt && Date.now() - view.lastTelemetryAt > 4000) {
      setPill("#pill-live", "warn", "stale");
    }
  }

  readPalette();
  wireControls();
  $("#btn-ai").addEventListener("click", async () => {
    const data = await post("/api/ai/analyze", {}, "Analysis requested");
    if (data) {
      $("#ai-status").textContent = "Gemini is analysing the latest readings.";
    }
  });
  setInterval(refreshAiStatus, 30000);
  renderEvents();
  setInterval(tickClock, 1000);
  tickClock();
  drawAll();
  connect();
})();
