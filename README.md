# ESP32 Smart Conveyor

An ESP32 runs a mini conveyor with **two DC motors**, protects it locally (over-current per motor, over-temperature, vibration, sensor failure, emergency stop) and sends live data over MQTT to a Flask server on **your own laptop**. A web dashboard, open to any device on the same Wi-Fi, starts, stops and sets the speed of each motor and shows the ESP32's confirmation. An optional Gemini advisor explains trends and suggests maintenance. Nothing is deployed to the cloud; only the Gemini call needs internet.

![Architecture](Project_Documentation/images/fig3_1_architecture.png)

> **Read this first.** This is a low-voltage educational prototype, not a certified safety system. The hardware has **not** been bench-tested, the firmware has **not** been flashed or compiled with the real ESP32 core, and the real Gemini API has not been called. The hardware E-stop is a design on paper. Details: [docs/UPGRADE_V2.md](docs/UPGRADE_V2.md) section 9.

---

## Step 0. What you need

**Hardware**

| Part | Notes |
| --- | --- |
| ESP32 DevKit V1 (30-pin) and a USB data cable | Powers the ESP32 from the laptop |
| TB6612FNG motor driver module | 1.2 A continuous per channel |
| 2 DC geared motors and an external DC supply | Match the supply to the motor rated voltage and stall current |
| 2 ACS712 5 A modules | One in each motor lead |
| DHT22, SW-420 vibration module, IR obstacle sensor | Temperature, vibration, item counting |
| SSD1306 I2C OLED (128x64, address 0x3C) | Status display |
| Latching mushroom E-stop with two normally-closed contact blocks | Hardware stop |
| Relay (DC contact rating above both stall currents), 1N4007, 2N2222 or BC547 | E-stop power switching |
| Fast fuse, 470 uF capacitor, 100 nF capacitors | Motor supply protection |
| Resistors: 2 x 10k and 2 x 20k (dividers), 10k (DHT pull-up), 3 x 10k (STBY and NPN base pull-downs, STOP pull-up), 2 x 1k, 2 x 220 ohm | |
| Buzzer, green and red LED, START and STOP push buttons (optional) | |

**Software**: Python 3.10 or newer, Git, the Mosquitto MQTT broker, Arduino CLI or Arduino IDE 2 with the ESP32 core 3.x and six libraries. Step 1 installs all of it for you.

---

## Step 1. Install the software (one command)

**Windows.** Open PowerShell anywhere and paste this single line. It installs Git if needed, clones the project to `%USERPROFILE%\esp32-smart-conveyor`, installs and verifies everything, then opens VS Code on the folder with this README:

```
powershell -ExecutionPolicy Bypass -c "& ([scriptblock]::Create((irm https://raw.githubusercontent.com/ChepuriNatraj/esp32-smart-conveyor/main/install_windows.ps1)))"
```

An administrator window asks for permission, then asks you to choose:
- an MQTT password for the broker user `conveyor`
- the dashboard control PIN
- your Gemini API key (press Enter to skip; the advisor then stays off)

It installs Python, Git, Mosquitto, Arduino CLI, the ESP32 core and the libraries (PubSubClient, ArduinoJson 7, DHT sensor library, Adafruit Unified Sensor, Adafruit GFX, Adafruit SSD1306), builds the backend environment, opens ports 1883 and 5000 on private networks, runs the tests and compiles the firmware. It ends with an OK or MISSING table.

Already cloned the project? Open the folder in VS Code (it verifies everything automatically after you allow the task), run `.\setup_windows.bat`, or press `Ctrl+Shift+B`. Add `-CheckOnly` to only verify.

**Linux or macOS.**

```bash
git clone https://github.com/ChepuriNatraj/esp32-smart-conveyor.git
cd esp32-smart-conveyor
sudo apt install mosquitto mosquitto-clients python3-venv
cp .env.example .env
```

Install the Arduino IDE 2 or Arduino CLI with the ESP32 core 3.x and the six libraries listed above.

These Windows scripts have not been run on a Windows machine yet; send back anything that shows MISSING.

---

## Step 2. Try it with no hardware

```bash
./run_demo.sh
```

On Windows: `backend\.venv\Scripts\python.exe backend\app.py --simulate`.

Open http://localhost:5000, type the PIN (default `1234`), press **Start both**, change a motor speed and watch the confirmation line turn green. The Simulator card injects jams, vibration, bearing wear, an E-stop and an ESP32 restart.

---

## Step 3. Build the hardware

Wire with **all power off**. The pins match `firmware/conveyor_esp32/config.h`. For every connection in detail, with a test after each step, read **[docs/HARDWARE.md](docs/HARDWARE.md)**.

![Pin connections](Project_Documentation/images/fig3_2_pin_connections.png)

1. **Check the parts first.** Decide the motor supply voltage and read each motor's running and stall current. The supply must not exceed 13.5 V (TB6612 limit), and each motor should run well below 1.2 A. If your supply is higher than the motor rating, set `MOTOR_RATED_V` and `MOTOR_SUPPLY_V` in `config.h` later.
2. **Sensors and display on the ESP32** as in the picture: DHT22 (10k pull-up to 3.3 V), IR sensor, SW-420 and the OLED all on 3.3 V; LEDs through 220 ohm; buzzer through the NPN.
3. **TB6612.** PWMA to GPIO25, PWMB to GPIO16. Connect AIN1 **and** BIN1 to GPIO26, AIN2 **and** BIN2 to GPIO27, STBY to GPIO17 with a 10k pull-down to GND, VCC to 3.3 V. Motor 1 on AO1/AO2, motor 2 on BO1/BO2 (swap a motor's two wires if it turns the wrong way).
4. **Current sensors.** One ACS712 in each motor lead (driver output to IP+, IP- to the motor). Each OUT goes through its divider to its pin: ACS712 #1 to GPIO35, #2 to GPIO34. Power both from 5 V (VIN pin) and GND. Never connect OUT directly to a GPIO.

![ACS712 divider](Project_Documentation/images/fig3_4_acs712_divider.png)

5. **Motor power path and hardware E-stop.** Motor supply, then fuse, then the relay's normally-open contact, then TB6612 VM (470 uF across VM and GND). The relay coil runs from its supply through E-stop contact 1, then the relay (1N4007 across it), then the NPN collector. NPN base: 1k to GPIO17 and 10k to GND, emitter to GND. E-stop contact 2 goes from GPIO13 to GND.

![Power and E-stop](Project_Documentation/images/fig3_3_power_estop.png)

6. **Buttons (optional).** START from GPIO14 to GND through 1k. STOP from GPIO39 to GND with a **10k pull-up to 3.3 V (required, GPIO39 has none)**.
7. **Join every ground** into one bus: ESP32, motor supply minus, TB6612, both ACS712, sensors, NPN emitter, E-stop return. Never power the motors from the ESP32.
8. Re-check against the pictures before connecting any supply. A larger version of the power drawing is in [docs/two_motor_power_and_estop.svg](docs/two_motor_power_and_estop.svg).

---

## Step 4. Set up the firmware and flash it

1. Find the laptop's address on the Wi-Fi (the installer prints it; or `ipconfig` on Windows, `hostname -I` on Linux). Give the laptop a fixed address in the router.
2. Edit `firmware/conveyor_esp32/config.h`:

| Setting | Set it to |
| --- | --- |
| `WIFI_SSID`, `WIFI_PASS` | Your Wi-Fi |
| `MQTT_HOST` | The laptop address |
| `MQTT_USER`, `MQTT_PASS` | `conveyor` and the MQTT password from step 1 |
| `MOTOR_RATED_V`, `MOTOR_SUPPLY_V` | Motor rated voltage and your supply voltage |
| `BTN_ENABLE` | Change to 1 only after wiring the buttons and the GPIO39 pull-up |

3. **Before you flash, check these.** The firmware expects a normally-closed E-stop contact on GPIO13 (an old normally-open button would latch an ESTOP fault at boot, or set `ESTOP_PRESSED_LEVEL` to `LOW`), and both ACS712 sensors wired (an unwired one refuses to start that motor).
4. Flash it. Plug the ESP32 in with **no motor supply connected**. With Arduino CLI (replace COM3):

```
arduino-cli compile --fqbn esp32:esp32:esp32 firmware/conveyor_esp32
arduino-cli upload -p COM3 --fqbn esp32:esp32:esp32 firmware/conveyor_esp32
```

Or open `firmware/conveyor_esp32/conveyor_esp32.ino` in Arduino IDE 2, choose **ESP32 Dev Module**, and Upload. Open the serial monitor at 115200 baud to see messages.

---

## Step 5. Start the broker and the dashboard

1. **Broker.** The Windows installer already configured and started Mosquitto. On Linux:

```bash
sudo mosquitto_passwd -c /etc/mosquitto/conveyor_passwd conveyor
sudo cp deploy/mosquitto.conf /etc/mosquitto/conf.d/conveyor.conf
sudo systemctl restart mosquitto
```

2. **Settings.** `.env` (created by the installer, or copy `.env.example`) holds `CONTROL_PIN`, `MQTT_USER`, `MQTT_PASSWORD` and optionally `GEMINI_API_KEY`. It is ignored by git. Change the default PIN.
3. **Start the backend.**

```bash
./run_local.sh
```

On Windows: `backend\.venv\Scripts\python.exe backend\app.py`.

4. **Open the dashboard** at http://localhost:5000 on the laptop, or http://LAPTOP-IP:5000 from a phone or another computer on the same Wi-Fi. The pills at the top should show Broker connected and Controller online within a few seconds of powering the ESP32.

---

## Step 6. First power-up checks

Do these in order and stop at the first surprise. The full list, with what to record, is in [docs/UPGRADE_V2.md](docs/UPGRADE_V2.md) section 8.

1. **USB only, no motor supply.** The OLED and dashboard come up. Press **Zero both sensors**; both currents should read about 0.00 A.
2. **E-stop.** Press it: the dashboard shows a FAULT. Release it, press **Reset**: the fault clears and nothing starts by itself.
3. **Motor supply on, motors off the belt, lowest speed.** Start motor 1 alone, then motor 2 alone, and confirm each current appears on the right tile.
4. **Set the limits.** Run both at normal speed, note each current, and set the current limit to 1.3 to 1.5 times that, never above 1.2 A. Set the vibration and temperature limits the same way.
5. **Stall test** one motor briefly from a current-limited supply: it must trip, name the motor and stop both.
6. **Unplug the router** while running: the belt keeps running and a jam still trips it.

The default limits (1.0 A per motor, 45 C, 8 pulses per second) are conservative placeholders, not validated for your motors.

---

## Step 7. Using it

- **Dashboard.** Start both, Stop both, Reset; per-motor Start, Stop and speed with Set. Under each box the line says Sent, then **Confirmed by controller**, **Rejected** with a reason, or no confirmation after 6 seconds.
- **Faults** stop both motors, latch (even across a reboot) and need an explicit Reset. The banner names the motor for over-current and sensor faults.
- **Buttons** (if enabled): START starts both, STOP stops both, holding START for 3 seconds resets a latched fault.
- **Items counted** come from the IR sensor; the total, rate and hourly history survive restarts of the ESP32 and the backend.
- **Gemini advisor** (optional): put the key in `.env` and restart the backend. The card explains trends, ranks possible causes and suggests checks. It cannot control the motors. If you see a 404, set `GEMINI_MODEL` in `.env` to a current model name.
- **Export** readings as CSV from the Events card.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Pill shows Broker down | Is Mosquitto running, and do `MQTT_USER` and `MQTT_PASSWORD` in `.env` match? |
| Controller offline | Wi-Fi name and password, `MQTT_HOST`, firewall port 1883, same Wi-Fi network |
| ESTOP fault right at power-up | E-stop contact 2 not wired as normally-closed, or wire cut (see Step 4, item 3) |
| "Start rejected: motor N current sensor invalid" | That ACS712, its divider or the GPIO34 or GPIO35 wire |
| Buttons do nothing | `BTN_ENABLE` is 0 by default; set it to 1 after wiring |
| Motor turns the wrong way | Swap that motor's two wires |
| Dashboard unreachable from the phone | Firewall port 5000, same Wi-Fi, use the laptop's address, not `localhost` |
| Gemini card says failed | Key in `.env`, internet, model name; it never affects the controller |

## Run the tests

```bash
cd backend
.venv/bin/python -m unittest test_logic -v
cd ..
firmware/host_test/run.sh
```

On Windows use `backend\.venv\Scripts\python.exe -m unittest test_logic -v`. `firmware/host_test/run.sh` runs the firmware safety logic on a PC and needs g++.

## Safety

- The hardware E-stop, current limits and wiring are **designs, not validated**. Never use this on machinery where a person can be hurt.
- Never power the motors from the ESP32. Check motor voltage, stall current and driver heat. The TB6612 peak rating is 3.2 A for 10 ms.
- The DHT22 measures air temperature near the motor, not winding temperature.
- Do not expose the dashboard, the Flask development server or the broker to the internet. Set a real `CONTROL_PIN`.

## More documentation

| File | What it is |
| --- | --- |
| [docs/HARDWARE.md](docs/HARDWARE.md) | **Hardware connections in detail**: every pin, power wiring, motors, current sensors, E-stop, assembly order, pre-power checks |
| [docs/UPGRADE_V2.md](docs/UPGRADE_V2.md) | Authoritative V2 guide: gap analysis, pin map, power sizing, E-stop, MQTT, Gemini, bench validation, verification status |
| [docs/two_motor_power_and_estop.svg](docs/two_motor_power_and_estop.svg) | Power and E-stop drawing |
| [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md) | Original full documentation (one-motor details; V2 notice at the top) |
| [Project_Documentation/](Project_Documentation/) | Project report and IEEE paper with all figures |
| `docs/connections.png`, `circuit_diagram.*`, `connection-map-ai.png`, `system-overview-ai.png` | **Old one-motor drawings. Do not wire from them.** |

Folders: `firmware/conveyor_esp32/` (sketch and `config.h`), `backend/` (Flask, MQTT bridge, SQLite, analytics, Gemini advisor, simulator, tests), `backend/static/` (dashboard), `deploy/` (Mosquitto configs), `firmware/host_test/` (PC test harness).
