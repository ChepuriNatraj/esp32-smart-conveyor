import argparse
import json
import random
import threading
import time

TOPIC_TELEMETRY = "conveyor/telemetry"
TOPIC_EVENT = "conveyor/event"
TOPIC_STATUS = "conveyor/status"
TOPIC_CMD = "conveyor/cmd"
TOPIC_SIM_INJECT = "conveyor/sim/inject"

STARTUP_GRACE_S = 1.5
CURRENT_TRIP_S = 0.5
CURRENT_HARD_FACTOR = 1.5
VIB_TRIP_SAMPLES = 3
TEMP_RESET_MARGIN = 3.0
MIN_SPEED = 20
INJECT_KINDS = ("overtemp", "jam", "vibration", "wear", "estop", "clear")


class ConveyorSim:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = "STOPPED"
        self.fault = "NONE"
        self.speed = 60
        self.limits = {"temp": 45.0, "current": 1.5, "vib": 8.0}
        self.ambient = 27.0
        self.temp = 27.0
        self.hum = 55.0
        self.current = 0.0
        self.vib = 0.0
        self.count = 0
        self.estop = False
        self.mode = None
        self.wear = 0.0
        self.uptime = 0
        self.run_time = 0.0
        self.item_wait = 3.0
        self.over_current_for = 0.0
        self.vib_strikes = 0
        self.events = []

    def event(self, level, type_, message):
        self.events.append({"level": level, "type": type_, "message": message})

    def trip(self, fault, message):
        self.state = "FAULT"
        self.fault = fault
        self.over_current_for = 0.0
        self.vib_strikes = 0
        self.event("fault", fault, message)

    def handle_command(self, cmd):
        with self.lock:
            name = cmd.get("cmd")
            if name == "start":
                self.start()
            elif name == "stop":
                if self.state == "RUNNING":
                    self.state = "STOPPED"
                    self.event("info", "STOP", "Conveyor stopped")
            elif name == "speed":
                self.speed = max(MIN_SPEED, min(100, int(cmd.get("value", 60))))
                self.event("info", "SPEED", "Speed changed")
            elif name == "reset":
                self.reset()
            elif name == "limits":
                self.set_limits(cmd)
            elif name == "calibrate":
                if self.state == "RUNNING":
                    self.event("warning", "REJECTED", "Calibration needs the motor stopped")
                else:
                    self.event("info", "CALIBRATE", "Current sensor zero set to 2500 mV")

    def start(self):
        if self.state == "FAULT":
            self.event("warning", "REJECTED", "Start rejected: fault is latched, reset first")
        elif self.estop:
            self.event("warning", "REJECTED", "Start rejected: emergency stop is pressed")
        elif self.temp >= self.limits["temp"]:
            self.event("warning", "REJECTED", "Start rejected: temperature above limit")
        elif self.state != "RUNNING":
            self.state = "RUNNING"
            self.run_time = 0.0
            self.over_current_for = 0.0
            self.vib_strikes = 0
            self.event("info", "START", "Conveyor started")

    def reset(self):
        if self.estop:
            self.event("warning", "REJECTED", "Reset rejected: release the emergency stop first")
        elif self.fault == "OVERTEMP" and self.temp >= self.limits["temp"] - TEMP_RESET_MARGIN:
            self.event("warning", "REJECTED", "Reset rejected: motor still too hot")
        elif self.state == "FAULT":
            self.fault = "NONE"
            self.state = "STOPPED"
            self.event("info", "RESET", "Fault cleared, conveyor stopped and ready")

    def set_limits(self, cmd):
        ranges = {"temp": (30.0, 100.0), "current": (0.2, 5.0), "vib": (1.0, 50.0)}
        changed = False
        for key, (lo, hi) in ranges.items():
            value = cmd.get(key)
            if value is None or float(value) <= 0:
                continue
            value = float(value)
            if not lo <= value <= hi:
                self.event("warning", "REJECTED", "%s limit must be %g to %g" % (key, lo, hi))
                return
            self.limits[key] = value
            changed = True
        if changed:
            self.event("info", "LIMITS", "Safety limits updated")

    def inject(self, kind):
        with self.lock:
            if kind not in INJECT_KINDS:
                return
            if kind == "clear":
                self.mode = None
                self.wear = 0.0
                self.estop = False
                self.event("info", "SIM", "Simulated faults cleared")
            elif kind == "estop":
                self.estop = True
                if self.fault != "ESTOP":
                    self.trip("ESTOP", "Emergency stop pressed")
            else:
                self.mode = kind
                self.event("info", "SIM", "Injected simulated condition: %s" % kind)

    def step(self, dt=1.0):
        with self.lock:
            self.uptime += dt
            running = self.state == "RUNNING"
            if running:
                self.run_time += dt

            target = self.ambient
            if running:
                target += 0.12 * self.speed
            if self.mode == "overtemp" and running:
                target += 18.0
            heating = target > self.temp and self.mode != "overtemp"
            rate = 0.03 if heating else 0.02
            self.temp += (target - self.temp) * rate + random.gauss(0, 0.05)
            self.hum = 55.0 - (self.temp - 27.0) * 0.6 + random.gauss(0, 0.3)

            if self.mode == "wear" and running:
                self.wear = min(1.0, self.wear + 0.01)

            if running:
                base_current = 0.35 + 0.006 * self.speed
                base_vib = 1.0 + 0.04 * self.speed
                self.current = base_current * (1 + 0.9 * self.wear) + random.gauss(0, 0.03)
                self.vib = base_vib * (1 + 2.5 * self.wear) + random.gauss(0, 0.4)
                if self.run_time < 1.0:
                    self.current *= 2.0
                if self.mode == "jam":
                    self.current = 2.6 + random.gauss(0, 0.1)
                if self.mode == "vibration":
                    self.vib += 12.0
            else:
                self.current = abs(random.gauss(0.01, 0.005))
                self.vib = abs(random.gauss(0.2, 0.15))
            self.current = max(0.0, self.current)
            self.vib = max(0.0, self.vib)

            if running:
                self.item_wait -= dt
                if self.item_wait <= 0:
                    self.count += 1
                    self.item_wait = (3.0 * 60.0 / self.speed) * random.uniform(0.8, 1.25)

            self.check_safety(dt, running)
            return self.telemetry()

    def check_safety(self, dt, running):
        if self.estop and self.fault != "ESTOP":
            self.trip("ESTOP", "Emergency stop pressed")
            return
        if not running or self.run_time < STARTUP_GRACE_S:
            self.over_current_for = 0.0
            self.vib_strikes = 0
            return
        if self.current > self.limits["current"] * CURRENT_HARD_FACTOR:
            self.trip("OVERCURRENT", "Motor current far above limit, stall or jam")
            return
        if self.current > self.limits["current"]:
            self.over_current_for += dt
            if self.over_current_for >= CURRENT_TRIP_S:
                self.trip("OVERCURRENT", "Motor current above limit")
                return
        else:
            self.over_current_for = 0.0
        if self.temp >= self.limits["temp"]:
            self.trip("OVERTEMP", "Temperature reached the safety limit")
            return
        if self.vib > self.limits["vib"]:
            self.vib_strikes += 1
            if self.vib_strikes >= VIB_TRIP_SAMPLES:
                self.trip("VIBRATION", "Abnormal vibration for several seconds")
        else:
            self.vib_strikes = 0

    def telemetry(self):
        return {
            "state": self.state,
            "fault": self.fault,
            "speed": self.speed,
            "temp": round(self.temp, 1),
            "hum": round(self.hum, 1),
            "current": round(self.current, 3),
            "vib": round(self.vib, 1),
            "count": self.count,
            "estop": self.estop,
            "rssi": -52 + random.randint(-3, 3),
            "uptime": int(self.uptime),
            "limits": dict(self.limits),
        }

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
            sim.handle_command(data)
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
