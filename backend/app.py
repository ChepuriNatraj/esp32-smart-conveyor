import argparse
import csv
import hmac
import io
import json
import os
import queue
import threading
import time
from collections import deque

from flask import Flask, Response, jsonify, request, send_from_directory

from analytics import HealthMonitor
from simulator import (
    INJECT_KINDS,
    TOPIC_CMD,
    TOPIC_EVENT,
    TOPIC_SIM_INJECT,
    TOPIC_STATUS,
    TOPIC_TELEMETRY,
    ConveyorSim,
)
from storage import Storage

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OFFLINE_AFTER_S = 5.0
STORE_EVERY_S = 5.0
RATE_WINDOW_S = 60.0
PIN_FAIL_LIMIT = 5
PIN_FAIL_WINDOW_S = 60.0
LIMIT_RANGES = {"temp": (30.0, 100.0), "current": (0.2, 5.0), "vib": (1.0, 50.0)}


def sse(name, data):
    return "event: %s\ndata: %s\n\n" % (name, json.dumps(data))


class Hub:
    def __init__(self, storage, mode, sim_controls, pin):
        self.storage = storage
        self.mode = mode
        self.sim_controls = sim_controls
        self.pin = pin
        self.sim = None
        self.mqtt = None
        self.mqtt_connected = False
        self.device_online = False
        self.latest = None
        self.last_telemetry_at = 0.0
        self.last_stored_at = 0.0
        self.prev_count = None
        self.total = int(storage.get_meta("total_items", 0))
        self.rate_history = deque()
        self.health = HealthMonitor()
        self.subscribers = set()
        self.sub_lock = threading.Lock()
        self.fail_log = {}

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
        }

    def status(self):
        return {"device_online": self.device_online, "mqtt_connected": self.mqtt_connected}

    def snapshot(self):
        return {
            "info": self.info(),
            "status": self.status(),
            "telemetry": self.latest,
            "events": self.storage.events(40),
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

    def on_telemetry(self, raw):
        now = time.time()
        self.last_telemetry_at = now
        self.set_device_online(True)
        count = int(raw.get("count", 0))
        if self.prev_count is None:
            delta = 0
        elif count >= self.prev_count:
            delta = count - self.prev_count
        else:
            delta = count
        self.prev_count = count
        if delta > 0:
            self.total += delta
            self.storage.add_production(now, delta)

        self.rate_history.append((now, self.total))
        while self.rate_history and now - self.rate_history[0][0] > RATE_WINDOW_S:
            self.rate_history.popleft()
        oldest_t, oldest_total = self.rate_history[0]
        span = now - oldest_t
        rate = (self.total - oldest_total) / span * 60.0 if span >= 5.0 else 0.0

        health = self.health.update(
            now,
            raw.get("state"),
            raw.get("fault"),
            raw.get("speed", 0),
            raw.get("temp"),
            raw.get("current"),
            raw.get("vib"),
            raw.get("limits"),
        )
        merged = dict(raw)
        merged.update({"ts": now, "total": self.total, "rate": round(rate, 1), "health": health})
        self.latest = merged

        if now - self.last_stored_at >= STORE_EVERY_S:
            self.last_stored_at = now
            self.storage.insert_reading(
                now,
                merged.get("state"),
                merged.get("speed"),
                merged.get("temp"),
                merged.get("current"),
                merged.get("vib"),
                self.total,
            )
            self.storage.set_meta("total_items", self.total)
        self.broadcast("telemetry", merged)

    def on_event(self, ev):
        now = time.time()
        level = str(ev.get("level", "info"))[:10]
        type_ = str(ev.get("type", ""))[:24]
        message = str(ev.get("message", ""))[:200]
        event_id = self.storage.add_event(now, level, type_, message)
        self.broadcast("event", {"id": event_id, "ts": now, "level": level, "type": type_, "message": message})

    def watchdog(self):
        while True:
            time.sleep(1.0)
            if self.device_online and time.time() - self.last_telemetry_at > OFFLINE_AFTER_S:
                self.set_device_online(False, "No telemetry for %d s, controller assumed offline" % OFFLINE_AFTER_S)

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
            self.sim.handle_command(payload)
            self.flush_sim_events()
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


def start_mqtt(hub, host, port, user, password):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="conveyor-backend")
    if user:
        client.username_pw_set(user, password)

    def on_connect(c, userdata, flags, reason_code, properties):
        if reason_code == 0:
            c.subscribe([(TOPIC_TELEMETRY, 0), (TOPIC_EVENT, 1), (TOPIC_STATUS, 1)])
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
        if msg.topic == TOPIC_TELEMETRY:
            hub.on_telemetry(data)
        elif msg.topic == TOPIC_EVENT:
            hub.on_event(data)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(1, 10)
    client.connect_async(host, port)
    client.loop_start()
    hub.mqtt = client


def validate_command(body):
    name = body.get("cmd")
    if name in ("start", "stop", "reset", "calibrate"):
        return {"cmd": name}, None
    if name == "speed":
        try:
            value = int(body.get("value"))
        except (TypeError, ValueError):
            return None, "speed needs a whole number"
        if not 20 <= value <= 100:
            return None, "speed must be 20 to 100"
        return {"cmd": "speed", "value": value}, None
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

    @app.route("/api/export.csv")
    def api_export():
        minutes = min(max(request.args.get("minutes", default=60, type=float), 1), 10080)
        rows = hub.storage.history(minutes, max_points=100000)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["timestamp", "state", "speed_pct", "temp_c", "current_a", "vibration_per_s", "total_items"])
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
        if not hub.send_command(payload):
            return jsonify({"ok": False, "error": "MQTT broker not connected"}), 503
        hub.on_event(
            {"level": "info", "type": "AUDIT", "message": "%s requested from %s" % (payload["cmd"], request.remote_addr)}
        )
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
    parser = argparse.ArgumentParser(description="Smart conveyor dashboard backend")
    parser.add_argument("--simulate", action="store_true", help="run an internal simulated conveyor, no broker or hardware needed")
    parser.add_argument("--mqtt-host", default=os.environ.get("MQTT_HOST", "localhost"))
    parser.add_argument("--mqtt-port", type=int, default=int(os.environ.get("MQTT_PORT", "1883")))
    parser.add_argument("--mqtt-user", default=os.environ.get("MQTT_USER", ""))
    parser.add_argument("--mqtt-password", default=os.environ.get("MQTT_PASSWORD", ""))
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--pin", default=os.environ.get("CONTROL_PIN", "1234"))
    parser.add_argument("--sim-controls", action="store_true", help="show fault-injection buttons when using a simulated ESP32 over MQTT")
    parser.add_argument("--db", default=os.path.join(BASE_DIR, "data", "conveyor.db"))
    args = parser.parse_args()

    storage = Storage(args.db)
    mode = "simulation" if args.simulate else "mqtt"
    hub = Hub(storage, mode, args.simulate or args.sim_controls, args.pin)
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
