## ABSTRACT
Small conveyors in workshops and teaching labs are usually run blind: a switch starts the motor, and nobody knows the belt is in trouble until it stops. We built a two-motor bench conveyor that reports on itself. An ESP32 microcontroller samples motor current every 200 ms, air temperature near the motor every 2 s, belt vibration as pulses per second and finished items through an infrared beam. Once a second it publishes all of this as one JSON record over MQTT. A Flask server on a laptop stores each record in SQLite for seven days and pushes it to a browser dashboard through Server-Sent Events. The dashboard draws live trends over 2-minute, 10-minute or 1-hour windows and lets an operator start, stop and set the speed of each motor; every command is confirmed by the controller before the screen changes. Protection stays on the ESP32, so a dropped Wi-Fi link never delays a trip. The server adds speed-aware drift detection, a temperature-rise forecast and a read-only Gemini assistant that explains trends in plain language. The hardware has not yet been bench tested. What has been checked is the software: 54 of 54 Python tests, 44 of 44 firmware logic checks compiled on a PC, and 16 of 16 checks over a real MQTT broker with a simulated controller.

## KEYWORDS
Conveyor monitoring, ESP32, MQTT, Real-time web dashboard, Internet of Things, Condition monitoring, Embedded motor control.

## I. INTRODUCTION
Conveyors carry material between almost every pair of stations in a factory, a warehouse or a mine. The motors that drive them wear out in predictable ways. Current creeps up as bearings dry out, the casing runs warmer, and the frame starts to shake. These signs show up hours or days before a breakdown, but only if somebody is recording them. Larger plants do this with PLCs and SCADA software. Small lines, training rigs and student projects rarely do, mostly because of cost.

Cheap Wi-Fi microcontrollers and open messaging standards have changed that. The Internet of Things [5] and the cyber-physical systems view of Industry 4.0 [6] both rest on the same simple idea: put a sensor on the machine, send its readings over the network, and look at them somewhere else. A board that costs a few hundred rupees can now do all three.

Moving data off the machine raises one awkward question. If the server or the network is slow, does the machine still protect itself? We decided early that it must. The ESP32 on our conveyor reads its own sensors, makes its own trip decisions and latches its own faults. The network carries copies of the readings and the operator's commands, nothing more. If the laptop is switched off, the belt still stops on an overload.

This paper describes that system with most attention on how data is captured, moved, stored and shown. Section II looks at related work. Section III covers the hardware, the acquisition path, the message format, the dashboard and the safety logic. Section IV reports the tests we have been able to run and is direct about what has not been tested. Sections V and VI conclude and list next steps.

## II. RELATED WORK
Anusha et al. [1] reviewed published work on IoT, cloud services, edge computing and machine learning for conveyor maintenance in 2024. The signals they saw most often were vibration, temperature, current and voltage. Wang et al. [2] ran an IoT platform with a LightGBM model on a working mine conveyor for three months. They logged belt speed, motor and drum temperature, motor current and belt tension. They reported good results, but the model ran only on a server.

For a low-cost setup, the same authors [3] built an ESP32 node to measure vibration, current and temperature. The node sent the readings over MQTT to AWS IoT Core. They used DynamoDB for storage and an Extra Trees classifier to predict faults. Gupta and Shivhare [4] ran a TinyML vibration model directly on the ESP32. We drew on the survey by Chandola et al. [7] for the statistics behind our drift alarms.

Most of these systems put all the processing in the cloud [2], [3] or all of it on the device [4]. We split the work between the controller and a server on the same local network. The controller handles the time-critical work, and the server handles storage, charts and trend analysis. We can run the line and view its data without an internet connection.

## III. SYSTEM DESIGN

### A. Overview
Fig. 1 shows the two halves of the system. On the machine side an ESP32 DevKit V1 [10] drives two geared DC motors through a Toshiba TB6612FNG dual H-bridge [11]. Its inputs are two Allegro ACS712 Hall-effect current sensors [12], an AM2302 (DHT22) temperature and humidity sensor [13], an SW-420 vibration switch, an infrared beam for counting items and a two-contact emergency stop button. Outputs include a small I2C OLED screen, status LEDs and a buzzer.

On the supervisory side, an Eclipse Mosquitto broker [8] passes MQTT [9] messages between the ESP32 and a Python Flask application [16]. The application writes to SQLite [18] and serves the dashboard to any browser on the network.

[[FIG 3.1]]

The ESP32 has two cores, and we used both under FreeRTOS. Core 1 runs the control loop: it reads sensors, checks every fault rule, updates the motor PWM and trips the drive when needed. Core 0 runs two background tasks. `networkTask` keeps Wi-Fi and MQTT connected, retrying every 8 s and 3 s respectively. `displayTask` redraws the OLED every 250 ms. The cores share data only through FreeRTOS queues and a snapshot structure guarded by a spinlock. A broker that takes ten seconds to reconnect therefore costs the control loop nothing.

### B. Data acquisition
Each signal is read at a rate that matches how fast it can change.

Motor current is the fastest. Every 200 ms the firmware takes 100 ADC samples per motor over 10 ms. At a 20 kHz PWM frequency that window spans 200 switching cycles, so the average is the true mean current and not a snapshot of one PWM edge. The ACS712-05B gives 185 mV per ampere around a 2.5 V midpoint and can swing to 3.43 V at 5 A. That is above the 3.3 V limit of the ESP32's ADC, so a 10 kΩ / 20 kΩ divider scales the output by two thirds. Both channels use ADC1 pins (GPIO34 and GPIO35), because ADC2 cannot be read while Wi-Fi is on.

Temperature and humidity come from the DHT22 every 2 s, which is the fastest the part allows. The SW-420 produces a pulse each time its contact is shaken open. The firmware counts these and reports pulses per second. The infrared beam generates an interrupt each time an item breaks it, and the count is kept with a boot number so that items counted during a network outage are not lost or added twice.

The control loop gathers all of this into a single snapshot. Once a second `networkTask` turns that snapshot into a JSON message of at most 900 bytes. It holds the machine state and any active fault, average speed, temperature, humidity, total current, vibration rate, item count, boot number, E-stop state, Wi-Fi signal strength (RSSI) and uptime. It also includes an array with each motor's own speed and current, and the trip limits currently in force. Sending the limits with every record means the dashboard always draws the same thresholds the controller is using.

### C. Messaging
We use five MQTT topics. `conveyor/telemetry` carries the 1 Hz record. `conveyor/event` carries state changes as they happen. `conveyor/status` holds a retained `online` message, and the broker publishes `offline` through the Last Will and Testament if the ESP32 drops off without warning. `conveyor/cmd` carries operator commands at QoS 1, and `conveyor/ack` carries the replies.

Every command from the server has a running correlation number (`cid`). The ESP32 checks the command and its range, then answers on `conveyor/ack` with the same `cid`, the motor it applied to, an accept or reject flag and, if rejected, the reason. It then sends a fresh telemetry record straight away rather than waiting for the next second. The dashboard does not show a speed change as done until this acknowledgement arrives. The operator never sees a button that says "running" while the belt is in fact stopped.

### D. Storage and visualization
The Flask server subscribes to all five topics. Each telemetry record becomes a row in the `readings` table. Events, shift production totals, settings and AI notes go into four smaller tables. Readings older than seven days are pruned automatically, and any time range can be downloaded as a CSV file for analysis in a spreadsheet.

New records reach the browser through Server-Sent Events, so the page updates without polling. The dashboard (Fig. 2) shows the machine state, a panel for each motor with its speed and current, temperature, vibration, the item count for the shift and a list of recent alarms. Trend charts are drawn on HTML Canvas with the trip limit as a line. The operator can switch the time window between 2 minutes, 10 minutes and 1 hour. A newly opened page fills its charts from stored history first, then continues live.

Anyone on the network can view the page, but every action that moves the belt needs a PIN. The server compares the PIN in constant time and blocks an address for a while after five wrong attempts within 60 s.

[[FIG 3.8]]

### E. Local protection
Data collection is only useful if the machine survives long enough to collect it. The control loop checks six faults on every pass: hard overcurrent, sustained overcurrent, overtemperature, excess vibration, sensor failure and emergency stop. Table I lists the default rules.

Any fault stops both motors, because both drive the same belt. PWM goes to zero, the direction pins are cleared and GPIO17 goes low. That pin feeds the driver's STBY input and the relay that supplies motor power. For current and sensor faults the record names which motor was at fault. The fault is also written to flash through the ESP32 Preferences API, so it survives a reset or a power cut. The motors will not restart until someone clears the fault from the dashboard or holds the START button for 3 s. A reset is refused while the E-stop is pressed, or while the temperature is still within 3.0 °C of its limit.

Motors draw a large current at start-up, so current and vibration checks are paused for 1500 ms after every start or speed step. No software limit can be set above the driver's 1.2 A continuous rating. If the loop itself hangs for 5 s, a watchdog resets the chip. A 10 kΩ pull-down on STBY keeps the driver off while the chip reboots.

**TABLE I: Safety faults and trip criteria (every fault stops both motors and latches)**

| Fault | Trip rule (default) | Reaction |
| --- | --- | --- |
| OVERCURRENT, hard | motor current ≥ 1.5 × limit (1.5 A) | ≤ 200 ms |
| OVERCURRENT, sustained | current ≥ limit (1.0 A) for 500 ms | ≈ 700 ms |
| OVERTEMP | air temperature ≥ 45.0 °C | ≤ 2 s |
| VIBRATION | > 8.0 pulses/s for 3 s | ≈ 3 s |
| SENSOR | 5 failed DHT22 reads, or ACS712 outside 500–4600 mV | 10 s / 1 s |
| ESTOP | contact opens (GPIO13 HIGH) | ≤ 30 ms |

The emergency stop (Fig. 3) works in hardware as well as software. Its first contact sits in series with the relay coil that switches motor power (`VMOT`, nominally 6.0 V). Pressing the button opens the coil circuit and cuts the supply, whatever the firmware is doing. Its second contact ties GPIO13 to ground. When that opens, the input is pulled high and the firmware records an `ESTOP` trip within 30 ms. The design follows the ideas in ISO 13850 [14] and IEC 60204-1 [15], but it is a teaching prototype and has not been certified.

[[FIG 3.3]]

Pin choices avoided the ESP32's known traps. The strapping pins (GPIO0, 2, 12 and 15) and the flash pins (GPIO6 to 11) are unused. Both motor channels share the direction pins (GPIO26 and GPIO27), which turn the motors the same way and free two pins for I2C. Speed is set separately for each motor by PWM on GPIO25 and GPIO16. The STOP button on GPIO39 has an external 10 kΩ pull-up, since GPIO34 to 39 have no internal one.

[[FIG 3.5]]

### F. Trend analysis and the advisor
Trip limits catch a failure when it happens. To see one coming, `backend/analytics.py` watches for slow drift. Normal current and vibration depend on speed, so the server keeps a separate baseline for each of five 20 % PWM bands. In the first 30 s of steady running in a band, it learns a mean and variance with an exponentially weighted average ($\alpha = 0.003$). Floors of 0.05 A and 0.7 pulses/s on the standard deviation stop a very quiet baseline from turning noise into alarms. Five readings in a row with $z > 3.5$ raise an anomaly. A smoothed $z \ge 2.0$ marks the signal for the operator to watch.

For temperature, the server averages three 20 s segments. If the reading is above 70 % of the limit, rising at least 1.0 °C per segment and heading for a plateau above $T_{\text{limit}}$, it estimates the time left before a trip ($t_{\text{ETA}}$). It shows that estimate once it has held for eight intervals. All of this rolls up into a health score from 0 to 100: healthy at 80 or above, watch from 50 to 79, critical below 50.

The last piece is `backend/ai.py`, which sends a summary to the Google Gemini API [17] (`gemini-3.8-flash`). The summary holds the limits, the per-motor figures, the health score and a 30-minute linear fit for each signal ($R^2$, slope per 10 minutes, and whether the speed changed). Gemini returns JSON with a severity, likely causes such as bearing wear, belt misalignment or a sagging supply, and what to inspect. Its output is only displayed. The AI code has no path to `conveyor/cmd`, so nothing it writes can move the belt or change a limit.

## IV. VALIDATION AND RESULTS

### A. How we tested
We have not yet built and run the conveyor on a bench, so this section reports software tests only. They ran in three places:
1. `backend/test_logic.py`, a Python suite covering command handling, the database, baselines, the temperature forecast and how the Gemini prompt is built and cleaned.
2. `firmware/host_test/run.sh`, which compiles the ESP32 control code on a 64-bit Linux PC against stand-in Arduino, FreeRTOS and register headers. This exercises PWM, trips, the flash latch and the buttons without the chip.
3. An end-to-end run in which the real Flask server talked through a Mosquitto-compatible broker to a simulated ESP32. This tested commands, acknowledgements, link drops and count recovery.

### B. Results
All 54 Python tests passed. They cover command checks, per-motor speed, `cid` matching, PIN throttling and database upgrades. One test restarts the simulated controller in the middle of a network outage. Because each count carries a boot number and is written in one SQLite transaction, the server's total came out exact, with no missing or doubled items. Another test confirms the Gemini module can read data but cannot reach the command path.

All 44 firmware logic checks passed. A current above 1.5 times the limit tripped at once; a smaller overload tripped only after 500 ms. A start-up surge inside the 1500 ms grace period did not trip. Every trip stopped both motors and named the right one. The fault survived a simulated reboot, and the controller refused to restart until it had cooled and received a reset.

The broker run passed 16 of 16 checks, including 1 Hz telemetry, the offline message when the simulated board vanished, and an acknowledgement for every command. With faults injected in the simulator, the drift detector flagged simulated bearing wear 9 to 18 s before the hard trip. It flagged a thermal runaway at least 30 s ahead in all 60 random seeds. In 300 normal simulated runs it raised no false alarm.

**TABLE II: Host-based and simulation verification**

| Suite | Result | What it verifies |
| --- | --- | --- |
| Python unit tests | 54 / 54 | command parsing, PIN throttling, count recovery, trend regression, AI isolation |
| Firmware logic checks (host C++) | 44 / 44 | dual-motor trip, culprit attribution, latch persistence, E-stop, cooldown reset |
| Broker integration (simulated ESP32) | 16 / 16 | QoS 1 delivery, acknowledgements, offline detection, telemetry |
| Predictive model runs (synthetic) | 300 runs | no false alarms on nominal runs; early warning on bearing wear and thermal rise |

### C. Limitations
The biggest gap is hardware. The firmware has not been built with the real ESP32 toolchain or flashed to a board. We have not measured electrical noise, interrupt jitter, switch bounce or back-EMF from the motors, and the timings in Table I are design values, not measurements.

The sensors set their own limits. The DHT22 reads the air near the motor, not the winding, and only every 2 s, so a fast temperature spike would be missed. With the divider in place, one ADC step on the current channel is about 6.5 mA. Averaging 100 samples helps, but the real noise floor is still unknown. The SW-420 counts shakes; it does not measure acceleration or frequency.

The E-stop is a teaching design. A certified circuit under ISO 13850 [14] or IEC 60204-1 [15] would need a monitored two-channel safety relay and force-guided contacts. The MQTT link also runs without TLS, so the system belongs on a closed lab network for now.

## V. CONCLUSION
We built an ESP32-based monitoring and control system for a two-motor conveyor. It samples current, temperature, vibration and item count at rates suited to each signal, sends a complete record every second over MQTT, keeps a week of history in SQLite and shows it live in a browser. Operators can run each motor from the dashboard, and every command is confirmed by the controller. All protection runs on the ESP32 itself, so losing the network or the server never weakens it. Above that, the server watches for slow drift and offers plain-language advice that cannot touch the machine. The software passed 54 Python tests, 44 firmware checks and 16 broker checks. Bench tests on real hardware are the next step.

## VI. FUTURE SCOPE
First, the firmware will be compiled for the ESP32, flashed and run on the real belt, so that sampling rates, trip times and noise can be measured instead of assumed. Several sensors would also improve. Digital current monitors such as the INA219 or INA226 would replace the ACS712 and its divider. A DS18B20 or thermistor fixed to each motor casing would replace the air sensor. A three-axis MEMS accelerometer would allow frequency-based vibration analysis on the chip with TinyML [4]. On the network side, MQTT over TLS with client certificates would make the system fit for a shared plant network. A certified safety relay, designed to ISO 13850 [14] and IEC 60204-1 [15], would take the E-stop beyond a teaching prototype.
