import os
import random
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from analytics import HealthMonitor
from app import validate_command
from simulator import ConveyorSim
from storage import Storage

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

    def test_speed_is_clamped(self):
        self.sim.handle_command({"cmd": "speed", "value": 5})
        self.assertEqual(self.sim.speed, 20)
        self.sim.handle_command({"cmd": "speed", "value": 500})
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


if __name__ == "__main__":
    unittest.main()
