# Hardware connections in detail

Everything you need to wire the two-motor conveyor, written for the parts in this build: ESP32 DevKit V1, TB6612FNG driver, two yellow TT gear motors (200 RPM, 3 V to 6 V), a 12 V 2 A wall adapter with a DC jack to screw-terminal adapter, two ACS712 5 A modules, DHT22, SW-420, IR sensor, SSD1306 OLED, a relay and a latching E-stop.

Pins match `firmware/conveyor_esp32/config.h`. If this file and `config.h` ever disagree, `config.h` wins. The wiring is a design that has **not been bench-tested**. Work with all power off, and read section 9 before you switch anything on.

Contents: 1 The big picture, 2 Decisions you must make, 3 Pin map, 4 Power wiring, 5 Motors, driver and current sensors, 6 Emergency stop and relay, 7 Sensors, display, indicators and buttons, 8 Assembly order with a test after each step, 9 Checks before power, 10 Settings in `config.h`, 11 Common mistakes.

---

## 1. The big picture

There are two separate power systems that share only a ground.

![Two power systems](illustrations/01_two_power_systems.png)

| System | Source | Powers | Never powers |
| --- | --- | --- | --- |
| Logic | Laptop USB cable into the ESP32 | ESP32, DHT22, IR, SW-420, OLED (3.3 V); both ACS712, buzzer (5 V from the VIN pin); the driver's logic side (3.3 V) | The motors |
| Motor | 12 V 2 A wall adapter (or battery) | The driver's VM pin only (and a 12 V relay coil, if you choose one) | The ESP32, sensors, LEDs |

The only link between the two is the **common ground**: the adapter minus, driver GND, ESP32 GND, both ACS712 GND and every sensor GND are joined.

Printed diagrams: [pin connections](../Project_Documentation/images/fig3_2_pin_connections.png), [power and E-stop](../Project_Documentation/images/fig3_3_power_estop.png), [ACS712 divider](../Project_Documentation/images/fig3_4_acs712_divider.png), [large power drawing](two_motor_power_and_estop.svg). The pictures in `illustrations/` are AI-generated teaching sketches; use the tables in this file for the real wiring.

---

## 2. Decisions you must make

**Motor voltage.** The TT motors are rated about 3 V to 6 V and your adapter is 12 V. Pick one:

| Option | What you do | `config.h` |
| --- | --- | --- |
| A. Use 12 V and let the firmware cap it | Wire the adapter straight to the driver. PWM is limited to 50 percent, so 100 percent on the dashboard is about 6 V on average. The motors still see 12 V pulses and a stall draws more current | `MOTOR_RATED_V 6.0f`, `MOTOR_SUPPLY_V 12.0f` |
| B. Add a 12 V to 6 V buck converter (recommended) | Adapter, then buck converter set to 6.0 V (check with a multimeter before connecting), then the fuse and relay to VM | `MOTOR_RATED_V 6.0f`, `MOTOR_SUPPLY_V 6.0f` |
| C. Battery | 4 x AA holder (about 6 V) instead of the adapter | `6.0f` and `6.0f` |

Do not use 9 V zinc-carbon batteries: they cannot supply the motor current and 9 V is too high for these motors.

**Relay coil voltage.** Use a 12 V relay and power its coil from the 12 V adapter (Option A), or a 5 V relay powered from USB 5 V. With Option B, power the coil from USB 5 V or the 12 V side before the converter. A bare relay needs its own transistor and diode (section 6). Do not mix: a 5 V relay on 12 V burns out.

**Relay contact rating.** A **DC** rating above the combined stall current of both motors at your motor voltage (for TT motors a 5 A or 10 A relay is plenty). The AC rating printed on the case does not apply to DC.

**Fuse.** About 1 A, fast-acting, in the motor + line before the relay.

---

## 3. Pin map

| ESP32 pin | Goes to | Notes |
| --- | --- | --- |
| GPIO25 | TB6612 PWMA | Motor 1 speed, 20 kHz PWM |
| GPIO16 | TB6612 PWMB | Motor 2 speed, 20 kHz PWM |
| GPIO26 | TB6612 AIN1 **and** BIN1 | Join both driver pins to this one GPIO |
| GPIO27 | TB6612 AIN2 **and** BIN2 | Join both driver pins to this one GPIO |
| GPIO17 | TB6612 STBY, and 1 kohm to the relay transistor base | Plus a 10 kohm pull-down to GND on STBY |
| GPIO35 | ACS712 #1 OUT, through its divider | Motor 1 current (ADC1) |
| GPIO34 | ACS712 #2 OUT, through its divider | Motor 2 current (ADC1) |
| GPIO13 | E-stop contact 2 (normally closed) to GND | Internal pull-up; pressed or cut wire reads HIGH |
| GPIO14 | START button to GND through 1 kohm | Internal pull-up. Buttons are off until `BTN_ENABLE` is 1 |
| GPIO39 | STOP button to GND | Input only: needs an **external 10 kohm pull-up to 3.3 V** |
| GPIO4 | DHT22 DATA | 10 kohm pull-up to 3.3 V |
| GPIO32 | IR sensor OUT | |
| GPIO33 | SW-420 DO | |
| GPIO21 | OLED SDA | |
| GPIO22 | OLED SCL | |
| GPIO18 | 1 kohm to the buzzer transistor base | |
| GPIO19 | 220 ohm to green LED | |
| GPIO23 | 220 ohm to red LED | |
| 3V3 | DHT22, IR, SW-420, OLED, driver VCC, STOP pull-up | About 100 mA total |
| VIN | Both ACS712 VCC, buzzer + | This is the USB 5 V rail |
| GND | Common ground bus | |

Do not use GPIO0, 2, 12 or 15 (boot pins) or GPIO6 to 11 (flash). GPIO34 to 39 are input only, which is why they are used only as inputs.

---

## 4. Power wiring

Adapter side:

1. Plug the 12 V adapter's round plug into the **black DC jack adapter**. Its two green screw terminals are now the adapter's + and -.
2. **Before connecting anything else**, set a multimeter to DC volts and measure across the two screw terminals. Note which terminal is positive. Confirm 12 V (it must be under 13.5 V). Mark the + terminal with tape. Most supplies are centre-positive but do not trust the adapter's printed marks.
3. Strip about 6 mm of wire, push it fully into the terminal, tighten the screw, tug gently.

Motor power path (thick wires, red = +):

```
adapter +  ->  fuse (1 A)  ->  relay contact (normally open)  ->  driver VM
adapter -  ---------------------------------------------------->  driver GND
```

- Put a 470 uF electrolytic capacitor across VM and GND right at the driver. The longer leg (and the side without the stripe) is +.
- If you use Option B, the buck converter sits between the adapter and the fuse: adapter + and - into its IN terminals, then the converter OUT + goes on to the fuse and OUT - to the ground bus.
- Tie the adapter minus to the common ground bus that the ESP32 GND also uses.

---

## 5. Motors, driver and current sensors

![Motor to driver](illustrations/02_motor_to_driver.png)

### 5.1 TB6612FNG pins

| Driver pin | Connect to |
| --- | --- |
| VM | Motor + after the fuse and relay contact (section 4) |
| VCC | ESP32 3V3 |
| GND (any, there are several) | Common ground bus |
| PWMA | GPIO25 |
| AIN1 | GPIO26 (same wire also goes to BIN1) |
| AIN2 | GPIO27 (same wire also goes to BIN2) |
| BIN1 | GPIO26 |
| BIN2 | GPIO27 |
| PWMB | GPIO16 |
| STBY | GPIO17, plus 10 kohm to GND |
| AO1, AO2 | Motor 1 (through ACS712 #1) |
| BO1, BO2 | Motor 2 (through ACS712 #2) |

The pin letters are the letter O (AO1, BO2), not a zero.

### 5.2 Motor 1 and motor 2

```
AO1 -> ACS712 #1 IP+        ACS712 #1 IP- -> motor 1 wire 1
motor 1 wire 2 -> AO2

BO1 -> ACS712 #2 IP+        ACS712 #2 IP- -> motor 2 wire 1
motor 2 wire 2 -> BO2
```

- The sensor is in series with **one** of the two wires of its motor.
- Solder or attach a 100 nF ceramic capacitor across each motor's two terminals to reduce noise.
- If a motor turns the wrong way, swap that motor's two wires at the motor. Both motors must pull the belt the same direction.
- The TT motor's two leads are short; solder 20 cm wires to them and add a strain relief.

### 5.3 ACS712 modules

Each module has VCC, OUT, GND and a two-way screw terminal IP+ / IP-.

| ACS712 pin | Connect to |
| --- | --- |
| VCC | ESP32 VIN (5 V) |
| GND | Common ground bus |
| OUT | 10 kohm resistor, then the ADC pin (GPIO35 for #1, GPIO34 for #2); from that same point 20 kohm to GND |
| IP+, IP- | In series with the motor, as in 5.2 |

![ACS712 divider](../Project_Documentation/images/fig3_4_acs712_divider.png)

Never connect OUT straight to a GPIO: at 0 A it sits at 2.5 V and the divider brings it to 1.67 V. The sensor is the 5 A version (185 mV per amp) and the TT motors draw only a fraction of that, so the readings are small; the firmware zeroes each sensor at boot and from the dashboard.

---

## 6. Emergency stop and relay

![Emergency stop](illustrations/03_emergency_stop.png)

The E-stop cuts the motor power with a relay so it works with the ESP32 off or hung.

**Parts:** latching mushroom button with two normally-closed contact blocks, a relay, 1N4007 diode, 2N2222 or BC547 transistor, 1 kohm, 10 kohm.

```
coil supply  ->  E-stop contact 1 (NC)  ->  relay coil (1N4007 across it)  ->  NPN collector
NPN emitter  ->  GND
GPIO17  ->  1 kohm  ->  NPN base,   and 10 kohm from the base to GND
E-stop contact 2 (NC)  ->  GPIO13 and GND
```

- Diode: stripe (cathode) toward the coil supply side, across the coil, so it absorbs the spike when the coil releases.
- The relay's switched contact (normally open) is the one in the motor + line (section 4).
- The NPN is a separate transistor from the buzzer's.
- Check the NPN pinout on your part (C, B, E order differs between 2N2222 and BC547).

How it behaves: with the button released and GPIO17 high, the coil is powered and the contact is closed. Pressing the button, or the ESP32 lowering GPIO17, or the ESP32 being off, opens the contact and the driver loses VM. After you twist-release the button nothing restarts: the relay only closes again when the firmware raises GPIO17, which happens only after a reset and a start.

This design has not been bench-tested and is not a certified safety function.

---

## 7. Sensors, display, indicators and buttons

| Part | Pin | Connect to |
| --- | --- | --- |
| DHT22 | VCC / DATA / GND | 3V3 / GPIO4 (10 kohm from DATA to 3V3) / GND |
| IR obstacle sensor | VCC / OUT / GND | 3V3 / GPIO32 / GND |
| SW-420 vibration | VCC / DO / GND | 3V3 / GPIO33 / GND |
| SSD1306 OLED (128x64, 0x3C) | VCC / GND / SDA / SCL | 3V3 / GND / GPIO21 / GPIO22 |
| Active buzzer 5 V | + | VIN (5 V) |
| | - | NPN collector (a second NPN; emitter to GND; GPIO18 through 1 kohm to the base) |
| Green LED | anode / cathode | GPIO19 through 220 ohm / GND |
| Red LED | anode / cathode | GPIO23 through 220 ohm / GND |
| START button (optional) | one side / other side | GPIO14 through 1 kohm / GND |
| STOP button (optional) | one side / other side | GPIO39 / GND, and a 10 kohm from GPIO39 to 3V3 |

Notes:
- Check your modules support 3.3 V. Most DHT22, IR and SW-420 boards do. If the OLED module's address is not 0x3C (some are 0x3D), change `OLED_ADDR` in `config.h`.
- Turn the SW-420 and IR potentiometers until they count only real events: stationary belt should read near zero.
- Set `BTN_ENABLE` to 1 in `config.h` only after wiring the buttons and the GPIO39 pull-up.

---

## 8. Assembly order with a test after each step

Do each step with the motor supply **disconnected** until step 7.

1. **ESP32 only.** Connect USB, flash the firmware, confirm the serial monitor at 115200 baud shows start-up text. Fix any problem here before wiring anything else.
2. **Sensors and OLED.** Add DHT22, IR, SW-420 and the OLED. Check the OLED text and that the dashboard shows temperature, vibration and item counts when you wave a hand past the IR sensor.
3. **LEDs and buzzer.** The green LED blinks when stopped. A fault turns the red LED on and sounds the buzzer.
4. **E-stop and relay.** Wire the E-stop contacts and the relay driver. Power the coil, press the E-stop: the relay should click and the dashboard shows an ESTOP fault. Release, press Reset in the dashboard: the fault clears.
5. **Driver logic.** Connect the driver's logic pins (not VM yet) and the STBY pull-down. Both channels' pins should show activity if you measure PWMA and PWMB while a motor is started from the dashboard.
6. **Current sensors.** Add both ACS712 modules (VCC, GND, dividers, OUT). Press **Zero both sensors** in the dashboard; both currents should read about 0.00 A.
7. **Motor power.** Wire the motors through the sensors, then connect the adapter (via the fuse and relay) with the motors off the belt. Start motor 1 alone at 20 percent, then motor 2 alone, and confirm each current appears on the correct tile.
8. **Belt.** Mount the motors on the conveyor, run both at a low speed, and measure each motor's running current. Set the current limit to 1.3 to 1.5 times the highest normal value.

---

## 9. Checks before power

Use a multimeter with the motor supply unplugged and then plugged in:

1. Continuity from adapter minus to driver GND, ESP32 GND, both ACS712 GND, and the E-stop and sensor grounds.
2. No continuity (open circuit) between the motor + line and any ESP32 pin, 3V3 or VIN.
3. The adapter voltage at the driver VM pin is 12 V (or the converter's set value) and under 13.5 V.
4. Polarity of the adapter and capacitor is right.
5. STBY has its 10 kohm pull-down, the relay transistor base has its 10 kohm pull-down.
6. Both ACS712 outputs read about 2.5 V at 0 A (before the divider).
7. The relay contact and the fuse are in the + wire only.
8. The two motors turn the same direction when started alone (swap wires if not).

---

## 10. Settings in `config.h`

| Setting | For this build |
| --- | --- |
| `WIFI_SSID`, `WIFI_PASS` | Your Wi-Fi |
| `MQTT_HOST`, `MQTT_USER`, `MQTT_PASS` | Laptop address, `conveyor`, the broker password |
| `MOTOR_RATED_V`, `MOTOR_SUPPLY_V` | `6.0f` and `12.0f` (Option A) or `6.0f` and `6.0f` (B or C) |
| `ESTOP_PRESSED_LEVEL` | `HIGH` for the normally-closed contact (default) |
| `BTN_ENABLE` | `1` after wiring the buttons |
| `OLED_ADDR` | `0x3C` unless your module is 0x3D |

Limits are set from the dashboard after measuring. The defaults (1.0 A per motor, 45 C, 8 pulses per second) are placeholders. TT motors run at about 0.15 A to 0.25 A, so a limit near 0.4 A to 0.5 A is more realistic.

---

## 11. Common mistakes

| Mistake | Result |
| --- | --- |
| Motor supply connected to the ESP32 or a GPIO | Destroys the ESP32 |
| Supply polarity reversed | Destroys the driver |
| ACS712 OUT wired straight to a GPIO | Damages the pin |
| Sensor wired across the motor instead of in series with one wire | Wrong readings or a short |
| E-stop contact 2 wired normally-open | ESTOP fault at power-up |
| STOP button on GPIO39 without the pull-up | STOP triggers by itself |
| 5 V relay on 12 V | Relay burns out |
| Unregulated 12 V wall adapter on a 12 V-limit part | Can exceed 13.5 V with a light load |
| No common ground | Random behaviour and wrong readings |
| Zero A or letter O in AO1, BO1 | Wrong pins; they are the letter O |

If anything is unclear, [README.md](../README.md) has the step-by-step guide and [UPGRADE_V2.md](UPGRADE_V2.md) has the full design notes and validation checklist.
