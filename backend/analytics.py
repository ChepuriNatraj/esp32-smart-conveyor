import math
from collections import deque

SPEED_BIN_PCT = 20
LEARN_SAMPLES = 30
ANOMALY_Z = 3.5
ANOMALY_STRIKES = 5
LEARN_MAX_Z = 3.0
EWMA_ALPHA = 0.003
FLOORS = {"current": 0.05, "vib": 0.7}
SKIP_AFTER_START_S = 3.0
SEGMENT = 20
MIN_RISE_PER_SEGMENT = 1.0
LINEAR_RATIO = 0.95
ETA_CONFIRM = 8
TREND_GATE = 0.7
ETA_WARN_S = 300
Z_SMOOTH = 0.3
WATCH_Z = 2.0


class Baseline:
    def __init__(self):
        self.mean = 0.0
        self.var = 0.0
        self.n = 0

    def z(self, x, floor):
        std = max(math.sqrt(self.var), floor)
        return (x - self.mean) / std

    def learn(self, x):
        self.n += 1
        if self.n == 1:
            self.mean = x
            self.var = 0.0
            return
        alpha = max(EWMA_ALPHA, 1.0 / self.n)
        diff = x - self.mean
        self.mean += alpha * diff
        self.var = (1 - alpha) * (self.var + alpha * diff * diff)


class HealthMonitor:
    def __init__(self):
        self.baselines = {}
        self.strikes = {"current": 0, "vib": 0}
        self.smooth_z = {"current": 0.0, "vib": 0.0}
        self.temps = deque(maxlen=3 * SEGMENT)
        self.eta_strikes = 0
        self.run_since = None
        self.last = self.result("learning", 100, [], None, [])

    @staticmethod
    def result(status, score, anomalies, eta, watching):
        return {
            "status": status,
            "score": score,
            "anomalies": anomalies,
            "temp_eta_s": eta,
            "watching": watching,
        }

    def update(self, t, state, fault, speed, temp, current, vib, limits, bin_key=None):
        if state != "RUNNING":
            self.strikes = {"current": 0, "vib": 0}
            self.smooth_z = {"current": 0.0, "vib": 0.0}
            self.temps.clear()
            self.eta_strikes = 0
            self.run_since = None
            return self.last

        if self.run_since is None:
            self.run_since = t
        if t - self.run_since < SKIP_AFTER_START_S:
            return self.last

        if temp is not None:
            self.temps.append((t, temp))

        if bin_key is None:
            bin_key = int(speed // SPEED_BIN_PCT)
        penalties = 0.0
        anomalies = []
        watching = []
        learning = False

        for name, value in (("current", current), ("vib", vib)):
            if value is None:
                continue
            floor = FLOORS[name]
            base = self.baselines.setdefault((name, bin_key), Baseline())
            if base.n < LEARN_SAMPLES:
                base.learn(value)
                learning = True
                continue
            z = base.z(value, floor)
            self.smooth_z[name] += Z_SMOOTH * (z - self.smooth_z[name])
            if self.smooth_z[name] >= WATCH_Z:
                watching.append({"metric": name, "z": round(self.smooth_z[name], 1)})
            if z > ANOMALY_Z:
                self.strikes[name] += 1
            else:
                self.strikes[name] = 0
            if z < LEARN_MAX_Z:
                base.learn(value)
            if self.strikes[name] >= ANOMALY_STRIKES:
                label = "Motor current" if name == "current" else "Vibration"
                anomalies.append(
                    {
                        "metric": name,
                        "z": round(z, 1),
                        "message": "%s is %.1f sigma above its normal level at this speed" % (label, z),
                    }
                )
            penalties += min(40.0, max(0.0, self.smooth_z[name] - 1.5) * 10.0)

        limit_temp = limits.get("temp") if limits else None
        if temp is not None and limit_temp:
            ratio = temp / limit_temp
            if ratio > 0.8:
                penalties += min(30.0, (ratio - 0.8) / 0.2 * 30.0)

        eta = self.temp_eta(limit_temp, temp)
        if eta is not None and eta < ETA_WARN_S:
            anomalies.append(
                {
                    "metric": "temp",
                    "z": None,
                    "message": "Temperature keeps rising and will reach the limit in about %d s" % eta,
                }
            )
            penalties += 15.0

        score = int(max(0.0, min(100.0, 100.0 - penalties)))
        if learning and not anomalies:
            status = "learning"
        elif score >= 80:
            status = "healthy"
        elif score >= 50:
            status = "watch"
        else:
            status = "critical"
        if anomalies and status == "healthy":
            status = "watch"
        self.last = self.result(status, score, anomalies, eta, watching)
        return self.last

    def temp_eta(self, limit_temp, temp):
        if not limit_temp or temp is None or len(self.temps) < 3 * SEGMENT or temp < TREND_GATE * limit_temp:
            self.eta_strikes = 0
            return None
        points = list(self.temps)
        means = [sum(p[1] for p in points[i * SEGMENT:(i + 1) * SEGMENT]) / SEGMENT for i in range(3)]
        segment_s = (points[-1][0] - points[0][0]) / 3.0
        d1 = means[1] - means[0]
        d2 = means[2] - means[1]
        remaining = limit_temp - temp
        eta = None
        if remaining <= 0:
            eta = 0.0
        elif d2 >= MIN_RISE_PER_SEGMENT:
            ratio = d2 / d1 if d1 > 0 else 1.0
            if ratio >= LINEAR_RATIO:
                eta = remaining / d2 * segment_s
            else:
                room = 1.0 - remaining * (1.0 - ratio) / (d2 * ratio)
                if room > 0:
                    eta = math.log(room) / math.log(ratio) * segment_s
        if eta is None:
            self.eta_strikes = 0
            return None
        self.eta_strikes += 1
        return int(eta) if self.eta_strikes >= ETA_CONFIRM else None
