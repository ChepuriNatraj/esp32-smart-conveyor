## 3.16 Backend server

The backend infrastructure is implemented as a lightweight Python application using the Flask web framework [16] coupled with an embedded SQLite database [18]. It serves as a central integration hub between the hardware messaging interface and operator-facing client applications. Network communications between the ESP32 microcontroller and the server are mediated by a local Eclipse Mosquitto message broker [8] operating under the MQTT 3.1.1 protocol standard [9]. The server establishes an asynchronous MQTT client thread via the Paho-MQTT library to subscribe to telemetry, lifecycle events, and acknowledgement streams, while simultaneously managing an HTTP server for REST transactions and live event streaming.

```
+--------------------------------------------------------------------------+
|                              Flask Backend                               |
|                                                                          |
|  +--------------------+   +-----------------------+   +---------------+  |
|  |    MQTT Bridge     |   |    SQLite Storage     |   |   REST API    |  |
|  |  (paho-mqtt client)|   |  (readings, events,   |   |   & SSE Hub   |  |
|  |                    |   |   production totals)  |   |               |  |
|  +---------+----------+   +-----------+-----------+   +-------+-------+  |
+------------|--------------------------|-----------------------|----------+
             |                          |                       |
     MQTT Topics (1883)                 | SQLite File       HTTP / SSE (5000)
             |                          |                       |
             v                          v                       v
      Mosquitto Broker          conveyor.db Disk         Web Browsers
```

Telemetry published by the ESP32 to `conveyor/telemetry` at 1000 ms intervals (`TELEMETRY_PERIOD_MS`) is ingested by the server hub. Each incoming JSON payload contains the operational state (`RUNNING`, `STOPPED`, or `FAULT`), latched fault classification, aggregate current, individual motor states and currents, ambient temperature, relative humidity, vibration pulse frequency, product pulse counts, hardware emergency stop status, active safety limits, and a monotonic boot counter (`boot`). Upon arrival, the backend stamps each record with a local high-resolution timestamp and marks the controller online. To guard against silent network dropouts, a software watchdog marks the controller offline if no telemetry packet is received for 5000 ms. In addition, the MQTT broker maintains a last-will-and-testament (LWT) registration on `conveyor/status`, which publishes an `offline` payload immediately if the TCP connection between the ESP32 and the broker terminates unexpectedly.

Product counting relies on an interrupt-driven optical infrared sensor on GPIO32. Because the ESP32 resets its internal pulse counter to zero upon every power cycle or watchdog reset, the backend maintains continuity through an atomic SQLite transaction. The server records the tuple of `(boot_id, last_esp_count, running_total)`. Whenever a telemetry packet arrives, the server evaluates the incoming boot counter: if the boot ID matches the recorded value, only the positive delta since the last sample is added to the running total. If a new boot ID is detected, the full reported count is treated as a fresh increment above the previously preserved cumulative total. This mechanism ensures that item pulses accumulated during server restarts are recovered without double counting. Throughput is computed as a sliding window sum of items detected over the preceding 60 seconds, expressed as items per minute.

To prevent storage exhaustion, historical operational data is sampled at 5-second intervals and committed to the SQLite `readings` table with an automatic 7-day retention horizon. Production tallies are aggregated into local hourly buckets corresponding to industrial shift schedules starting at 06:00, 14:00, and 22:00 local time. The system exposes these metrics through dedicated REST endpoints, detailed in Table 3.1.

**Table 3.1: REST API endpoints exposed by the Flask backend**

| Endpoint | Purpose |
| :--- | :--- |
| `GET /` | The single-page web dashboard |
| `GET /stream` | Server-Sent Events (SSE) live data stream |
| `GET /api/info` | Execution mode, limit ranges and simulation flag |
| `GET /api/state` | Latest telemetry frame and connectivity status |
| `GET /api/history` | Stored telemetry for the trend charts |
| `GET /api/events` | Event log, filterable by severity |
| `GET /api/production` | Shift totals and hourly product histogram |
| `GET /api/export.csv` | Recorded telemetry as a CSV download |
| `POST /api/command` | Sends a machine command to MQTT (operator PIN) |
| `POST /api/ai/analyze` | Forces an immediate advisor evaluation (operator PIN) |
| `POST /api/sim/inject` | Injects a synthetic fault, simulation mode only (operator PIN) |

Security on mutating endpoints (`/api/command`, `/api/ai/analyze`, and `/api/sim/inject`) is enforced through an operator PIN supplied in the `X-Control-Pin` HTTP header, compared against the server configuration variable `CONTROL_PIN` using a constant-time comparison algorithm. A sliding-window rate limiter tracks failed authentication attempts per client IP address: if five invalid PIN entries occur within a 60-second window, subsequent requests from that address are blocked for the remainder of the minute. Accepted commands and authentication rejections are written to the database audit log alongside the client network address. Numerical limits are validated on the server before publishing to `conveyor/cmd` with QoS 1, ensuring speed values remain within 20% to 100% and current limits do not exceed the driver limit of 1.2 A. Telemetry history can be extracted through `GET /api/export.csv?minutes=60`, which streams comma-separated rows containing timestamps, operating state, aggregate values, and individual motor metrics (`current1`, `current2`, `speed1`, and `speed2`).

## 3.17 Web dashboard

The client interface is implemented as a single-page application using HTML5, CSS, and vanilla ECMAScript (`app.js`). To permit deployment on air-gapped laboratory networks, the application avoids external styling libraries, JavaScript frameworks, or cloud-hosted Content Delivery Networks (CDNs). Live data is delivered from the server using Server-Sent Events (SSE) over the persistent HTTP connection `GET /stream`, which carries structured event channels for initial handshake payloads (`hello`), periodic telemetry (`telemetry`), connectivity changes (`status`), and operational warnings (`event`). The browser's native `EventSource` interface manages automatic reconnection upon link disruption.

The visual layout is organized into functional zones:

1. **Header bar**: Displays the operational environment (hardware mode or software simulation), the Mosquitto broker connection status, the ESP32 controller network state, and the active SSE data streaming link.
2. **Alert banner**: Renders fault conditions across the top of the interface. When the system trips into a `FAULT` state, the banner turns red, names the fault category, and specifies the culprit motor (for example, "FAULT: Over-current (Motor 2)"), alongside procedural guidance for the operator.
3. **Status strip**: Shows machine state badges (`RUNNING`, `STOPPED`, `FAULT`, or `OFFLINE`), aggregate belt speed, system uptime, Wi-Fi Received Signal Strength Indicator (RSSI), the physical state of the emergency stop switch contacts, and the timestamp of the latest packet.
4. **Telemetry tiles**: Displays readouts for Motor 1 current, Motor 2 current, air temperature near the motor, vibration pulse rate, total accumulated items, product throughput rate, and ambient relative humidity. Visual limit bars under current, temperature, and vibration shift from green to amber at 70% of the active limit, turning red when the threshold is reached.
5. **Interactive trend charts**: Renders real-time traces on an HTML5 canvas element. A tabbed interface toggles between Temperature, Dual-Motor Current (displaying independent traces for Motor 1 and Motor 2), and Vibration. Active thresholds are drawn as dashed horizontal lines. Operators can select display windows of 2 minutes, 10 minutes, or 1 hour.
6. **Production and logging panels**: Presents daily item totals, shift totals based on regional operating schedules, an hourly production bar chart, a filterable event log, and the CSV export button.

Machine manipulation is managed through two operational control sections. A global control strip contains master buttons for Start Both, Stop Both, and Reset Fault. Below this strip, individual control cards for Motor 1 and Motor 2 display each motor's operational state, confirmed speed, and measured current, accompanied by independent Start, Stop, and speed control sliders (configurable between 20% and 100% duty cycle) with an execution button. To prevent user interface conflicts while an operator adjusts a setting, the speed sliders decouple from incoming telemetry updates during active pointer drag events. 

Every command dispatched from the interface is assigned a unique correlation identifier (`cid`). Beneath each motor panel, a status line tracks command progress through distinct lifecycle stages: `sent`, followed by `Confirmed by controller` in green upon receipt of a matching `conveyor/ack` packet, `Rejected: <reason>` in red if refused by local safety logic, or an amber alert indicating `no confirmation` if no acknowledgement arrives within 6 seconds. Master buttons use context-sensitive enablement: Start is inhibited when a fault is latched, while Reset Fault is enabled only when a fault condition is present.

[[FIG 3.8]]

Fig. 3.8 illustrates the web dashboard during standard dual-motor operation within the simulated environment, showing steady telemetry values, live canvas traces, and individual motor control cards.

[[FIG 3.9]]

Fig. 3.9 depicts the dashboard response following a sustained over-current condition, showing the red diagnostic banner identifying the offending motor channel, latched fault indicators, and disabled start controls.

## 3.18 Analytics and predictive maintenance

Predictive maintenance algorithms are implemented in `backend/analytics.py` and `backend/trend.py`. The design applies statistical process monitoring and deterministic extrapolation to identify mechanical degradation and thermal runaway without requiring external machine learning libraries.

Dynamic baselines for electrical current and vibration pulse rates are segregated into 20% speed intervals (`SPEED_BIN_PCT = 20`) to account for speed-dependent mechanical loading. Within each speed bin, the initial 30 running seconds (`LEARN_SAMPLES = 30`), excluding an initial 3.0-second startup grace period (`SKIP_AFTER_START_S = 3.0`), serve as a baseline calibration phase. The running sample mean $\mu$ and variance $\sigma^2$ are updated using an exponentially weighted moving average (EWMA) with weighting factor $\alpha = 0.003$:

$$\mu \leftarrow \mu + \alpha (x - \mu)$$

$$\sigma^2 \leftarrow (1 - \alpha)(\sigma^2 + \alpha (x - \mu)^2)$$

For each incoming measurement $x$, a standardized deviation score $z$ is computed:

$$z = \frac{x - \mu}{\max(\sigma, \sigma_{\text{floor}})}$$

Noise floors ($\sigma_{\text{floor}}$) are established at 0.05 A for motor current and 0.7 pulses/s for the SW-420 vibration sensor to prevent micro-fluctuations in quiescent states from triggering large statistical artifacts. The deviation score undergoes exponential smoothing:

$$z_{\text{smooth}} \leftarrow z_{\text{smooth}} + 0.3(z - z_{\text{smooth}})$$

When $z_{\text{smooth}} \ge 2.0$ (`WATCH_Z`), the metric is placed on an active observation list. If an instantaneous measurement exceeds $z > 3.5$ (`ANOMALY_Z`) for 5 consecutive evaluation cycles (`ANOMALY_STRIKES = 5`), a persistent anomaly warning is registered. To prevent creeping mechanical faults from contaminating the baseline, statistical parameters adapt only when the instantaneous deviation satisfies $z < 3.0$ (`LEARN_MAX_Z`).



Over-temperature forecasting evaluates a rolling buffer of DHT22 temperature readings across three consecutive 20-second segments ($m_0, m_1, m_2$). The algorithm activates only when the temperature reaches at least 70% of the trip limit ($T \ge 0.7 \times T_{\text{limit}}$) and the rise between recent segments satisfies $d_2 = m_2 - m_1 \ge 1.0\text{ }^\circ\text{C}$. The ratio of temperature acceleration $r = d_2 / d_1$ distinguishes linear thermal runaway from natural asymptotic warm-up:

$$\Delta t = \begin{cases} \frac{T_{\text{limit}} - T}{d_2} \times \Delta t_{\text{seg}}, & \text{if } r \ge 0.95 \\ \frac{\ln\left(1 - \frac{(T_{\text{limit}} - T)(1 - r)}{d_2 r}\right)}{\ln(r)} \times \Delta t_{\text{seg}}, & \text{if } r < 0.95 \text{ and argument} > 0 \end{cases}$$

An estimated time-to-trip is confirmed if the projected breach falls within 300 seconds (`ETA_WARN_S`) across 8 consecutive evaluations (`ETA_CONFIRM = 8`).

A composite health score ranging from 0 to 100 aggregates these indicators. Deductions are calculated from smoothed current and vibration deviations according to $\min(40, (z_{\text{smooth}} - 1.5) \times 10)$, temperatures above 80% of the limit incur penalties up to 30 points, and an active thermal runaway projection deducts 15 points. Scores $\ge 80$ indicate healthy status, 50 to 79 indicate a watch state, and values below 50 reflect critical operation. The presence of any active anomaly automatically limits the status to watch.

The trend analysis module (`trend.py`) processes historical data over a 30-minute window across five series: temperature, vibration, total current, Motor 1 current, and Motor 2 current. Requiring a minimum of 12 samples (`MIN_SAMPLES = 12`), it computes the mean of the initial third, the mean of the final third, the percentage change, and the ordinary least squares slope alongside the coefficient of determination $R^2$. Traces exhibiting $R^2 \ge 0.6$ with a change $\ge +10\%$ are designated "rising", those with $R^2 \ge 0.6$ and change $\le -10\%$ are designated "falling", and all others are classified as "flat or noisy". Operational velocity adjustments (`speed_changed_in_window`) are tracked to prevent routine operator commands from being misinterpreted as mechanical degradation.

## 3.19 Gemini advisor

Higher-level diagnostic interpretation is provided through an optional advisory subsystem in `backend/ai.py`, which interfaces with the Google Gemini API [17]. The advisor operates strictly as a supervisory diagnostic tool executed within the Flask backend. It is decoupled from the ESP32 firmware and browser clients, possessing no publishing access to MQTT command topics or motor actuation interfaces. Safety enforcement remains entirely on the ESP32. If the `GEMINI_API_KEY` environment variable is blank or undefined, the advisor subsystem remains inactive without affecting data acquisition or system protection.

When invoked, the backend compiles a structured operational summary: current machine state, active latched faults, configured safety limits, individual motor electrical and speed readings, health scores, 30-minute regression statistics from `trend.py`, and recent system events. Network credentials, operator PINs, and IP addresses are omitted from this payload.

Calls to the Gemini API are governed by strict triggering policies:
1. **Periodic reviews**: Dispatched every 300 seconds (`AI_INTERVAL_S`) while the conveyor is in the `RUNNING` state; periodic reviews are suppressed when the belt is stopped.
2. **Event-driven assessments**: Triggered immediately upon health status degradation (such as a transition from healthy to watch), upon detection of a new statistical anomaly, or when a hardware fault trips.
3. **Manual on-demand requests**: Triggered via the "Analyze now" dashboard button, which requires operator PIN validation.

Rate-limiting logic enforces an automated minimum separation of `AI_MIN_GAP_S` between calls, reduced to 10.0 seconds (`MANUAL_MIN_GAP_S`) for manual requests. If operational events occur while the rate gate is closed, the request is deferred to execute immediately upon gate expiration rather than discarded. In the event of HTTP 429 rate limits or 5xx server errors, the client initiates a 120-second backoff (`BACKOFF_S = 120.0`).

The client connects to `gemini-3.8-flash` via the `generateContent` REST interface using the `x-goog-api-key` authentication header. The system prompt instructs the model to evaluate physical fault hypotheses (such as bearing wear, belt tension issues, mechanical jams, voltage sag, or sensor drift) and cite specific telemetry figures. The output is constrained to a single JSON object structured as follows:

```json
{
  "severity": "info | watch | warning | critical",
  "headline": "Brief diagnostic title (<= 100 chars)",
  "summary": "Plain language technical explanation (2 to 4 sentences)",
  "trend_assessment": "Summary sentence of the 30-minute trend patterns",
  "possible_causes": [
    {"cause": "Physical fault hypothesis", "likelihood": "low | medium | high", "evidence": "Data citation"}
  ],
  "recommended_actions": ["Imperative mitigation step (safest first)"],
  "confidence": "low | medium | high"
}
```

The backend validates, cleans, and bounds all text fields before recording the analysis in the SQLite database, dispatching an `AI` event, and broadcasting the diagnostic card to connected dashboard clients via SSE.

## 3.20 Simulation mode and local deployment

The entire architecture is designed to operate locally on a personal computer or single-board computer without requiring public internet access or external cloud services. Deployment orchestration is handled through configuration templates and shell scripts:

```
deploy/
├── conveyor-backend.service     # systemd service unit for persistent execution
├── mosquitto.conf               # Mosquitto config with password authentication
└── mosquitto_open_lan.conf      # Open Mosquitto config for private test benches
```

The local messaging topology uses an Eclipse Mosquitto broker [8]. Because Mosquitto version 2.x defaults to loopback-only binding, `deploy/mosquitto.conf` specifies an explicit LAN listener on TCP port 1883 and points to an authenticated credential store (`conveyor_passwd`). For quick evaluation, `run_demo.sh` sets up an isolated Python virtual environment, installs dependencies from `requirements.txt`, and launches the Flask server alongside an embedded software simulator (`backend/simulator.py`) on port 5000:

```bash
./run_demo.sh
```

For live hardware or external broker testing, `run_local.sh` checks for an active broker on port 1883 before initializing the backend. It reads environment configurations (`CONTROL_PIN`, `MQTT_USER`, `MQTT_PASSWORD`, and `GEMINI_API_KEY`) from a local `.env` file:

```bash
./run_local.sh
```

Passing `--simulate` (as `run_demo.sh` does) makes the backend run an internal simulated conveyor, so the whole dashboard can be exercised without a broker or any hardware. The software simulator models dual DC motor electrical loads, thermal heating profiles, vibration dynamics, and synthetic noise, enabling end-to-end verification of fault trips (bearing friction, cooling failure, jam, and emergency stop). For persistent Linux deployments, `deploy/conveyor-backend.service` provides a systemd service unit configured for automatic startup and restart management.

Several operational and security boundaries must be noted:
1. **Network security**: The Flask development server and unencrypted MQTT on port 1883 are suitable only for isolated private subnets or benchtop networks. Deploying across public networks requires a reverse proxy (such as Nginx or Caddy) providing TLS encryption, a secure virtual private network (such as Tailscale), and MQTT TLS encryption on port 8883.
2. **Access credentials**: The default operator PIN (`1234`) is an educational convenience and must be modified via `CONTROL_PIN` prior to use.
3. **Host power management**: If the host computer enters a sleep or suspended state, background logging, analytics, and dashboard streaming halt. The ESP32 continues to enforce all safety trips locally, but telemetry data generated during host sleep is lost.
4. **Verification boundaries**: System evaluation to date has been conducted exclusively within simulated, host-level, and unit-test environments. The software suite has passed 54 automated Python unit tests, 44 PC-based firmware logic checks compiled against stub headers, a 16-point automated broker end-to-end test suite, and browser simulation runs. The firmware has not been compiled using the official Espressif ESP32 toolchain or flashed to physical hardware, and the dual-motor hardware circuit has not undergone physical bench testing. The emergency stop circuit is an educational prototype design; it has not been validated against formal machinery safety standards such as ISO 13850 [14] or IEC 60204-1 [15], and must not be used as a certified industrial safety system.
