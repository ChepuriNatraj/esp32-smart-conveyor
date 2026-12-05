
import sys
sys.path.insert(0, "/home/user/esp32-smart-conveyor/Project_Documentation/build")
from make_figures import *


def fig_pins2():
    fig, ax = canvas(21, 15.5, size=(13.5, 10.0))
    box(ax, 6.0, 1.0, 9.0, 13.5, "", C["esp"], C["espe"])
    ax.text(10.5, 14.1, "ESP32 DevKit V1", ha="center", fontsize=11.5, fontweight="bold")
    P = lambda k: f"GPIO{PIN[k]}"
    left = [(P('PIN_PWMA'), "PWMA", "drv"), (P('PIN_PWMB'), "PWMB", "drv"), (P('PIN_AIN1'), "AIN1 + BIN1", "drv"),
            (P('PIN_AIN2'), "AIN2 + BIN2", "drv"), (P('PIN_STBY'), "STBY + relay driver", "drv"),
            (P('PIN_CURRENT_1'), "ACS712 #1 (divider)", "acs"), (P('PIN_CURRENT_2'), "ACS712 #2 (divider)", "acs"),
            (P('PIN_ESTOP'), "E-stop aux contact", "est"), (P('PIN_BTN_START'), "START button", "btn"),
            (P('PIN_BTN_STOP'), "STOP (10k pull-up)", "btn")]
    right = [(P('PIN_DHT'), "DHT22 data", "dht"), (P('PIN_IR'), "IR sensor OUT", "ir"), (P('PIN_VIB'), "SW-420 DO", "vib"),
             (P('PIN_SDA'), "LCD SDA", "lcd"), (P('PIN_SCL'), "LCD SCL", "lcd"), (P('PIN_BUZZER'), "Buzzer via NPN", "buz"),
             (P('PIN_LED_GREEN'), "Green LED", "led"), (P('PIN_LED_RED'), "Red LED", "led")]
    ml = {"drv": (0.2, 9.0, 4.4, 4.6, "TB6612FNG\ndual motor driver\nVM from fused, relay-\nswitched motor supply\nAO1/AO2 to M1\nBO1/BO2 to M2"),
          "acs": (0.2, 5.6, 4.4, 2.4, "2 x ACS712 (5 A)\nin each motor lead\nOUT to 10k / 20k\ndivider to ADC1"),
          "est": (0.2, 3.9, 4.4, 1.2, "E-stop NC contact 2\nto GND (internal pull-up)"),
          "btn": (0.2, 1.0, 4.4, 2.3, "START to GND (1 k series)\nSTOP to GND\n(optional, BTN_ENABLE)")}
    mr = {"dht": (16.4, 12.6, 4.4, 1.5, "DHT22 (3V3)\n10 k pull-up on data"), "ir": (16.4, 10.6, 4.4, 1.3, "IR object sensor"),
          "vib": (16.4, 8.7, 4.4, 1.3, "SW-420 vibration module"), "lcd": (16.4, 6.4, 4.4, 1.7, "16x2 LCD, I2C backpack"),
          "buz": (16.4, 4.5, 4.4, 1.3, "Buzzer + NPN, 1 k base"), "led": (16.4, 2.1, 4.4, 1.9, "Green + red LEDs\n220 ohm each,\ncathodes to GND")}
    mp = {}
    for k, (x, y, w, h, t) in ml.items():
        box(ax, x, y, w, h, t, C["mod"], C["mode"], fs=8.3); mp[k] = (x + w, y + h / 2)
    for k, (x, y, w, h, t) in mr.items():
        box(ax, x, y, w, h, t, C["mod"], C["mode"], fs=8.3); mp[k] = (x, y + h / 2)
    n = {}
    for g, s, k in left: n[k] = n.get(k, 0) + 1
    seen = {}
    for i, (g, s, k) in enumerate(left):
        y = 13.2 - 1.2 * i
        ax.text(6.2, y, g, fontsize=8.8, va="center", fontweight="bold", color=C["espe"])
        ax.text(7.9, y, s, fontsize=8.2, va="center")
        c = seen.get(k, 0); seen[k] = c + 1
        ty = mp[k][1] + (c - (n[k] - 1) / 2) * 0.28
        ax.plot([6.0, 5.4], [y, y], color="#374151", lw=1.1); ax.plot([5.4, 4.6], [y, ty], color="#374151", lw=1.1)
    n = {}
    for g, s, k in right: n[k] = n.get(k, 0) + 1
    seen = {}
    for i, (g, s, k) in enumerate(right):
        y = 13.2 - 1.45 * i
        ax.text(14.8, y, g, fontsize=8.8, va="center", ha="right", fontweight="bold", color=C["espe"])
        ax.text(13.0, y, s, fontsize=8.2, va="center", ha="right")
        c = seen.get(k, 0); seen[k] = c + 1
        ty = mp[k][1] + (c - (n[k] - 1) / 2) * 0.28
        ax.plot([15.0, 15.7], [y, y], color="#374151", lw=1.1); ax.plot([15.7, 16.4], [y, ty], color="#374151", lw=1.1)
    ax.text(10.5, 0.55, "All grounds joined in one bus. 5 V (USB, VIN): ACS712 x2, buzzer, LCD backlight. 3V3: DHT22, IR, SW-420, TB6612 VCC.\nThe motor supply is separate and never taken from the ESP32. Pin numbers match firmware/conveyor_esp32/config.h.\nDesign drawing, not bench-verified.",
            ha="center", va="top", fontsize=8.2, color="#374151")
    save(fig, "fig3_2_pin_connections.png")


def fig_mqtt2():
    fig, ax = canvas(15, 8.2, size=(11, 6.0))
    box(ax, 0.2, 1.4, 2.6, 4.6, "ESP32\nconveyor-01", C["esp"], C["espe"], fs=11, bold=True)
    box(ax, 6.1, 1.4, 2.6, 4.6, "MQTT broker", C["mod"], C["mode"], fs=11, bold=True)
    box(ax, 12.0, 1.4, 2.8, 4.6, "Flask backend", C["soft"], C["softe"], fs=11, bold=True)
    ax.text(7.5, 7.8, "MQTT topics and directions", ha="center", fontsize=11.5, fontweight="bold")
    rows = [("conveyor/telemetry", "1 per second + after commands", 1), ("conveyor/event", "level, type, message", 1),
            ("conveyor/status", "online / offline (retained)", 1), ("conveyor/ack", "cid, cmd, motor, ok, reason", 1),
            ("conveyor/cmd", "cmd, motor, value, limits, cid", -1)]
    for i, (t, d, dr) in enumerate(rows):
        y = 5.4 - 0.85 * i
        col = C["espe"] if dr == 1 else C["softe"]
        for x0, x1 in ((2.8, 6.1), (8.7, 12.0)):
            p, q = ((x0, y), (x1, y)) if dr == 1 else ((x1, y), (x0, y))
            arrow(ax, p, q, color=col)
        ax.text(4.45, y + 0.1, t, ha="center", va="bottom", fontsize=8, family="monospace", color=col)
        ax.text(10.35, y + 0.1, t, ha="center", va="bottom", fontsize=8, family="monospace", color=col)
        ax.text(4.45, y - 0.1, d, ha="center", va="top", fontsize=6.8, color="#4b5563")
    ax.text(7.5, 0.55, "Blue: ESP32 publishes, backend subscribes.  Green: backend publishes the command, ESP32 subscribes.\ntelemetry also carries state, fault, fault_motor, speed, temp, hum, current, vib, count, estop, rssi, uptime, limits, boot and motors[].",
            ha="center", va="center", fontsize=7.8, color="#374151")
    save(fig, "fig3_7_mqtt_flow.png")


fig_pins2(); fig_mqtt2()
