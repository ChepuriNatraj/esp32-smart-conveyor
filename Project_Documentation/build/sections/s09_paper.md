## ABSTRACT
Material transport systems in automated facilities require responsive local protection alongside supervisory health monitoring to prevent equipment damage and operational downtime. This paper presents the architecture, implementation, and host-level verification of an Internet of Things monitoring and control system for a miniature dual-motor conveyor belt. The design enforces an explicit separation of concerns: an Espressif ESP32 microcontroller executes real-time sensor acquisition, dual-channel motor control, deterministic threshold tripping, and non-volatile fault latching across dual processing cores, while a local Flask application provides telemetry logging, state visualization, and advisory diagnostics. Sensing modalities include discrete current monitoring for both direct-current motors, air temperature near the motor, mechanical vibration, and infrared product detection, supplemented by a hardwired emergency stop circuit. Supervisory capabilities incorporate baseline statistical drift detection, asymptotic thermal rise forecasting, and an external Gemini generative advisor operating strictly in a read-only support capacity. Because physical bench deployment has not yet been conducted, system verification is established through comprehensive host-level testing. The implementation successfully passes 54 Python unit tests, 44 PC-hosted firmware logic checks, and 16 broker integration trials, validating fail-safe latching, command handshakes, and diagnostic isolation without relying on unverified hardware claims.

## KEYWORDS
Condition monitoring, Conveyor belt systems, Embedded safety logic, ESP32 microcontroller, Internet of Things, MQTT messaging, Predictive maintenance.

## I. INTRODUCTION
Industrial conveyor belts serve as essential transport infrastructure in manufacturing, logistics, and mineral processing. In continuous operating environments, drive components experience electrical, thermal, and mechanical stresses, including sustained motor overloads, bearing deterioration, and unexpected physical jams. Traditional industrial monitoring architectures rely on centralized supervisory control or scheduled manual maintenance. However, modern manufacturing frameworks increasingly adopt Internet of Things (IoT) paradigms [5] and cyber-physical systems (CPS) architectures [6] to achieve continuous, granular observation of equipment health by interfacing physical machines with networked computation.

A central architectural challenge in networked industrial equipment is balancing remote supervisory access against local real-time safety. When protective trip mechanisms depend on cloud services or remote networks, packet latency, broker downtime, or server stalls can delay intervention, causing motor damage or mechanical failure. Conversely, purely standalone controllers prevent operators from tracking degradation trends or coordinating distributed equipment.

To address this trade-off, this paper presents an IoT condition monitoring and control platform for an experimental two-motor conveyor belt. The core design principle is that safety remains strictly local: an Espressif ESP32 microcontroller executes all safety checks and trip actions autonomously on dedicated hardware tasks, ensuring protection even during total network failure. Meanwhile, operational telemetry is transmitted via publish-subscribe messaging to a local workstation hosting a web dashboard, statistical anomaly detection, and a read-only generative advisory agent.

The remainder of this paper is organized as follows: Section II reviews relevant conveyor monitoring and IoT literature; Section III presents the system architecture, hardware interface, safety logic, and predictive analytics; Section IV details host-based validation, test results, and limitations; Section V concludes; and Section VI outlines future research directions.

## II. RELATED WORK
Predictive maintenance for conveyor systems has evolved through advancements in multi-sensor data acquisition and distributed computing. Anusha, Peravali, and Reddy [1] reviewed digital transformation technologies in conveyor maintenance, analyzing the integration of IoT sensors, cloud platforms, edge processing, and machine learning models based on vibration, temperature, current, and voltage telemetry. Their analysis underscores that multi-parameter sensing is critical for identifying mechanical degradation before failure occurs.

In large-scale industrial installations, data-driven fault diagnosis has demonstrated practical efficacy. Wang et al. [2] developed an IoT platform coupled with a LightGBM model for conveyor belt fault diagnosis, monitoring belt speed, motor temperature, motor current, drum temperature, and belt tension over a three-month field trial in an operational mine. Although effective, complex tree-based gradient boosting models require substantial computational resources, typically demanding remote server or cloud infrastructure.

For embedded implementations, microcontrollers offer cost-effective local sensing. Anusha, Peravali, and Reddy [3] designed an ESP32-based conveyor monitoring node measuring vibration, current, and temperature, transmitting data via MQTT to AWS IoT Core and DynamoDB, where an Extra Trees classifier achieved optimal fault prediction. In parallel, Gupta and Shivhare [4] demonstrated embedded TinyML algorithms executed directly on an ESP32 for on-device vibration analysis and real-time mechanical anomaly detection.

Supervisory anomaly detection relies on statistical and distance-based methodologies, as surveyed by Chandola, Banerjee, and Kumar [7]. Existing implementations typically separate into cloud-dependent analytics [2], [3] or isolated edge classifiers [4]. In contrast, dual-motor transport platforms require coordinated edge shutdown, non-volatile fault latching, local operator visualization, and strict isolation for diagnostic models. This paper implements an architecture where deterministic safety runs on dual-core embedded hardware, while supervisory analytics and generative diagnosis remain decoupled on a local supervisory tier.

## III. SYSTEM DESIGN

### A. Architecture
The platform adopts a two-tier cyber-physical architecture dividing embedded edge control from supervisory monitoring. The edge tier is controlled by an ESP32 DevKit V1 microcontroller [10], which drives two direct-current (DC) geared motors through a Toshiba TB6612FNG dual H-bridge driver IC [11]. The sensing array comprises two Allegro ACS712 Hall-effect current sensors [12], an Aosong AM2302 (DHT22) temperature and humidity sensor [13], an SW-420 vibration sensor, an infrared (IR) beam-interruption counter, an I2C OLED display, status LEDs, an active buzzer, and a dual-contact emergency stop (E-stop) switch.

The ESP32 firmware partitions tasks across its two 32-bit Xtensa cores using FreeRTOS. Core 1 executes the primary control loop (`loop()`), performing sensor sampling, multi-fault evaluation, pulse-width modulation (PWM) updates, and trip execution. Core 0 executes background communication and display routines: `networkTask` manages Wi-Fi connectivity and MQTT messaging, while `displayTask` refreshes the OLED display every 250 ms. Data between cores flows via FreeRTOS queues and spinlock-protected snapshot structures, ensuring that network latency or MQTT reconnection routines never block the control loop. Supervisory data flows over Wi-Fi through an Eclipse Mosquitto MQTT broker [8], [9] to a local Python Flask server [16] backed by SQLite [18] and a browser dashboard.

[[FIG 3.1]]

### B. Sensing and motor drive
Motor actuation utilizes a TB6612FNG driver [11] rated at 1.2 A continuous per channel (3.2 A peak). Both driver channels share direction logic inputs (GPIO26 to AIN1/BIN1; GPIO27 to AIN2/BIN2) to ensure identical belt direction, while motor speeds are independently modulated using 20 kHz PWM signals on PWMA (GPIO25) and PWMB (GPIO16). Microcontroller logic and sensors are powered from 3.3 V and 5 V USB supplies, while motor power (`VMOT`, nominal 6.0 V) is supplied by an external DC source.

Motor currents are monitored independently by placing an ACS712-05B sensor [12] in series with each motor lead (driver output to IP+, returning from IP- to the motor). The ACS712 provides 185 mV/A sensitivity centered at 2.5 V. Because its output can reach 3.43 V at 5 A, a resistive voltage divider (10 kΩ / 20 kΩ) scales the output by 0.667 to maintain voltages within the ESP32 ADC1 operating limit (3.3 V). The firmware averages 100 samples over 10 ms (200 PWM cycles at 20 kHz) to obtain the true mean current.

Emergency stopping uses a dual-contact latching mushroom switch. Contact 1 is wired in series with the coil of an SPST power relay controlling the `VMOT` supply to the TB6612. An NPN transistor driven by GPIO17 energizes the coil. Depressing the switch breaks coil current, opening relay contacts and isolating motor power at the hardware level regardless of software state. Contact 2 connects GPIO13 to ground; opening this contact causes the internal pull-up to pull GPIO13 HIGH, triggering an immediate firmware `ESTOP` trip. While informed by principles in ISO 13850 [14] and IEC 60204-1 [15], this design represents an educational prototype rather than a certified safety function.

[[FIG 3.3]]

### C. Pin assignment
Pin assignments on the ESP32 [10] were configured to avoid strapping conflicts and peripheral constraints. Strapping pins (GPIO0, 2, 12, 15) and integrated flash pins (GPIO6-11) were left disconnected. Current sensing uses GPIO34 and GPIO35 on ADC1, avoiding ADC2 channels which become unavailable when the Wi-Fi subsystem is active. Driver standby (STBY) is connected to GPIO17 with an external 10 kΩ pull-down resistor to ground; this holds the driver in standby during processor boot and suppresses transient PWM output. Direction inputs are shared between channels to preserve pins for I2C and dedicated interrupts. The physical STOP switch on GPIO39 uses an external 10 kΩ pull-up resistor to 3.3 V, as GPIO34-39 lack internal pull-up circuitry.



### D. Safety logic
The Core 1 control loop executes safety evaluations deterministically every cycle. Six fault conditions are monitored: hard overcurrent, sustained overcurrent, overtemperature, excessive vibration, sensor malfunction, and emergency stop activation.

Breaching any safety limit immediately triggers a dual-motor shutdown: PWM outputs are set to zero, direction pins are cleared, and GPIO17 is pulled LOW to engage driver standby and de-energize the power relay. Stopping both motors is mandatory because both units mechanically drive the shared conveyor belt. For current and sensor faults, the telemetry record logs the specific culprit motor channel.

Every fault is latched into non-volatile flash memory via the ESP32 Preferences API (`persistFault()`), ensuring that fault states survive reboots and power cycles. The controller rejects start commands while a fault remains latched. Clearing a fault requires an explicit reset command from the dashboard or a 3-second hold on the physical START button. The firmware rejects reset attempts if the E-stop button remains depressed or if the motor air temperature near the motor has not dropped by at least 3.0 °C below the thermal limit. A 1500 ms startup grace period suppresses current and vibration checks during motor acceleration and PWM step increases to tolerate inrush transients. Software current limits are capped at `DRIVER_MAX_CONTINUOUS_A` (1.2 A). The loop watchdog timer (`LOOP_WDT_ENABLE`) resets the processor if the control loop stalls for 5 s, causing the STBY pull-down to disable motor drive.

[[FIG 3.5]]

**TABLE I: Safety faults and trip criteria (every fault stops both motors and latches)**

| Fault | Trip rule (default) | Reaction |
| --- | --- | --- |
| OVERCURRENT, hard | motor current ≥ 1.5 × limit (1.5 A) | ≤ 200 ms |
| OVERCURRENT, sustained | current ≥ limit (1.0 A) for 500 ms | ≈ 700 ms |
| OVERTEMP | air temperature ≥ 45.0 °C | ≤ 2 s |
| VIBRATION | > 8.0 pulses/s for 3 s | ≈ 3 s |
| SENSOR | 5 failed DHT22 reads, or ACS712 outside 500–4600 mV | 10 s / 1 s |
| ESTOP | contact opens (GPIO13 HIGH) | ≤ 30 ms |

### E. Messaging and dashboard
Communication adheres to the MQTT v3.1.1 standard [9] with a local broker such as Mosquitto [8]. The messaging architecture employs five topics: `conveyor/telemetry` publishes periodic 1 Hz JSON status packets; `conveyor/event` transmits asynchronous state transitions; `conveyor/status` maintains node availability using retained messages and Last Will and Testament (LWT) disconnect payloads; `conveyor/cmd` receives QoS 1 commands; and `conveyor/ack` delivers command execution confirmations.

To prevent command ambiguity, server-issued commands include an incremental correlation identifier (`cid`). The ESP32 validates syntax and operating bounds, returning a structured confirmation to `conveyor/ack` specifying the `cid`, motor index, status code, and any rejection reason. The node then immediately emits an expedited telemetry payload.

The supervisory application is built with Flask [16] and backed by SQLite [18]. Telemetry is pushed to web clients via Server-Sent Events (SSE). The dashboard displays status badges, multi-channel Canvas trend graphs, per-motor actuation panels, shift production metrics, and alarm logs. Operator actions require a PIN verified via constant-time comparison, protected by client rate limiting (blocking addresses with five failed attempts in 60 s).

[[FIG 3.8]]

### F. Predictive analytics and advisor
Predictive condition monitoring in `backend/analytics.py` detects equipment degradation prior to safety trips. Because baseline current and vibration vary with speed, the monitor tracks empirical baselines across five 20% PWM speed bins. During the first 30 s of steady-state operation within a bin, baseline mean and variance are learned via an exponentially weighted moving average ($\alpha = 0.003$). Standard deviation floors (0.05 A for current, 0.7 pulses/s for vibration) prevent inflated z-scores during quiet operation. Readings exceeding $z > 3.5$ for five consecutive evaluations generate an anomaly alert, while smoothed z-scores ($z \ge 2.0$) flag metrics for operator observation.

Thermal forecasting evaluates whether air temperature near the motor will plateau or breach safety limits. The algorithm evaluates three consecutive 20 s segmented averages. If temperature exceeds 70% of the limit, rises by at least 1.0 °C per segment, and projects an asymptote above $T_{\text{limit}}$, an estimated time-to-trip ($t_{\text{ETA}}$) is calculated and confirmed after eight intervals. Health status is summarized as a score (0 to 100), graded as healthy ($\ge 80$), watch (50–79), or critical ($< 50$).

To aid diagnostics, `backend/ai.py` queries the Google Gemini API [17] (`gemini-3.8-flash`). The server formats an operational context containing limits, per-motor metrics, health scores, and 30-minute linear regression statistics ($R^2$ fit, slope per 10 minutes, speed change flags). The model returns structured JSON outlining anomaly severity, potential mechanical causes (such as bearing wear, belt misalignment, or supply voltage drop), and recommended inspections. The advisory module operates strictly read-only: it has no network route to `conveyor/cmd`, ensuring synthetic text cannot alter machine states or bypass safety limits.

## IV. VALIDATION AND RESULTS

### A. Test methodology
Because the physical hardware has not undergone bench commissioning or hardware-in-the-loop testing, system correctness is evaluated through multi-stage software simulation and host-based test harnesses. Validation is structured across three environments:
1. Python unit and integration tests (`backend/test_logic.py`): Validates backend routing, database transactions, command parsing, statistical baseline calculations, thermal rise forecasting, and Gemini prompt sanitization.
2. C++ firmware logic host testing (`firmware/host_test/run.sh`): Compiles the core ESP32 firmware on a 64-bit Linux PC against stubbed Arduino, FreeRTOS, and register headers. This tests dual-motor PWM computation, safety tripping, flash persistence, and button handling in an isolated environment.
3. End-to-end broker integration testing: Couples the backend server with an independent MQTT broker and a simulated ESP32 client, testing command handshakes, network dropouts, and count synchronization.

### B. Results
The automated test suites verified all specified functional, protective, and communication requirements within simulation and host environments.

All 54 Python unit tests passed. Validated behaviors include command validation, per-motor speed control, correlation identifier tracking, rate limiting, and database schema migration. Item counting integrity was verified across simulated controller restarts: by coupling an incremental boot identifier with SQLite transactions, counts accumulated during broker disconnects were reconciled without omission or double counting. Tests verified that the Gemini module extracts diagnostics while remaining strictly isolated from motor control routes.

The C++ firmware host-test suite executed 44 test cases without failure. Overcurrent testing confirmed that exceeding 1.5 times the current limit causes an immediate trip, while moderate overloads require 500 ms of sustained duration. The 1500 ms startup grace period successfully tolerated initial inrush surges. In all trip scenarios, both motors were disabled within cycle limits, and the culprit channel was recorded in the latched fault structure. Fault states persisted across emulated reboots, and the controller rejected restart commands until an explicit reset followed simulated cooling.

Integration testing across the MQTT broker validated 16 out of 16 checkpoints, verifying telemetry publishing, LWT offline detection, and command acknowledgements. In simulated fault-injection scenarios, the predictive maintenance module detected gradual bearing wear between 9 s and 18 s before a hard trip, and identified thermal runaway at least 30 s before threshold breach across 60 randomized seeds, with zero false alarms in 300 normal baseline runs.

**TABLE II: Host-based and simulation verification**

| Suite | Result | What it verifies |
| --- | --- | --- |
| Python unit tests | 54 / 54 | command parsing, PIN throttling, count recovery, trend regression, AI isolation |
| Firmware logic checks (host C++) | 44 / 44 | dual-motor trip, culprit attribution, latch persistence, E-stop, cooldown reset |
| Broker integration (simulated ESP32) | 16 / 16 | QoS 1 delivery, acknowledgements, offline detection, telemetry |
| Predictive model runs (synthetic) | 300 runs | no false alarms on nominal runs; early warning on bearing wear and thermal rise |

### C. Limitations
The primary limitation of this evaluation is the lack of physical bench validation. The firmware has not been compiled using the production ESP32 toolchain or flashed to physical hardware. Electrical noise, interrupt latency jitter, contact bounce, and motor back-electromotive force (back-EMF) transients remain unmeasured.

Sensor characteristics introduce additional operational limitations. The AM2302 (DHT22) measures ambient air temperature rather than internal motor winding heat; combined with its 2.0 s read period, it cannot detect rapid thermal transients. With the 10k/20k divider, one 12-bit ADC step on the ACS712 channel is roughly 6.5 mA, so the firmware averages 100 samples per reading and the real noise level still has to be measured. The SW-420 sensor detects discrete tilt pulses rather than calibrated spectral acceleration.

In terms of machinery safety, the dual-contact emergency stop circuit is an educational prototype. It has not been evaluated against functional safety standards such as ISO 13850 [14] or IEC 60204-1 [15], which require cross-monitored dual-channel safety relays and positive-guided contacts. Furthermore, the local MQTT broker operates without Transport Layer Security (TLS), restricting deployment to trusted, isolated laboratory networks.

## V. CONCLUSION
This paper presented the design, architecture, and host-level verification of an IoT condition monitoring and control platform for a dual-motor miniature conveyor belt. By partitioning tasks across dual microcontroller cores and an external supervisory server, the system guarantees that real-time safety logic, electrical protection, and non-volatile fault latching remain strictly local to the edge node, immune to communication latency or server downtime. Concurrently, an on-premise supervisory tier provides real-time visualization, statistical baseline tracking, and generative diagnostic advisories. While physical bench testing remains necessary to validate analog noise rejection and thermal response, host-based verification across 54 Python unit tests, 44 C++ firmware logic checks, and 16 broker integration trials confirms the architectural validity, deterministic trip behavior, and communication robustness of the design.

## VI. FUTURE SCOPE
Future work will focus on physical commissioning, hardware-in-the-loop benchmarking, and transducer upgrades. The immediate priority is compiling firmware with the production ESP32 toolchain, conducting physical bench testing, and calibrating digital filters on physical conveyor hardware. To enhance measurement accuracy, future iterations will replace the analog ACS712 sensors with digital I2C current monitors (such as the INA219 or INA226) and replace the ambient DHT22 with contact-mounted thermistors or digital temperature sensors (such as the DS18B20) attached directly to the motor casings. In addition, integrating a three-axis MEMS accelerometer will enable frequency-domain vibration analysis via on-device TinyML techniques [4]. Finally, implementing MQTTS with mutual TLS authentication will secure supervisory channels, while hardware revisions will explore certified safety relay architectures aligned with ISO 13850 [14] and IEC 60204-1 [15].
