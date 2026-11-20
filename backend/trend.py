SERIES = (
    ("temp", "temp"),
    ("vib", "vib"),
    ("current_total", "current"),
    ("current_motor1", "current1"),
    ("current_motor2", "current2"),
)
MIN_SAMPLES = 12
RISING_R2 = 0.6
RISING_PCT = 10.0
FALLING_PCT = -10.0


def linear_fit(points):
    n = len(points)
    if n < 2:
        return 0.0, 0.0
    mean_t = sum(p[0] for p in points) / n
    mean_v = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mean_t) ** 2 for p in points)
    sxy = sum((p[0] - mean_t) * (p[1] - mean_v) for p in points)
    syy = sum((p[1] - mean_v) ** 2 for p in points)
    if sxx <= 0:
        return 0.0, 0.0
    slope = sxy / sxx
    r2 = (sxy * sxy) / (sxx * syy) if syy > 0 else 0.0
    return slope, r2


def series_stats(points):
    n = len(points)
    if n < MIN_SAMPLES:
        return {"samples": n, "trend": "insufficient data"}
    third = max(1, n // 3)
    first = sum(p[1] for p in points[:third]) / third
    last = sum(p[1] for p in points[-third:]) / third
    slope, r2 = linear_fit(points)
    base = abs(first) if abs(first) > 1e-6 else 1e-6
    change_pct = (last - first) / base * 100.0
    if r2 >= RISING_R2 and change_pct >= RISING_PCT:
        trend = "rising"
    elif r2 >= RISING_R2 and change_pct <= FALLING_PCT:
        trend = "falling"
    else:
        trend = "flat or noisy"
    values = [p[1] for p in points]
    return {
        "samples": n,
        "trend": trend,
        "start_mean": round(first, 3),
        "end_mean": round(last, 3),
        "change_pct": round(change_pct, 1),
        "slope_per_10min": round(slope * 600.0, 3),
        "r2": round(r2, 2),
        "min": round(min(values), 3),
        "max": round(max(values), 3),
    }


def summarize(rows):
    running = [r for r in rows if r.get("state") == "RUNNING"]
    out = {"samples_total": len(rows), "samples_running": len(running), "series": {}}
    if running:
        span = running[-1]["ts"] - running[0]["ts"]
        out["running_span_minutes"] = round(span / 60.0, 1)
    speeds = {}
    for key in ("speed1", "speed2"):
        vals = [r[key] for r in running if r.get(key) is not None]
        if vals:
            speeds[key] = (min(vals), max(vals))
    out["speed_ranges"] = {k: list(v) for k, v in speeds.items()}
    out["speed_changed_in_window"] = any(lo != hi for lo, hi in speeds.values())
    for name, key in SERIES:
        points = [(r["ts"], r[key]) for r in running if r.get(key) is not None]
        out["series"][name] = series_stats(points)
    return out
