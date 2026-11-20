import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    ts REAL NOT NULL,
    state TEXT,
    speed INTEGER,
    temp REAL,
    current REAL,
    vib REAL,
    total INTEGER
);
CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    level TEXT,
    type TEXT,
    message TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS production (
    hour_ts INTEGER PRIMARY KEY,
    items INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS ai_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    severity TEXT,
    headline TEXT,
    trigger TEXT,
    model TEXT,
    body TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_alerts_ts ON ai_alerts(ts);
"""

READING_EXTRA_COLUMNS = (
    ("speed1", "INTEGER"),
    ("speed2", "INTEGER"),
    ("current1", "REAL"),
    ("current2", "REAL"),
)
AI_ALERT_KEEP = 500

RETENTION_SECONDS = 7 * 24 * 3600
SHIFT_STARTS = (6, 14, 22)


def local_hour(ts):
    return int(datetime.fromtimestamp(ts).replace(minute=0, second=0, microsecond=0).timestamp())


class Storage:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.executescript(SCHEMA)
            self.migrate()
            self.db.commit()
        self.prune()

    def migrate(self):
        existing = {row["name"] for row in self.db.execute("PRAGMA table_info(readings)")}
        for name, kind in READING_EXTRA_COLUMNS:
            if name not in existing:
                self.db.execute("ALTER TABLE readings ADD COLUMN %s %s" % (name, kind))

    def insert_reading(self, ts, state, speed, temp, current, vib, total, motors=None):
        motors = motors or {}
        with self.lock:
            self.db.execute(
                "INSERT INTO readings (ts, state, speed, temp, current, vib, total, speed1, speed2, current1, current2) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ts,
                    state,
                    speed,
                    temp,
                    current,
                    vib,
                    total,
                    motors.get("speed1"),
                    motors.get("speed2"),
                    motors.get("current1"),
                    motors.get("current2"),
                ),
            )
            self.db.commit()

    def add_event(self, ts, level, type_, message):
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO events (ts, level, type, message) VALUES (?,?,?,?)",
                (ts, level, type_, message),
            )
            self.db.commit()
            return cur.lastrowid

    def add_production(self, ts, delta):
        if delta <= 0:
            return
        hour = local_hour(ts)
        with self.lock:
            self.db.execute(
                "INSERT INTO production (hour_ts, items) VALUES (?, ?) "
                "ON CONFLICT(hour_ts) DO UPDATE SET items = items + excluded.items",
                (hour, delta),
            )
            self.db.commit()

    def record_items(self, ts, delta, state):
        hour = local_hour(ts)
        with self.lock:
            if delta > 0:
                self.db.execute(
                    "INSERT INTO production (hour_ts, items) VALUES (?, ?) "
                    "ON CONFLICT(hour_ts) DO UPDATE SET items = items + excluded.items",
                    (hour, delta),
                )
            for key, value in state.items():
                self.db.execute(
                    "INSERT INTO meta (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, str(value)),
                )
            self.db.commit()

    def add_ai_alert(self, ts, severity, headline, trigger, model, body):
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO ai_alerts (ts, severity, headline, trigger, model, body) VALUES (?,?,?,?,?,?)",
                (ts, severity, headline, trigger, model, json.dumps(body)),
            )
            self.db.execute(
                "DELETE FROM ai_alerts WHERE id <= (SELECT MAX(id) FROM ai_alerts) - ?", (AI_ALERT_KEEP,)
            )
            self.db.commit()
            return cur.lastrowid

    def ai_alerts(self, limit=20):
        with self.lock:
            rows = self.db.execute(
                "SELECT id, ts, severity, headline, trigger, model, body FROM ai_alerts ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            try:
                item["body"] = json.loads(item["body"])
            except (TypeError, ValueError):
                item["body"] = {}
            out.append(item)
        return out

    def history(self, minutes, max_points=400):
        since = time.time() - minutes * 60
        with self.lock:
            rows = self.db.execute(
                "SELECT ts, state, speed, temp, current, vib, total, speed1, speed2, current1, current2 FROM readings "
                "WHERE ts >= ? ORDER BY ts",
                (since,),
            ).fetchall()
        step = max(1, len(rows) // max_points)
        return [dict(r) for r in rows[::step]]

    def events(self, limit=100, faults_only=False):
        sql = "SELECT id, ts, level, type, message FROM events "
        if faults_only:
            sql += "WHERE level IN ('fault','warning') "
        sql += "ORDER BY id DESC LIMIT ?"
        with self.lock:
            rows = self.db.execute(sql, (limit,)).fetchall()
        return [dict(r) for r in rows]

    def production(self, hours=12):
        now = time.time()
        current_hour = local_hour(now)
        first = current_hour - (hours - 1) * 3600
        with self.lock:
            rows = self.db.execute(
                "SELECT hour_ts, items FROM production WHERE hour_ts >= ?", (first,)
            ).fetchall()
            day_start = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
            today = self.db.execute(
                "SELECT COALESCE(SUM(items),0) FROM production WHERE hour_ts >= ?", (day_start,)
            ).fetchone()[0]
            shift_start = self._shift_start()
            shift = self.db.execute(
                "SELECT COALESCE(SUM(items),0) FROM production WHERE hour_ts >= ?", (shift_start,)
            ).fetchone()[0]
        by_hour = {r["hour_ts"]: r["items"] for r in rows}
        bars = [
            {"hour_ts": first + i * 3600, "items": by_hour.get(first + i * 3600, 0)}
            for i in range(hours)
        ]
        return {"hours": bars, "today": today, "shift": shift, "shift_start": shift_start}

    def _shift_start(self):
        now = datetime.now()
        started = [h for h in SHIFT_STARTS if h <= now.hour]
        if started:
            start = now.replace(hour=max(started), minute=0, second=0, microsecond=0)
        else:
            start = (now - timedelta(days=1)).replace(
                hour=SHIFT_STARTS[-1], minute=0, second=0, microsecond=0
            )
        return int(start.timestamp())

    def get_meta(self, key, default=None):
        with self.lock:
            row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key, value):
        with self.lock:
            self.db.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
            self.db.commit()

    def prune(self):
        cutoff = time.time() - RETENTION_SECONDS
        with self.lock:
            self.db.execute("DELETE FROM readings WHERE ts < ?", (cutoff,))
            self.db.commit()
