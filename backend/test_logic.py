import os
import random
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import json
import queue
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import ai
from ai import AiAdvisor, AiError, GeminiClient, parse_alert
from analytics import HealthMonitor
from app import Hub, normalize_motors, validate_command
from simulator import ConveyorSim
from storage import Storage
from trend import summarize

TMP_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tmp")


def run(sim, monitor, seconds, start_t=0.0):
    t = start_t
    log = []
    for _ in range(seconds):
        t += 1.0
        tel = sim.step(1.0)
        health = monitor.update(
            t, tel["state"], tel["fault"], tel["speed"], tel["temp"], tel["current"], tel["vib"], tel["limits"]
        )
        log.append((t, tel, health))
    return t, log


class SafetyLogic(unittest.TestCase):
    def setUp(self):
        random.seed(7)
        self.sim = ConveyorSim()
        self.monitor = HealthMonitor()

    def test_start_runs_and_counts_items(self):
        self.sim.handle_command({"cmd": "start"})
        _, log = run(self.sim, self.monitor, 60)
        self.assertEqual(log[-1][1]["state"], "RUNNING")
        self.assertGreater(log[-1][1]["count"], 5)

    def test_overtemp_trips_and_latches(self):
        self.sim.handle_command({"cmd": "start"})
        run(self.sim, self.monitor, 10)
        self.sim.inject("overtemp")
        _, log = run(self.sim, self.monitor, 120)
        states = [tel["state"] for _, tel, _ in log]
        self.assertIn("FAULT", states)
        first = states.index("FAULT")
        self.assertEqual(log[first][1]["fault"], "OVERTEMP")
        self.assertLess(log[first][1]["temp"] - self.sim.limits["temp"], 1.5)
        self.assertTrue(all(s == "FAULT" for s in states[first:]))

    def test_reset_rejected_while_hot_then_accepted_when_cool(self):
        self.sim.handle_command({"cmd": "start"})
        self.sim.inject("overtemp")
        for _ in range(300):
            self.sim.step(1.0)
            if self.sim.state == "FAULT":
                break
        self.assertEqual(self.sim.state, "FAULT")
        self.assertEqual(self.sim.fault, "OVERTEMP")
        self.sim.inject("clear")
        self.sim.handle_command({"cmd": "reset"})
        self.assertEqual(self.sim.state, "FAULT")
        for _ in range(300):
            self.sim.step(1.0)
        self.sim.handle_command({"cmd": "reset"})
        self.assertEqual(self.sim.state, "STOPPED")

    def test_start_rejected_while_fault_latched(self):
        self.sim.inject("estop")
        self.sim.handle_command({"cmd": "start"})
        self.assertEqual(self.sim.state, "FAULT")
        self.assertEqual(self.sim.fault, "ESTOP")

    def test_estop_must_be_released_before_reset(self):
        self.sim.inject("estop")
        self.sim.handle_command({"cmd": "reset"})
        self.assertEqual(self.sim.state, "FAULT")
        self.sim.inject("clear")
        self.sim.handle_command({"cmd": "reset"})
        self.assertEqual(self.sim.state, "STOPPED")

    def test_jam_trips_overcurrent_immediately(self):
        self.sim.handle_command({"cmd": "start"})
        run(self.sim, self.monitor, 5)
        self.sim.inject("jam")
        _, log = run(self.sim, self.monitor, 5)
        self.assertEqual(log[1][1]["fault"], "OVERCURRENT")

    def test_vibration_needs_several_samples(self):
        self.sim.handle_command({"cmd": "start"})
        run(self.sim, self.monitor, 5)
        self.sim.inject("vibration")
        _, log = run(self.sim, self.monitor, 6)
        states = [tel["state"] for _, tel, _ in log]
        self.assertEqual(states[0], "RUNNING")
        self.assertEqual(states[-1], "FAULT")
        self.assertEqual(log[-1][1]["fault"], "VIBRATION")

    def test_limits_are_validated(self):
        self.sim.handle_command({"cmd": "limits", "temp": 500})
        self.assertEqual(self.sim.limits["temp"], 45.0)
        self.sim.handle_command({"cmd": "limits", "temp": 50})
        self.assertEqual(self.sim.limits["temp"], 50.0)

    def test_out_of_range_speed_is_rejected_not_clamped(self):
        ack = self.sim.handle_command({"cmd": "speed", "value": 5, "cid": 1})
        self.assertFalse(ack["ok"])
        self.assertEqual(self.sim.speed, 60)
        ack = self.sim.handle_command({"cmd": "speed", "value": 500, "cid": 2})
        self.assertFalse(ack["ok"])
        self.assertEqual(self.sim.speed, 60)
        ack = self.sim.handle_command({"cmd": "speed", "value": 100, "cid": 3})
        self.assertTrue(ack["ok"])
        self.assertEqual(self.sim.speed, 100)


class Analytics(unittest.TestCase):
    def setUp(self):
        random.seed(11)
        self.sim = ConveyorSim()
        self.monitor = HealthMonitor()

    def test_normal_run_has_no_false_alarms(self):
        for speed in (60, 100):
            sim = ConveyorSim()
            monitor = HealthMonitor()
            sim.handle_command({"cmd": "speed", "value": speed})
            sim.handle_command({"cmd": "start"})
            _, log = run(sim, monitor, 240)
            self.assertTrue(all(sim_tel["state"] == "RUNNING" for _, sim_tel, _ in log))
            self.assertEqual([h for _, _, h in log if h["anomalies"]], [])
            self.assertEqual(log[-1][2]["status"], "healthy")

    def test_bearing_wear_is_flagged_before_the_trip(self):
        self.sim.handle_command({"cmd": "start"})
        t, _ = run(self.sim, self.monitor, 45)
        self.sim.inject("wear")
        _, log = run(self.sim, self.monitor, 120, start_t=t)
        first_warning = next(i for i, (_, _, h) in enumerate(log) if h["anomalies"])
        first_trip = next(i for i, (_, tel, _) in enumerate(log) if tel["state"] == "FAULT")
        self.assertGreater(first_trip - first_warning, 5)

    def test_slow_overheat_gives_a_countdown_before_the_trip(self):
        self.sim.handle_command({"cmd": "start"})
        t, _ = run(self.sim, self.monitor, 60)
        self.sim.inject("overtemp")
        _, log = run(self.sim, self.monitor, 120, start_t=t)
        first_eta = next(i for i, (_, _, h) in enumerate(log) if h["temp_eta_s"] is not None)
        first_trip = next(i for i, (_, tel, _) in enumerate(log) if tel["state"] == "FAULT")
        self.assertGreater(first_trip - first_eta, 5)


class CommandValidation(unittest.TestCase):
    def test_accepts_known_commands(self):
        for name in ("start", "stop", "reset", "calibrate"):
            payload, error = validate_command({"cmd": name})
            self.assertIsNone(error)
            self.assertEqual(payload, {"cmd": name})

    def test_rejects_bad_input(self):
        self.assertIsNotNone(validate_command({"cmd": "explode"})[1])
        self.assertIsNotNone(validate_command({"cmd": "speed", "value": 5})[1])
        self.assertIsNotNone(validate_command({"cmd": "speed", "value": "fast"})[1])
        self.assertIsNotNone(validate_command({"cmd": "limits"})[1])
        self.assertIsNotNone(validate_command({"cmd": "limits", "temp": 500})[1])

    def test_limits_payload_only_has_given_keys(self):
        payload, error = validate_command({"cmd": "limits", "temp": "50", "current": ""})
        self.assertIsNone(error)
        self.assertEqual(payload, {"cmd": "limits", "temp": 50.0})


class StorageTests(unittest.TestCase):
    def test_production_buckets_and_counters(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TMP_ROOT) as folder:
            store = Storage(os.path.join(folder, "t.db"))
            now = time.time()
            store.add_production(now, 5)
            store.add_production(now, 3)
            store.add_production(now, 0)
            data = store.production(12)
            self.assertEqual(len(data["hours"]), 12)
            self.assertEqual(data["hours"][-1]["items"], 8)
            self.assertEqual(data["today"], 8)
            self.assertEqual(data["shift"], 8)
            event_id = store.add_event(now, "fault", "OVERTEMP", "hot")
            store.add_event(now, "info", "START", "go")
            self.assertEqual(len(store.events(10)), 2)
            self.assertEqual([e["id"] for e in store.events(10, faults_only=True)], [event_id])
            store.insert_reading(now, "RUNNING", 60, 30.0, 0.7, 3.0, 8)
            self.assertEqual(len(store.history(5)), 1)


class LocalProductionHours(unittest.TestCase):
    def assert_kolkata_boundary(self, hour):
        local_tz = ZoneInfo("Asia/Kolkata")
        boundary = datetime(2026, 1, 15, hour, tzinfo=local_tz)
        previous_hour = boundary - timedelta(hours=1)
        now = boundary + timedelta(minutes=20)
        # Mock local clock conversion as well as "now", without changing host TZ.
        with patch("storage.datetime", wraps=datetime) as clock, patch(
            "storage.time.time", return_value=now.timestamp()
        ), tempfile.TemporaryDirectory() as folder:
            clock.now.return_value = now
            clock.fromtimestamp.side_effect = lambda ts: datetime.fromtimestamp(ts, local_tz)
            store = Storage(os.path.join(folder, "t.db"))
            self.addCleanup(store.db.close)
            store.add_production((previous_hour + timedelta(minutes=10)).timestamp(), 7)
            store.add_production((boundary + timedelta(minutes=10)).timestamp(), 5)
            data = store.production(2)

        self.assertEqual(data["today"], 5 if hour == 0 else 12)
        self.assertEqual(data["shift"], 12 if hour == 0 else 5)
        expected_shift = boundary if hour else (boundary - timedelta(days=1)).replace(hour=22)
        self.assertEqual(data["shift_start"], int(expected_shift.timestamp()))
        self.assertEqual(data["hours"], [
            {"hour_ts": int(previous_hour.timestamp()), "items": 7},
            {"hour_ts": int(boundary.timestamp()), "items": 5},
        ])

    def test_kolkata_midnight_keeps_first_ten_minutes_in_today(self):
        self.assert_kolkata_boundary(0)

    def test_kolkata_0600_shift_keeps_first_ten_minutes(self):
        self.assert_kolkata_boundary(6)

    def test_kolkata_1400_shift_keeps_first_ten_minutes(self):
        self.assert_kolkata_boundary(14)

    def test_kolkata_2200_shift_keeps_first_ten_minutes(self):
        self.assert_kolkata_boundary(22)


class TwoMotorLogic(unittest.TestCase):
    def setUp(self):
        random.seed(5)
        self.sim = ConveyorSim()

    def motors(self):
        return self.sim.telemetry()["motors"]

    def test_motors_start_stop_and_set_speed_independently(self):
        self.sim.handle_command({"cmd": "start", "motor": 1})
        self.sim.handle_command({"cmd": "speed", "motor": 2, "value": 80})
        states = [m["state"] for m in self.motors()]
        self.assertEqual(states, ["RUNNING", "STOPPED"])
        self.assertEqual([m["speed"] for m in self.motors()], [60, 80])
        self.sim.handle_command({"cmd": "start", "motor": 2})
        self.sim.handle_command({"cmd": "speed", "motor": 1, "value": 40})
        self.assertEqual([m["speed"] for m in self.motors()], [40, 80])
        self.sim.handle_command({"cmd": "stop", "motor": 1})
        self.assertEqual([m["state"] for m in self.motors()], ["STOPPED", "RUNNING"])

    def test_speed_change_is_acknowledged_and_visible_in_telemetry(self):
        self.sim.handle_command({"cmd": "start"})
        self.sim.handle_command({"cmd": "speed", "value": 40})
        ack = self.sim.handle_command({"cmd": "speed", "value": 70, "cid": 99})
        self.assertEqual((ack["cid"], ack["ok"]), (99, True))
        tel = self.sim.step(1.0)
        self.assertEqual([m["speed"] for m in tel["motors"]], [70, 70])
        self.assertEqual([m["duty"] for m in tel["motors"]], [70, 70])

    def test_unknown_motor_is_rejected(self):
        ack = self.sim.handle_command({"cmd": "start", "motor": 3, "cid": 4})
        self.assertFalse(ack["ok"])
        self.assertEqual(self.sim.state, "STOPPED")

    def test_jam_on_motor_two_stops_both_and_names_the_motor(self):
        self.sim.handle_command({"cmd": "start"})
        for _ in range(5):
            self.sim.step(1.0)
        self.sim.inject("jam2")
        tel = None
        for _ in range(4):
            tel = self.sim.step(1.0)
        self.assertEqual(tel["state"], "FAULT")
        self.assertEqual(tel["fault"], "OVERCURRENT")
        self.assertEqual(tel["fault_motor"], 2)
        self.assertEqual([m["state"] for m in tel["motors"]], ["FAULT", "FAULT"])
        self.assertEqual([m["duty"] for m in tel["motors"]], [0, 0])

    def test_motor_one_current_is_independent_of_motor_two(self):
        self.sim.handle_command({"cmd": "start", "motor": 1})
        for _ in range(5):
            tel = self.sim.step(1.0)
        self.assertGreater(tel["motors"][0]["current"], 0.2)
        self.assertLess(tel["motors"][1]["current"], 0.1)
        self.assertAlmostEqual(tel["current"], sum(m["current"] for m in tel["motors"]), places=2)

    def test_fault_latches_start_is_refused_and_reset_stops_both(self):
        self.sim.handle_command({"cmd": "start"})
        for _ in range(3):
            self.sim.step(1.0)
        self.sim.inject("estop")
        self.assertEqual(self.sim.state, "FAULT")
        ack = self.sim.handle_command({"cmd": "start", "motor": 1, "cid": 8})
        self.assertFalse(ack["ok"])
        self.sim.inject("clear")
        ack = self.sim.handle_command({"cmd": "reset", "cid": 9})
        self.assertTrue(ack["ok"])
        self.assertEqual(self.sim.state, "STOPPED")
        self.assertEqual([m["state"] for m in self.motors()], ["STOPPED", "STOPPED"])

    def test_fault_survives_a_controller_restart_and_count_restarts(self):
        self.sim.handle_command({"cmd": "start"})
        for _ in range(20):
            self.sim.step(1.0)
        self.sim.inject("vibration")
        for _ in range(6):
            self.sim.step(1.0)
        self.assertEqual(self.sim.state, "FAULT")
        before = self.sim.boot
        self.sim.inject("reboot")
        self.assertEqual(self.sim.boot, before + 1)
        self.assertEqual(self.sim.count, 0)
        self.assertEqual(self.sim.state, "FAULT")

    def test_current_limit_cannot_exceed_driver_rating(self):
        ack = self.sim.handle_command({"cmd": "limits", "current": 3.0, "cid": 5})
        self.assertFalse(ack["ok"])
        self.assertEqual(self.sim.limits["current"], 1.0)
        payload, error = validate_command({"cmd": "limits", "current": 3.0})
        self.assertIsNotNone(error)


class CommandValidationMotors(unittest.TestCase):
    def test_motor_field_is_validated_and_passed_through(self):
        payload, error = validate_command({"cmd": "speed", "value": 70, "motor": 2})
        self.assertIsNone(error)
        self.assertEqual(payload, {"cmd": "speed", "value": 70, "motor": 2})
        payload, error = validate_command({"cmd": "start", "motor": "1"})
        self.assertEqual(payload, {"cmd": "start", "motor": 1})
        self.assertIsNotNone(validate_command({"cmd": "stop", "motor": 3})[1])
        self.assertIsNotNone(validate_command({"cmd": "stop", "motor": "x"})[1])
        payload, _ = validate_command({"cmd": "start", "motor": 0})
        self.assertEqual(payload, {"cmd": "start"})


def make_hub(folder, name="h.db"):
    return Hub(Storage(os.path.join(folder, name)), "mqtt", False, "1234")


def telemetry(count, boot=1, uptime=10, state="STOPPED", motors=None):
    return {
        "state": state,
        "fault": "NONE",
        "speed": 60,
        "temp": 28.0,
        "current": 0.0,
        "vib": 0.0,
        "count": count,
        "boot": boot,
        "uptime": uptime,
        "limits": {"temp": 45.0, "current": 1.0, "vib": 8.0},
        "motors": motors
        or [
            {"id": 1, "state": state, "speed": 60, "duty": 0, "current": 0.0, "sensor_ok": True},
            {"id": 2, "state": state, "speed": 60, "duty": 0, "current": 0.0, "sensor_ok": True},
        ],
    }


class ProductCounting(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.dir = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        self.addCleanup(self.dir.cleanup)

    def test_total_survives_controller_restart(self):
        hub = make_hub(self.dir.name)
        hub.on_telemetry(telemetry(0))
        hub.on_telemetry(telemetry(5))
        self.assertEqual(hub.total, 5)
        hub.on_telemetry(telemetry(2, boot=2, uptime=3))
        self.assertEqual(hub.total, 7)
        hub.on_telemetry(telemetry(4, boot=2, uptime=5))
        self.assertEqual(hub.total, 9)

    def test_restart_is_detected_even_when_new_count_is_higher(self):
        hub = make_hub(self.dir.name)
        hub.on_telemetry(telemetry(3, boot=1))
        hub.on_telemetry(telemetry(10, boot=2, uptime=30))
        self.assertEqual(hub.total, 10)

    def test_total_and_items_counted_while_backend_was_down_survive_a_backend_restart(self):
        first = make_hub(self.dir.name)
        first.on_telemetry(telemetry(0))
        first.on_telemetry(telemetry(6))
        first.storage.db.close()
        second = make_hub(self.dir.name)
        self.assertEqual(second.total, 6)
        second.on_telemetry(telemetry(9))
        self.assertEqual(second.total, 9)
        self.assertEqual(second.storage.production(1)["today"], 9)

    def test_legacy_controller_without_boot_id_still_handles_reset(self):
        hub = make_hub(self.dir.name)
        legacy = telemetry(0)
        del legacy["boot"]
        hub.on_telemetry(legacy)
        legacy = dict(legacy, count=8, uptime=20)
        hub.on_telemetry(legacy)
        legacy = dict(legacy, count=1, uptime=2)
        hub.on_telemetry(legacy)
        self.assertEqual(hub.total, 9)

    def test_per_motor_data_reaches_telemetry_history_and_health(self):
        hub = make_hub(self.dir.name)
        motors = [
            {"id": 1, "state": "RUNNING", "speed": 60, "duty": 60, "current": 0.5, "sensor_ok": True},
            {"id": 2, "state": "RUNNING", "speed": 80, "duty": 80, "current": 0.6, "sensor_ok": True},
        ]
        hub.on_telemetry(telemetry(0, state="RUNNING", motors=motors))
        latest = hub.latest
        self.assertEqual(len(latest["motors"]), 2)
        self.assertIn("health", latest["motors"][1])
        rows = hub.storage.history(5)
        self.assertEqual((rows[-1]["current1"], rows[-1]["current2"], rows[-1]["speed2"]), (0.5, 0.6, 80))

    def test_single_motor_payload_is_still_accepted(self):
        motors = normalize_motors({"state": "RUNNING", "speed": 50, "current": 0.4})
        self.assertEqual(len(motors), 1)
        self.assertEqual(motors[0]["current"], 0.4)


class CommandAcknowledgement(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.dir = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        self.addCleanup(self.dir.cleanup)
        self.hub = make_hub(self.dir.name)
        self.q = queue.Queue()
        self.hub.subscribe(self.q)

    def drain(self):
        out = []
        while not self.q.empty():
            out.append(self.q.get_nowait())
        return out

    def test_ack_is_forwarded_once_with_the_tracked_command(self):
        payload = {"cmd": "speed", "value": 70, "motor": 1, "cid": 41}
        self.hub.track_command(payload)
        self.hub.on_ack({"cid": 41, "ok": True, "reason": "speed applied"})
        self.hub.on_ack({"cid": 41, "ok": True, "reason": "speed applied"})
        messages = [m for m in self.drain() if m.startswith("event: ack")]
        self.assertEqual(len(messages), 1)
        body = json.loads(messages[0].split("data: ", 1)[1])
        self.assertEqual((body["cid"], body["value"], body["motor"], body["ok"]), (41, 70, 1, True))

    def test_unconfirmed_command_times_out_and_is_logged(self):
        self.hub.track_command({"cmd": "start", "cid": 7})
        self.hub.pending[7]["ts"] -= 30
        self.hub.expire_commands()
        messages = self.drain()
        acks = [m for m in messages if m.startswith("event: ack")]
        self.assertEqual(len(acks), 1)
        self.assertIn('"timeout": true', acks[0])
        self.assertEqual(self.hub.storage.events(5)[0]["type"], "NOACK")

    def test_simulation_command_round_trip_returns_ack_and_fresh_telemetry(self):
        hub = Hub(Storage(os.path.join(self.dir.name, "s.db")), "simulation", True, "1234")
        hub.sim = ConveyorSim()
        hub.set_mqtt_connected(True)
        hub.on_telemetry(hub.sim.step(1.0))
        q = queue.Queue()
        hub.subscribe(q)
        payload = {"cmd": "speed", "value": 70, "motor": 2, "cid": hub.next_cid()}
        hub.track_command(payload)
        self.assertTrue(hub.send_command(payload))
        kinds = []
        while not q.empty():
            kinds.append(q.get_nowait().split("\n", 1)[0])
        self.assertIn("event: ack", kinds)
        self.assertIn("event: telemetry", kinds)
        self.assertEqual(hub.latest["motors"][1]["speed"], 70)


class OldDatabaseMigration(unittest.TestCase):
    def test_old_readings_table_gains_motor_columns_and_keeps_rows(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TMP_ROOT) as folder:
            path = os.path.join(folder, "old.db")
            db = sqlite3.connect(path)
            db.execute(
                "CREATE TABLE readings (ts REAL NOT NULL, state TEXT, speed INTEGER, temp REAL, current REAL, vib REAL, total INTEGER)"
            )
            db.execute("INSERT INTO readings VALUES (?,?,?,?,?,?,?)", (time.time(), "RUNNING", 60, 30.0, 0.7, 3.0, 4))
            db.commit()
            db.close()
            store = Storage(path)
            self.addCleanup(store.db.close)
            store.insert_reading(time.time(), "RUNNING", 60, 30.0, 0.7, 3.0, 5, {"current1": 0.3, "current2": 0.4})
            rows = store.history(5)
            self.assertEqual(len(rows), 2)
            self.assertIsNone(rows[0]["current1"])
            self.assertEqual(rows[1]["current2"], 0.4)


class TrendSummary(unittest.TestCase):
    def rows(self, current_end, vib_end, speed_changes=False):
        out = []
        for i in range(60):
            frac = i / 59.0
            out.append(
                {
                    "ts": 1000.0 + i * 5,
                    "state": "RUNNING",
                    "speed1": 60,
                    "speed2": 60 if not speed_changes or i < 30 else 80,
                    "temp": 30.0,
                    "vib": 3.0 + (vib_end - 3.0) * frac,
                    "current": 1.0,
                    "current1": 0.5 + (current_end - 0.5) * frac,
                    "current2": 0.5,
                }
            )
        return out

    def test_steady_rise_is_reported_as_rising_and_flat_as_flat(self):
        summary = summarize(self.rows(0.8, 6.0))
        self.assertEqual(summary["series"]["current_motor1"]["trend"], "rising")
        self.assertEqual(summary["series"]["vib"]["trend"], "rising")
        self.assertEqual(summary["series"]["current_motor2"]["trend"], "flat or noisy")
        self.assertFalse(summary["speed_changed_in_window"])

    def test_speed_changes_are_flagged_and_short_series_are_unclear(self):
        self.assertTrue(summarize(self.rows(0.5, 3.0, speed_changes=True))["speed_changed_in_window"])
        short = summarize(self.rows(0.8, 6.0)[:5])
        self.assertEqual(short["series"]["vib"]["trend"], "insufficient data")


GOOD_ANSWER = {
    "severity": "warning",
    "headline": "Motor 1 current and vibration rising together",
    "summary": "Both are climbing.",
    "trend_assessment": "Steady rise over 20 minutes.",
    "possible_causes": [{"cause": "Bearing wear", "likelihood": "high", "evidence": "current and vibration rise together"}],
    "recommended_actions": ["Inspect the motor 1 bearing"],
    "confidence": "medium",
}


class FakeClient:
    model = "fake-model"

    def __init__(self, outcome):
        self.outcome = outcome
        self.prompts = []

    def generate(self, system, prompt):
        self.prompts.append((system, prompt))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class GeminiAdvisor(unittest.TestCase):
    def setUp(self):
        os.makedirs(TMP_ROOT, exist_ok=True)
        self.dir = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        self.addCleanup(self.dir.cleanup)
        self.store = Storage(os.path.join(self.dir.name, "ai.db"))
        self.addCleanup(self.store.db.close)
        self.seen = []

    def advisor(self, outcome, state="RUNNING"):
        client = FakeClient(outcome)
        adv = AiAdvisor(
            self.store, lambda: {"conveyor": {"state": state}}, self.seen.append, client, interval_s=1, min_gap_s=0
        )
        return adv, client

    def test_parse_alert_cleans_and_bounds_the_model_output(self):
        fenced = "```json\n" + json.dumps(dict(GOOD_ANSWER, severity="URGENT", confidence="certain")) + "\n```"
        alert = parse_alert(fenced)
        self.assertEqual(alert["severity"], "info")
        self.assertEqual(alert["confidence"], "low")
        self.assertEqual(alert["possible_causes"][0]["likelihood"], "high")
        long = parse_alert(json.dumps(dict(GOOD_ANSWER, headline="x" * 500)))
        self.assertLessEqual(len(long["headline"]), 120)
        with self.assertRaises(AiError):
            parse_alert("not json at all")
        with self.assertRaises(AiError):
            parse_alert("[1, 2]")

    def test_successful_analysis_is_stored_and_published(self):
        adv, client = self.advisor(json.dumps(GOOD_ANSWER))
        alert = adv.run_once("health: watch")
        self.assertEqual(alert["severity"], "warning")
        self.assertEqual(self.seen[0]["id"], self.store.ai_alerts(1)[0]["id"])
        self.assertEqual(self.store.ai_alerts(1)[0]["body"]["possible_causes"][0]["cause"], "Bearing wear")
        self.assertIn("Machine data", client.prompts[0][1])
        self.assertTrue(adv.status()["last_ok"])

    def test_periodic_analysis_is_skipped_while_the_conveyor_is_not_running(self):
        adv, client = self.advisor(json.dumps(GOOD_ANSWER), state="STOPPED")
        now = time.time()
        adv.next_periodic = now
        self.assertIsNone(adv.step(now))
        self.assertEqual(client.prompts, [])
        self.assertGreater(adv.next_periodic, now)
        adv.queue_request("fault: OVERCURRENT", False)
        self.assertIsNotNone(adv.step(now + 1))

    def test_event_trigger_inside_the_gap_is_deferred_not_dropped(self):
        client = FakeClient(json.dumps(GOOD_ANSWER))
        adv = AiAdvisor(self.store, lambda: {"conveyor": {"state": "FAULT"}}, self.seen.append, client, interval_s=300, min_gap_s=60)
        base = time.time()
        adv.queue_request("health: watch", False)
        self.assertIsNotNone(adv.step(base))
        adv.queue_request("fault: OVERCURRENT", False)
        self.assertIsNone(adv.step(base + 10))
        self.assertEqual(len(client.prompts), 1)
        self.assertEqual(adv.status()["queued"], "fault: OVERCURRENT")
        alert = adv.step(base + 61)
        self.assertEqual(alert["trigger"], "fault: OVERCURRENT")
        self.assertEqual(len(client.prompts), 2)
        self.assertIsNone(adv.status()["queued"])

    def test_manual_request_uses_the_short_gap_and_wins_priority(self):
        client = FakeClient(json.dumps(GOOD_ANSWER))
        adv = AiAdvisor(self.store, lambda: {"conveyor": {"state": "RUNNING"}}, self.seen.append, client, interval_s=300, min_gap_s=60)
        base = time.time()
        adv.queue_request("health: watch", False)
        adv.step(base)
        adv.queue_request("health: watch", False)
        adv.queue_request("manual", True)
        adv.queue_request("health: watch", False)
        self.assertEqual(adv.pending[0], "manual")
        self.assertIsNone(adv.step(base + 5))
        self.assertEqual(adv.step(base + 11)["trigger"], "manual")

    def test_failure_is_reported_without_raising_and_rate_limit_backs_off(self):
        adv, client = self.advisor(AiError("Gemini HTTP 429 quota", status=429))
        base = time.time()
        adv.queue_request("manual", True)
        self.assertIsNone(adv.step(base))
        status = adv.status()
        self.assertIn("429", status["last_error"]["message"])
        self.assertIsNotNone(status["backoff_until"])
        adv.queue_request("health: watch", False)
        self.assertIsNone(adv.step(base + 5))
        self.assertEqual(len(client.prompts), 1)
        self.assertEqual(adv.status()["queued"], "health: watch")
        self.assertEqual(self.store.ai_alerts(5), [])

    def test_bad_model_answer_becomes_an_error_not_an_alert(self):
        adv, _ = self.advisor("sorry, I cannot help")
        self.assertIsNone(adv.run_once("manual", manual=True))
        self.assertIn("valid JSON", adv.status()["last_error"]["message"])

    def test_no_key_means_disabled_and_nothing_is_queued(self):
        self.assertIsNone(ai.client_from_env({}))
        adv = AiAdvisor(self.store, dict, self.seen.append, None)
        self.assertFalse(adv.enabled)
        self.assertFalse(adv.trigger("manual"))

    def test_advisor_has_no_path_to_the_motors(self):
        with open(ai.__file__, encoding="utf-8") as handle:
            source = handle.read()
        for word in ("send_command", "publish", "mqtt", "TOPIC_CMD"):
            self.assertNotIn(word, source)

    def test_hub_context_has_what_gemini_needs_and_no_secrets(self):
        hub = make_hub(self.dir.name, "ctx.db")
        motors = [
            {"id": 1, "state": "RUNNING", "speed": 60, "duty": 60, "current": 0.5, "sensor_ok": True},
            {"id": 2, "state": "RUNNING", "speed": 60, "duty": 60, "current": 0.5, "sensor_ok": True},
        ]
        hub.on_telemetry(telemetry(0, state="RUNNING", motors=motors))
        context = hub.ai_context()
        for key in ("conveyor", "limits", "latest", "predictive_maintenance", "trends", "recent_events", "production"):
            self.assertIn(key, context)
        self.assertEqual(len(context["latest"]["motors"]), 2)
        text = json.dumps(context)
        self.assertNotIn("1234", text)


class FakeGemini(BaseHTTPRequestHandler):
    seen = {}

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        FakeGemini.seen = {
            "path": self.path,
            "key": self.headers.get("x-goog-api-key"),
            "body": json.loads(self.rfile.read(length).decode()),
        }
        answer = {"candidates": [{"content": {"parts": [{"text": json.dumps(GOOD_ANSWER)}]}}]}
        if self.path.endswith("strict:generateContent") and "responseMimeType" in FakeGemini.seen["body"]["generationConfig"]:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": "Unknown name responseMimeType"}}).encode())
            return
        if self.path.endswith("missing:generateContent"):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": "model not found"}}).encode())
            return
        data = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        return


class GeminiHttpClient(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), FakeGemini)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def test_request_shape_and_response_parsing(self):
        client = GeminiClient("secret-key", "some-model", self.base, timeout=5)
        alert = parse_alert(client.generate("system text", "user text"))
        self.assertEqual(alert["headline"], GOOD_ANSWER["headline"])
        seen = FakeGemini.seen
        self.assertEqual(seen["path"], "/v1beta/models/some-model:generateContent")
        self.assertEqual(seen["key"], "secret-key")
        self.assertNotIn("secret-key", seen["path"])
        self.assertEqual(seen["body"]["systemInstruction"]["parts"][0]["text"], "system text")
        self.assertEqual(seen["body"]["generationConfig"]["responseMimeType"], "application/json")

    def test_client_retries_without_json_mode_when_the_field_is_rejected(self):
        client = GeminiClient("k", "strict", self.base, timeout=5)
        alert = parse_alert(client.generate("s", "u"))
        self.assertEqual(alert["severity"], "warning")
        self.assertFalse(client.json_mode)
        self.assertNotIn("responseMimeType", FakeGemini.seen["body"]["generationConfig"])
        parse_alert(client.generate("s", "u"))

    def test_http_error_and_unreachable_server_become_ai_errors(self):
        client = GeminiClient("k", "missing", self.base, timeout=5)
        with self.assertRaises(AiError) as caught:
            client.generate("s", "u")
        self.assertEqual(caught.exception.status, 404)
        self.assertIn("model not found", str(caught.exception))
        dead = GeminiClient("k", "m", "http://127.0.0.1:1", timeout=2)
        with self.assertRaises(AiError):
            dead.generate("s", "u")


if __name__ == "__main__":
    unittest.main()
