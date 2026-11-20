import argparse
import json
import random
import threading
import time

TOPIC_TELEMETRY = "conveyor/telemetry"
TOPIC_EVENT = "conveyor/event"
TOPIC_STATUS = "conveyor/status"
TOPIC_CMD = "conveyor/cmd"
TOPIC_ACK = "conveyor/ack"
TOPIC_SIM_INJECT = "conveyor/sim/inject"

STARTUP_GRACE_S = 1.5
CURRENT_TRIP_S = 0.5
CURRENT_HARD_FACTOR = 1.5
VIB_TRIP_SAMPLES = 3
TEMP_RESET_MARGIN = 3.0
MIN_SPEED = 20
MOTOR_COUNT = 2
LIMIT_RANGES = {"temp": (30.0, 100.0), "current": (0.2, 1.2), "vib": (1.0, 50.0)}
INJECT_KINDS = ("overtemp", "jam", "jam2", "vibration", "wear", "wear2", "estop", "reboot", "clear")
MOTOR_BIAS = (1.0, 1.06)


def new_motor():
    return {
        "running": False,
        "speed": 60,
        "current": 0.0,
        "over_for": 0.0,
        "run_time": 0.0,
        "wear": 0.0,
    }


class ConveyorSim:
    def __init__(self):
        self.lock = threading.Lock()
        self.fault = "NONE"
        self.fault_motor = 0
        self.motors = [new_motor() for _ in range(MOTOR_COUNT)]
        self.limits = {"temp": 45.0, "current": 1.0, "vib": 8.0}
        self.ambient = 27.0
        self.temp = 27.0
        self.hum = 55.0
        self.vib = 0.0
        self.count = 0
        self.boot = 1
        self.estop = False
        self.modes = set()
        self.uptime = 0
        self.since_change = 0.0
        self.item_wait = 3.0
        self.vib_strikes = 0
        self.events = []

    @property
    def state(self):
        if self.fault != "NONE":
            return "FAULT"
        return "RUNNING" if any(m["running"] for m in self.motors) else "STOPPED"

    @property
    def speed(self):
        running = [m["speed"] for m in self.motors if m["running"]]
        if running:
            return int(sum(running) / len(running))
        return max(m["speed"] for m in self.motors)

    @property
    def current(self):
        return sum(m["current"] for m in self.motors)

    def event(self, level, type_, message):
        self.events.append({"level": level, "type": type_, "message": message})

    def selected(self, motor):
        if motor == 0:
            return range(MOTOR_COUNT)
        return [motor - 1]

    def trip(self, fault, motor, message):
        if self.fault != "NONE" and not (fault == "ESTOP" and self.fault != "ESTOP"):
            return
        self.fault = fault
        self.fault_motor = motor
        for m in self.motors:
            m["running"] = False
            m["over_for"] = 0.0
        self.vib_strikes = 0
        self.event("fault", fault, message)

    def handle_command(self, cmd):
        with self.lock:
            name = cmd.get("cmd")
            motor = cmd.get("motor", 0)
            ack = {"cid": cmd.get("cid"), "cmd": name, "motor": motor, "ok": True, "reason": ""}
            if not isinstance(motor, int) or not 0 <= motor <= MOTOR_COUNT:
                return self.reject(ack, "Unknown motor number")
            if name == "start":
                return self.start(ack, motor)
            if name == "stop":
                return self.stop(ack, motor)
            if name == "speed":
                return self.set_speed(ack, motor, cmd.get("value"))
            if name == "reset":
                return self.reset(ack)
            if name == "limits":
                return self.set_limits(ack, cmd)
            if name == "calibrate":
                if any(m["running"] for m in self.motors):
                    return self.reject(ack, "Calibration needs the motors stopped")
                self.event("info", "CALIBRATE", "Current sensor zero set")
                ack["reason"] = "zero set"
                return ack
            return self.reject(ack, "unknown command")

    def reject(self, ack, message):
        self.event("warning", "REJECTED", message)
        ack["ok"] = False
        ack["reason"] = message
        return ack

    def start(self, ack, motor):
        if self.fault != "NONE":
            return self.reject(ack, "Start rejected: fault is latched, reset first")
        if self.estop:
            return self.reject(ack, "Start rejected: emergency stop is pressed")
        if self.temp >= self.limits["temp"]:
            return self.reject(ack, "Start rejected: temperature above limit")
        started = False
        for i in self.selected(motor):
            m = self.motors[i]
            if not m["running"]:
                m["running"] = True
                m["run_time"] = 0.0
                m["over_for"] = 0.0
                self.since_change = 0.0
                self.vib_strikes = 0
                started = True
        if started:
            label = "Conveyor started" if motor == 0 else "Motor %d started" % motor
            self.event("info", "START", label)
        ack["reason"] = "started" if started else "already running"
        return ack

    def stop(self, ack, motor):
        stopped = False
        for i in self.selected(motor):
            m = self.motors[i]
            if m["running"]:
                m["running"] = False
                m["over_for"] = 0.0
                stopped = True
        if stopped:
            label = "Conveyor stopped" if motor == 0 else "Motor %d stopped" % motor
            self.event("info", "STOP", label)
        ack["reason"] = "stopped" if stopped else "already stopped"
        return ack

    def set_speed(self, ack, motor, value):
        try:
            value = int(round(float(value)))
        except (TypeError, ValueError):
            return self.reject(ack, "Speed must be 20 to 100 percent")
        if not MIN_SPEED <= value <= 100:
            return self.reject(ack, "Speed must be 20 to 100 percent")
        for i in self.selected(motor):
            m = self.motors[i]
            if m["running"] and value > m["speed"]:
                m["run_time"] = 0.0
                m["over_for"] = 0.0
                self.since_change = 0.0
                self.vib_strikes = 0
            m["speed"] = value
        self.event("info", "SPEED", "Speed changed")
        ack["reason"] = "speed applied"
        return ack

    def reset(self, ack):
        if self.estop:
            return self.reject(ack, "Reset rejected: release the emergency stop first")
        if self.fault == "OVERTEMP" and self.temp >= self.limits["temp"] - TEMP_RESET_MARGIN:
            return self.reject(ack, "Reset rejected: motor still too hot")
        if self.fault == "NONE":
            ack["reason"] = "no fault latched"
            return ack
        self.fault = "NONE"
        self.fault_motor = 0
        for m in self.motors:
            m["running"] = False
            m["over_for"] = 0.0
        self.event("info", "RESET", "Fault cleared, conveyor stopped and ready")
        ack["reason"] = "fault cleared"
        return ack

    def set_limits(self, ack, cmd):
        changed = False
        for key, (lo, hi) in LIMIT_RANGES.items():
            value = cmd.get(key)
            if value is None or float(value) <= 0:
                continue
            value = float(value)
            if not lo <= value <= hi:
                return self.reject(ack, "%s limit must be %g to %g" % (key, lo, hi))
        for key in LIMIT_RANGES:
            value = cmd.get(key)
            if value is None or float(value) <= 0:
                continue
            self.limits[key] = float(value)
            changed = True
        if changed:
            self.event("info", "LIMITS", "Safety limits updated")
        ack["reason"] = "limits applied" if changed else "no change"
        return ack

    def restart(self):
        with self.lock:
            self.boot += 1
            self.count = 0
            self.uptime = 0
            for m in self.motors:
                m["running"] = False
                m["current"] = 0.0
                m["over_for"] = 0.0
            self.event("info", "ONLINE", "Simulated controller restarted")

    def inject(self, kind):
        if kind == "reboot":
            self.restart()
            return
        with self.lock:
            if kind not in INJECT_KINDS:
                return
            if kind == "clear":
                self.modes.clear()
                for m in self.motors:
                    m["wear"] = 0.0
                self.estop = False
                self.event("info", "SIM", "Simulated faults cleared")
            elif kind == "estop":
                self.estop = True
                self.trip("ESTOP", 0, "Emergency stop pressed")
            else:
                self.modes.add(kind)
                self.event("info", "SIM", "Injected simulated condition: %s" % kind)

    def step(self, dt=1.0):
        with self.lock:
            self.uptime += dt
            self.since_change += dt
            running_any = any(m["running"] for m in self.motors)
            for m in self.motors:
                if m["running"]:
                    m["run_time"] += dt

            target = self.ambient
            for m in self.motors:
                if m["running"]:
                    target += 0.06 * m["speed"]
            if "overtemp" in self.modes and running_any:
                target += 18.0
            heating = target > self.temp and "overtemp" not in self.modes
            rate = 0.03 if heating else 0.02
            self.temp += (target - self.temp) * rate + random.gauss(0, 0.05)
            self.hum = 55.0 - (self.temp - 27.0) * 0.6 + random.gauss(0, 0.3)

            vib_parts = 0.0
            for i, m in enumerate(self.motors):
                wear_mode = "wear" if i == 0 else "wear2"
                jam_mode = "jam" if i == 0 else "jam2"
                if wear_mode in self.modes and m["running"]:
                    m["wear"] = min(1.0, m["wear"] + 0.01)
                if m["running"]:
                    base = (0.20 + 0.0045 * m["speed"]) * MOTOR_BIAS[i]
                    current = base * (1 + 0.9 * m["wear"]) + random.gauss(0, 0.025)
                    if m["run_time"] < 1.0:
                        current *= 2.0
                    if jam_mode in self.modes:
                        current = 2.6 + random.gauss(0, 0.1)
                    m["current"] = max(0.0, current)
                    vib_parts += 0.5 + 0.02 * m["speed"]
                else:
                    m["current"] = abs(random.gauss(0.01, 0.005))
            if running_any:
                worst_wear = max(m["wear"] for m in self.motors if m["running"])
                self.vib = vib_parts * (1 + 4.0 * worst_wear) + random.gauss(0, 0.4)
                if "vibration" in self.modes:
                    self.vib += 12.0
            else:
                self.vib = abs(random.gauss(0.2, 0.15))
            self.vib = max(0.0, self.vib)

            if running_any:
                self.item_wait -= dt
                if self.item_wait <= 0:
                    self.count += 1
                    self.item_wait = (3.0 * 60.0 / max(self.speed, MIN_SPEED)) * random.uniform(0.8, 1.25)

            self.check_safety(dt, running_any)
            return self.telemetry()

    def check_safety(self, dt, running_any):
        if self.estop and self.fault != "ESTOP":
            self.trip("ESTOP", 0, "Emergency stop pressed")
            return
        for i, m in enumerate(self.motors):
            if not m["running"] or m["run_time"] < STARTUP_GRACE_S:
                m["over_for"] = 0.0
                continue
            if m["current"] > self.limits["current"] * CURRENT_HARD_FACTOR:
                self.trip("OVERCURRENT", i + 1, "Motor %d current far above limit, stall or jam" % (i + 1))
                return
            if m["current"] > self.limits["current"]:
                m["over_for"] += dt
                if m["over_for"] >= CURRENT_TRIP_S:
                    self.trip("OVERCURRENT", i + 1, "Motor %d current above limit" % (i + 1))
                    return
            else:
                m["over_for"] = 0.0
        if not running_any:
            self.vib_strikes = 0
            return
        if self.temp >= self.limits["temp"]:
            self.trip("OVERTEMP", 0, "Temperature reached the safety limit")
            return
        if self.since_change < STARTUP_GRACE_S:
            self.vib_strikes = 0
            return
        if self.vib > self.limits["vib"]:
            self.vib_strikes += 1
            if self.vib_strikes >= VIB_TRIP_SAMPLES:
                self.trip("VIBRATION", 0, "Abnormal vibration for several seconds")
        else:
            self.vib_strikes = 0

    def telemetry(self):
        motors = []
        for i, m in enumerate(self.motors):
            if self.fault != "NONE":
                state = "FAULT"
            else:
                state = "RUNNING" if m["running"] else "STOPPED"
            motors.append(
                {
                    "id": i + 1,
                    "state": state,
                    "speed": m["speed"],
                    "duty": m["speed"] if m["running"] else 0,
                    "current": round(m["current"], 3),
                    "sensor_ok": True,
                }
            )
        return {
            "state": self.state,
            "fault": self.fault,
            "fault_motor": self.fault_motor,
            "speed": self.speed,
            "temp": round(self.temp, 1),
            "hum": round(self.hum, 1),
            "current": round(self.current, 3),
            "vib": round(self.vib, 1),
            "count": self.count,
            "boot": self.boot,
            "estop": self.estop,
            "rssi": -52 + random.randint(-3, 3),
            "uptime": int(self.uptime),
            "motors": motors,
            "limits": dict(self.limits),
        }

    def snapshot(self):
        with self.lock:
            return self.telemetry()

    def pop_events(self):
        with self.lock:
            out, self.events = self.events, []
        return out


def run_mqtt(host, port, user, password):
    import paho.mqtt.client as mqtt

    sim = ConveyorSim()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="conveyor-sim")
    if user:
        client.username_pw_set(user, password)
    client.will_set(TOPIC_STATUS, "offline", qos=1, retain=True)

    def on_connect(c, userdata, flags, reason_code, properties):
        c.subscribe([(TOPIC_CMD, 1), (TOPIC_SIM_INJECT, 0)])
        c.publish(TOPIC_STATUS, "online", qos=1, retain=True)
        sim.event("info", "ONLINE", "Simulated controller connected to broker")

    def on_message(c, userdata, msg):
        try:
            data = json.loads(msg.payload.decode())
        except ValueError:
            return
        if msg.topic == TOPIC_CMD:
            ack = sim.handle_command(data)
            if ack.get("cid"):
                c.publish(TOPIC_ACK, json.dumps(ack))
                c.publish(TOPIC_TELEMETRY, json.dumps(sim.snapshot()))
        elif msg.topic == TOPIC_SIM_INJECT:
            sim.inject(data.get("kind"))

    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(1, 10)
    client.connect_async(host, port)
    client.loop_start()
    print("simulated ESP32 publishing to mqtt://%s:%d" % (host, port))
    try:
        while True:
            telemetry = sim.step(1.0)
            if client.is_connected():
                client.publish(TOPIC_TELEMETRY, json.dumps(telemetry))
                for ev in sim.pop_events():
                    client.publish(TOPIC_EVENT, json.dumps(ev))
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        client.publish(TOPIC_STATUS, "offline", qos=1, retain=True)
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Simulated ESP32 conveyor controller over MQTT")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--user", default="")
    parser.add_argument("--password", default="")
    args = parser.parse_args()
    run_mqtt(args.host, args.port, args.user, args.password)
