# Upgrade V2: two motors, local deployment, Gemini advisor

This document describes what changed when the single-motor conveyor became a two-motor, locally hosted, two-way IoT system. Where it disagrees with [DOCUMENTATION.md](DOCUMENTATION.md) or the older pictures (`connections.png`, `connection-map-ai.png`, `circuit_diagram.svg`), **this document and `config.h` win**. The old pictures show one motor and one current sensor and are out of date.

Contents: 1 Gap analysis, 2 Hardware, 3 Safety behaviour, 4 MQTT and REST contract, 5 Dashboard, 6 Local deployment, 7 Gemini advisor, 8 Bench validation, 9 Verification status, 10 Known limits and before flashing.

---

## 1. What was already there and what changed

| # | Request | State before | What was done |
| --- | --- | --- | --- |
| 1 | Two DC motors on one TB6612 | One channel only | Channel B added (PWMB on GPIO16). Direction pins are shared by both channels. Any fault stops both motors |
| 2 | Dashboard read and write control | Start, stop, one speed slider, no confirmation | Per-motor start, stop and speed. Every command carries an id and the ESP32 answers on `conveyor/ack`; telemetry is sent at once after each command. The dashboard shows sent, confirmed, rejected or not confirmed |
| 3 | IR product counting, totals, rate, history | Already present (ISR counter, total, items per minute, hourly history in SQLite) | Made restart-proof: the ESP32 sends a boot id, the backend stores the last count and boot id with the total in one transaction. Items counted while the backend was down are recovered, and an ESP32 restart cannot lose or double count |
| 4 | Gemini from the Python backend | Not present | `backend/ai.py`, called only from Flask, never from the ESP32 or the browser |
| 5 | AI alerts on the dashboard | Not present | Trend summary plus predictive-maintenance results go to Gemini; answers are stored, pushed live and logged as events |
| 6 | Everything local | Already local (Flask, SQLite, MQTT broker) | Added `run_local.sh`, `deploy/` broker configs, `.env.example` and the steps in section 6 |
| 7 | Power supply layout | Documented for one motor | Section 2.3 and `two_motor_power_and_estop.svg` |
| 8 | Independent current per motor | One sensor on the combined supply | One ACS712 per motor lead, per-motor limits, offsets, plausibility checks, trends and health baselines |
| 9 | Safety extended to two motors and a hardware E-stop | Software only, single motor, E-stop on a GPIO | Per-motor overcurrent, fault names the motor, latch survives a restart, relay-based hardware E-stop, loop watchdog, current sensor plausibility check |
| 10 | Independent ESP32 operation, physical buttons | Safety already ran on the ESP32 without the network | Physical START, STOP and 3 s hold-to-reset. All of it runs with no Wi-Fi, MQTT, Flask or Gemini |
| 11 | Keep existing features | | Kept: MQTT, SQLite logging, predictive maintenance, production stats, charts, fault handling, local display (now an I2C OLED, see section 10), simulator, CSV export. Changes to existing behaviour are listed in section 10 |

---

## 2. Hardware

New parts compared with V1: a second ACS712 module with its own 10k/20k divider, a relay (5 V or motor-supply coil, DC contact rating as in 2.3), a 1N4007 flyback diode, a 2N2222 or BC547 with 1 kohm and 10 kohm resistors, a fast fuse, a latching mushroom E-stop with two normally-closed contact blocks, START and STOP push buttons (optional), and a 10 kohm pull-up for GPIO39. The motors, the TB6612 and the supply must be sized to your motors (2.3).

![Power and E-stop](two_motor_power_and_estop.svg)

### 2.1 Pin map (matches `firmware/conveyor_esp32/config.h`)

| ESP32 pin | Connects to | Notes |
| --- | --- | --- |
| GPIO25 | TB6612 PWMA | Motor 1 speed, 20 kHz |
| GPIO16 | TB6612 PWMB | Motor 2 speed, 20 kHz |
| GPIO26 | AIN1 **and** BIN1 | One wire to each pin: both motors run the same direction |
| GPIO27 | AIN2 **and** BIN2 | Same |
| GPIO17 | TB6612 STBY, and 1 kohm to the relay driver base | 10 kohm pull-down to GND. Low means everything off |
| GPIO35 | ACS712 #1 through a 10k/20k divider | ADC1. Motor 1 current |
| GPIO34 | ACS712 #2 through a 10k/20k divider | ADC1. Motor 2 current |
| GPIO13 | E-stop auxiliary NC contact to GND | Internal pull-up. Pressed or wire cut reads HIGH |
| GPIO14 | START button to GND, 1 kohm in series | Internal pull-up |
| GPIO39 | STOP button to GND | Input only, needs an **external 10 kohm pull-up to 3V3** |
| GPIO4, 32, 33 | DHT22, IR sensor, SW-420 | Unchanged |
| GPIO18, 19, 23 | Buzzer, green LED, red LED | Unchanged |
| GPIO21, 22 | OLED I2C | Unchanged (this is why the direction pins are shared) |

Why sharing the direction pins is fine: the belt only ever runs one way. If one motor turns the wrong way, swap that motor's two wires at its terminals. Stopping one motor alone leaves the direction pins as they are and sets that channel's PWM to 0, which the TB6612 treats as a short brake. Stopping both pulls STBY low and the motors coast.

### 2.2 Current sensing per motor

Put one ACS712 in **each motor's own lead** (TB6612 output to ACS712 IP+, IP- to the motor), not in the shared supply. Each OUT pin gets its own 10k/20k divider to its ADC pin (see section 4.2 of DOCUMENTATION.md). The firmware averages 100 samples over 10 ms, which is 200 PWM cycles, so the reading is the average motor current. Each sensor has its own zero offset, measured at boot and by the **Zero both sensors** button (motors must be stopped; a zero outside 2.0 to 3.0 V is refused as a sensor fault).

### 2.3 Power

| Rail | Source | Feeds | Rule |
| --- | --- | --- | --- |
| 5 V | Laptop USB into the ESP32, VIN pin | Both ACS712, buzzer | USB gives 500 mA nominally. Typical load is about 350 mA, with Wi-Fi bursts higher |
| 3V3 | ESP32 regulator | DHT22, IR, SW-420, OLED, TB6612 VCC | Never power anything big from it |
| VMOT | **Separate external DC supply** | TB6612 VM only, through fuse and relay contact | Never from the ESP32 or USB |
| GND | All of the above | Everything | One common ground bus |

How to size the motor supply (I do not know your motors; fill these in):

1. **Voltage.** Choose a supply at or slightly above the motor's rated voltage, inside the TB6612 range of 4.5 to 13.5 V. The driver drops about 0.5 V at 1 A. If the supply is higher than the motor rating, set `MOTOR_RATED_V` and `MOTOR_SUPPLY_V` in `config.h`: the firmware then limits PWM so that 100 percent on the dashboard equals the rated average voltage.
2. **Current per motor.** Each TB6612 channel is rated 1.2 A continuous and 3.2 A for a 10 ms pulse. The normal running current of each motor must be well under 1.2 A, and its stall current should not be far above about 2 A. If your motors need more, use a bigger driver; software trips cannot protect a driver from a stall that exceeds its peak rating faster than the 0.2 s sampling period.
3. **Supply capacity.** At least the sum of both motors' stall currents, because a jam can stall both.
4. **Fuse.** Fast-acting, in the supply positive line before the relay, about 1.5 to 2 times the sum of the running currents and below what the wiring and relay contacts can take.
5. **Relay contact.** SPST normally open, a **DC** rating at your supply voltage above the sum of both stall currents (DC ratings are far lower than the AC numbers on the case).
6. Capacitors: 470 uF at the driver VM pin, 100 nF across each motor.

### 2.4 Hardware emergency stop

The E-stop must work with the ESP32 off, hung or unplugged, so it does not depend on a GPIO:

1. A latching mushroom button with two normally-closed contact blocks.
2. Contact 1 sits in series with the relay **coil** supply. The coil supply is the motor supply if you pick a relay with a matching coil voltage, otherwise USB 5 V (check the 500 mA budget, or use a powered hub). The coil path is: supply, contact 1, relay coil with a 1N4007 across it, NPN collector. NPN base is driven by GPIO17 through 1 kohm with 10 kohm to GND, emitter to GND.
3. The relay's normally-open contact carries the motor supply to TB6612 VM. Pressing the button, losing the ESP32, or the firmware pulling GPIO17 low all open it.
4. Contact 2 goes from GPIO13 to GND. Pressed, or a cut wire, reads HIGH and the firmware latches `ESTOP`. This keeps the dashboard and OLED informed and blocks restarts.
5. Release is by twisting the button. Nothing restarts when it is released: the fault stays latched until a reset, and the relay only closes again when the firmware raises GPIO17 after a start.

If your E-stop is wired the old way (normally-open button to GND, pressed reads LOW) set `ESTOP_PRESSED_LEVEL` to `LOW` in `config.h`, but the normally-closed chain above is the fail-safe form. This is a design for an educational prototype. It has not been assessed against machinery standards such as ISO 13850 or IEC 60204-1 and must not be treated as a certified safety function.

The firmware also enables the Arduino loop watchdog (`LOOP_WDT_ENABLE`): if the control loop hangs for about 5 s the ESP32 resets, its pins go to inputs and the STBY pull-down turns the driver off. Without this, the PWM hardware would keep driving the motors after a hang.

### 2.5 Physical buttons

START starts both motors (ignored while a fault is latched). STOP stops both. **Holding START for 3 s while a fault is latched** performs the explicit reset (refused while the E-stop is pressed or the motor is still hot). The belt stays stopped after the reset. Buttons are **off by default** (`BTN_ENABLE` is 0 in `config.h`) because GPIO39 floats until you fit its pull-up. Set `BTN_ENABLE` to 1 after wiring both buttons.

---

## 3. Safety behaviour (runs on the ESP32 only)

| Fault | Condition | Culprit reported |
| --- | --- | --- |
| OVERCURRENT hard | One motor above 1.5 times the limit | That motor |
| OVERCURRENT sustained | One motor above the limit for 0.5 s | That motor |
| OVERTEMP | DHT22 at or above the limit while any motor runs | System |
| VIBRATION | Pulse rate above the limit for 3 s in a row | System |
| SENSOR | DHT22 fails 5 reads, or a current sensor reads outside its plausible range 5 times in a row | System or that motor |
| ESTOP | Contact opened or wire cut, also checked at power-up | System |

Rules:

- **Every fault stops both motors** (PWM 0, inputs low, STBY low). I made this the policy because the temperature and vibration sensors cannot be attributed to one motor and both motors drive the same belt. The fault records which motor caused an overcurrent or sensor fault.
- The fault is **latched and stored in flash**, so a reboot or power cut does not clear it. Start is refused until an explicit reset.
- Reset is refused while the E-stop is pressed, and after an over-temperature until the motor is 3 C below the limit.
- Start is refused if a motor's current sensor is implausible.
- Current and vibration checks are skipped for 1.5 s after a start **and after a speed increase** (the surge).
- The current limit cannot be set above `DRIVER_MAX_CONTINUOUS_A` (1.2 A).
- Commands out of range are rejected with a reason, not silently clamped.
- Nothing from Gemini or the dashboard can bypass these checks: all commands go through the same validation as before.

---

## 4. MQTT and REST contract

| Topic | Direction | Content |
| --- | --- | --- |
| `conveyor/telemetry` | ESP32 to backend | JSON once per second and straight after each command |
| `conveyor/event` | ESP32 to backend | `{level, type, message}` |
| `conveyor/status` | ESP32 to backend | `online` or `offline` (retained, last will) |
| `conveyor/cmd` | backend to ESP32 | `{cmd, motor?, value?, temp?, current?, vib?, cid}` |
| `conveyor/ack` | ESP32 to backend | `{cid, cmd, motor, ok, reason}` |

`cmd` is one of `start`, `stop`, `speed`, `reset`, `limits`, `calibrate`. `motor` is 0 or absent for both, 1 or 2. `value` is a speed from 20 to 100.

Telemetry keeps the old top-level fields (`state`, `fault`, `speed` as the mean of the running motors, `temp`, `hum`, `current` as the sum, `vib`, `count`, `estop`, `rssi`, `uptime`, `limits`) and adds `fault_motor`, `boot` (increments at every ESP32 start) and `motors`: `[{id, state, speed, duty, current, sensor_ok}, ...]`.

New REST endpoints: `POST /api/command` now returns `{ok, cid}`; `GET /api/ai/status`; `GET /api/ai/alerts`; `POST /api/ai/analyze` (PIN). The CSV export gains per-motor columns at the end.

---

## 5. Dashboard

Control card: Start both, Stop both, Reset, then a box per motor with its state, applied speed, current, Start, Stop and a speed slider with Set. Under each box a line shows the command's life: sent, then **Confirmed by controller** (green), **Rejected: reason** (red) or **no confirmation** (amber, after 6 s). The slider is not overwritten while you are dragging it. The state shown always comes from telemetry, so a confirmed 70 percent is also visible as the applied speed.

Also new: two current tiles and a two-line current chart, the fault banner names the motor, per-motor health under Predictive maintenance, and the AI advisor card.

---

## 6. Local deployment (no cloud)

Everything runs on the laptop: broker, Flask, SQLite (`backend/data/conveyor.db`), dashboard. The ESP32 joins the same Wi-Fi. Only the Gemini call leaves the laptop.

1. Install the broker (needs administrator rights):

```bash
sudo apt install mosquitto mosquitto-clients
```

2. Create a broker user and apply the LAN config (Mosquitto 2.x only listens on localhost unless told otherwise):

```bash
sudo mosquitto_passwd -c /etc/mosquitto/conveyor_passwd conveyor
sudo cp deploy/mosquitto.conf /etc/mosquitto/conf.d/conveyor.conf
sudo systemctl restart mosquitto
```

3. Allow the two ports if a firewall is on (`sudo ufw allow 1883/tcp` and `sudo ufw allow 5000/tcp`) and give the laptop a fixed address, either a DHCP reservation in the router or a static IP.
4. Copy `.env.example` to `.env` and set `CONTROL_PIN`, `MQTT_USER`, `MQTT_PASSWORD` (and later `GEMINI_API_KEY`). `.env` is git-ignored.
5. In `firmware/conveyor_esp32/config.h` set `WIFI_SSID`, `WIFI_PASS`, `MQTT_HOST` (the laptop address), `MQTT_USER`, `MQTT_PASS`. Flash the ESP32.
6. Start the backend:

```bash
./run_local.sh
```

It prints the dashboard address for the laptop and for other devices, and refuses to start if no broker answers. Open `http://<laptop-ip>:5000` from a phone or another computer on the same Wi-Fi.

`./run_local.sh --simulate` runs the simulated conveyor with no hardware or broker. `deploy/mosquitto_open_lan.conf` is an anonymous variant for a closed bench network only. `deploy/conveyor-backend.service` is a systemd example for starting at boot.

Notes: the Flask development server and an unencrypted broker are for a trusted LAN only; do not port-forward them. Keep the laptop from sleeping while it logs data. The ESP32 stays safe if the laptop sleeps, but nothing is recorded.

---

## 7. Gemini advisor

1. Create a key in Google AI Studio under your own account and put it in `.env` as `GEMINI_API_KEY`. Never put it in `config.h`, the dashboard code or a commit.
2. `GEMINI_MODEL` selects the model (default `gemini-3.8-flash`). Google renames and retires models, so if **Analyze now** shows an HTTP 404 error, set another current Flash model name there. The request uses the `generateContent` REST endpoint with the key in the `x-goog-api-key` header and JSON output; Google now labels this endpoint legacy but still supported, and `GeminiClient.generate` in `backend/ai.py` is the only place to change if it is retired.
3. The Python backend builds a summary: current state and fault, limits, latest per-motor readings, predictive-maintenance results, **trend statistics over the last 30 minutes** (start and end means, change in percent, slope and fit quality per signal, whether the speed was changed in the window) and the last events. It contains no passwords, PIN or network addresses (audit events are left out).
4. Gemini returns one JSON object: severity (info, watch, warning, critical), headline, summary, trend assessment, ranked possible causes with evidence, recommended actions and confidence. The backend validates and truncates every field, stores it in SQLite, pushes it to the dashboard and logs an `AI` event. Text is rendered as plain text.
5. When it runs: about every `AI_INTERVAL_S` (300 s) while the belt is running, when the health status gets worse, when a new anomaly appears, when a fault latches, and on the **Analyze now** button (PIN). At least `AI_MIN_GAP_S` apart. A 429 or 5xx response pauses calls for two minutes.
6. **Separation from safety:** `ai.py` has no access to MQTT or the command path (a test checks the source for this). Gemini can only produce text for people. If there is no key, no internet or Gemini fails, the card says so and nothing else changes.

---

## 8. Bench validation (to do on your hardware)

The thresholds in `config.h` are conservative defaults, **not validated against your motors**. Record the results of each step.

1. Unpowered: check polarity, continuity, the divider values, the STBY pull-down, the GPIO39 pull-up, and that the E-stop opens the relay coil path.
2. USB only (no motor supply): sensors, OLED, buttons, E-stop sense. Press **Zero both sensors**; both should read about 0.00 A.
3. Motor supply on, motors off the belt, lowest speed. Load one motor at a time and confirm the current appears on the **right** tile.
4. Run both motors on the loaded belt at 20, 60 and 100 percent. Note each current. Set the current limit to 1.3 to 1.5 times the highest normal value and keep it at or below 1.2 A. If normal current is above about 0.8 A, change the driver.
5. Stall one motor briefly at the lowest speed from a current-limited supply. Note the stall current, confirm the trip and the culprit motor, and feel the driver for heat.
6. E-stop: press while running (relay clicks, both stop), repeat with Wi-Fi off, with the USB cable pulled, and with the aux wire cut (must latch ESTOP).
7. Remove router power while running: the belt keeps running, and a jam still trips it.
8. Vibration: tune the SW-420 and set the limit about 2.5 times the normal rate. Temperature: remember the DHT22 reads air near the motor, not the winding.
9. Reboot while latched: the fault must still be latched.
10. Optional: add an endless loop to the sketch and confirm the watchdog resets the board and the motors stop.

---

## 9. Verification status

What was run, on a development laptop:

- 54 Python unit tests (the original 20 plus 34 new) pass: two-motor logic in the simulator, acknowledgements, count recovery after ESP32 and backend restarts, old-database migration, trends, Gemini client against a local fake server, advisor behaviour, and the rule that the advisor has no path to the motors, and event triggers inside the minimum gap being deferred instead of dropped.
- An end-to-end run through a **real MQTT broker** (a pure-Python one, not Mosquitto) with the simulated ESP32 and the real backend: commands, acks, per-motor speeds in telemetry, fault attribution, reset, ESP32 restart and backend restart totals. 16 of 16 checks passed.
- The dashboard was driven in a browser against the simulator: start, per-motor speed with confirmation, fault banner naming the motor, and an AI alert from a **fake** Gemini server.
- The firmware logic was compiled on the PC against stub Arduino headers and exercised by `firmware/host_test/run.sh`: 44 checks covering independent speeds, acks, both-motor stop, per-motor overcurrent and grace, E-stop, over-temperature, vibration, sensor failures, buttons, reset by hold, fault restore after reboot and limits.
- The same script then runs 16 display checks on the OLED code (a stub SSD1306 library records what is drawn): every page fits the 21-character width, speeds, count, limits and fault text appear where expected, an unchanged frame is not redrawn, a missing display is retried, and nothing is drawn below the bottom edge. These do not prove how the screen looks.

What was **not** done: the OLED driver has never run on a real SSD1306 module (the I2C address, the 400 kHz bus clock, the 6144-byte display task stack and the module's pin order are untested); the sketch has not been compiled with the real ESP32 core (no toolchain installed here) or flashed; ArduinoJson, PubSubClient, LEDC, ADC, interrupt and flash behaviour are untested on real hardware; Mosquitto was not installed; the real Gemini API was never called (so the default model name and the response format are unconfirmed); no current, E-stop or stall test was done on a bench.

---

## 10. Known limits, behaviour changes and before flashing

**Before flashing V2 onto the existing rig** (all of these change what the board sees at boot):

1. **E-stop wiring.** `ESTOP_PRESSED_LEVEL` is HIGH, for a normally-closed chain. An old normally-open button to GND would read as pressed, and the board would latch an `ESTOP` fault into flash at power-up (it stays latched until you reset it with the contact in its released state). Either wire the NC auxiliary contact, or set `ESTOP_PRESSED_LEVEL` to `LOW` for the old button.
2. **Both current sensors.** Each ACS712 must be wired with its divider. An unwired or dead sensor fails the plausibility check, a start that includes that motor is refused with the reason, and it trips if it fails while running. You can still start the other motor on its own. For a bench test without sensors set `ACS_PLAUSIBILITY_CHECK` to 0, which removes that protection.
3. **Buttons.** Off by default. Wire START, STOP and the GPIO39 pull-up first, then set `BTN_ENABLE` to 1.
4. **Direction wiring.** Connect BIN1 and BIN2 to the same GPIO26 and GPIO27 as AIN1 and AIN2.
5. **Stored values.** The latch, speeds, limits and boot counter live in the ESP32 flash. A previously saved current limit above 1.2 A is clamped. If you do not want an old latched fault, erase flash or reset it from the dashboard.
6. `MOTOR_RATED_V` and `MOTOR_SUPPLY_V` default to 6 V each; set them to your values.
7. **Display.** The 16x2 LCD was replaced by an I2C OLED on the same GPIO21 and GPIO22. In the Arduino IDE install **Adafruit GFX Library** and **Adafruit SSD1306** (the hd44780 library is no longer used). `config.h` assumes a 128x64 SSD1306 at address 0x3C (`OLED_WIDTH`, `OLED_HEIGHT`, `OLED_ADDR`); change them if your module differs. Power the module from 3V3.

Behaviour changes and limits:

- Default current limit changed from 1.5 A to **1.0 A per motor**, and the settable maximum from 5 A to **1.2 A**, because the TB6612 is rated 1.2 A continuous per channel. A limit already saved in an ESP32's flash above 1.2 A is clamped at boot.
- Out-of-range speeds are rejected instead of clamped. The simulator's old clamp test was changed to match.
- The simulator's current model was rescaled so its normal currents sit below the new limit.
- Items counted while the ESP32 has no connection are added when it reconnects, so they land in the hour of reconnection in the hourly chart.
- The DHT22 reads air temperature, not winding temperature, and the ACS712 resolves about 6 mA with noise.
- The USB 5 V budget is tight if the relay coil is also fed from it.
- One TB6612 channel pair cannot drive stall currents beyond its peak rating; see 2.3.
