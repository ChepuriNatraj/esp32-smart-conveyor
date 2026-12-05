#!/usr/bin/env python3
import json
import re
import sys
from figlib import Fig, esc, SRC as SRCDIR

ROOT = "/home/user/esp32-smart-conveyor"
IMGDIR = ROOT + "/Project_Documentation/images"
cfg = open(ROOT + "/firmware/conveyor_esp32/config.h").read()
PIN = {m[0]: int(m[1]) for m in re.findall(r"#define (PIN_[A-Z0-9_]+) (\d+)", cfg)}
GREY = "#374151"


def fig_arch():
    f = Fig(1150, 740)
    f.box(20, 20, 330, 225, "Machine and field hardware",
          "<b>Sensing:</b> 2 × ACS712, DHT22,<br>SW-420, IR item counter<br><b>Actuation:</b> TB6612FNG, 2 DC motors<br><b>Inputs:</b> E-stop contacts, START, STOP<br><b>Outputs:</b> OLED, buzzer, LEDs",
          "amber", tfs=18, bfs=15)

    f.box(430, 20, 330, 225, "", "", "blue")
    f.text(595, 28, "<b>ESP32 node</b>", 18, color="#1d4ed8", align="center")
    f.box(448, 64, 294, 80, "Core 1: control and safety", "limits, fault latch, E-stop, watchdog", "white", tfs=16, bfs=14)
    f.box(448, 156, 294, 76, "Core 0: network and display", "Wi-Fi, MQTT client, OLED", "white", tfs=16, bfs=14)

    f.box(840, 20, 290, 225, "MQTT broker", "Mosquitto on the local network<br>5 topics", "amber", tfs=18, bfs=15)

    f.line([(350, 132), (430, 132)], "grey", start=True)
    f.text(390, 78, "GPIO,<br>ADC,<br>PWM", 14, color=GREY, align="center", w=80, wrap=True)
    f.line([(760, 132), (840, 132)], "grey", start=True)
    f.text(800, 100, "Wi-Fi", 14, color=GREY, align="center")

    f.box(430, 340, 700, 270, "", "", "green")
    f.text(780, 348, "<b>Flask backend on the laptop</b>", 18, color="#15803d", align="center")
    f.box(450, 386, 325, 62, "REST API and live stream", "SSE to the browser", "white", tfs=15, bfs=13)
    f.box(785, 386, 325, 62, "Analytics", "learned normal, forecast, health", "white", tfs=15, bfs=13)
    f.box(450, 458, 325, 62, "SQLite storage", "history and CSV export", "white", tfs=15, bfs=13)
    f.box(785, 458, 325, 62, "MQTT bridge", "validates every command", "white", tfs=15, bfs=13)
    f.box(450, 532, 660, 62, "Optional Gemini advisor", "read-only: no path to the motors, reached over the internet", "white", tfs=15, bfs=13, dashed=True)
    f.line([(985, 245), (985, 340)], "grey", start=True)
    f.text(997, 280, "MQTT", 14, color=GREY)

    f.box(20, 410, 330, 130, "Web dashboard", "any browser on the LAN", "grey", tfs=18, bfs=15)
    f.line([(350, 475), (430, 475)], "grey", start=True)
    f.text(390, 420, "HTTP,<br>SSE", 14, color=GREY, align="center", w=80, wrap=True)

    f.box(20, 640, 1110, 84, "", "", "red", extra="background:#fff5f5;")
    f.text(575, 650, "<b>Safety runs on the ESP32 alone.</b> If Wi-Fi, the broker or the laptop fails, the limits, the fault latch and the watchdog keep working. Dashboard commands are checked again on the ESP32 before anything moves, and a hardware E-stop relay cuts motor power without the ESP32.", 15, align="center", w=1070, wrap=True)
    f.render("fig3_1_architecture")


def fig_pins():
    f = Fig(1050, 700)
    pitch, y0 = 54, 110
    ry = lambda i: y0 + i * pitch
    bx, bw = 410, 230
    top, bottom = 56, ry(9) + 34
    f.box(bx, top, bw, bottom - top, "", "", "blue")
    f.text(bx + bw / 2, top + 8, "<b>ESP32 DevKit V1</b>", 17, align="center")

    left = [("PIN_PWMA", "PWMA"), ("PIN_PWMB", "PWMB"), ("PIN_AIN1", "AIN1 + BIN1"), ("PIN_AIN2", "AIN2 + BIN2"), ("PIN_STBY", "STBY + relay"),
            ("PIN_CURRENT_1", "OUT #1"), ("PIN_CURRENT_2", "OUT #2"), ("PIN_ESTOP", "aux contact"),
            ("PIN_BTN_START", "START"), ("PIN_BTN_STOP", "STOP")]
    right = [("PIN_DHT", "DATA"), ("PIN_IR", "OUT"), ("PIN_VIB", "DO"), ("PIN_SDA", "SDA"), ("PIN_SCL", "SCL"),
             ("PIN_BUZZER", "via NPN"), ("PIN_LED_GREEN", "green"), ("PIN_LED_RED", "red")]
    for i, (k, lab) in enumerate(left):
        y = ry(i)
        f.text(bx + 12, y - 11, f"GPIO{PIN[k]}", 16, color="#1d4ed8", weight=700)
        f.line([(bx, y), (260, y)], "grey", end=False)
        f.text((bx + 260) / 2, y - 24, lab, 14, align="center", color=GREY)
    for i, (k, lab) in enumerate(right):
        y = ry(i)
        f.text(bx + bw - 12, y - 11, f"GPIO{PIN[k]}", 16, color="#1d4ed8", weight=700, align="right", w=90)
        f.line([(bx + bw, y), (790, y)], "grey", end=False)
        f.text((bx + bw + 790) / 2, y - 24, lab, 14, align="center", color=GREY)

    def grp(x, a, b, title, body):
        f.box(x, ry(a) - 25, 250, ry(b) - ry(a) + 50, title, body, "amber", tfs=15, bfs=13)

    grp(10, 0, 4, "TB6612FNG driver", "VM: fused, relay-switched supply<br>VCC: 3.3 V<br>STBY: 10 kΩ pull-down to GND<br>AO1, AO2 to motor 1<br>BO1, BO2 to motor 2")
    grp(10, 5, 6, "2 × ACS712 (5 A)", "in each motor lead<br>OUT via 10 kΩ / 20 kΩ")
    grp(10, 7, 7, "E-stop contact 2 (NC)", "to GND, internal pull-up")
    grp(10, 8, 9, "START and STOP", "START to GND via 1 kΩ<br>STOP to GND, 10 kΩ pull-up to 3.3 V (required, GPIO39 has none)")
    grp(790, 0, 0, "DHT22", "10 kΩ pull-up to 3.3 V")
    grp(790, 1, 1, "IR object sensor", "3.3 V")
    grp(790, 2, 2, "SW-420 vibration", "3.3 V")
    grp(790, 3, 4, "I2C OLED display", "3.3 V, typically SSD1306<br>address 0x3C or 0x3D")
    grp(790, 5, 5, "Buzzer and NPN", "1 kΩ base resistor")
    grp(790, 6, 7, "Green and red LEDs", "220 Ω each, cathodes to GND")

    f.text(525, bottom + 14, "Grounds joined in one bus. 5 V (USB, VIN): ACS712 × 2, buzzer. 3.3 V: DHT22, IR, SW-420, OLED, TB6612 VCC.", 13, align="center", color=GREY)
    f.text(525, bottom + 36, "The motor supply is separate. Design drawing, not bench-verified. Pins match firmware/conveyor_esp32/config.h.", 13, align="center", color=GREY)
    f.render("fig3_2_pin_connections")


def fig_power():
    f = Fig(1150, 740)
    cw, gap = 195, 33
    cx = lambda k: 12 + k * (cw + gap)
    h = 118
    y1, y2, y3 = 40, 262, 470

    f.text(12, 8, "Motor power path", 16, weight=700, color="#b91c1c")
    f.box(cx(0), y1, cw, h, "Motor supply", "external DC, rated for the motors", "red", tfs=17, bfs=14)
    f.box(cx(1), y1, cw, h, "Fuse", "about 2 × the run current", "red", tfs=17, bfs=14)
    f.box(cx(2), y1, cw, h, "Relay contact (NO)", "rated above both stall currents", "red", tfs=17, bfs=14)
    f.box(cx(3), y1, 2 * cw + gap, h, "TB6612FNG and motors", "470 µF across VM and GND<br>one ACS712 in each motor lead, then M1 and M2", "red", tfs=17, bfs=14)
    for k in range(3):
        f.line([(cx(k) + cw, y1 + h / 2), (cx(k + 1), y1 + h / 2)], "red")

    f.text(12, y2 - 36, "Hardware emergency stop (works with the ESP32 off or hung)", 16, weight=700, color="#b45309")
    f.box(cx(0), y2, cw, h, "Coil supply", "motor supply if it matches the coil, else USB 5 V", "amber", tfs=17, bfs=14)
    f.box(cx(1), y2, cw, h, "E-stop contact 1 (NC)", "twist to release", "amber", tfs=17, bfs=14)
    f.box(cx(2), y2, cw, h, "Relay coil + 1N4007", "diode across the coil", "amber", tfs=17, bfs=14)
    f.box(cx(3), y2, cw, h, "NPN 2N2222 / BC547", "base 1 kΩ from GPIO17, 10 kΩ base to GND, emitter to GND", "blue", tfs=17, bfs=14)
    f.box(cx(4), y2, cw, h, "ESP32 DevKit", "GPIO17, USB powered", "blue", tfs=17, bfs=14)
    for k in range(3):
        f.line([(cx(k) + cw, y2 + h / 2), (cx(k + 1), y2 + h / 2)], "amber")
    f.line([(cx(4), y2 + h / 2), (cx(3) + cw, y2 + h / 2)], "blue")
    f.line([(cx(2) + cw / 2, y2), (cx(2) + cw / 2, y1 + h)], "amber", dashed=True, start=True)
    f.text(cx(2) + cw / 2 + 12, (y2 + y1 + h) / 2 - 10, "relay armature", 13, color="#b45309")
    f.line([(cx(4) + cw / 2, y2), (cx(4) + cw / 2, y1 + h)], "blue")
    f.text(cx(4) + cw / 2 - 10, (y2 + y1 + h) / 2 - 10, "STBY, PWM, direction", 13, color="#1d4ed8", align="right", w=170, bg=True)

    f.box(cx(3), y3, 2 * cw + gap, 100, "E-stop contact 2 (NC)", "auxiliary block to GPIO13 and GND<br>pressed or cut wire reads HIGH", "amber", tfs=17, bfs=14)
    f.line([(cx(4) + cw / 2, y3), (cx(4) + cw / 2, y2 + h)], "amber")

    f.rect(12, 600, 1126, 7, color="#111827", fill="#111827")
    f.text(12, 614, "<b>Common ground bus.</b> Joined: laptop USB ground through the ESP32, ESP32 GND, motor supply minus, TB6612 GND, both ACS712, the NPN emitter, all sensors and the E-stop aux return.", 13.5, w=1126, wrap=True)
    f.text(12, 656, "Pressing the E-stop opens the coil path, so the relay drops and VM loses power with no software involved. After release nothing restarts until the ESP32 raises GPIO17 again, which happens only after a reset and a start.", 13.5, color=GREY, w=1126, wrap=True)
    f.text(12, 706, "Colour key: red = motor power, blue = logic and USB, amber = emergency-stop chain. Design drawing, not bench-verified.", 12.5, color="#6b7280")
    f.render("fig3_3_power_estop")


def fig_state():
    f = Fig(1100, 430)
    f.text(550, 12, "<b>Fault triggers</b>", 16, align="center")
    f.text(550, 38, "OVERCURRENT (hard above 1.5 × limit, or above the limit for 0.5 s) · OVERTEMP · VIBRATION (3 s)", 14, align="center", color=GREY)
    f.text(550, 60, "SENSOR (5 failed reads) · ESTOP (contact opened, wire cut, or pressed at power-up)", 14, align="center", color=GREY)
    f.box(20, 110, 250, 120, "STOPPED", "motors off, STBY low", "grey", tfs=21, bfs=16)
    f.box(425, 110, 250, 120, "RUNNING", "M1 and M2 at independent speeds", "green", tfs=21, bfs=15)
    f.box(830, 110, 250, 120, "FAULT (latched)", "both motors off<br>stored in flash", "red", tfs=21, bfs=15)
    f.line([(270, 150), (425, 150)], "grey")
    f.text(347, 112, "start", 14, color=GREY, align="center")
    f.line([(425, 200), (270, 200)], "grey")
    f.text(347, 206, "stop", 14, color=GREY, align="center")
    f.line([(675, 170), (830, 170)], "red")
    f.text(752, 134, "any fault limit", 14, color="#b91c1c", align="center", w=130, wrap=True)
    f.line([(955, 230), (955, 290), (145, 290), (145, 235)], "green", dashed=True)
    f.text(550, 300, "<b>reset: dashboard Reset, or hold START for 3 s</b>", 15, color="#15803d", align="center")
    f.text(550, 326, "Refused while the E-stop is pressed or the motor is still hot (limit minus 3 °C).", 14, color="#15803d", align="center")
    f.text(550, 348, "After a reset the belt stays STOPPED and a new start is needed.", 14, color="#15803d", align="center")
    f.text(550, 370, "A reboot or power cut does not clear a latched fault.", 14, color="#15803d", align="center")
    f.render("fig3_6_state_fault_latch")


def fig_flow():
    f = Fig(1100, 1260)
    steps = [
        ("Power-up or reboot", "restore settings and the latched fault from flash; check the E-stop contact", "grey"),
        ("Read inputs (every loop)", "E-stop contact, buttons, IR and vibration pulses", "blue"),
        ("Sample sensors on their schedules", "ACS712 × 2 every 200 ms (100-sample average), DHT22 every 2 s", "blue"),
        ("Validate sensors", "DHT22 read failures, ACS712 out of its plausible range", "amber"),
        ("Evaluate safety limits", "current and vibration checks are skipped during the start and speed-increase grace", "amber"),
        ("Fault found?", "stop both motors, latch the fault, write to flash, sound the buzzer, light the red LED", "red"),
        ("Apply validated commands", "start, stop, speed, reset, limits, calibrate; reject with a reason; send an ack", "green"),
        ("Update outputs", "PWM, STBY, LEDs, OLED display", "blue"),
        ("Publish telemetry (1 s) and events over MQTT", "reconnect Wi-Fi and the broker without blocking the loop", "green"),
    ]
    y, h, g = 20, 100, 30
    for i, (t, b, c) in enumerate(steps):
        f.box(60, y, 880, h, t, b, c, tfs=20, bfs=17)
        if i < len(steps) - 1:
            f.line([(500, y + h), (500, y + h + g)], "grey")
        y += h + g
    top = 20 + (h + g) + h / 2
    bot = 20 + 8 * (h + g) + h / 2
    f.line([(940, bot), (1010, bot), (1010, top), (940, top)], "grey")
    f.text(1030, (top + bot) / 2, "repeat", 16, color=GREY)
    f.text(550, y - 4, "Hardware loop watchdog: if this loop hangs for about 5 s the ESP32 resets and the STBY pull-down turns the driver off.", 15, align="center", color=GREY)
    f.render("fig3_5_control_loop")


def fig_mqtt():
    f = Fig(1000, 560)
    f.box(20, 30, 180, 400, "ESP32", "conveyor-01", "blue", tfs=20, bfs=15)
    f.box(410, 30, 180, 400, "MQTT broker", "Mosquitto", "amber", tfs=20, bfs=15)
    f.box(800, 30, 180, 400, "Flask backend", "", "green", tfs=20)
    rows = [
        ("conveyor/telemetry", "once a second, and after each command", "blue", True),
        ("conveyor/event", "level, type, message", "blue", True),
        ("conveyor/status", "online or offline, retained", "blue", True),
        ("conveyor/ack", "cid, cmd, motor, ok, reason", "blue", True),
        ("conveyor/cmd", "cmd, motor, value, limits, cid", "green", False),
    ]
    for i, (topic, sub, col, fwd) in enumerate(rows):
        y = 100 + i * 70
        color = "#1d4ed8" if col == "blue" else "#15803d"
        for x0, x1 in ((200, 410), (590, 800)):
            if fwd:
                f.line([(x0, y), (x1, y)], col)
            else:
                f.line([(x1, y), (x0, y)], col)
            f.text((x0 + x1) / 2, y - 26, topic, 14, color=color, align="center", mono=True)
            f.text((x0 + x1) / 2, y + 7, sub, 11.5, color="#6b7280", align="center", w=200, wrap=True)
    f.text(500, 462, "Blue: the ESP32 publishes and the backend subscribes. Green: the backend publishes the command and the ESP32 subscribes.", 14, align="center", color=GREY, w=960, wrap=True)
    f.text(500, 508, "telemetry also carries state, fault, fault_motor, speed, temp, hum, current, vib, count, estop, rssi, uptime, limits, boot and motors[].", 13, align="center", color="#6b7280", w=960, wrap=True)
    f.render("fig3_7_mqtt_flow")


def terminal(name, cmd, lines, w):
    lh = 28
    f = Fig(w, 56 + lh * (len(lines) + 2))
    body = []
    for ln in lines:
        e = esc(ln)
        e = re.sub(r"\b(ok|OK)\b", r"<span style='color:#4ade80'>\1</span>", e)
        e = re.sub(r"\b(\d+ checks, 0 failed)\b", r"<span style='color:#4ade80;font-weight:700'>\1</span>", e)
        body.append(e)
    f.parts.append(
        f"<div style='position:absolute;left:0;top:0;width:{w}px;height:{f.h}px;background:#0f172a;border-radius:10px;box-sizing:border-box'>"
        f"<div style='height:36px;background:#1e293b;border-radius:10px 10px 0 0;display:flex;align-items:center;padding-left:14px;gap:8px'>"
        f"<span style='width:12px;height:12px;border-radius:6px;background:#ef4444'></span><span style='width:12px;height:12px;border-radius:6px;background:#f59e0b'></span><span style='width:12px;height:12px;border-radius:6px;background:#22c55e'></span>"
        f"<span style='color:#94a3b8;font-size:14px;margin-left:12px'>terminal</span></div>"
        f"<pre style='margin:0;padding:12px 20px;color:#e2e8f0;font-family:\"DejaVu Sans Mono\",monospace;font-size:17px;line-height:{lh}px;white-space:pre'>"
        f"<span style='color:#38bdf8'>$ {esc(cmd)}</span>\n" + "\n".join(body) + "</pre></div>"
    )
    f.render(name)


def fig_terminals():
    ut = open(IMGDIR + "/../evidence/unit_tests_output_2026-11-27.txt").read().splitlines()
    ut = [re.sub(r"\s+\(test_logic\.[^)]*\)", "", l) for l in ut if not l.startswith("bash:")]
    ut = [l.replace("test_", "", 1) if l.startswith("test_") else l for l in ut]
    terminal("fig4_1_unit_tests", "cd backend && .venv/bin/python -m unittest test_logic -v", ["..."] + ut[-22:], 1100)
    fw = [l for l in open(IMGDIR + "/../evidence/firmware_host_test_output_2026-11-27.txt").read().splitlines() if not l.startswith("bash:")]
    terminal("fig4_2_firmware_checks", "firmware/host_test/run.sh", ["..."] + fw[-22:], 1100)


def fig_modules():
    from PIL import Image, ImageOps
    meta = json.load(open(IMGDIR + "/photos/meta.json"))
    order = [
        ("esp32", "ESP32 DevKit", (0, 0, 1280, 640)),
        ("tb6612", "TB6612FNG driver board", "contain"),
        ("acs712", "ACS712 current sensor board", None),
        ("dht22", "AM2302 (DHT22) sensor", None),
        ("oled", "0.96-inch I2C OLED module", "contain_oled"),
        ("estop", "Emergency-stop pushbutton", (0, 330, 1280, 1500)),
    ]
    cw, ph = 340, 230
    f = Fig(1100, 2 * (ph + 62) + 100)
    for i, (k, cap, crop) in enumerate(order):
        im = Image.open(f"{IMGDIR}/photos/{k}.jpg").convert("RGB")
        if crop in ("contain", "contain_oled"):
            im = im.crop((200, 470, 1100, 1380) if crop == "contain" else (90, 400, 680, 920))
            im.thumbnail((cw * 2, ph * 2), Image.LANCZOS)
            bg = Image.new("RGB", (cw * 2, ph * 2), (22, 22, 22) if crop == "contain" else (40, 40, 42))
            bg.paste(im, ((cw * 2 - im.width) // 2, 0))
            im = bg
        else:
            if crop:
                im = im.crop(crop)
            im = ImageOps.fit(im, (cw * 2, ph * 2), method=Image.LANCZOS)
        im.save(f"{SRCDIR}/crop_{k}.jpg", quality=90)
        x, y = 20 + (i % 3) * (cw + 20), 14 + (i // 3) * (ph + 62)
        f.parts.append(f"<img src='crop_{k}.jpg' style='position:absolute;left:{x}px;top:{y}px;width:{cw}px;height:{ph}px;border:1px solid #d1d5db;border-radius:6px'>")
        f.text(x, y + ph + 6, f"<b>{cap}</b>", 15)
        m = meta[k]
        f.text(x, y + ph + 29, f"{esc(m['artist'])[:34]}, {esc(m['license'])}", 12, color="#6b7280")
    f.text(20, 2 * (ph + 62) + 20, "Representative photographs of the module types used, not photographs of this project's own hardware. The actual boards may look different. Full credits are in the Image credits section.", 14, color=GREY, w=1060, wrap=True)
    f.render("fig3_10_modules")


def paper_arch():
    f = Fig(760, 800)
    f.box(10, 10, 740, 130, "Field hardware", "2 × ACS712, DHT22, SW-420, IR sensor,<br>E-stop, buttons · TB6612FNG and 2 motors<br>OLED, buzzer, LEDs", "amber", tfs=26, bfs=21)
    f.line([(380, 140), (380, 200)], "grey", start=True)
    f.text(396, 158, "GPIO, ADC, PWM", 20, color=GREY)
    f.box(10, 200, 740, 140, "ESP32 node", "Core 1: limits, fault latch, watchdog<br>Core 0: Wi-Fi, MQTT client, OLED", "blue", tfs=26, bfs=21)
    f.line([(380, 340), (380, 400)], "grey", start=True)
    f.text(396, 358, "Wi-Fi, MQTT", 20, color=GREY)
    f.box(10, 400, 740, 80, "MQTT broker (Mosquitto)", "", "amber", tfs=26)
    f.line([(380, 480), (380, 540)], "grey", start=True)
    f.text(396, 498, "MQTT", 20, color=GREY)
    f.box(10, 540, 740, 130, "Flask backend (laptop)", "bridge, SQLite, analytics<br>optional Gemini advisor, read-only", "green", tfs=26, bfs=21)
    f.line([(380, 670), (380, 724)], "grey", start=True)
    f.text(396, 686, "HTTP, SSE", 20, color=GREY)
    f.box(10, 724, 740, 66, "Web dashboard", "", "grey", tfs=26)
    f.render("paper_fig_arch")


def paper_power():
    f = Fig(760, 600)
    cw, gap = 124, 28
    cx = lambda k: 10 + k * (cw + gap)
    h = 110
    f.box(cx(0), 20, cw, h, "Supply", "external DC", "red", tfs=22, bfs=18)
    f.box(cx(1), 20, cw, h, "Fuse", "", "red", tfs=22, bfs=18)
    f.box(cx(2), 20, cw, h, "Relay contact", "NO", "red", tfs=22, bfs=18)
    f.box(cx(3), 20, 2 * cw + gap, h, "Driver and motors", "TB6612FNG, one ACS712 per motor, M1, M2", "red", tfs=22, bfs=18)
    for k in range(3):
        f.line([(cx(k) + cw, 75), (cx(k + 1), 75)], "red")
    y2 = 230
    f.box(cx(0), y2, cw, h, "Coil supply", "", "amber", tfs=22, bfs=18)
    f.box(cx(1), y2, cw, h, "E-stop contact 1", "NC", "amber", tfs=22, bfs=18)
    f.box(cx(2), y2, cw, h, "Relay coil", "1N4007 across it", "amber", tfs=22, bfs=18)
    f.box(cx(3), y2, cw, h, "NPN", "2N2222<br>10k to GND", "blue", tfs=22, bfs=18)
    f.box(cx(4), y2, cw, h, "ESP32", "GPIO17", "blue", tfs=22, bfs=18)
    for k in range(3):
        f.line([(cx(k) + cw, y2 + 55), (cx(k + 1), y2 + 55)], "amber")
    f.line([(cx(4), y2 + 55), (cx(3) + cw, y2 + 55)], "blue")
    f.line([(cx(2) + cw / 2, y2), (cx(2) + cw / 2, 20 + h)], "amber", dashed=True, start=True)
    f.line([(cx(4) + cw / 2, y2), (cx(4) + cw / 2, 20 + h)], "blue")
    f.text(cx(4) + cw / 2 - 6, 168, "STBY, PWM", 17, color="#1d4ed8", align="right", w=120, bg=True)
    y3 = 430
    f.box(cx(3), y3, 2 * cw + gap, 100, "E-stop contact 2", "NC, to GPIO13 and GND", "amber", tfs=22, bfs=18)
    f.line([(cx(4) + cw / 2, y3), (cx(4) + cw / 2, y2 + h)], "amber")
    f.text(10, y3 + 8, "Red: motor power<br>Amber: E-stop chain<br>Blue: logic", 18, color=GREY)
    f.text(10, 560, "Common ground bus joins all grounds.", 18, color=GREY)
    f.render("paper_fig_power")


def paper_flow():
    f = Fig(760, 850)
    steps = [
        ("Power-up", "restore settings and latched fault", "grey"),
        ("Read inputs", "E-stop, buttons, IR and vibration pulses", "blue"),
        ("Sample sensors", "ACS712 × 2 every 200 ms, DHT22 every 2 s", "blue"),
        ("Validate sensors, check limits", "skip current checks in the start grace", "amber"),
        ("Fault found?", "stop both motors, latch in flash, buzzer", "red"),
        ("Apply commands", "validate, execute, send ack", "green"),
        ("Update outputs", "PWM, STBY, LEDs, OLED", "blue"),
        ("Publish telemetry", "1 s period, events on change", "green"),
    ]
    y, h, g = 10, 82, 24
    for i, (t, b, c) in enumerate(steps):
        f.box(10, y, 620, h, t, b, c, tfs=22, bfs=18)
        if i < len(steps) - 1:
            f.line([(320, y + h), (320, y + h + g)], "grey")
        y += h + g
    f.line([(630, 10 + 7 * (h + g) + h / 2), (684, 10 + 7 * (h + g) + h / 2), (684, 10 + (h + g) + h / 2), (630, 10 + (h + g) + h / 2)], "grey")
    f.text(694, 420, "repeat", 17, color=GREY)
    f.render("paper_fig_flow")


ALL = {"arch": fig_arch, "pins": fig_pins, "power": fig_power, "state": fig_state, "flow": fig_flow, "mqtt": fig_mqtt,
       "terminals": fig_terminals, "modules": fig_modules, "parch": paper_arch, "ppower": paper_power, "pflow": paper_flow}

if __name__ == "__main__":
    for w in sys.argv[1:] or list(ALL):
        ALL[w]()
        print("done", w)
