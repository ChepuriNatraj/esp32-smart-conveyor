AVAILABLE FIGURES (you may reference these by number in the text, as "Fig. 3.2", and the assembler will insert them; do NOT draw or describe pixel details beyond what is stated here):
Fig. 3.1  System architecture block diagram: ESP32 node (sensors, two-motor driver, OLED, indicators, E-stop) -> Wi-Fi -> MQTT broker (Mosquitto) -> Flask backend (SQLite, analytics, Gemini advisor) -> web dashboard in a browser; commands flow back the same path.
Fig. 3.2  ESP32 pin connection diagram (GPIO to TB6612FNG, 2x ACS712 with dividers, DHT22, IR sensor, SW-420, OLED I2C, buzzer, LEDs, buttons, E-stop contact).
Fig. 3.3  Motor power path and hardware emergency stop (fuse, relay contact in the motor supply, E-stop NC contacts, TB6612 VM, flyback diode, NPN relay driver on GPIO17).
Fig. 3.4  ACS712 output divider (10 kohm / 20 kohm) to an ADC1 pin.
Fig. 3.5  Firmware control loop flowchart (read sensors, validate, check safety limits, latch fault, apply commands, publish telemetry).
Fig. 3.6  Conveyor state and fault-latch diagram (STOPPED, RUNNING, FAULT-latched, reset conditions).
Fig. 3.7  MQTT topics and message flow between ESP32, broker and backend.
Fig. 3.8  Web dashboard screenshot while both motors run (simulation mode).
Fig. 3.9  Web dashboard screenshot with a fault latched and the culprit motor named (simulation mode).
Fig. 4.1  Bar chart of automated tests by test group (54 Python tests).
Fig. 4.2  Bar chart of firmware logic checks by scenario group (44 checks).
