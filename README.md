# ESP32 Smart Conveyor Monitoring and Control

Final-year ECE project: an ESP32 monitors and protects a mini conveyor belt with two DC motors and sends live data over MQTT to a Flask server on your own laptop, which feeds a web dashboard that any device on the network can open. The dashboard can start, stop and change the speed of each motor, and an optional Gemini advisor explains trends and suggests maintenance.

**Version 2 (two motors, local deployment, Gemini) is described in [docs/UPGRADE_V2.md](docs/UPGRADE_V2.md).** The older pictures below show the one-motor design and are out of date; the V2 document, [the V2 power and E-stop drawing](docs/two_motor_power_and_estop.svg) and `config.h` are current.

## Project overview and connections

![System overview](docs/system-overview-ai.png)

- [Checked connection reference](docs/connections.png) - use this and `config.h` for wiring.
- [AI-generated connection map](docs/connection-map-ai.png) - educational illustration, with the driver VCC label manually corrected.
- [Original circuit drawing](docs/circuit_diagram.svg)
- [Full documentation](docs/DOCUMENTATION.md)

![Connection map](docs/connection-map-ai.png)

### Safety and verification status

This is a **low-voltage educational prototype**, not an industrial safety controller. Physical hardware has **not** been bench-validated.

- V2 adds a hardware E-stop design (normally-closed contact opening a relay in the motor supply, plus a sense contact on GPIO13). It is a design on paper: not built, not bench-tested and **not safety-rated**. Real machinery needs a certified safety function.
- Never power the motors from the ESP32. Check motor voltage, stall current and driver thermal limits. The V2 default current trip is 1.0 A per motor with a 1.2 A ceiling, matching the TB6612's 1.2 A continuous per channel. These defaults are **not validated against your motors**; follow the bench checklist in docs/UPGRADE_V2.md section 8.
- Use the ACS712 signal divider and keep GPIO signals within ESP32 voltage limits. Confirm each module supports the specified supply. All grounds are common.
- The DHT22 measures local temperature; it is not a fast or calibrated motor-winding temperature sensor.
- The default PIN `1234` is for a local demo only. Set `CONTROL_PIN` to a different value before network use. The Flask development server and plain MQTT setup must not be exposed to the public internet.

### Recovery status

The original working folder was missing. This repository was recovered from successful source-file writes/edits and the final analytics/diagram transformations preserved in development history. Private conversations, logs, credentials, databases and virtual environments are not included. The original diagram generator is now `scripts/gen_circuit.py`.

Verification of the original recovery: 20/20 unit tests passed. V2 status (54 unit tests, a broker end-to-end run, 44 firmware logic checks on a PC) and what is still untested on hardware are listed in docs/UPGRADE_V2.md section 9. The original ESP32 compilation result is historical; the firmware has not been recompiled or flashed during recovery. AI illustrations are explanatory aids; the checked connection reference and firmware pin map take precedence. Diagram command-return arrows summarize the path through the backend and MQTT broker, not a direct browser-to-ESP32 connection.

## Windows: one command from nothing

Open PowerShell anywhere and paste this single line. It installs Git if needed, clones the project to `%USERPROFILE%\esp32-smart-conveyor`, installs and verifies every dependency, then opens VS Code on the folder with this README showing:

```
powershell -ExecutionPolicy Bypass -c "& ([scriptblock]::Create((irm https://raw.githubusercontent.com/ChepuriNatraj/esp32-smart-conveyor/main/install_windows.ps1)))"
```

If you already have the folder, run `.\install_windows.bat` (clone or update, setup, open VS Code) or `.\setup_windows.bat` (setup only), or press `Ctrl+Shift+B` in VS Code. The setup installs Python, Git, the Mosquitto broker, Arduino CLI with the ESP32 core and the six libraries, builds the backend environment, configures the broker, `.env` and firewall, runs the tests, compiles the firmware and prints a pass/fail table. Add `-CheckOnly` to verify without changing anything. These scripts have not been run on a Windows machine yet, and the repository must be readable by your GitHub login.

## Try it in 30 seconds (no hardware needed)

Requires Python 3 with `venv` and pip, plus internet access for the initial dependency install.

```bash
git clone https://github.com/ChepuriNatraj/esp32-smart-conveyor.git
cd esp32-smart-conveyor
```

```
./run_demo.sh
```

Open http://localhost:5000, type the PIN `1234`, press Start. The built-in simulator behaves like the real ESP32, including the safety trips, so every feature can be shown. The simulator panel at the bottom right injects overheating, jams, vibration, bearing wear and an emergency stop.

## What is in this folder

| Path | What it is |
| --- | --- |
| [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md) | Full documentation: architecture, parts list, circuit connections, firmware, MQTT, dashboard, testing, troubleshooting |
| [docs/circuit_diagram.svg](docs/circuit_diagram.svg) | Wiring diagram (PNG copy next to it) |
| [firmware/conveyor_esp32/](firmware/conveyor_esp32/) | Arduino sketch for the ESP32 (`config.h` holds Wi-Fi, broker, pins and limits) |
| [backend/](backend/) | Flask server, MQTT bridge, SQLite storage, predictive maintenance, simulator, tests |
| [backend/static/](backend/static/) | The dashboard web page (HTML, CSS, JavaScript, no internet needed) |
| [run_demo.sh](run_demo.sh) | One command to start the dashboard in simulation mode |
| [run_local.sh](run_local.sh) | Start the backend against a real local MQTT broker (loads `.env`) |
| [deploy/](deploy/) | Mosquitto configs and a systemd example |
| [firmware/host_test/](firmware/host_test/) | Runs the firmware safety logic on a PC against stub headers |
| [.env.example](.env.example) | Template for PIN, broker login and the Gemini key |

## Run the tests

```
cd backend
.venv/bin/python -m unittest test_logic -v
```

Start reading at [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md).
