# ESP32 Smart Conveyor Monitoring and Control

Final-year ECE project: an ESP32 monitors and protects a mini conveyor belt and sends live data over MQTT to a Flask server, which feeds a web dashboard that any device on the network can open.

## Project overview and connections

![System overview](docs/system-overview-ai.png)

- [Checked connection reference](docs/connections.png) - use this and `config.h` for wiring.
- [AI-generated connection map](docs/connection-map-ai.png) - educational illustration, with the driver VCC label manually corrected.
- [Original circuit drawing](docs/circuit_diagram.svg)
- [Full documentation](docs/DOCUMENTATION.md)

![Connection map](docs/connection-map-ai.png)

### Safety and verification status

This is a **low-voltage educational prototype**, not an industrial safety controller. Physical hardware has **not** been bench-validated.

- The normally-open GPIO13 stop button is a software input, **not a safety-rated emergency stop**. Real machinery needs independent hardware power isolation.
- Never power the motor from the ESP32. Check motor voltage, stall current and driver thermal limits. The recovered firmware defaults to a 1.5 A current trip; the specified TB6612 is rated at 1.2 A continuous per channel. Review these before connecting motor power; a software trip does not replace properly rated hardware protection.
- Use the ACS712 signal divider and keep GPIO signals within ESP32 voltage limits. Confirm each module supports the specified supply. All grounds are common.
- The DHT22 measures local temperature; it is not a fast or calibrated motor-winding temperature sensor.
- The default PIN `1234` is for a local demo only. Set `CONTROL_PIN` to a different value before network use. The Flask development server and plain MQTT setup must not be exposed to the public internet.

### Recovery status

The original working folder was missing. This repository was recovered from successful source-file writes/edits and the final analytics/diagram transformations preserved in development history. Private conversations, logs, credentials, databases and virtual environments are not included. The original diagram generator is now `scripts/gen_circuit.py`.

Fresh local verification after recovery: **20/20 unit tests passed**. The original ESP32 compilation result is historical; the firmware has not been recompiled or flashed during recovery. AI illustrations are explanatory aids; the checked connection reference and firmware pin map take precedence. Diagram command-return arrows summarize the path through the backend and MQTT broker, not a direct browser-to-ESP32 connection.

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

## Run the tests

```
cd backend
.venv/bin/python -m unittest test_logic -v
```

Start reading at [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md).
