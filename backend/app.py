import argparse
import csv
import hmac
import io
import json
import os
import queue
import random
import threading
import time
from collections import deque

from flask import Flask, Response, jsonify, request, send_from_directory

from ai import AiAdvisor, client_from_env
from analytics import HealthMonitor
from simulator import (
    INJECT_KINDS,
    LIMIT_RANGES,
    MOTOR_COUNT,
    TOPIC_ACK,
    TOPIC_CMD,
    TOPIC_EVENT,
    TOPIC_SIM_INJECT,
    TOPIC_STATUS,
    TOPIC_TELEMETRY,
    ConveyorSim,
)
from storage import Storage
from trend import summarize

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OFFLINE_AFTER_S = 5.0
STORE_EVERY_S = 5.0
RATE_WINDOW_S = 60.0
PIN_FAIL_LIMIT = 5
PIN_FAIL_WINDOW_S = 60.0
ACK_TIMEOUT_S = 6.0
AI_WINDOW_MIN = 30
SPEED_BIN_PCT = 20


def sse(name, data):
    return "event: %s\ndata: %s\n\n" % (name, json.dumps(data))


def to_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def normalize_motors(raw):
    motors = raw.get("motors")
    out = []
    if isinstance(motors, list) and motors:
        for index, m in enumerate(motors[:MOTOR_COUNT]):
            if not isinstance(m, dict):
                continue
            out.append(
                {
                    "id": int(to_float(m.get("id"), index + 1)),
                    "state": str(m.get("state", "STOPPED")),
                    "speed": to_float(m.get("speed")),
                    "duty": to_float(m.get("duty")),
                    "current": to_float(m.get("current")),
                    "sensor_ok": bool(m.get("sensor_ok", True)),
                }
            )
    if not out:
        out.append(
            {
                "id": 1,
                "state": str(raw.get("state", "STOPPED")),
                "speed": to_float(raw.get("speed")),
                "duty": to_float(raw.get("speed")),
                "current": to_float(raw.get("current")),
                "sensor_ok": True,
            }
        )
    return out


class Hub:
    def __init__(self, storage, mode, sim_controls, pin):
        self.storage = storage
        self.mode = mode
        self.sim_controls = sim_controls
        self.pin = pin
        self.sim = None
        self.mqtt = None
        self.ai = None
        self.mqtt_connected = False
        self.device_online = False
        self.latest = None
        self.last_telemetry_at = 0.0
        self.last_stored_at = 0.0
        saved_count = storage.get_meta("dev_count")
        saved_boot = storage.get_meta("dev_boot", "")
        self.counter = {
            "count": int(saved_count) if saved_count not in (None, "") else None,
            "boot": int(saved_boot) if saved_boot not in (None, "") else None,
        }
        self.prev_uptime = None
        self.total = int(storage.get_meta("total_items", 0))
        self.rate_history = deque()
        self.health = HealthMonitor()
        self.motor_health = {}
        self.prev_health_status = None
        self.prev_anomaly_count = 0
        self.subscribers = set()
        self.sub_lock = threading.Lock()
        self.fail_log = {}
        self.pending = {}
        self.pending_lock = threading.Lock()
        self.cid_next = random.randint(1, 1 << 20)
        self.telemetry_lock = threading.RLock()

    def subscribe(self, q):
        with self.sub_lock:
            self.subscribers.add(q)

    def unsubscribe(self, q):
        with self.sub_lock:
            self.subscribers.discard(q)

    def broadcast(self, name, data):
        message = sse(name, data)
        with self.sub_lock:
            targets = list(self.subscribers)
        for q in targets:
            try:
                q.put_nowait(message)
            except queue.Full:
                pass

    def info(self):
        return {
            "mode": self.mode,
            "sim_controls": self.sim_controls,
            "inject_kinds": list(INJECT_KINDS) if self.sim_controls else [],
            "limit_ranges": LIMIT_RANGES,
            "motor_count": MOTOR_COUNT,
            "ai_enabled": bool(self.ai and self.ai.enabled),
        }

    def status(self):
        return {"device_online": self.device_online, "mqtt_connected": self.mqtt_connected}

    def ai_state(self):
        status = self.ai.status() if self.ai else {"enabled": False}
        return {"status": status, "alerts": self.storage.ai_alerts(10)}

    def snapshot(self):
        return {
            "info": self.info(),
            "status": self.status(),
            "telemetry": self.latest,
            "events": self.storage.events(40),
            "ai": self.ai_state(),
        }

    def set_mqtt_connected(self, value):
        if self.mqtt_connected != value:
            self.mqtt_connected = value
            self.broadcast("status", self.status())

    def set_device_online(self, value, reason=None):
        if self.device_online == value:
            return
        self.device_online = value
        self.broadcast("status", self.status())
        if reason:
            self.on_event({"level": "info" if value else "warning", "type": "ONLINE" if value else "OFFLINE", "message": reason})

    def count_delta(self, raw):
        count = int(to_float(raw.get("count")))
        boot = raw.get("boot")
        boot = int(to_float(boot)) if boot is not None else None
        uptime = raw.get("uptime")
        prev = self.counter
        delta = 0
        if prev["count"] is not None:
            if boot is not None and prev["boot"] is not None:
                same_boot = boot == prev["boot"] and count >= prev["count"]
                delta = count - prev["count"] if same_boot else count
            else:
                rebooted = count < prev["count"] or (
                    uptime is not None and self.prev_uptime is not None and uptime < self.prev_uptime
                )
                delta = count if rebooted else count - prev["count"]
        changed = prev["count"] != count or prev["boot"] != boot
        self.counter = {"count": count, "boot": boot}
        self.prev_uptime = uptime
        return delta, changed

    def on_telemetry(self, raw):
        with self.telemetry_lock:
            self.handle_telemetry(raw)

    def handle_telemetry(self, raw):
        now = time.time()
        self.last_telemetry_at = now
        self.set_device_online(True)
        delta, changed = self.count_delta(raw)
        if delta > 0:
            self.total += delta
        if delta > 0 or changed:
            boot = self.counter["boot"]
            self.storage.record_items(
                now,
                delta,
                {
                    "total_items": self.total,
                    "dev_count": self.counter["count"],
                    "dev_boot": "" if boot is None else boot,
                },
            )

        self.rate_history.append((now, self.total))
        while self.rate_history and now - self.rate_history[0][0] > RATE_WINDOW_S:
            self.rate_history.popleft()
        oldest_t, oldest_total = self.rate_history[0]
        span = now - oldest_t
        rate = (self.total - oldest_total) / span * 60.0 if span >= 5.0 else 0.0

        motors = normalize_motors(raw)
        bin_key = None
        if len(motors) > 1:
            bin_key = tuple(int(m["speed"] // SPEED_BIN_PCT) if m["state"] == "RUNNING" else -1 for m in motors)
        health = self.health.update(
            now,
            raw.get("state"),
            raw.get("fault"),
            raw.get("speed", 0),
            raw.get("temp"),
            raw.get("current"),
            raw.get("vib"),
            raw.get("limits"),
            bin_key=bin_key,
        )
        for m in motors:
            monitor = self.motor_health.setdefault(m["id"], HealthMonitor())
            result = monitor.update(now, m["state"], raw.get("fault"), m["speed"], None, m["current"], None, None)
            m["health"] = {
                "status": result["status"],
                "score": result["score"],
                "anomalies": result["anomalies"],
                "watching": result["watching"],
            }
        self.track_health(health, motors)

        merged = dict(raw)
        merged.update({"ts": now, "total": self.total, "rate": round(rate, 1), "health": health, "motors": motors})
        self.latest = merged

        if now - self.last_stored_at >= STORE_EVERY_S:
            self.last_stored_at = now
            by_id = {m["id"]: m for m in motors}
            self.storage.insert_reading(
                now,
                merged.get("state"),
                merged.get("speed"),
                merged.get("temp"),
                merged.get("current"),
                merged.get("vib"),
                self.total,
                {
                    "speed1": by_id.get(1, {}).get("speed"),
                    "speed2": by_id.get(2, {}).get("speed"),
                    "current1": by_id.get(1, {}).get("current"),
                    "current2": by_id.get(2, {}).get("current"),
                },
            )
        self.broadcast("telemetry", merged)

    def track_health(self, health, motors):
        anomaly_count = len(health["anomalies"]) + sum(len(m["health"]["anomalies"]) for m in motors)
        status = health["status"]
        worse = status in ("watch", "critical") and status != self.prev_health_status
        more = anomaly_count > self.prev_anomaly_count
        self.prev_health_status = status
        self.prev_anomaly_count = anomaly_count
        if self.ai and (worse or more):
            self.ai.trigger("health: %s" % status)

    def on_event(self, ev):
        now = time.time()
        level = str(ev.get("level", "info"))[:10]
        type_ = str(ev.get("type", ""))[:24]
        message = str(ev.get("message", ""))[:200]
        event_id = self.storage.add_event(now, level, type_, message)
        self.broadcast("event", {"id": event_id, "ts": now, "level": level, "type": type_, "message": message})
        if level == "fault" and self.ai:
            self.ai.trigger("fault: %s" % type_)

    def next_cid(self):
        with self.pending_lock:
            self.cid_next += 1
            return self.cid_next

    def track_command(self, payload):
        with self.pending_lock:
            self.pending[payload["cid"]] = {
                "ts": time.time(),
                "cmd": payload["cmd"],
                "motor": payload.get("motor", 0),
                "value": payload.get("value"),
            }

    def forget_command(self, cid):
        with self.pending_lock:
            self.pending.pop(cid, None)

    def on_ack(self, data):
        try:
            cid = int(data.get("cid"))
        except (TypeError, ValueError):
            return
        with self.pending_lock:
            entry = self.pending.pop(cid, None)
        if entry is None:
            return
        self.broadcast(
            "ack",
            {
                "cid": cid,
                "cmd": entry["cmd"],
                "motor": entry["motor"],
                "value": entry["value"],
                "ok": bool(data.get("ok")),
                "reason": str(data.get("reason", ""))[:120],
                "ts": time.time(),
            },
        )

    def expire_commands(self):
        now = time.time()
        with self.pending_lock:
            stale = [cid for cid, e in self.pending.items() if now - e["ts"] > ACK_TIMEOUT_S]
            entries = [(cid, self.pending.pop(cid)) for cid in stale]
        for cid, entry in entries:
            self.broadcast(
                "ack",
                {
                    "cid": cid,
                    "cmd": entry["cmd"],
                    "motor": entry["motor"],
                    "value": entry["value"],
                    "ok": False,
                    "reason": "no confirmation from the controller",
                    "timeout": True,
                    "ts": now,
                },
            )
            self.on_event(
                {"level": "warning", "type": "NOACK", "message": "%s command was not confirmed by the controller" % entry["cmd"]}
            )

    def watchdog(self):
        while True:
            time.sleep(1.0)
            if self.device_online and time.time() - self.last_telemetry_at > OFFLINE_AFTER_S:
                self.set_device_online(False, "No telemetry for %d s, controller assumed offline" % OFFLINE_AFTER_S)
            self.expire_commands()

    def sim_loop(self):
        while True:
            telemetry = self.sim.step(1.0)
            self.on_telemetry(telemetry)
            self.flush_sim_events()
            time.sleep(1.0)

    def flush_sim_events(self):
        for ev in self.sim.pop_events():
            self.on_event(ev)

    def pin_ok(self, supplied, ip):
        now = time.time()
        fails = [t for t in self.fail_log.get(ip, []) if now - t < PIN_FAIL_WINDOW_S]
        self.fail_log[ip] = fails
        if len(fails) >= PIN_FAIL_LIMIT:
            return None
        if hmac.compare_digest(str(supplied or ""), self.pin):
            return True
        fails.append(now)
        return False

    def send_command(self, payload):
        if self.mode == "simulation":
            ack = self.sim.handle_command(payload)
            self.on_ack(ack)
            self.flush_sim_events()
            self.on_telemetry(self.sim.snapshot())
            return True
        if not self.mqtt_connected:
            return False
        self.mqtt.publish(TOPIC_CMD, json.dumps(payload), qos=1)
        return True

    def send_inject(self, kind):
        if self.mode == "simulation":
            self.sim.inject(kind)
            self.flush_sim_events()
            return True
        if not self.mqtt_connected:
            return False
        self.mqtt.publish(TOPIC_SIM_INJECT, json.dumps({"kind": kind}))
        return True

    def ai_context(self):
        t = self.latest or {}
        health = t.get("health") or {}
        rows = self.storage.history(AI_WINDOW_MIN, max_points=600)
        now = time.time()
        events = []
        for ev in self.storage.events(40):
            if ev["type"] == "AUDIT":
                continue
            events.append(
                {
                    "seconds_ago": int(now - ev["ts"]),
                    "level": ev["level"],
                    "type": ev["type"],
                    "message": ev["message"],
                }
            )
            if len(events) >= 12:
                break
        motors = []
        for m in t.get("motors") or []:
            motors.append(
                {
                    "id": m["id"],
                    "state": m["state"],
                    "speed_pct": m["speed"],
                    "current_a": m["current"],
                    "health": (m.get("health") or {}).get("status"),
                    "anomalies": [a["message"] for a in (m.get("health") or {}).get("anomalies", [])],
                }
            )
        trends = summarize(rows)
        trends["window_minutes"] = AI_WINDOW_MIN
        return {
            "conveyor": {
                "state": t.get("state"),
                "fault": t.get("fault"),
                "fault_motor": t.get("fault_motor"),
                "estop_pressed": t.get("estop"),
                "controller_online": self.device_online,
            },
            "limits": t.get("limits"),
            "latest": {"temp_c": t.get("temp"), "humidity_pct": t.get("hum"), "vibration_per_s": t.get("vib"), "motors": motors},
            "predictive_maintenance": {
                "status": health.get("status"),
                "score": health.get("score"),
                "anomalies": [a["message"] for a in health.get("anomalies", [])],
                "temperature_eta_s": health.get("temp_eta_s"),
            },
            "trends": trends,
            "recent_events": events,
            "production": {"total_items": self.total, "items_per_min": t.get("rate")},
        }

    def on_ai_alert(self, alert):
        self.broadcast("ai_alert", alert)
        level = "warning" if alert["severity"] in ("warning", "critical") else "info"
        self.on_event({"level": level, "type": "AI", "message": "[%s] %s" % (alert["severity"], alert["headline"])})


def start_mqtt(hub, host, port, user, password):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="conveyor-backend")
    if user:
        client.username_pw_set(user, password)

    def on_connect(c, userdata, flags, reason_code, properties):
        if reason_code == 0:
            c.subscribe([(TOPIC_TELEMETRY, 0), (TOPIC_EVENT, 1), (TOPIC_STATUS, 1), (TOPIC_ACK, 1)])
            hub.set_mqtt_connected(True)
            print("connected to MQTT broker %s:%d" % (host, port))
        else:
            print("MQTT connection refused: %s" % reason_code)

    def on_disconnect(c, userdata, disconnect_flags, reason_code, properties):
        hub.set_mqtt_connected(False)
        hub.set_device_online(False)

    def on_message(c, userdata, msg):
        payload = msg.payload.decode(errors="replace")
        if msg.topic == TOPIC_STATUS:
            if payload == "offline":
                hub.set_device_online(False, "Controller went offline (broker last will)")
            return
        try:
            data = json.loads(payload)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        if msg.topic == TOPIC_TELEMETRY:
            hub.on_telemetry(data)
        elif msg.topic == TOPIC_EVENT:
            hub.on_event(data)
        elif msg.topic == TOPIC_ACK:
            hub.on_ack(data)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(1, 10)
    client.connect_async(host, port)
    client.loop_start()
    hub.mqtt = client


def validate_command(body):
    name = body.get("cmd")
    if name in ("start", "stop", "calibrate", "speed"):
        raw_motor = body.get("motor", 0)
        try:
            motor = int(raw_motor if raw_motor not in (None, "") else 0)
        except (TypeError, ValueError):
            return None, "motor must be 0, 1 or 2"
        if not 0 <= motor <= MOTOR_COUNT:
            return None, "motor must be 0 (both), 1 or 2"
    else:
        motor = 0
    if name in ("start", "stop", "calibrate"):
        payload = {"cmd": name}
        if motor:
            payload["motor"] = motor
        return payload, None
    if name == "reset":
        return {"cmd": name}, None
    if name == "speed":
        try:
            value = int(body.get("value"))
        except (TypeError, ValueError):
            return None, "speed needs a whole number"
        if not 20 <= value <= 100:
            return None, "speed must be 20 to 100"
        payload = {"cmd": "speed", "value": value}
        if motor:
            payload["motor"] = motor
        return payload, None
    if name == "limits":
        payload = {"cmd": "limits"}
        for key, (lo, hi) in LIMIT_RANGES.items():
            raw = body.get(key)
            if raw in (None, ""):
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                return None, "%s limit must be a number" % key
            if not lo <= value <= hi:
                return None, "%s limit must be %g to %g" % (key, lo, hi)
            payload[key] = value
        if len(payload) == 1:
            return None, "give at least one limit"
        return payload, None
    return None, "unknown command"


def load_env_file(path):
    try:
        handle = open(path, encoding="utf-8")
    except OSError:
        return
    with handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def create_app(hub):
    app = Flask(__name__, static_folder=os.path.join(BASE_DIR, "static"), static_url_path="/static")

    @app.route("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.route("/api/info")
    def api_info():
        return jsonify(hub.info())

    @app.route("/api/state")
    def api_state():
        return jsonify({"status": hub.status(), "telemetry": hub.latest})

    @app.route("/api/history")
    def api_history():
        minutes = min(max(request.args.get("minutes", default=10, type=float), 1), 1440)
        return jsonify(hub.storage.history(minutes))

    @app.route("/api/events")
    def api_events():
        limit = min(max(request.args.get("limit", default=100, type=int), 1), 500)
        faults_only = request.args.get("faults", default=0, type=int) == 1
        return jsonify(hub.storage.events(limit, faults_only))

    @app.route("/api/production")
    def api_production():
        hours = min(max(request.args.get("hours", default=12, type=int), 1), 72)
        return jsonify(hub.storage.production(hours))

    @app.route("/api/ai/status")
    def api_ai_status():
        return jsonify(hub.ai_state()["status"])

    @app.route("/api/ai/alerts")
    def api_ai_alerts():
        limit = min(max(request.args.get("limit", default=20, type=int), 1), 100)
        return jsonify(hub.storage.ai_alerts(limit))

    @app.route("/api/export.csv")
    def api_export():
        minutes = min(max(request.args.get("minutes", default=60, type=float), 1), 10080)
        rows = hub.storage.history(minutes, max_points=100000)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(
            [
                "timestamp",
                "state",
                "speed_pct",
                "temp_c",
                "current_a",
                "vibration_per_s",
                "total_items",
                "speed_m1",
                "speed_m2",
                "current_m1_a",
                "current_m2_a",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["ts"])),
                    r["state"],
                    r["speed"],
                    r["temp"],
                    r["current"],
                    r["vib"],
                    r["total"],
                    r["speed1"],
                    r["speed2"],
                    r["current1"],
                    r["current2"],
                ]
            )
        return Response(
            out.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=conveyor_readings.csv"},
        )

    def authorised(body):
        ip = request.remote_addr or "unknown"
        supplied = request.headers.get("X-Control-Pin") or body.get("pin")
        verdict = hub.pin_ok(supplied, ip)
        if verdict is True:
            return None
        if verdict is None:
            return jsonify({"ok": False, "error": "too many wrong PIN attempts, wait a minute"}), 429
        hub.on_event({"level": "warning", "type": "AUDIT", "message": "Command refused: wrong PIN from %s" % ip})
        return jsonify({"ok": False, "error": "wrong PIN"}), 401

    @app.route("/api/command", methods=["POST"])
    def api_command():
        body = request.get_json(silent=True) or {}
        denied = authorised(body)
        if denied:
            return denied
        payload, error = validate_command(body)
        if error:
            return jsonify({"ok": False, "error": error}), 400
        if not hub.device_online:
            return jsonify({"ok": False, "error": "controller is offline"}), 409
        payload["cid"] = hub.next_cid()
        hub.track_command(payload)
        if not hub.send_command(payload):
            hub.forget_command(payload["cid"])
            return jsonify({"ok": False, "error": "MQTT broker not connected"}), 503
        target = payload.get("motor", 0)
        hub.on_event(
            {
                "level": "info",
                "type": "AUDIT",
                "message": "%s%s requested from %s"
                % (payload["cmd"], "" if not target else " motor %d" % target, request.remote_addr),
            }
        )
        return jsonify({"ok": True, "cid": payload["cid"]})

    @app.route("/api/ai/analyze", methods=["POST"])
    def api_ai_analyze():
        body = request.get_json(silent=True) or {}
        denied = authorised(body)
        if denied:
            return denied
        if not hub.ai or not hub.ai.enabled:
            return jsonify({"ok": False, "error": "Gemini is not configured, set GEMINI_API_KEY on the server"}), 503
        if not hub.ai.trigger("manual", manual=True):
            return jsonify({"ok": False, "error": "an analysis is already queued"}), 429
        return jsonify({"ok": True})

    @app.route("/api/sim/inject", methods=["POST"])
    def api_inject():
        if not hub.sim_controls:
            return jsonify({"ok": False, "error": "simulator controls are disabled"}), 404
        body = request.get_json(silent=True) or {}
        denied = authorised(body)
        if denied:
            return denied
        kind = body.get("kind")
        if kind not in INJECT_KINDS:
            return jsonify({"ok": False, "error": "unknown condition"}), 400
        if not hub.send_inject(kind):
            return jsonify({"ok": False, "error": "MQTT broker not connected"}), 503
        return jsonify({"ok": True})

    @app.route("/stream")
    def stream():
        q = queue.Queue(maxsize=200)
        hub.subscribe(q)

        def generate():
            try:
                yield sse("hello", hub.snapshot())
                while True:
                    try:
                        yield q.get(timeout=15)
                    except queue.Empty:
                        yield ": ping\n\n"
            finally:
                hub.unsubscribe(q)

        return Response(
            generate(),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def main():
    load_env_file(os.path.join(BASE_DIR, ".env"))
    load_env_file(os.path.join(BASE_DIR, "..", ".env"))
    parser = argparse.ArgumentParser(description="Smart conveyor dashboard backend")
    parser.add_argument("--simulate", action="store_true", help="run an internal simulated conveyor, no broker or hardware needed")
    parser.add_argument("--mqtt-host", default=os.environ.get("MQTT_HOST", "localhost"))
    parser.add_argument("--mqtt-port", type=int, default=int(os.environ.get("MQTT_PORT", "1883")))
    parser.add_argument("--mqtt-user", default=os.environ.get("MQTT_USER", ""))
    parser.add_argument("--mqtt-password", default=os.environ.get("MQTT_PASSWORD", ""))
    parser.add_argument("--host", default=os.environ.get("BIND_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "5000")))
    parser.add_argument("--pin", default=os.environ.get("CONTROL_PIN", "1234"))
    parser.add_argument("--sim-controls", action="store_true", help="show fault-injection buttons when using a simulated ESP32 over MQTT")
    parser.add_argument("--db", default=os.environ.get("DB_PATH", os.path.join(BASE_DIR, "data", "conveyor.db")))
    parser.add_argument("--no-ai", action="store_true", help="never call Gemini even if a key is present")
    parser.add_argument("--ai-interval", type=float, default=float(os.environ.get("AI_INTERVAL_S", "300")))
    parser.add_argument("--ai-min-gap", type=float, default=float(os.environ.get("AI_MIN_GAP_S", "60")))
    args = parser.parse_args()

    storage = Storage(args.db)
    mode = "simulation" if args.simulate else "mqtt"
    hub = Hub(storage, mode, args.simulate or args.sim_controls, args.pin)

    client = None if args.no_ai else client_from_env()
    hub.ai = AiAdvisor(
        storage, hub.ai_context, hub.on_ai_alert, client, interval_s=args.ai_interval, min_gap_s=args.ai_min_gap
    )
    hub.ai.start()
    if client:
        print("Gemini advisor on, model %s, every %d s while running" % (client.model, args.ai_interval))
    else:
        print("Gemini advisor off: set GEMINI_API_KEY to enable it")

    threading.Thread(target=hub.watchdog, daemon=True).start()

    if args.simulate:
        hub.sim = ConveyorSim()
        hub.set_mqtt_connected(True)
        threading.Thread(target=hub.sim_loop, daemon=True).start()
        print("simulation mode: no ESP32 or MQTT broker needed")
    else:
        start_mqtt(hub, args.mqtt_host, args.mqtt_port, args.mqtt_user, args.mqtt_password)

    if args.pin == "1234":
        print("control PIN is the default 1234, set CONTROL_PIN to change it")
    app = create_app(hub)
    print("dashboard on http://localhost:%d" % args.port)
    app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
