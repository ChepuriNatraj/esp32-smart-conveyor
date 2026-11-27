# ESP32-Based Smart Conveyor Monitoring and Control with a Distributed IoT Dashboard

> **Version 2 notice.** The conveyor now has two motors, per-motor current sensing, a hardware E-stop design, command acknowledgements and a Gemini advisor. Pin map, safety rules, MQTT topics and power wiring changed; see [UPGRADE_V2.md](UPGRADE_V2.md), which takes precedence over sections 3 to 6 and 12 of this document. Sections on the dashboard layout, predictive maintenance and the simulator still apply in principle.


Project documentation: architecture, parts list, circuit connections, firmware, MQTT interface, server, dashboard, testing and troubleshooting.

> **Recovery and safety notice:** This is recovered prototype documentation, not a bench-validated industrial circuit. Use [the checked connection reference](connections.png) and the firmware pin map for assembly. A normally-open GPIO stop button is NOT a safety-rated emergency stop; real machinery needs independent hardware power isolation. The saved 1.5 A software current limit needs review against the TB6612's 1.2 A continuous rating, motor stall current and thermal limits. The DHT22 reports local temperature, not motor winding temperature, and its read interval prevents instantaneous overtemperature detection. Do not expose the demo PIN, Flask development server or plain MQTT configuration to the public internet. Historical performance/compile statements below are original records; after recovery, the 20 unit tests were rerun successfully, but hardware and firmware compilation were not revalidated.

See also [AI system overview](system-overview-ai.png), [AI connection map](connection-map-ai.png) and [checked reference](connections.png). AI art is explanatory, not a construction-certified schematic.

## Contents

1. [Project overview](#1-project-overview)
2. [System architecture](#2-system-architecture)
3. [Bill of materials](#3-bill-of-materials)
4. [Circuit connections](#4-circuit-connections)
5. [Firmware](#5-firmware)
6. [MQTT interface](#6-mqtt-interface)
7. [Server (Flask backend)](#7-server-flask-backend)
8. [Dashboard guide](#8-dashboard-guide)
9. [Predictive maintenance](#9-predictive-maintenance)
10. [Running the project](#10-running-the-project)
11. [Testing and verification](#11-testing-and-verification)
12. [Troubleshooting](#12-troubleshooting)
13. [Limitations and future work](#13-limitations-and-future-work)
14. [Viva preparation](#14-viva-preparation)
15. [Verification status](#15-verification-status)

---

## 1. Project overview

A mini conveyor belt is driven by a DC geared motor. An ESP32 reads four sensors (temperature, motor current, vibration, object detection), protects the motor, and publishes everything over Wi-Fi using MQTT. A Flask server receives the data, stores it in SQLite, runs a predictive-maintenance check and streams it live to a web dashboard. The dashboard can be opened on many devices at once, and an authorised operator can start, stop and reset the conveyor and change safety limits from it.

**Example behaviour.** The motor overheats. The ESP32 sees the temperature reach the configured limit, stops the motor within a few milliseconds, lights the red LED, sounds the buzzer and latches a FAULT. The dashboard turns red, shows "FAULT: Over-temperature", and records the event. The operator cannot restart until the motor has cooled and the fault has been reset.

### Features

| Area | Feature |
| --- | --- |
| Sensing | Motor temperature and humidity (DHT22), motor current (ACS712), vibration (SW-420), product counting (IR) |
| Protection | Over-temperature, over-current (stall or jam), abnormal vibration, sensor failure, emergency-stop button. All enforced on the ESP32 itself |
| Control | Start, stop, speed (20 to 100 percent PWM), fault reset, editable safety limits, current-sensor zero calibration |
| Dashboard | Live status (RUNNING, STOPPED, FAULT, OFFLINE), six live readings, tabbed live charts, OLED readout, alerts and fault history, hourly production chart, CSV export |
| Distributed | MQTT broker plus server; any number of browsers see the same live data; commands protected by an operator PIN |
| Analytics | Learns normal current and vibration per speed, flags drift; predicts overheating from the temperature trend; 0 to 100 health score |
| Demo mode | Built-in simulator so the whole system can be shown without hardware |

### Design principle: safety stays local

All protection logic runs on the ESP32 in its own task. Wi-Fi, the broker, the server, the dashboard and the analytics can all fail and the motor is still protected. The server only displays, records, advises and forwards operator commands. This is the most important design decision in the project.

---

## 2. System architecture

```
 +--------------------------- ESP32 (control core) ---------------------------+
 | sensors ----> readings ----> SAFETY LOGIC ----> motor driver ---> motor    |
 | (DHT22, ACS712, SW-420, IR, E-stop)   |  trips and latches locally          |
 |                                       v                                     |
 |                              snapshot + event queue                         |
 +---------------------------------------|-------------------------------------+
                                         | (network core, Wi-Fi)
                                         v
                     MQTT broker (Mosquitto) on a PC or Raspberry Pi
                       conveyor/telemetry   conveyor/event   conveyor/status
                       conveyor/cmd  <------------------------------+
                                         |                           |
                                         v                           |
                       Flask server (backend/app.py)                 |
                         - MQTT bridge                               |
                         - SQLite storage (readings, events, counts) |
                         - predictive maintenance                    |
                         - REST API and live stream (SSE) ---------- commands (PIN)
                                         |
                     +-------------------+-------------------+
                     v                   v                   v
                 Laptop browser     Phone browser       Another PC
                         (same live data, many clients)
```

### Why these choices

| Choice | Reason |
| --- | --- |
| MQTT | Light publish/subscribe protocol made for IoT. The ESP32 never needs to know who is watching. Last-will messages report a dead controller instantly |
| Flask | Small, readable Python. Easy to explain and to extend |
| SSE (Server-Sent Events) | One-way live stream from server to browser using plain HTTP. Simpler than WebSockets, reconnects automatically |
| SQLite | Single file, no server to install, enough for one conveyor |
| Canvas charts, no libraries | The dashboard works with no internet (labs often have none) |
| Two ESP32 tasks | The control loop runs on core 1 and never waits for the network; Wi-Fi and MQTT run on core 0 |

### How the ESP32 software is split

| Part | Core | Job |
| --- | --- | --- |
| `loop()` | 1 | Reads sensors, runs all safety checks, drives the motor, updates LEDs and buzzer, handles commands |
| `networkTask` | 0 | Keeps Wi-Fi and MQTT connected, publishes telemetry every second, receives commands |
| `displayTask` | 0 | Copies the snapshot every 250 ms and redraws the OLED only when the text changed. Looks for the OLED again every 5 s if it did not answer at boot |
| Command queue | | Network task puts commands in; control loop takes them out |
| Event queue | | Control loop puts events (START, FAULT, ...) in; network task publishes them |
| Snapshot | | Control loop writes the latest readings under a spinlock; network task copies them |

Because the two tasks only exchange data through queues and a snapshot, a slow or broken network can never delay a safety trip.

---

## 3. Bill of materials

| Qty | Part | Purpose | Notes |
| --- | --- | --- | --- |
| 1 | ESP32 DevKit V1, 30-pin | Controller and Wi-Fi | Pin numbers in this document are for this board |
| 1 | Mini conveyor with DC geared motor (6 to 12 V) | Machine | Note the motor's rated and stall current |
| 1 | TB6612FNG motor driver module | Drives the motor with PWM | 1.2 A continuous per channel. Use a bigger driver for bigger motors |
| 1 | ACS712 5 A module | Measures motor current | Use the 5 A version for small motors |
| 1 | DHT22 (AM2302) module | Temperature and humidity | Place against the motor housing |
| 1 | SW-420 vibration module | Vibration pulses | Has a sensitivity potentiometer |
| 1 | IR obstacle sensor module | Counts products | Output is LOW when an object is in front |
| 1 | 0.96-inch I2C OLED module (SSD1306, 128x64) | Local readout of state and readings | Address 0x3C (0x3D on some). Runs from 3.3 V |
| 1 | Push button (normally open) | Emergency stop | A real mushroom E-stop button can replace it |
| 1 | Active buzzer, 5 V | Fault alarm | Driven through a transistor |
| 1 | NPN transistor 2N2222 or BC547 | Buzzer driver | |
| 1 each | Green and red LEDs, 5 mm | Status | |
| 1 | Resistor 10 kohm | DHT22 pull-up | |
| 1 | Resistor 10 kohm | Voltage divider (upper) | |
| 1 | Resistor 20 kohm | Voltage divider (lower) | |
| 1 | Resistor 10 kohm | STBY pull-down | Keeps the driver off while the ESP32 boots |
| 1 | Resistor 1 kohm | Transistor base | |
| 2 | Resistor 220 ohm | LED current limiting | |
| 1 | Electrolytic capacitor 470 uF, 16 V | Across the motor supply at the driver | Absorbs motor current spikes |
| 1 | Ceramic capacitor 100 nF | Across the motor terminals | Reduces electrical noise |
| 1 | Motor supply 6 to 12 V | Powers the motor | Match the motor, rate for its stall current |
| 1 | USB cable and 5 V supply | Powers the ESP32 | |
| 1 | Breadboard or perfboard and jumper wires | Assembly | |
| 1 | PC or Raspberry Pi | Runs the broker and server | Same Wi-Fi network as the ESP32 |

---

## 4. Circuit connections

![Wiring diagram](circuit_diagram.svg)

The diagram is in [circuit_diagram.svg](circuit_diagram.svg) with a PNG copy, [circuit_diagram.png](circuit_diagram.png).

### 4.1 Pin map (matches `firmware/conveyor_esp32/config.h`)

**Motor driver (TB6612FNG)**

| ESP32 pin | Driver pin | Function |
| --- | --- | --- |
| GPIO25 | PWMA | Speed (PWM, 20 kHz) |
| GPIO26 | AIN1 | Direction |
| GPIO27 | AIN2 | Direction |
| GPIO17 | STBY | Enable. Add a 10 kohm resistor from STBY to GND |
| 3V3 | VCC | Logic supply |
| GND | GND | Common ground |
| Motor supply (+) through the ACS712 | VM | Motor power. See 4.3 |
| | AO1, AO2 | To the motor terminals. Swap them if the belt runs backwards |

**Sensors**

| ESP32 pin | Sensor pin | Notes |
| --- | --- | --- |
| GPIO4 | DHT22 DATA | 10 kohm resistor from DATA to 3V3. VCC to 3V3, GND to GND |
| GPIO32 | IR sensor OUT | VCC to 3V3, GND to GND. Output goes LOW on an object |
| GPIO33 | SW-420 DO | VCC to 3V3, GND to GND. Turn the potentiometer to set sensitivity |
| GPIO35 | ACS712 OUT through a divider | See 4.2. ACS712 VCC to 5 V (the ESP32 VIN pin) |
| GPIO13 | E-stop button, terminal 1 | Terminal 2 to GND. Pressed means the pin is pulled LOW |

**Indicators**

| ESP32 pin | Connection |
| --- | --- |
| GPIO19 | 220 ohm resistor, then green LED anode. LED cathode to GND |
| GPIO23 | 220 ohm resistor, then red LED anode. LED cathode to GND |
| GPIO18 | 1 kohm resistor to the base of the NPN transistor. Emitter to GND. Buzzer minus to the collector, buzzer plus to 5 V |

**I2C OLED display (SSD1306)**

| ESP32 pin | OLED pin | Notes |
| --- | --- | --- |
| GPIO21 | SDA | I2C data |
| GPIO22 | SCL | I2C clock |
| 3V3 | VCC | Use 3.3 V so SDA and SCL stay at 3.3 V |
| GND | GND | Common ground |

The pin order differs between modules (GND, VCC, SCL, SDA is common), so read the labels on yours. Most 0.96-inch 128x64 modules answer at address 0x3C and a few at 0x3D; change `OLED_ADDR` in `config.h` if yours differs. A 128x32 module also works if you set `OLED_HEIGHT` to 32, but only the header and the first two lines fit. The pull-up resistors on the module run from its own supply, so feeding it 3.3 V keeps the ESP32 pins safe. The firmware finds the display again every 5 s if it did not answer at boot.

The OLED shows a header bar with the state and the page number, then up to five lines of text. The four pages (changing every 2.5 s) are: both motor speeds and currents with the item count and temperature; currents, vibration and humidity; Wi-Fi and MQTT status with the boot count and E-stop state; the active safety limits. On a fault the screen stays on the fault name and shows the motor, the readings and what to do (press RESET, or release the E-stop).

### 4.2 The ACS712 voltage divider (important)

The ACS712 runs from 5 V, so its output swings around 2.5 V. The ESP32 ADC pin must never see more than 3.3 V. A divider scales the signal:

```
ACS712 OUT ---[ 10 kohm ]---+--- GPIO35
                            |
                        [ 20 kohm ]
                            |
                           GND
```

- Scaling factor: 20 / (10 + 20) = 0.667 (the firmware multiplies by `ADC_DIVIDER_RATIO` = 1.5 to undo it).
- At 0 A the sensor outputs 2.5 V, so the pin sees 1.67 V.
- The 5 A version gives 185 mV per ampere. At 5 A the sensor outputs 3.43 V, so the pin sees 2.28 V, inside the ADC range.
- GPIO35 is an ADC1 pin. ADC2 pins cannot be used while Wi-Fi is on, which is why GPIO35 was chosen.

If you use the 20 A (100 mV/A) or 30 A (66 mV/A) module, change `ACS_MV_PER_A` in `config.h`.

### 4.3 Power wiring

| Rail | Source | Feeds |
| --- | --- | --- |
| 5 V | USB into the ESP32, available on the VIN pin | ACS712 VCC, buzzer plus |
| 3V3 | ESP32 3V3 pin | DHT22, IR sensor, SW-420, OLED, TB6612 VCC, DHT22 pull-up |
| VBAT | Motor supply plus (6 to 12 V) | ACS712 IP+ |
| VMOT | ACS712 IP- | TB6612 VM |
| GND | Everything | All grounds joined, including the motor supply minus |

The ACS712 sits **in series with the motor supply**: VBAT goes into IP+, comes out of IP-, and continues to the driver's VM pin. The current to be measured must pass through it.

Rules:

- Never power the motor from the ESP32 3V3 or VIN pins.
- Join every ground. Without a common ground the signals have no reference.
- Fit the 470 uF capacitor across VM and GND at the driver, and the 100 nF capacitor across the motor terminals.
- Keep motor wires away from the sensor wires where you can.

### 4.4 Why these pins

| Decision | Reason |
| --- | --- |
| STBY on GPIO17, with a pull-down | GPIO14 outputs a short PWM burst at boot on the ESP32, which would start the motor. GPIO17 stays quiet, and the pull-down keeps the driver in standby until the firmware takes control |
| No use of GPIO0, 2, 12, 15 | They are boot-strapping pins and can stop the ESP32 from booting if loaded |
| No use of GPIO6 to 11 | Connected to the flash chip |
| GPIO34 to 39 | Input only, no internal pull-ups. Only GPIO35 is used, with an external divider |
| E-stop on GPIO13 | Has an internal pull-up, so only the button is needed |

### 4.5 Assembly order

1. Wire the ESP32 on the breadboard and connect only the USB. Flash the firmware first (section 5) with the motor supply **disconnected**.
2. Add the sensors one at a time and confirm each reading on the dashboard or Serial Monitor.
3. Add the LEDs, buzzer and E-stop. Press E-stop: the red LED and buzzer should start and the dashboard should show FAULT.
4. Connect the motor driver and motor, still with no motor supply. Check the STBY pull-down is fitted.
5. Add the ACS712 in the motor supply line.
6. Connect the motor supply and test at the lowest speed.

---

## 5. Firmware

Files: [firmware/conveyor_esp32/conveyor_esp32.ino](../firmware/conveyor_esp32/conveyor_esp32.ino) and [config.h](../firmware/conveyor_esp32/config.h).

### 5.1 Setup

1. Install the Arduino IDE 2.x.
2. In Settings, add this URL to Additional Boards Manager URLs: `https://espressif.github.io/arduino-esp32/package_esp32_index.json`.
3. Boards Manager: install **esp32 by Espressif Systems**, version **3.0 or newer** (the sketch uses the 3.x `ledcAttach` API).
4. Library Manager: install **PubSubClient** (Nick O'Leary), **ArduinoJson** (version 7), **DHT sensor library** (Adafruit), **Adafruit Unified Sensor**, **Adafruit GFX Library** and **Adafruit SSD1306** (for the OLED).
5. Select the board **ESP32 Dev Module** and the right port.
6. Edit `config.h`:

| Setting | Meaning |
| --- | --- |
| `WIFI_SSID`, `WIFI_PASS` | Your Wi-Fi |
| `MQTT_HOST` | IP address of the PC or Raspberry Pi running the broker |
| `MQTT_USER`, `MQTT_PASS` | Leave empty for an open broker on a private network |
| `DEFAULT_LIMIT_*` | First-boot safety limits (can be changed later from the dashboard) |
| `ACS_MV_PER_A` | Sensitivity of your ACS712 version |

7. Upload. Open the Serial Monitor at 115200 baud to see fault messages.

### 5.2 Safety logic

| Fault | Condition | Reaction time |
| --- | --- | --- |
| OVERTEMP | Temperature at or above the limit while running | Next DHT22 read (within 2 s) |
| OVERCURRENT, hard | Current above 1.5 times the limit | Within 200 ms |
| OVERCURRENT, sustained | Current above the limit for 0.5 s | About 0.7 s |
| VIBRATION | Pulse rate above the limit for 3 consecutive seconds | About 3 s |
| SENSOR | DHT22 fails 5 reads in a row while running | About 10 s |
| ESTOP | Emergency stop pressed (also checked at power-up) | Within 30 ms |

Rules that apply to every fault:

- The motor is switched off immediately (PWM 0, both inputs LOW, driver in standby).
- The fault is **latched**: it stays until someone sends a reset. A fault that clears by itself must not restart a machine.
- Start commands are refused while a fault is latched.
- Reset is refused while the E-stop is pressed, and refused after an over-temperature until the motor has cooled by 3 degrees below the limit.
- For the first 1.5 s after starting, current and vibration checks are skipped, because motors draw a surge when they start.
- The buzzer sounds for 15 s after a fault and then stops. The red LED stays on.

LED meaning: green steady = running, green slow blink = stopped and ready, red steady = fault.

### 5.3 Settings stored in the ESP32

The three safety limits are saved in the ESP32's flash memory (Preferences), so they survive a power cycle. Speed and the current-sensor zero are not stored; the zero is measured again at every boot with the motor off.

### 5.4 Calibration

1. **Current zero.** Power on with the motor stopped. The firmware measures the ACS712 zero level during boot. Press **Zero current sensor** on the dashboard whenever the motor is stopped to repeat it. With the belt stopped, the current reading should be close to 0.00 A.
2. **Current limit.** Run the belt at your normal speed and note the current. Set the limit to 1.3 to 1.5 times that, and below the motor's stall current.
3. **Vibration limit.** Run normally, note the vibration number, and set the limit to about 2.5 times that. Turn the SW-420 potentiometer until it counts a few pulses per second at normal running and stays quiet when the belt is stopped.
4. **Temperature limit.** The DHT22 reads the air near the motor, so it reads lower than the winding. Note the steady running temperature and set the limit 10 to 15 degrees above it.
5. **IR sensor.** Turn its potentiometer until the on-board LED lights only when an item is in front and not on the empty belt.

### 5.5 If a sensor behaves differently

| Observation | Change |
| --- | --- |
| Vibration module output idles HIGH and pulses LOW | In `setup()` change `RISING` to `FALLING` for `onVibPulse` |
| Item counts twice per item | Increase `IR_DEBOUNCE_US` |
| Belt runs backwards | Swap the motor wires on AO1 and AO2 |
| Current reads high with the motor stopped | Press Zero current sensor; check the divider resistors |

---

## 6. MQTT interface

| Topic | Direction | Content |
| --- | --- | --- |
| `conveyor/telemetry` | ESP32 to server | JSON readings, once per second |
| `conveyor/event` | ESP32 to server | JSON event (START, FAULT, ...) when something happens |
| `conveyor/status` | ESP32 to server | `online` (retained) and `offline` (the broker publishes it as the ESP32's last will if the connection dies) |
| `conveyor/cmd` | Server to ESP32 | JSON command, delivered at QoS 1 |
| `conveyor/sim/inject` | Server to simulator | Fault injection, used only with the simulated ESP32 |

**Telemetry example**

```
{"state":"RUNNING","fault":"NONE","speed":60,"temp":33.4,"hum":52.1,"current":0.712,"vib":3.2,"count":18,"estop":false,"rssi":-54,"uptime":412,"limits":{"temp":45,"current":1.5,"vib":8}}
```

| Field | Meaning |
| --- | --- |
| `state` | RUNNING, STOPPED or FAULT |
| `fault` | NONE, OVERTEMP, OVERCURRENT, VIBRATION, ESTOP or SENSOR |
| `speed` | PWM duty in percent |
| `temp`, `hum` | DHT22 readings (left out until the first valid read) |
| `current` | Motor current in amperes |
| `vib` | Vibration pulses per second |
| `count` | IR count since the ESP32 booted (the server turns this into a running total) |
| `limits` | Active safety limits |

**Commands** (`conveyor/cmd`)

| Command | Payload |
| --- | --- |
| Start | `{"cmd":"start"}` |
| Stop | `{"cmd":"stop"}` |
| Speed | `{"cmd":"speed","value":70}` (20 to 100) |
| Reset fault | `{"cmd":"reset"}` |
| Set limits | `{"cmd":"limits","temp":50,"current":1.8,"vib":10}` (any subset) |
| Zero current sensor | `{"cmd":"calibrate"}` (motor must be stopped) |

Useful tools on the broker machine:

```
mosquitto_sub -h localhost -t 'conveyor/#' -v
mosquitto_pub -h localhost -t conveyor/cmd -m '{"cmd":"start"}'
```

---

## 7. Server (Flask backend)

Files in [backend/](../backend/):

| File | Job |
| --- | --- |
| `app.py` | Flask app, MQTT bridge, REST API, live stream, command checking |
| `storage.py` | SQLite tables for readings, events and hourly production; shift totals |
| `analytics.py` | Predictive maintenance (section 9) |
| `simulator.py` | A simulated ESP32 with the same safety logic and message format |
| `static/` | The dashboard (`index.html`, `style.css`, `app.js`) |
| `test_logic.py` | Automated tests |

### 7.1 What the server does with each telemetry message

1. Stamps the time and marks the controller online.
2. Converts the ESP32's `count` (which restarts at zero on every reboot) into a running total, and adds new items to the hourly production table.
3. Calculates throughput (items per minute over the last 60 s).
4. Runs the health monitor.
5. Stores one reading every 5 s (kept for 7 days).
6. Broadcasts the result to every open browser.

A watchdog marks the controller offline if no telemetry arrives for 5 s, and the broker's last-will message does the same within moments of a dropped connection.

### 7.2 REST API

| Method and path | Purpose |
| --- | --- |
| `GET /` | The dashboard |
| `GET /stream` | Live stream (SSE) with `hello`, `telemetry`, `status` and `event` messages |
| `GET /api/info` | Mode, limit ranges, whether simulator controls are on |
| `GET /api/state` | Latest telemetry and connection status |
| `GET /api/history?minutes=10` | Stored readings for the charts |
| `GET /api/events?limit=100&faults=1` | Event log, optionally only faults and warnings |
| `GET /api/production?hours=12` | Items per hour, today's total and this shift's total (shifts start at 06:00, 14:00 and 22:00 server time) |
| `GET /api/export.csv?minutes=60` | Readings as a spreadsheet file |
| `POST /api/command` | Send a command (needs the PIN) |
| `POST /api/sim/inject` | Simulator fault injection (needs the PIN, simulator only) |

Example command from a terminal:

```
curl -X POST http://localhost:5000/api/command -H 'Content-Type: application/json' -H 'X-Control-Pin: 1234' -d '{"cmd":"speed","value":70}'
```

### 7.3 Security

| Measure | Detail |
| --- | --- |
| Operator PIN | Every command needs it. Set it with `CONTROL_PIN`. The default `1234` is for demos only and the server prints a warning |
| Throttling | 5 wrong PINs in 60 s from one address blocks that address for the rest of the minute |
| Input checking | Commands and limits are validated against fixed ranges before reaching MQTT |
| Audit log | Every accepted command and every refused PIN is stored as an event with the sender's address |
| Local limits win | The ESP32 re-checks limit ranges, so a bad message cannot disable protection |

For anything beyond a private network: use a broker username and password, serve the dashboard over HTTPS through a reverse proxy (Caddy or Nginx), and do not open the broker port to the internet without TLS.

### 7.4 Making it genuinely remote

| Option | How | Use for |
| --- | --- | --- |
| Local network | Broker and server on one PC or Raspberry Pi. Any device on the same Wi-Fi opens `http://<pc-ip>:5000` | The demo and viva |
| Private VPN | Install Tailscale on the server and on your phone or laptop, then open the server's Tailscale address | Remote access with no public exposure |
| Cloud server | Run Mosquitto and the Flask app on a small cloud machine; the ESP32 connects to it over the internet | A deployment. Needs broker passwords and TLS |

---

## 8. Dashboard guide

Open `http://<server-ip>:5000`.

| Area | What it shows |
| --- | --- |
| Top bar | Mode (simulation or live hardware), broker connection, controller online or offline, and whether this page is receiving the live stream |
| Alert banner | Appears on a FAULT (with what to check) and when the controller or broker is down |
| Status strip | RUNNING, STOPPED, FAULT or OFFLINE badge with speed, uptime, Wi-Fi strength, E-stop state and last update |
| Reading tiles | Temperature, current and vibration each show a thin bar against their limit (green, then amber from 70 percent, then red at the limit). Also item total, throughput and humidity |
| Live trends | One chart at a time (Temperature, Current or Vibration tab) with the limit drawn as a dashed line. Choose 2 minutes, 10 minutes or 1 hour. Hover the chart to read exact values |
| Alerts and fault history | Every event with time, level and message. Filter to faults and warnings. Export CSV downloads the stored readings |
| Control panel | PIN field, Start, Stop, Reset fault, speed slider, editable safety limits, Zero current sensor. Buttons enable only when the action makes sense: Start only when stopped, Reset only during a fault |
| Predictive maintenance | Health ring from 0 to 100, plus the reason for any warning |
| Production | Items today, items this shift, and a bar chart of items per hour |
| Simulator | Only in simulation mode: inject faults |

The dashboard uses a light, flat theme with no animations beyond the status dot, and works on a phone. Safety limits are folded away under a "Safety limits" heading in the control panel.

### Five-minute demonstration script

1. Run `./run_demo.sh` and open the page. Point out the three connection indicators.
2. Enter the PIN and press **Start**. The belt moves, the item count and throughput climb, the charts fill.
3. Open the same address on a phone on the same network. Both screens update together: that is the distributed dashboard.
4. Move the speed slider and press **Set**. The belt, current and vibration change.
5. Press **Bearing wear** in the simulator. Current and vibration creep up. The health ring falls and the page says it is watching them. A warning appears before any limit is reached.
6. Press **Clear all**, **Stop**, then **Overheat motor**, and **Start**. The temperature climbs, the page predicts the time to the limit, then the motor trips. The banner turns red and the fault is logged.
7. Press **Reset fault** while hot: it is refused. Press **Clear all**, wait for the motor to cool, reset again, and it is accepted.
8. Press **Press E-stop**, then **Clear all** and reset: the E-stop must be released before a reset is allowed.
9. Press **Export CSV** to download the readings for the report.

---

## 9. Predictive maintenance

Implemented in [backend/analytics.py](../backend/analytics.py). It needs no cloud service and no training data.

### 9.1 Learned normal for current and vibration

- Motor current and vibration both depend on belt speed, so a separate baseline is kept for each 20-percent speed band.
- For the first 30 running seconds in a band (ignoring the first 3 s after a start) the monitor learns the mean and spread.
- After that, each new reading is compared with the baseline as a z-score: how many spreads above normal it is. A floor is applied to the spread (0.05 A for current, 0.7 pulses/s for vibration) so quiet sensors do not give huge scores from tiny changes.
- A reading above 3.5 spreads five times in a row is reported as an **anomaly**. A smoothed score above 2 puts the metric on the **watching** list, which shows as "watching motor current" before any warning.
- The baseline keeps adapting only very slowly, and only from readings that look normal, so a slow fault cannot teach it that the fault is normal.

### 9.2 Overheating forecast

Warm-up and a real overheating problem both look like a rising temperature. They differ in where the temperature is heading. The monitor looks at three consecutive 20-second averages and works out whether the curve is flattening, as a healthy warm-up does, and where it would settle. A warning appears only if the temperature is already above 70 percent of the limit, is rising by at least 1 degree per 20 s, and is heading for a level above the limit. It must hold for 8 consecutive checks, then it shows the estimated time to the limit.

### 9.3 Health score

Starts at 100 and loses points for current and vibration drift, for being close to the temperature limit, and for a temperature forecast. 80 or more is healthy, 50 to 79 is watch, below 50 is critical.

### 9.4 How well it works

Measured with the built-in simulator, which models the motor with random noise:

| Test | Result |
| --- | --- |
| Normal runs of 15 minutes at 20, 40, 60, 80 and 100 percent speed, 60 random seeds each | 0 false alarms in 300 runs |
| Gradual bearing wear, 60 random seeds | Warned in 60 of 60, at least 9 s and typically 18 s before the hard trip. The "watching" hint came about 40 s before the trip |
| Cooling failure (slow overheating), 60 random seeds | Warned in 60 of 60, at least 30 s and typically 34 s before the trip |

These are simulator results. On a real machine the thresholds in `analytics.py` (listed at the top of the file) need tuning against its actual behaviour, and the real motor's thermal behaviour is much slower than the simulated one.

---

## 10. Running the project

### 10.1 Demo with no hardware

```
./run_demo.sh
```

This creates a Python environment, installs Flask and paho-mqtt, and starts the server with the built-in simulator on http://localhost:5000. PIN: `1234`.

Options: `./run_demo.sh --port 8000`, or set `CONTROL_PIN=4821` first to change the PIN.

### 10.2 Real hardware

On the PC or Raspberry Pi that will run the broker and server:

```
sudo apt install mosquitto mosquitto-clients
```

Create `/etc/mosquitto/conf.d/conveyor.conf`:

```
listener 1883
allow_anonymous false
password_file /etc/mosquitto/passwd
```

Create the broker user, restart, then start the server:

```
sudo mosquitto_passwd -c /etc/mosquitto/passwd conveyor
sudo systemctl restart mosquitto
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
MQTT_USER=conveyor MQTT_PASSWORD=yourpassword CONTROL_PIN=4821 .venv/bin/python app.py --mqtt-host localhost
```

Put the same broker user and password, and this machine's IP address, in `firmware/conveyor_esp32/config.h`, then flash the ESP32. Allow ports 1883 and 5000 through the firewall if needed.

### 10.3 Simulated ESP32 over a real broker

Useful to test the whole MQTT path without the board:

```
backend/.venv/bin/python backend/simulator.py --host localhost
backend/.venv/bin/python backend/app.py --mqtt-host localhost --sim-controls
```

### 10.4 Project layout

```
README.md
run_demo.sh
docs/
    DOCUMENTATION.md
    circuit_diagram.svg
    circuit_diagram.png
firmware/conveyor_esp32/
    conveyor_esp32.ino
    config.h
backend/
    app.py
    storage.py
    analytics.py
    simulator.py
    test_logic.py
    requirements.txt
    static/
        index.html
        style.css
        app.js
```

---

## 11. Testing and verification

### 11.1 Automated tests

```
cd backend
.venv/bin/python -m unittest test_logic -v
```

20 tests cover: start and counting, over-temperature trip and latch, reset refused while hot, start refused during a fault, E-stop must be released, jam trips over-current immediately, vibration needs several samples, limit and speed validation, command validation, storage and production buckets, no false alarms in normal runs, early warning for bearing wear, and a countdown before an overheat trip.

### 11.2 Hardware bring-up checklist

| Step | Action | Expected result |
| --- | --- | --- |
| 1 | Power the ESP32 with the motor supply off | Green LED blinks slowly. Dashboard shows the controller online |
| 2 | Warm the DHT22 with a finger | Temperature rises on the dashboard |
| 3 | Pass an object in front of the IR sensor | Count rises by one on the dashboard and the OLED |
| 4 | Tap the table near the SW-420 | Vibration value jumps |
| 5 | Press E-stop | Red LED and buzzer, FAULT: Emergency stop |
| 6 | Release E-stop and press Reset | Fault clears, state STOPPED |
| 7 | Switch on the motor supply, press Zero current sensor, Start at 20 percent | Belt moves, current is a small steady value |
| 8 | If the belt runs backwards | Swap the motor wires on AO1 and AO2 |
| 9 | Briefly hold the belt (a few seconds at low speed) | FAULT: Over-current, motor stops |
| 10 | Lower the temperature limit to just above room temperature and run | FAULT: Over-temperature, then restore the limit |
| 11 | Switch off the router while running | The belt keeps running, the dashboard shows OFFLINE. Press E-stop while offline: the motor still stops |
| 12 | Switch the router back on | Controller returns online without restarting |

### 11.3 Acceptance criteria

| Requirement | Pass condition |
| --- | --- |
| Motor stops on any fault without the network | Test 11 passes |
| Faults latch | Motor does not restart by itself after a fault clears |
| Commands are authorised | Wrong PIN returns an error and is logged |
| Multiple viewers | Two browsers show the same live values |
| Data survives a server restart | History and counts are still there after restarting the server |

### 11.4 What has and has not been verified

See [section 15](#15-verification-status) for the exact status of each part.

---

## 12. Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| Dashboard says "Broker not connected" | The server cannot reach Mosquitto. Check `systemctl status mosquitto`, the `--mqtt-host` value and the broker credentials |
| Broker connected but controller offline | The ESP32 is not publishing. Check Wi-Fi name and password, `MQTT_HOST`, broker credentials. Watch `mosquitto_sub -t 'conveyor/#' -v` |
| ESP32 cannot connect to the broker | Mosquitto 2.x only listens on localhost unless a `listener` line is present (section 10.2). Open port 1883 in the firewall |
| Temperature is missing or the SENSOR fault trips | DHT22 wiring or the pull-up resistor. DATA must go to GPIO4 with 10 kohm to 3V3 |
| Current reads about 0.4 A with the motor stopped | Offset not calibrated. Stop the motor and press Zero current sensor |
| Current reading jumps around | Add the 470 uF capacitor at the driver, keep sensor wires away from motor wires, check the divider resistors |
| Motor does not move | STBY is LOW (check GPIO17 wiring), no motor supply on VM, or speed below the motor's minimum. Try 60 percent |
| Motor starts for an instant when powered up | STBY pull-down missing |
| Over-current trip on every start | Start-up surge. Raise the current limit, or raise `STARTUP_GRACE_MS` |
| Count rises with no objects | IR sensitivity too high. Turn its potentiometer, shield it from sunlight |
| Count is double | Reduce sensitivity or raise `IR_DEBOUNCE_US` |
| Vibration always zero, or always high | Adjust the SW-420 potentiometer. If it idles HIGH, change the interrupt edge (5.5) |
| Dashboard lists "Command refused: wrong PIN" | The PIN field is empty or wrong |
| "too many wrong PIN attempts" | Wait one minute |
| Browser shows "reconnecting" | The server stopped or the network dropped. It reconnects by itself |
| Upload fails with a `ledcAttach` error | ESP32 core older than 3.0. Update it in Boards Manager |
| `mqtt.setBufferSize` or JSON errors | Install ArduinoJson version 7, not 6 |

---

## 13. Limitations and future work

| Limitation | Possible improvement |
| --- | --- |
| The DHT22 measures air near the motor, not the winding | Use a DS18B20 or NTC thermistor glued to the motor casing |
| The E-stop is a normally open button; a broken wire is not detected | Use a normally closed contact and treat an open circuit as pressed |
| ACS712 resolution is about 6 mA per ADC step, with noise | Use an INA219 or INA226 current monitor over I2C |
| Vibration is a pulse count, not acceleration | Use an MPU6050 or ADXL345 and compute RMS or FFT features |
| Events generated while Wi-Fi is down are queued only up to 16 | Log to the ESP32 flash or an SD card |
| MQTT is unencrypted on the local network | Use TLS (port 8883, `WiFiClientSecure`) and per-device credentials |
| Analytics are statistical rules | Train an anomaly model (for example an isolation forest) on logged data from the real conveyor |
| One conveyor only | Add a device id to the topics (`conveyor/<id>/telemetry`) and a device selector on the dashboard |
| Open-loop speed | Add a belt encoder or tachometer and close the speed loop |

---

## 14. Viva preparation

**Why MQTT instead of HTTP?** It is publish/subscribe, so the ESP32 sends once and any number of consumers receive. It has very small messages, handles unreliable Wi-Fi well, and supports a last-will message that reports a dead device at once.

**What makes the dashboard "distributed"?** The data is not served by the ESP32 itself. It goes through a broker to a server, and any number of browsers on any device connect to that server and see the same live data. The system parts (controller, broker, server, clients) can run on different machines.

**What happens if Wi-Fi fails?** The ESP32 keeps running and protecting the motor, because the safety logic runs locally in its own task. The dashboard marks the controller offline. When Wi-Fi returns it reconnects automatically.

**Why latch faults?** A machine that restarts by itself when a fault condition clears is dangerous. A person must check the machine and press reset.

**Why does the ACS712 need a divider?** Its output is up to about 3.4 V with a 5 V supply, which would damage the ESP32 ADC. A 10k/20k divider scales it to about two thirds.

**Why a pull-down on STBY?** Pins float during boot. The pull-down keeps the driver off until the firmware sets the pin.

**Why GPIO35 for current?** It is an ADC1 pin. ADC2 pins cannot be read while Wi-Fi is on.

**How does the predictive maintenance work?** It learns normal current and vibration per speed band and flags readings several spreads above normal that persist. For temperature it estimates where the curve is heading from three consecutive averages and warns if that is above the limit.

**How do you stop the motor quickly without blocking on the network?** Two tasks on two cores. The control loop on core 1 never calls network functions; it exchanges data with the network task through queues.

**How is the PIN protected?** It is compared in constant time, wrong attempts are rate-limited and logged, and it should be sent over HTTPS when the dashboard is exposed beyond the local network.

---

## 15. Verification status

This section records what was actually checked when the project was written, so nobody mistakes "written" for "proven on the bench".

| Part | Status | How |
| --- | --- | --- |
| Firmware compiles | Verified | Compiled with arduino-cli for ESP32 Dev Module with core 3.3.12, PubSubClient 2.8, ArduinoJson 7.4.3, DHT sensor library 1.4.7. Result: 71 percent of flash, 14 percent of RAM, no errors |
| Firmware runs on a real ESP32 with the sensors and motor | **Not tested** | No hardware was available. Use the bring-up checklist in 11.2. Calibrate the limits and re-check pin wiring against the diagram. Expect to tune the vibration edge and the IR debounce for your actual modules |
| Server, REST API, command checking, PIN and throttling | Verified | Run against the simulator and with curl |
| Full MQTT path | Verified | Simulated ESP32 and the Flask server connected through a real broker (amqtt). Commands travelled HTTP to MQTT to the simulated controller, a jam fault came back, and killing the simulator made the dashboard show OFFLINE through the last-will message. Not tested against Mosquitto itself, which behaves the same for these features |
| Dashboard | Verified | Rendered in headless Chrome in light and dark themes, in RUNNING and FAULT states, with live data streaming |
| Predictive maintenance | Verified on simulated data only | See 9.4. Real motors will need threshold tuning |
| Automated tests | Passing | 20 tests, also run with the clock set to an Indian time zone |
| Circuit diagram | Drawn from the firmware pin map | Cross-check against your own modules' pin labels, because module pin order differs between manufacturers |

Two bugs found and fixed during verification, worth knowing because they show the value of testing:

1. The first overheating forecast raised false alarms during normal warm-up. It was replaced by the steady-state estimate in 9.2 and checked across 300 random normal runs.
2. Production was grouped by UTC hour, so in a time zone with a half-hour offset the "this shift" total missed items. It now groups by local hour.
