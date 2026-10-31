(function () {
  "use strict";

  const $ = (selector) => document.querySelector(selector);

  const FAULT_TEXT = {
    OVERTEMP: ["Over-temperature", "The motor reached the temperature limit. Let it cool, then reset."],
    OVERCURRENT: ["Over-current", "Motor current stayed above the limit. Check for a jam or stall, then reset."],
    VIBRATION: ["Abnormal vibration", "Vibration stayed above the limit. Inspect the belt and bearings, then reset."],
    ESTOP: ["Emergency stop", "The E-stop button is pressed. Release it, then reset."],
    SENSOR: ["Sensor failure", "The temperature sensor stopped responding. Check the DHT22 wiring, then reset."],
  };

  const SIM_BUTTONS = {
    overtemp: "Overheat motor",
    jam: "Belt jam",
    vibration: "High vibration",
    wear: "Bearing wear",
    estop: "Press E-stop",
    clear: "Clear all",
  };

  const view = {
    info: null,
    status: { device_online: false, mqtt_connected: false },
    telemetry: null,
    windowMin: 10,
    series: { temp: [], current: [], vib: [] },
    events: [],
    eventFilter: "all",
    dirty: { speed: false, limits: false },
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
      const values = this.points.map((p) => p.v);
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

      const xMax = this.points.length ? this.points[this.points.length - 1].t : Date.now() / 1000;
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
      if (!visible.length) {
        ctx.fillStyle = palette.muted;
        ctx.textAlign = "center";
        ctx.fillText("waiting for data", pad.l + pw / 2, pad.t + ph / 2);
        return;
      }

      const color = palette[this.options.color];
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
        const label = nearest.v.toFixed(this.options.decimals) + " " + this.options.unit + "  " + clock(nearest.t);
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
    current: new LineChart($("#chart-current"), { unit: "A", color: "accent", decimals: 2, axisDecimals: 1, floor: 0, minTop: 1 }),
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
      $("#banner-title").textContent = "FAULT: " + text[0];
      $("#banner-text").textContent = text[1];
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
    const belt = $("#belt");
    belt.dataset.state = state;
    if (t) {
      const speed = Math.max(20, t.speed || 60);
      const dur = (14 * 60) / speed;
      belt.style.setProperty("--belt-dur", dur.toFixed(2) + "s");
      belt.style.setProperty("--track-dur", (dur * 0.05).toFixed(3) + "s");
      $("#meta-speed").textContent = t.speed + "%";
      $("#meta-uptime").textContent = uptime(t.uptime);
      $("#meta-rssi").textContent = t.rssi !== undefined ? t.rssi + " dBm" : "-";
      $("#meta-estop").textContent = t.estop ? "PRESSED" : "released";
      $("#meta-updated").textContent = clock(t.ts);
    }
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
    setKpi("#kpi-current", t.current, 2, lim.current, "A");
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
  }

  function renderControls() {
    const online = view.status.device_online && view.status.mqtt_connected;
    const state = view.telemetry ? view.telemetry.state : "STOPPED";
    $("#btn-start").disabled = !online || state !== "STOPPED";
    $("#btn-stop").disabled = !online || state !== "RUNNING";
    $("#btn-reset").disabled = !online || state !== "FAULT";
    ["#btn-speed", "#btn-limits", "#btn-calibrate"].forEach((id) => {
      $(id).disabled = !online;
    });
    const t = view.telemetry;
    if (t && t.limits && !view.dirty.limits && !document.activeElement.closest(".limits")) {
      $("#lim-temp").value = t.limits.temp;
      $("#lim-current").value = t.limits.current;
      $("#lim-vib").value = t.limits.vib;
    }
    if (t && !view.dirty.speed) {
      $("#speed").value = t.speed;
      $("#speed-val").textContent = t.speed;
    }
  }

  function flashIr() {
    const ir = $("#ir");
    ir.classList.add("hit");
    clearTimeout(flashIr.timer);
    flashIr.timer = setTimeout(() => ir.classList.remove("hit"), 350);
  }

  function pushSeries(t) {
    const keep = view.windowMin * 60 + 30;
    [["temp", t.temp], ["current", t.current], ["vib", t.vib]].forEach(([key, value]) => {
      const arr = view.series[key];
      if (value !== undefined && value !== null) arr.push({ t: t.ts, v: value });
      while (arr.length && t.ts - arr[0].t > keep) arr.shift();
      charts[key].points = arr;
      charts[key].windowSec = view.windowMin * 60;
    });
    const lim = t.limits || {};
    charts.temp.limit = lim.temp || null;
    charts.current.limit = lim.current || null;
    charts.vib.limit = lim.vib || null;
  }

  function onTelemetry(t) {
    view.telemetry = t;
    view.lastTelemetryAt = Date.now();
    if (view.lastTotal !== null && t.total > view.lastTotal) flashIr();
    view.lastTotal = t.total;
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
      ["temp", "current", "vib"].forEach((key) => {
        const hist = rows.filter((r) => r[key] !== null && r.ts < live).map((r) => ({ t: r.ts, v: r[key] }));
        const merged = hist.concat(view.series[key].filter((p) => p.t >= live));
        view.series[key] = merged;
        charts[key].points = merged;
        charts[key].windowSec = view.windowMin * 60;
        charts[key].draw();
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
    if (pin === null) return false;
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Control-Pin": pin },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        toast(okMessage, "ok");
        return true;
      }
      if (res.status === 401) $("#pin").classList.add("bad");
      toast(data.error || "Command failed", "bad");
    } catch (err) {
      toast("Server not reachable", "bad");
    }
    return false;
  }

  function inject(kind) {
    post("/api/sim/inject", { kind }, "Simulator: " + (SIM_BUTTONS[kind] || kind));
  }

  function wireControls() {
    $("#btn-start").addEventListener("click", () => post("/api/command", { cmd: "start" }, "Start sent"));
    $("#btn-stop").addEventListener("click", () => post("/api/command", { cmd: "stop" }, "Stop sent"));
    $("#btn-reset").addEventListener("click", () => post("/api/command", { cmd: "reset" }, "Reset sent"));
    $("#btn-calibrate").addEventListener("click", () => post("/api/command", { cmd: "calibrate" }, "Calibration sent"));

    const slider = $("#speed");
    slider.addEventListener("input", () => {
      view.dirty.speed = true;
      $("#speed-val").textContent = slider.value;
    });
    $("#btn-speed").addEventListener("click", async () => {
      const ok = await post("/api/command", { cmd: "speed", value: Number(slider.value) }, "Speed set to " + slider.value + "%");
      if (ok) view.dirty.speed = false;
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
      const ok = await post("/api/command", body, "Limits sent");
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

    document.querySelectorAll("#event-seg button").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#event-seg button").forEach((b) => b.classList.toggle("on", b === btn));
        view.eventFilter = btn.dataset.filter;
        renderEvents();
      });
    });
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
  }

  function tickClock() {
    $("#clock").textContent = new Date().toLocaleTimeString([], { hour12: false });
    if (view.liveOk && view.lastTelemetryAt && Date.now() - view.lastTelemetryAt > 4000) {
      setPill("#pill-live", "warn", "stale");
    }
  }

  function setBeltWidth() {
    const frame = document.querySelector(".belt-frame");
    $("#belt").style.setProperty("--belt-w", frame.clientWidth + "px");
  }

  function buildBelt() {
    const holder = $("#belt-items");
    for (let i = 0; i < 6; i++) {
      const box = document.createElement("span");
      box.className = "box";
      box.style.animationDelay = "calc(var(--belt-dur) * " + (-i / 6).toFixed(3) + ")";
      holder.appendChild(box);
    }
    setBeltWidth();
    new ResizeObserver(setBeltWidth).observe(document.querySelector(".belt-frame"));
  }

  readPalette();
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    readPalette();
    drawAll();
  });
  buildBelt();
  wireControls();
  renderEvents();
  setInterval(tickClock, 1000);
  tickClock();
  drawAll();
  connect();
})();
