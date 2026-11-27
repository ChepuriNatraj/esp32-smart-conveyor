## 3.1 System overview

The smart conveyor apparatus monitors, actuates, and protects a small-scale material handling system driven by two direct-current (DC) geared motors. The operational architecture partitions functional responsibilities between a dedicated local embedded controller and a distributed host workstation. At the physical layer, an ESP32 microcontroller interfaces directly with the dual-channel motor driver, analog and digital process sensors, visual and acoustic indicators, and electromechanical safety switchgear. 

A central tenet of the system design is that safety-critical protection runs strictly on the ESP32. All sensor evaluation, fault threshold comparison, overcurrent tripping, and actuator cut-off routines execute locally on the microcontroller. Consequently, the conveyor belt remains protected even in the event of an external network loss, broker termination, or host workstation failure. 

For supervisory monitoring, data logging, and operator interaction, the ESP32 connects to a local 2.4 GHz Wi-Fi network and publishes telemetry and event packets to an Eclipse Mosquitto MQTT broker [8], [9]. A host workstation executes a Flask web backend [16], which ingests these message streams, persists operational records and item counts in an SQLite relational database, and broadcasts live updates to connected web browsers via Server-Sent Events (SSE). Operators interact with a web dashboard to observe real-time metrics, inspect operational trends, adjust software safety limits, and dispatch operational commands (such as starting, stopping, and setting independent motor speeds). Commands issued from the dashboard travel through the Flask backend and MQTT broker to the ESP32, which acknowledges each command and enforces parameter limits. An optional Gemini generative language model advisor [17] can be queried on demand via the Flask server to evaluate historical operating trends and report potential mechanical wear. Fig. 3.1 illustrates the complete system architecture and information flow.

[[FIG 3.1]]

## 3.2 ESP32 controller

The edge computing and control node is based on the 30-pin ESP32 DevKit V1 development board, powered by the Espressif Systems ESP32 system-on-chip [10]. The ESP32 integrates a dual-core 32-bit Xtensa LX6 microprocessor operating at clock frequencies up to 240 MHz, 520 kB of internal SRAM, and an integrated 802.11 b/g/n Wi-Fi radio baseband. 

The dual-core architecture is utilized to decouple real-time safety enforcement from asynchronous network communication. Core 1 executes the primary control loop (`loop()`), which polls input sensors, executes threshold validation logic, modulates motor drive signals, manages fault latches, and processes hardware button events. Core 0 is assigned to background communication tasks, running `networkTask` for maintaining Wi-Fi connectivity and MQTT publish/subscribe routines, alongside `displayTask` for periodic OLED display updates. Inter-core communication is managed through non-blocking FreeRTOS queues for incoming commands and outgoing events, while sensor data are shared via a structured memory snapshot guarded by a spinlock.

The ESP32 incorporates two 12-bit successive approximation register (SAR) analog-to-digital converters (ADCs). A documented hardware characteristic of the ESP32 is that ADC2 peripherals cannot be utilized concurrently with the Wi-Fi subsystem due to shared radio resources [10]. To ensure uninterrupted current acquisition during continuous telemetry publication, both analog current measurement channels are assigned exclusively to ADC1 pins: GPIO35 for Motor 1 and GPIO34 for Motor 2. To safeguard the system against software deadlocks, the hardware loop watchdog timer (`LOOP_WDT_ENABLE`) is active; should the Core 1 control loop stall for approximately 5 s, the watchdog forces a microcontroller reset, which returns the output pins to high-impedance states and engages passive driver shutdown.

## 3.3 Dual motor driver TB6612FNG

Actuation of the two DC geared motors is executed by a Toshiba TB6612FNG dual H-bridge motor driver IC [11]. The TB6612FNG employs power MOSFET output stages, offering lower conduction losses and lower forward voltage drops (approximately 0.5 V at 1.0 A) compared to older bipolar drivers. Each driver channel delivers a continuous current rating of 1.2 A and handles non-repetitive peak pulse currents up to 3.2 A for 10 ms. 

Motor 1 is mapped to driver Channel A, and Motor 2 is mapped to driver Channel B. Independent speed regulation is achieved via separate pulse-width modulation (PWM) inputs: PWMA on GPIO25 and PWMB on GPIO16. The PWM peripheral operates at a carrier frequency of 20 kHz with 8-bit resolution (0 to 255 discrete duty levels). The firmware sets this frequency in `PWM_FREQ_HZ`.

Direction control pins are shared across both channels: GPIO26 drives AIN1 and BIN1 simultaneously, while GPIO27 drives AIN2 and BIN2. This sharing conserves limited general-purpose input/output (GPIO) pins on the ESP32 while meeting the operational requirements of a unidirectional conveyor. Because the conveyor belt travels in a single direction, independent forward and reverse switching is unnecessary. If motor assembly or gearing causes one motor to rotate counter to belt motion, polarity is corrected by reversing the physical leads at that motor's terminal block (AO1/AO2 or BO1/BO2). Stopping an individual motor while the other continues running is accomplished by setting the respective PWM duty cycle to 0, which places that channel into short-circuit braking mode. A complete system stop pulls the driver standby pin (STBY) on GPIO17 LOW, switching both channels into high-impedance coasting states.

The STBY pin on GPIO17 is tied to ground through an external 10 kohm pull-down resistor. This configuration prevents the driver from floating into an active state while the ESP32 bootloader initializes during power-up. To prevent motor overvoltage when using a DC power supply with a voltage rating higher than the rated motor voltage, the firmware implements software duty cycle limiting based on the parameters `MOTOR_RATED_V` and `MOTOR_SUPPLY_V`. The maximum permissible duty fraction is determined as:

$$\text{MAX\_DUTY\_FRACTION} = \begin{cases} 1.0, & \text{if } \text{MOTOR\_RATED\_V} \ge \text{MOTOR\_SUPPLY\_V} \\ \frac{\text{MOTOR\_RATED\_V}}{\text{MOTOR\_SUPPLY\_V}}, & \text{if } \text{MOTOR\_RATED\_V} < \text{MOTOR\_SUPPLY\_V} \end{cases}$$

When the dashboard requests a 100% operating speed, the firmware scales the applied PWM duty cycle to this fraction, restricting the average terminal voltage to the safe rating of the motors.

## 3.4 Current sensing with ACS712

Electrical current is monitored individually on each motor branch using two Allegro ACS712-05B Hall-effect linear current sensor modules [12]. Rather than placing a single sensor in the common power bus, one ACS712 is placed in series with each motor's positive drive lead (from TB6612 output AO1/BO1 to ACS712 IP+, and from IP- to the motor terminal). This arrangement enables per-motor fault detection and individual health monitoring.

The ACS712 operates from a 5 V supply rail and exhibits a nominal sensitivity of 185 mV/A, outputting a quiescent voltage centred at $V_{CC}/2$ (nominally 2.5 V at 0 A). Because the maximum sensor output voltage can reach approximately 3.43 V at 5 A, an attenuating resistive voltage divider is required to protect the 3.3 V ESP32 ADC inputs. Each ACS712 output is routed through a voltage divider comprising a 10 kohm series resistor and a 20 kohm shunt resistor to ground, as shown in Fig. 3.4.

[[FIG 3.4]]

The divider applies an attenuation factor of $20 / (10 + 20) = 0.667$. The firmware compensates for this reduction by scaling raw ADC voltages by `ADC_DIVIDER_RATIO` (1.5). At 0 A, the nominal 2.5 V output is scaled down to 1.67 V at the ADC pin. At the 5 A design ceiling, the 3.43 V output is attenuated to 2.28 V, remaining safely inside the linear range of the converter.

Current sampling runs every 200 ms (`CURRENT_PERIOD_MS`). To filter PWM switching noise, the firmware averages 100 raw ADC samples over a 10 ms acquisition window (`CURRENT_SAMPLES`), spanning exactly 200 complete PWM cycles at 20 kHz. Sensor zero-current offsets are acquired automatically at boot while the motors are stopped, and can be recalibrated via dashboard command. Zero offset calibration is accepted only if the raw signal falls within an acceptable window between 2000 mV and 3000 mV (`ACS_ZERO_MIN_MV` to `ACS_ZERO_MAX_MV`). During continuous operation, a plausibility check validates that readings stay between 500 mV and 4600 mV (`ACS_VALID_MIN_MV` to `ACS_VALID_MAX_MV`). If a sensor produces voltages outside this window for five consecutive checks (`ACS_FAIL_LIMIT`), a sensor fault (`F_SENSOR`) is latched, identifying the affected motor channel.

## 3.5 Temperature, vibration and object sensing

The system incorporates three physical sensing modules to track mechanical, thermal, and production states:
1. **Temperature and Humidity:** Ambient conditions near the motor chassis are captured by an Aosong AM2302 (DHT22) digital sensor [13] interfaced to GPIO4 with an external 10 kohm pull-up resistor to 3.3 V. The sensor provides digital readouts with a resolution of 0.1 °C. It is important to note that the DHT22 measures air temperature adjacent to the motor housing; it does not measure internal rotor or stator winding temperature. Furthermore, its minimum read interval of 2.0 s (`DHT_PERIOD_MS`) precludes detection of instantaneous thermal surges. A read failure persisting across five consecutive cycles (`DHT_FAIL_LIMIT`) triggers an unlatched sensor fault (`F_SENSOR`).
2. **Vibration:** Mechanical vibration is captured using an SW-420 omnidirectional vibration switch module connected to GPIO33. The sensor incorporates an internal spring contact and an LM393 comparator with an adjustable sensitivity potentiometer. Mechanical shocks cause the spring contact to break momentarily, generating digital pulses. An interrupt service routine (`IRAM_ATTR onVibPulse`) increments a pulse counter on falling edges, bounded by a 2000 µs software debounce window (`VIB_DEBOUNCE_US`). The firmware calculates the pulse count per second every 1000 ms. This measurement indicates relative mechanical agitation; it does not quantify calibrated acceleration, velocity, displacement, or frequency spectra.
3. **Product Counting:** Throughput is monitored using an active infrared (IR) reflection obstacle sensor on GPIO32. When an object passes through the detection zone, reflected IR light triggers an LM393 comparator, asserting the digital output LOW. An interrupt service routine (`onIrPulse`) records discrete unit passes, filtered by a 60 ms software debounce lockout (`IR_DEBOUNCE_US`) to suppress double-counting from reflective package edges. The sensor operates strictly as a binary event counter and does not determine item dimensions, profile, or mass.

## 3.6 Local display, indicators and buttons

Local human-machine interaction is maintained through alphanumeric display hardware, acoustic indicators, and manual controls:
- **I2C OLED Display:** A 0.96-inch monochrome OLED module (typically an SSD1306 controller, 128×64 pixels) connects to the ESP32 hardware I2C bus, SDA on GPIO21 and SCL on GPIO22, and runs from the 3.3 V rail. Common modules answer at address 0x3C or 0x3D; the firmware assumes 0x3C (`OLED_ADDR`). It uses the Adafruit_GFX and Adafruit_SSD1306 libraries. Driven by `displayTask` on Core 0, the screen is checked every 250 ms and redrawn only when its text has changed. A header bar shows the state and the page number, and up to five text lines follow. Four pages rotate every 2.5 s during normal running: both motor speeds and currents with the item count and temperature; currents, vibration and humidity; Wi-Fi and MQTT status with the boot count and E-stop state; and the active safety limits. When a fault occurs, the screen fixes its output to the fault name, the culprit motor, the readings and what to do next (press RESET, or release the E-stop). If the display does not answer on the bus, the task retries every 5 s without disturbing the control loop.
- **Acoustic and Visual Status Indicators:** A 5 V active buzzer is driven from GPIO18 through an NPN switching transistor (2N2222 or BC547) with a 1 kohm base resistor. When a safety fault latches, the buzzer sounds for up to 15 s (`BUZZER_MAX_MS`) to alert local personnel before turning off. Visual indication is provided by two 5 mm LEDs with 220 ohm current-limiting resistors: a green LED on GPIO19 indicates active running (steady ON) or a ready, stopped condition (slow blink), while a red LED on GPIO23 illuminates steadily when a fault is latched.
- **Push Buttons:** Local manual inputs are provided by momentary push buttons. The START button connects GPIO14 to ground in series with a 1 kohm protective resistor, using the internal pull-up. The STOP button connects GPIO39 to ground. Because GPIO39 is an input-only pin lacking an internal pull-up circuit, an external 10 kohm pull-up resistor to 3.3 V must be fitted. Physical button processing is disabled by default (`BTN_ENABLE 0`) in firmware to prevent spurious triggers if the external resistor is absent. When enabled, pressing START energizes both motors, while pressing STOP halts both. A latched fault cannot be cleared by a brief START press; the button must be held continuously for 3.0 s (`RESET_HOLD_MS`) to clear the latch, provided thermal and emergency stop conditions have returned to normal.

## 3.7 Power distribution

The system segregates power into three distinct voltage domains to isolate sensitive microcontroller logic from inductive motor noise and switching transients. The complete power path is illustrated in Fig. 3.3.

[[FIG 3.3]]

1. **5 V Logic and Sensor Bus:** Powered from the host computer's USB port via the ESP32 VIN pin. This rail feeds both ACS712 current sensors and the active buzzer. Standard USB ports provide 500 mA; nominal logic and sensor consumption is approximately 350 mA, with transient current spikes during Wi-Fi transmission.
2. **3.3 V Regulated Logic Bus:** Supplied by the internal low-dropout regulator on the ESP32 DevKit board. It powers the DHT22, the IR obstacle module, the SW-420 vibration sensor, the OLED display, the TB6612FNG logic supply (VCC), and peripheral pull-up circuits. Actuators and high-current loads are strictly prohibited from this rail.
3. **VMOT Motor Power Rail:** An external, dedicated DC power supply connects exclusively to the TB6612FNG motor supply pin (VM) to deliver current to the two DC motors. The voltage is selected between 4.5 V and 13.5 V to match motor requirements (defaulting to 6.0 V). This rail routes through an inline fast-acting fuse and an electromechanical relay contact.
All three power domains converge at a single common ground bus. Transient filtering includes a 470 µF, 16 V electrolytic bulk decoupling capacitor placed across VM and GND directly at the TB6612FNG driver terminals, and 100 nF ceramic capacitors placed across the terminals of each DC motor to suppress brush arcing and high-frequency emissions.

## 3.8 Hardware emergency stop

The emergency stop mechanism provides machine isolation that operates even if the ESP32 hangs, loses power, or suffers firmware failure. The subsystem employs an industrial latching mushroom emergency push button with dual normally-closed (NC) contact blocks.

The circuit implements a two-channel architecture:
1. **Hardwired Actuator Power Isolation:** Contact Block 1 is wired in series with the excitation coil of a power relay. The relay coil is driven by an NPN transistor connected to GPIO17 (the TB6612 STBY line) with a 1N4007 flyback diode across the coil. The normally-open (NO) power contacts of this relay carry the external DC supply to the TB6612FNG VM pin. Depressing the mushroom button mechanically opens Contact Block 1, de-energizing the relay coil and disconnecting VMOT from the motor driver within contact transit time. This cuts motor power independently of software state.
2. **Microcontroller State Sense:** Contact Block 2 is connected between GPIO13 and digital ground. With the internal pull-up enabled on GPIO13, the pin reads logic LOW when the button is released. When depressed or if the auxiliary sense wiring is severed, GPIO13 is pulled HIGH (`ESTOP_PRESSED_LEVEL HIGH`). Debounced over a 30 ms window (`ESTOP_DEBOUNCE_MS`), the firmware detects the open circuit, latches an `F_ESTOP` fault, sets both motor PWM channels to 0, and asserts GPIO17 LOW.

The mushroom button mechanically latches in the open state and must be twisted to reset. Releasing the switch does not automatically restart the conveyor; the `F_ESTOP` state remains latched in flash memory until an explicit reset command is issued.

This emergency stop arrangement is a laboratory prototype design. The circuit and physical assembly have not been assessed, validated, or certified under machinery safety standards such as ISO 13850:2015 [14] or IEC 60204-1 [15]. It must not be treated as a certified industrial safety function.

## 3.9 Pin assignment

Fig. 3.2 shows every GPIO used by the firmware, the signal it carries and the part it connects to. The pin numbers match the definitions in `config.h`, and the resistors and pull-ups needed on each line are written next to the part.

[[FIG 3.2]]



## 3.10 Component list

Table 3.2 enumerates the hardware modules, discrete semiconductor components, and passive devices comprising the conveyor control system.

**Table 3.2: Components**

| Component | Qty | Key rating |
| :--- | :---: | :--- |
| ESP32 DevKit V1 (30-pin) | 1 | 240 MHz dual core, 520 kB SRAM, 2.4 GHz Wi-Fi |
| DC geared motor | 2 | 6 V to 12 V; rating to be chosen for your motors |
| TB6612FNG motor driver | 1 | 1.2 A continuous, 3.2 A peak per channel; VM 4.5 V to 13.5 V |
| ACS712-05B current sensor module | 2 | 5 A range, 185 mV/A, 5 V supply |
| AM2302 (DHT22) module | 1 | -40 °C to 80 °C (±0.5 °C), 0 to 100 % RH |
| SW-420 vibration module | 1 | spring switch with LM393 comparator |
| IR obstacle sensor | 1 | active-low output, LM393 comparator |
| 0.96-inch I2C OLED module | 1 | 3.3 V, typically SSD1306, 128×64, address 0x3C or 0x3D |
| Latching mushroom E-stop button | 1 | two normally-closed contact blocks |
| Active buzzer, 5 V | 1 | driven through an NPN transistor |
| NPN transistor 2N2222 or BC547 | 2 | buzzer driver and relay-coil driver |
| Relay with 1N4007 flyback diode | 1 | contact rated above both stall currents |
| Resistors | 12 | 220 Ω ×2, 1 kΩ ×3, 10 kΩ ×5, 20 kΩ ×2 |
| Capacitors | 3 | 470 µF 16 V across VM and GND; 100 nF across each motor |
| Inline fuse | 1 | fast-acting; rating to be chosen for your motors |
| Motor supply | 1 | regulated DC, 6 V to 12 V |
| Logic supply | 1 | 5 V from USB, 500 mA minimum |

Fig. 3.10 shows representative photographs of the main modules.

[[FIG 3.10]]

[[FIG 3.11]]
