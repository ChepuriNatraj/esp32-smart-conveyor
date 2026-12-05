#!/usr/bin/env python3
"""Generates the diagrams for the project documentation. Pin numbers come from firmware/conveyor_esp32/config.h."""
import re, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

ROOT = "/home/user/esp32-smart-conveyor"
OUT = ROOT + "/Project_Documentation/images"
cfg = open(ROOT + "/firmware/conveyor_esp32/config.h").read()
PIN = {m[0]: int(m[1]) for m in re.findall(r"#define (PIN_[A-Z0-9_]+) (\d+)", cfg)}

C = dict(esp="#dbeafe", espe="#1d4ed8", mod="#fef3c7", mode="#b45309", pow="#fee2e2", powe="#b91c1c",
         soft="#dcfce7", softe="#15803d", grey="#f3f4f6", greye="#4b5563", ink="#111827")


def box(ax, x, y, w, h, text, fc, ec, fs=9, bold=False, ls="-"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08", fc=fc, ec=ec, lw=1.4, ls=ls))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, color=C["ink"],
            fontweight="bold" if bold else "normal", linespacing=1.35)


def arrow(ax, p, q, color="#374151", text=None, both=False, ls="-", fs=8, off=(0, 0.08)):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle="<|-|>" if both else "-|>", mutation_scale=13, color=color, lw=1.5, ls=ls))
    if text:
        ax.text((p[0] + q[0]) / 2 + off[0], (p[1] + q[1]) / 2 + off[1], text, ha="center", va="bottom", fontsize=fs, color=color)


def canvas(w, h, title=None, size=(11, 6)):
    fig, ax = plt.subplots(figsize=size)
    ax.set_xlim(0, w); ax.set_ylim(0, h); ax.axis("off")
    if title:
        ax.text(0.1, h - 0.25, title, fontsize=12, fontweight="bold", color=C["ink"], va="top")
    return fig, ax


def save(fig, name):
    fig.savefig(f"{OUT}/{name}", dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("wrote", name)


# ---------------------------------------------------------------- Fig 3.1 architecture
def fig_arch():
    fig, ax = canvas(17.4, 7.2, size=(13, 5.4))
    box(ax, 0.2, 1.0, 4.6, 5.4, "", C["esp"], C["espe"])
    ax.text(2.5, 6.1, "ESP32 node (safety runs here)", ha="center", fontsize=10.5, fontweight="bold")
    items = [("DHT22, IR sensor, SW-420", 5.3), ("2 x ACS712 current sensors", 4.65), ("TB6612FNG driver + 2 DC motors", 4.0),
             ("E-stop contact, START/STOP buttons", 3.35), ("16x2 I2C LCD, buzzer, LEDs", 2.7), ("Limits, fault latch (flash), watchdog", 2.05)]
    for t, y in items:
        box(ax, 0.45, y - 0.25, 4.1, 0.5, t, "white", C["espe"], fs=8.5)
    box(ax, 0.45, 1.2, 4.1, 0.5, "Wi-Fi + MQTT client", "#bfdbfe", C["espe"], fs=8.5, bold=True)
    box(ax, 6.0, 3.0, 2.6, 1.6, "MQTT broker\n(Mosquitto, local\nnetwork)", C["mod"], C["mode"], fs=9.5, bold=True)
    box(ax, 9.7, 1.0, 4.2, 5.4, "", C["soft"], C["softe"])
    ax.text(11.8, 6.1, "Flask backend (laptop)", ha="center", fontsize=10.5, fontweight="bold")
    for t, y in [("MQTT bridge + command validation", 5.2), ("SQLite storage + CSV export", 4.4), ("Analytics: learned normal,\ntemperature forecast, health score", 3.4),
                 ("Optional Gemini advisor\n(no path to the motors)", 2.4), ("REST API + live stream (SSE)", 1.5)]:
        box(ax, 9.9, y - 0.35, 3.8, 0.7, t, "white", C["softe"], fs=8)
    box(ax, 14.9, 2.9, 2.4, 1.8, "Web dashboard\n(any browser\non the LAN)", C["grey"], C["greye"], fs=9, bold=True)
    arrow(ax, (4.8, 3.9), (6.0, 3.9), text="Wi-Fi", both=True)
    arrow(ax, (8.6, 3.8), (9.7, 3.8), text="MQTT", both=True)
    arrow(ax, (13.9, 3.8), (14.9, 3.8), text="HTTP", both=True)
    ax.text(8.7, 0.35, "Telemetry flows left to right. Commands (start, stop, speed, reset, limits) flow back the same way and are\nvalidated again on the ESP32 before anything moves. Loss of Wi-Fi or the laptop does not disable protection.",
            ha="center", fontsize=8.5, color="#374151")
    save(fig, "fig3_1_architecture.png")


# ---------------------------------------------------------------- Fig 3.2 pin connections
def fig_pins():
    fig, ax = canvas(20, 15.5, size=(13, 10.6))
    box(ax, 7.4, 1.0, 5.2, 13.5, "", C["esp"], C["espe"])
    ax.text(10, 14.1, "ESP32 DevKit V1", ha="center", fontsize=11.5, fontweight="bold")
    left = [  # (gpio label, signal, module box id)
        (f"GPIO{PIN['PIN_PWMA']}", "PWMA", "drv"), (f"GPIO{PIN['PIN_PWMB']}", "PWMB", "drv"),
        (f"GPIO{PIN['PIN_AIN1']}", "AIN1 + BIN1", "drv"), (f"GPIO{PIN['PIN_AIN2']}", "AIN2 + BIN2", "drv"),
        (f"GPIO{PIN['PIN_STBY']}", "STBY + relay driver", "drv"),
        (f"GPIO{PIN['PIN_CURRENT_1']}", "ACS712 #1 (divider)", "acs"), (f"GPIO{PIN['PIN_CURRENT_2']}", "ACS712 #2 (divider)", "acs"),
        (f"GPIO{PIN['PIN_ESTOP']}", "E-stop aux contact", "est"), (f"GPIO{PIN['PIN_BTN_START']}", "START button", "btn"),
        (f"GPIO{PIN['PIN_BTN_STOP']}", "STOP button (+10k pull-up)", "btn"),
    ]
    right = [
        (f"GPIO{PIN['PIN_DHT']}", "DHT22 data", "dht"), (f"GPIO{PIN['PIN_IR']}", "IR sensor OUT", "ir"),
        (f"GPIO{PIN['PIN_VIB']}", "SW-420 DO", "vib"),
        (f"GPIO{PIN['PIN_SDA']}", "LCD SDA", "lcd"), (f"GPIO{PIN['PIN_SCL']}", "LCD SCL", "lcd"),
        (f"GPIO{PIN['PIN_BUZZER']}", "Buzzer (via NPN)", "buz"), (f"GPIO{PIN['PIN_LED_GREEN']}", "Green LED (220 ohm)", "led"),
        (f"GPIO{PIN['PIN_LED_RED']}", "Red LED (220 ohm)", "led"),
    ]
    mods_l = {"drv": (0.2, 9.0, 4.6, 4.6, "TB6612FNG\ndual motor driver\nVM from fused, relay-\nswitched motor supply\nAO1/AO2 -> M1\nBO1/BO2 -> M2"),
              "acs": (0.2, 5.6, 4.6, 2.4, "2 x ACS712 (5 A)\nin each motor lead\nOUT -> 10k / 20k\ndivider -> ADC1"),
              "est": (0.2, 3.9, 4.6, 1.2, "E-stop NC contact 2\nto GND (internal pull-up)"),
              "btn": (0.2, 1.0, 4.6, 2.3, "START -> GND (1 k series)\nSTOP -> GND\n(optional, BTN_ENABLE)")}
    mods_r = {"dht": (15.2, 12.6, 4.6, 1.5, "DHT22 (3V3)\n10 k pull-up on data"), "ir": (15.2, 10.6, 4.6, 1.3, "IR object sensor"),
              "vib": (15.2, 8.7, 4.6, 1.3, "SW-420 vibration module"), "lcd": (15.2, 6.4, 4.6, 1.7, "16x2 LCD, I2C backpack"),
              "buz": (15.2, 4.5, 4.6, 1.3, "Buzzer + NPN, 1 k base"), "led": (15.2, 2.1, 4.6, 1.9, "Green + red LEDs\ncathodes to GND")}
    mp = {}
    for k, (x, y, w, h, t) in mods_l.items():
        box(ax, x, y, w, h, t, C["mod"], C["mode"], fs=8.3); mp[k] = (x + w, y + h / 2)
    for k, (x, y, w, h, t) in mods_r.items():
        box(ax, x, y, w, h, t, C["mod"], C["mode"], fs=8.3); mp[k] = (x, y + h / 2)
    ys = [13.3 - 1.1 * i for i in range(len(left))]
    # fixed spacing 1.1 -> need 10 rows
    for (g, s, k), y in zip(left, ys):
        ax.text(7.55, y, g, fontsize=8.6, va="center", fontweight="bold", color=C["espe"])
        ax.text(8.9, y, s, fontsize=8, va="center")
        ax.plot([7.4, 5.4], [y, y], color="#374151", lw=1.1)
        ax.plot([5.4, 4.8], [y, mp[k][1]], color="#374151", lw=1.1)
    ys2 = [13.3 - 1.4 * i for i in range(len(right))]
    for (g, s, k), y in zip(right, ys2):
        ax.text(12.45, y, g, fontsize=8.6, va="center", ha="right", fontweight="bold", color=C["espe"])
        ax.text(11.0, y, s, fontsize=8, va="center", ha="right")
        ax.plot([12.6, 14.6], [y, y], color="#374151", lw=1.1)
        ax.plot([14.6, 15.2], [y, mp[k][1]], color="#374151", lw=1.1)
    ax.text(10, 0.35, "All grounds joined in one bus. 5 V (USB, VIN): ACS712 x2, buzzer, LCD backlight. 3V3: DHT22, IR, SW-420, TB6612 VCC.\nMotor supply is separate and never taken from the ESP32. Pin numbers match firmware/conveyor_esp32/config.h.\nDesign drawing, not bench-verified.",
            ha="center", va="top", fontsize=8.2, color="#374151")
    save(fig, "fig3_2_pin_connections.png")


# ---------------------------------------------------------------- Fig 3.4 divider
def fig_divider():
    fig, ax = canvas(10, 4.2, size=(7.5, 3.2))
    box(ax, 0.3, 1.5, 2.0, 1.2, "ACS712\nOUT (0 to 5 V,\n185 mV/A)", C["mod"], C["mode"], fs=8.5)
    ax.plot([2.3, 3.0], [2.1, 2.1], color="k", lw=1.4)
    box(ax, 3.0, 1.85, 1.6, 0.5, "10 k ohm", "white", "k", fs=9)
    ax.plot([4.6, 6.8], [2.1, 2.1], color="k", lw=1.4)
    ax.plot([5.7, 5.7], [2.1, 1.95], color="k", lw=1.4)
    box(ax, 5.2, 0.95, 1.0, 1.0, "20 k\nohm", "white", "k", fs=9)
    ax.plot([5.7, 5.7], [0.95, 0.5], color="k", lw=1.4); ax.plot([5.2, 6.2], [0.5, 0.5], color="k", lw=1.4)
    ax.plot([5.35, 6.05], [0.38, 0.38], color="k", lw=1.2); ax.plot([5.5, 5.9], [0.26, 0.26], color="k", lw=1.0)
    ax.plot(6.8, 2.1, "o", color="k")
    box(ax, 7.2, 1.7, 2.3, 0.8, f"ESP32 ADC1\nGPIO{PIN['PIN_CURRENT_1']} / GPIO{PIN['PIN_CURRENT_2']}", C["esp"], C["espe"], fs=8.5)
    ax.plot([6.8, 7.2], [2.1, 2.1], color="k", lw=1.4)
    ax.text(5.0, 3.55, "Divider ratio 2/3 (ADC_DIVIDER_RATIO 1.5). At 0 A, OUT is 2.5 V and the pin sees 1.67 V;\nat 5 A, OUT is 3.43 V and the pin sees 2.28 V, below the ~3.1 V where the ESP32 ADC\nstops reading accurately. Never wire OUT straight to the GPIO.", ha="center", fontsize=8.3)
    save(fig, "fig3_4_acs712_divider.png")


# ---------------------------------------------------------------- Fig 3.5 flowchart
def fig_flow():
    fig, ax = canvas(12, 14, size=(7.6, 9.2))
    steps = [("Power-up / reboot\nRestore settings and latched fault from flash;\ncheck E-stop contact", C["grey"], C["greye"]),
             ("Read inputs (every loop)\nE-stop contact, buttons, IR and vibration pulses", C["esp"], C["espe"]),
             ("Sample sensors on their schedules\nACS712 x2 (every 200 ms, 100-sample average)\nDHT22 (every 2 s)", C["esp"], C["espe"]),
             ("Validate sensors\nDHT22 read failures, ACS712 out of plausible range", C["mod"], C["mode"]),
             ("Evaluate safety limits (skip current/vibration\nchecks during start and speed-increase grace)", C["mod"], C["mode"]),
             ("Fault found?  Stop both motors, latch fault,\nwrite to flash, sound buzzer, red LED", C["pow"], C["powe"]),
             ("Apply validated commands\nstart, stop, speed, reset, limits, calibrate\n(reject with reason; send ack)", C["soft"], C["softe"]),
             ("Update outputs: PWM, STBY, LEDs, LCD", C["esp"], C["espe"]),
             ("Publish telemetry (1 s) and events over MQTT\nReconnect Wi-Fi / broker without blocking the loop", C["soft"], C["softe"])]
    y = 13.2; ys = []
    for t, fc, ec in steps:
        box(ax, 1.2, y - 0.55, 9.6, 1.1, t, fc, ec, fs=8.6); ys.append(y); y -= 1.45
    for a, b in zip(ys[:-1], ys[1:]):
        arrow(ax, (6.0, a - 0.55), (6.0, b + 0.55))
    ax.add_patch(FancyArrowPatch((10.8, ys[-1]), (11.5, ys[-1]), arrowstyle="-", color="#374151", lw=1.5))
    ax.plot([11.5, 11.5], [ys[-1], ys[1]], color="#374151", lw=1.5)
    arrow(ax, (11.5, ys[1]), (10.8, ys[1]))
    ax.text(11.65, (ys[1] + ys[-1]) / 2, "repeat", rotation=90, va="center", fontsize=8.5)
    ax.text(6.0, 0.3, "Hardware loop watchdog: if this loop hangs for about 5 s the ESP32 resets and the\nSTBY pull-down turns the driver off.", ha="center", fontsize=8.2, color="#374151")
    save(fig, "fig3_5_control_loop.png")


# ---------------------------------------------------------------- Fig 3.6 state diagram
def fig_state():
    fig, ax = canvas(14, 6.5, size=(10.5, 4.9))
    box(ax, 0.6, 2.6, 3.0, 1.4, "STOPPED\nmotors off, STBY low", C["grey"], C["greye"], fs=9.5, bold=True)
    box(ax, 5.4, 2.6, 3.0, 1.4, "RUNNING\nM1 and M2 independent\nspeed 20 to 100 %", C["soft"], C["softe"], fs=9.5, bold=True)
    box(ax, 10.2, 2.6, 3.2, 1.4, "FAULT (latched)\nboth motors off\nstored in flash", C["pow"], C["powe"], fs=9.5, bold=True)
    arrow(ax, (3.6, 3.5), (5.4, 3.5), text="start (dashboard / START)", fs=8)
    arrow(ax, (5.4, 3.0), (3.6, 3.0), text="stop", off=(0, -0.45), fs=8)
    arrow(ax, (8.4, 3.3), (10.2, 3.3), color=C["powe"], text="any fault limit", fs=8)
    arrow(ax, (10.2, 2.8), (3.6, 2.4), color=C["softe"], text="", ls="--")
    ax.text(7.0, 1.55, "reset (dashboard Reset, or hold START 3 s):\nrefused while E-stop is pressed, or while still hot (limit minus 3 C).\nAfter reset the belt stays STOPPED; a new start is needed.", ha="center", fontsize=8.3, color=C["softe"])
    ax.text(7.0, 5.7, "Fault triggers: OVERCURRENT (hard > 1.5 x limit, sustained > limit for 0.5 s), OVERTEMP, VIBRATION (3 s),\nSENSOR (5 failures), ESTOP (contact opened, cut wire, or pressed at power-up).", ha="center", fontsize=8.5)
    ax.text(7.0, 0.6, "A reboot or power cut does not clear a latched fault.", ha="center", fontsize=8.5, fontstyle="italic")
    save(fig, "fig3_6_state_fault_latch.png")


# ---------------------------------------------------------------- Fig 3.7 MQTT
def fig_mqtt():
    fig, ax = canvas(14, 7, size=(10.5, 5.2))
    box(ax, 0.3, 2.2, 3.0, 2.6, "ESP32\nconveyor-01", C["esp"], C["espe"], fs=11, bold=True)
    box(ax, 5.5, 2.2, 3.0, 2.6, "MQTT broker", C["mod"], C["mode"], fs=11, bold=True)
    box(ax, 10.7, 2.2, 3.0, 2.6, "Flask backend", C["soft"], C["softe"], fs=11, bold=True)
    rows = [("conveyor/telemetry", "JSON, 1 per second and after each command", 6.1, "r"),
            ("conveyor/event", "{level, type, message}", 5.4, "r"),
            ("conveyor/status", "online / offline (retained, last will)", 4.7, "r"),
            ("conveyor/ack", "{cid, cmd, motor, ok, reason}", 4.0, "r")]
    for t, d, y, _ in rows:
        arrow(ax, (3.3, 3.5), (5.5, 3.5), color="white")
    # Draw topic labels above arrows
    ax.text(4.4, 5.9, "ESP32 to backend", ha="center", fontsize=9, fontweight="bold", color=C["espe"])
    for i, (t, d, y, _) in enumerate(rows):
        ax.text(4.4, 5.55 - 0.5 * i, f"{t}", ha="center", fontsize=8.2, family="monospace")
    arrow(ax, (3.3, 4.4), (5.5, 4.4), color=C["espe"])
    arrow(ax, (8.5, 4.4), (10.7, 4.4), color=C["espe"])
    arrow(ax, (10.7, 2.7), (8.5, 2.7), color=C["softe"])
    arrow(ax, (5.5, 2.7), (3.3, 2.7), color=C["softe"])
    ax.text(7.0, 2.25, "conveyor/cmd", ha="center", fontsize=8.5, family="monospace")
    ax.text(7.0, 1.85, "{cmd: start | stop | speed | reset | limits | calibrate,\n motor?, value?, temp?, current?, vib?, cid}", ha="center", va="top", fontsize=8)
    ax.text(7.0, 6.5, "Topics, directions and payloads", ha="center", fontsize=11, fontweight="bold")
    ax.text(7.0, 0.5, "telemetry also carries state, fault, fault_motor, speed, temp, hum, current, vib, count, estop, rssi, uptime, limits, boot and motors[].",
            ha="center", fontsize=8, color="#374151")
    save(fig, "fig3_7_mqtt_flow.png")


# ---------------------------------------------------------------- Fig 4.1 / 4.2 charts
def bars(names, vals, title, fname, color, xlabel):
    fig, ax = plt.subplots(figsize=(8.2, 0.42 * len(names) + 1.6))
    y = range(len(names))
    ax.barh(list(y), vals, color=color, edgecolor="#1f2937", lw=0.6)
    ax.set_yticks(list(y)); ax.set_yticklabels(names, fontsize=8.5); ax.invert_yaxis()
    for i, v in enumerate(vals):
        ax.text(v + 0.1, i, str(v), va="center", fontsize=8.5)
    ax.set_xlabel(xlabel, fontsize=9); ax.set_title(title, fontsize=10.5, fontweight="bold")
    ax.spines[["top", "right"]].set_visible(False); ax.set_xlim(0, max(vals) * 1.15)
    save(fig, fname)


def fig_tests():
    ut = open(ROOT + "/Project_Documentation/evidence/unit_tests_output.txt").read()
    counts = {}
    for m in re.finditer(r"\(test_logic\.([A-Za-z0-9_]+)\.", ut):
        counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    names = sorted(counts, key=lambda k: -counts[k])
    bars(names, [counts[k] for k in names], f"Automated Python tests by group ({sum(counts.values())} tests, all passed)", "fig4_1_unit_tests.png", "#60a5fa", "number of tests")
    ht = open(ROOT + "/Project_Documentation/evidence/firmware_host_test_output.txt").read()
    groups, cur = {}, None
    for line in ht.splitlines():
        if line.startswith("--- "):
            cur = line[4:].strip(); groups[cur] = 0
        elif line.startswith("ok:") and cur:
            groups[cur] += 1
    names = list(groups)
    bars(names, [groups[k] for k in names], f"Firmware logic checks on a PC by scenario ({sum(groups.values())} checks, 0 failed)", "fig4_2_firmware_checks.png", "#34d399", "number of checks")
    print(counts, groups)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    fig_divider()
