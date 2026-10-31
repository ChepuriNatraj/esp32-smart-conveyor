import sys

W, H = 1260, 1010
out = []

COLORS = {
    "sig": "#1565c0",
    "pwm": "#e65100",
    "3v3": "#ef6c00",
    "5v": "#c62828",
    "gnd": "#455a64",
    "vbat": "#8e0000",
    "vmot": "#ad1457",
    "ink": "#17202a",
    "muted": "#5a6a7c",
    "box": "#f4f7fa",
    "edge": "#9fb0c2",
}


def add(s):
    out.append(s)


def text(x, y, s, size=12, weight="400", anchor="start", fill=None, italic=False):
    fill = fill or COLORS["ink"]
    style = ' font-style="italic"' if italic else ""
    add(
        '<text x="%s" y="%s" font-size="%s" font-weight="%s" text-anchor="%s" fill="%s"%s>%s</text>'
        % (x, y, size, weight, anchor, fill, style, s)
    )


def rect(x, y, w, h, fill=None, stroke=None, rx=6, sw=1.5, dash=None):
    d = ' stroke-dasharray="%s"' % dash if dash else ""
    add(
        '<rect x="%s" y="%s" width="%s" height="%s" rx="%s" fill="%s" stroke="%s" stroke-width="%s"%s/>'
        % (x, y, w, h, rx, fill or COLORS["box"], stroke or COLORS["edge"], sw, d)
    )


def wire(points, color, sw=2.4):
    pts = " ".join("%s,%s" % p for p in points)
    add(
        '<polyline points="%s" fill="none" stroke="%s" stroke-width="%s" stroke-linejoin="round" stroke-linecap="round"/>'
        % (pts, color, sw)
    )


def dot(x, y, color, r=3.4):
    add('<circle cx="%s" cy="%s" r="%s" fill="%s"/>' % (x, y, r, color))


def resistor_h(x, y, label, w=54):
    rect(x, y - 8, w, 16, fill="#ffffff", stroke=COLORS["ink"], rx=2, sw=1.4)
    text(x + w / 2, y - 12, label, 11, "600", "middle")


def resistor_v(x, y, label, h=30, lx=10):
    rect(x - 7, y, 14, h, fill="#ffffff", stroke=COLORS["ink"], rx=2, sw=1.4)
    text(x + lx + 6, y + h / 2 + 4, label, 11, "600")


def netlabel(x, y, name, direction="right"):
    color = COLORS[name.lower()]
    length = 26
    if direction == "right":
        wire([(x, y), (x + length, y)], color, 2.2)
        text(x + length + 5, y + 4, name.upper(), 11, "700", "start", color)
    elif direction == "left":
        wire([(x, y), (x - length, y)], color, 2.2)
        text(x - length - 5, y + 4, name.upper(), 11, "700", "end", color)
    elif direction == "down":
        wire([(x, y), (x, y + length)], color, 2.2)
        text(x, y + length + 14, name.upper(), 11, "700", "middle", color)
    elif direction == "up":
        wire([(x, y), (x, y - length)], color, 2.2)
        text(x, y - length - 5, name.upper(), 11, "700", "middle", color)


def component(x, y, w, h, title, subtitle):
    rect(x, y, w, h)
    text(x + 10, y + 20, title, 13, "700")
    text(x + 10, y + 36, subtitle, 11, "400", "start", COLORS["muted"], True)


add(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" '
    'font-family="system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif">' % (W, H, W, H)
)
add('<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H))
text(40, 44, "Smart Conveyor - ESP32 wiring diagram", 24, "700")
text(40, 68, "Signal wires are drawn. Coloured stubs are shared rails: 3V3, 5V, GND, VBAT (motor supply +), VMOT (after the current sensor).", 12.5, "400", "start", COLORS["muted"])

ex, ey, ew, eh = 440, 100, 260, 640
rect(ex, ey, ew, eh, fill="#e8eef5", stroke="#51657a", rx=10, sw=2.4)
rect(ex + 70, ey - 12, 120, 20, fill="#51657a", stroke="#51657a", rx=4)
text(ex + ew / 2, ey + 2, "USB", 11, "700", "middle", "#ffffff")
text(ex + ew / 2, ey + 40, "ESP32 DevKit V1", 16, "700", "middle")
text(ex + ew / 2, ey + 58, "30-pin, Arduino core 3.x", 11.5, "400", "middle", COLORS["muted"])

left_pins = [("GPIO4", 220), ("GPIO32", 300), ("GPIO33", 380), ("GPIO35", 460), ("GPIO13", 540)]
for name, y in left_pins:
    dot(ex, y, COLORS["sig"], 4.5)
    text(ex + 12, y + 4, name, 12.5, "600")

rows = {
    "dht": 220,
    "ir": 300,
    "vib": 380,
    "acs": 460,
    "estop": 540,
}

bx, bw, bh = 130, 190, 64


def left_box(key, title, subtitle, vcc, sig_label, gnd=True):
    y = rows[key]
    component(bx, y - 32, bw, bh, title, subtitle)
    wire([(bx + bw, y), (ex, y)], COLORS["sig"])
    text(bx + bw - 6, y - 5, sig_label, 10.5, "600", "end", COLORS["sig"])
    if vcc:
        wire([(bx + bw, y - 22), (bx + bw + 26, y - 22)], COLORS[vcc.lower()], 2.2)
        text(bx + bw + 31, y - 18, vcc.upper(), 10.5, "700", "start", COLORS[vcc.lower()])
        text(bx + bw - 6, y - 19, "VCC", 10.5, "400", "end", COLORS["muted"])
    if gnd:
        wire([(bx + bw, y + 22), (bx + bw + 26, y + 22)], COLORS["gnd"], 2.2)
        text(bx + bw + 31, y + 26, "GND", 10.5, "700", "start", COLORS["gnd"])
        text(bx + bw - 6, y + 25, "GND", 10.5, "400", "end", COLORS["muted"])


left_box("dht", "DHT22 temperature", "motor / ambient", "3V3", "DATA")
wire([(400, 220), (400, 200)], COLORS["3v3"], 2.2)
rect(393, 172, 14, 28, fill="#ffffff", stroke=COLORS["ink"], rx=2, sw=1.4)
text(412, 190, "10k", 11, "600")
wire([(400, 172), (400, 160)], COLORS["3v3"], 2.2)
text(400, 154, "3V3", 10.5, "700", "middle", COLORS["3v3"])
dot(400, 220, COLORS["sig"])

left_box("ir", "IR obstacle sensor", "counts items, LOW = object", "3V3", "OUT")
left_box("vib", "SW-420 vibration", "digital output pulses", "3V3", "DO")

yacs = rows["acs"]
component(bx, yacs - 32, bw, bh, "ACS712 5A", "current sensor, 185 mV/A")
wire([(bx, yacs - 14), (bx - 22, yacs - 14)], COLORS["vbat"], 2.2)
text(bx - 27, yacs - 10, "VBAT (IP+)", 10.5, "700", "end", COLORS["vbat"])
wire([(bx, yacs + 14), (bx - 22, yacs + 14)], COLORS["vmot"], 2.2)
text(bx - 27, yacs + 18, "VMOT (IP-)", 10.5, "700", "end", COLORS["vmot"])
wire([(bx + bw, yacs - 22), (bx + bw + 26, yacs - 22)], COLORS["5v"], 2.2)
text(bx + bw + 31, yacs - 18, "5V", 10.5, "700", "start", COLORS["5v"])
text(bx + bw - 6, yacs - 19, "VCC", 10.5, "400", "end", COLORS["muted"])
wire([(bx + bw, yacs + 22), (bx + bw + 26, yacs + 22)], COLORS["gnd"], 2.2)
text(bx + bw + 31, yacs + 26, "GND", 10.5, "700", "start", COLORS["gnd"])
text(bx + bw - 6, yacs + 25, "GND", 10.5, "400", "end", COLORS["muted"])
text(bx + bw - 6, yacs - 5, "OUT", 10.5, "600", "end", COLORS["sig"])
wire([(bx + bw, yacs), (365, yacs)], COLORS["sig"])
resistor_h(365, yacs, "10k", 46)
wire([(411, yacs), (ex, yacs)], COLORS["sig"])
dot(424, yacs, COLORS["sig"])
wire([(424, yacs), (424, yacs + 14)], COLORS["sig"])
resistor_v(424, yacs + 14, "20k", 28, -36)
wire([(424, yacs + 42), (424, yacs + 52)], COLORS["gnd"], 2.2)
text(424, yacs + 64, "GND", 10.5, "700", "middle", COLORS["gnd"])

yes = rows["estop"]
component(bx, yes - 32, bw, bh, "E-STOP button", "normally open push button")
wire([(bx + bw, yes), (ex, yes)], COLORS["sig"])
text(bx + bw - 6, yes - 5, "1", 10.5, "600", "end", COLORS["sig"])
wire([(bx + bw, yes + 22), (bx + bw + 26, yes + 22)], COLORS["gnd"], 2.2)
text(bx + bw + 31, yes + 26, "GND", 10.5, "700", "start", COLORS["gnd"])
text(bx + bw - 6, yes + 25, "2", 10.5, "400", "end", COLORS["muted"])

right_pins = [
    ("GPIO25", 170, "pwm"),
    ("GPIO26", 230, "sig"),
    ("GPIO27", 290, "sig"),
    ("GPIO17", 350, "sig"),
    ("GPIO18", 480, "sig"),
    ("GPIO19", 595, "sig"),
    ("GPIO23", 660, "sig"),
]
for name, y, kind in right_pins:
    dot(ex + ew, y, COLORS[kind], 4.5)
    text(ex + ew - 12, y + 4, name, 12.5, "600", "end")

pw_pins = [("3V3", 630, "3v3"), ("VIN", 666, "5v"), ("GND", 702, "gnd")]
for name, y, kind in pw_pins:
    dot(ex, y, COLORS[kind], 4.5)
    text(ex + 12, y + 4, name, 12.5, "600")
    wire([(ex, y), (ex - 30, y)], COLORS[kind], 2.2)
    text(ex - 36, y + 4, {"3V3": "3V3", "VIN": "5V", "GND": "GND"}[name], 11, "700", "end", COLORS[kind])

tx, tw = 860, 190
ty, th = 110, 290
component(tx, ty, tw, th, "TB6612FNG driver", "dual H-bridge, channel A used")
term = [("PWMA", 170, "pwm"), ("AIN1", 230, "sig"), ("AIN2", 290, "sig"), ("STBY", 350, "sig")]
for name, y, kind in term:
    wire([(ex + ew, y), (tx, y)], COLORS[kind])
    text(tx + 8, y + 4, name, 11.5, "700")
text(ex + ew + 70, 164, "PWM 20 kHz", 10.5, "600", "middle", COLORS["pwm"])
text(ex + ew + 70, 224, "direction", 10.5, "600", "middle", COLORS["sig"])
text(ex + ew + 70, 284, "direction", 10.5, "600", "middle", COLORS["sig"])
text(ex + ew + 70, 344, "enable", 10.5, "600", "middle", COLORS["sig"])

dot(790, 350, COLORS["sig"])
wire([(790, 350), (790, 372)], COLORS["sig"])
resistor_v(790, 372, "10k", 28, -38)
wire([(790, 400), (790, 410)], COLORS["gnd"], 2.2)
text(790, 424, "GND", 10.5, "700", "middle", COLORS["gnd"])

for name, x, kind in (("VM", tx + 40, "vmot"), ("VCC", tx + 95, "3v3"), ("GND", tx + 150, "gnd")):
    text(x, ty + th - 8, name, 11, "700", "middle")
    wire([(x, ty + th), (x, ty + th + 22)], COLORS[kind], 2.2)
    text(x, ty + th + 36, {"VM": "VMOT", "VCC": "3V3", "GND": "GND"}[name], 10.5, "700", "middle", COLORS[kind])

mx, my = 1160, 230
wire([(tx + tw, 190), (mx, 190), (mx, my - 36)], COLORS["pwm"], 3)
wire([(tx + tw, 270), (mx, 270), (mx, my + 36)], COLORS["pwm"], 3)
text(tx + tw - 8, 186, "AO1", 11.5, "700", "end")
text(tx + tw - 8, 266, "AO2", 11.5, "700", "end")
add('<circle cx="%d" cy="%d" r="36" fill="#fff3e0" stroke="#e65100" stroke-width="2.4"/>' % (mx, my))
text(mx, my + 8, "M", 24, "700", "middle", "#e65100")
text(mx, my + 62, "DC geared motor", 12, "600", "middle")
text(mx, my + 78, "(conveyor drive)", 11, "400", "middle", COLORS["muted"])

by = 480
wire([(ex + ew, by), (740, by)], COLORS["sig"])
resistor_h(740, by, "1k", 50)
wire([(790, by), (820, by), (820, by + 40), (tx, by + 40)], COLORS["sig"])
component(tx, by - 28, 110, 76, "NPN", "2N2222/BC547")
text(tx + 6, by + 44, "B", 11, "700")
text(tx + 104, by - 6, "C", 11, "700", "end")
text(tx + 55, by + 40, "E", 11, "700", "middle")
wire([(tx + 55, by + 48), (tx + 55, by + 64)], COLORS["gnd"], 2.2)
text(tx + 55, by + 78, "GND", 10.5, "700", "middle", COLORS["gnd"])
wire([(tx + 110, by - 8), (1010, by - 8)], COLORS["sig"])
rect(1010, by - 36, 190, 56)
text(1022, by - 16, "Active buzzer", 13, "700")
text(1022, by + 2, "fault alarm", 11, "400", "start", COLORS["muted"], True)
text(1018, by - 4, "-", 12, "700", "start", COLORS["sig"])
wire([(1200, by - 8), (1226, by - 8)], COLORS["5v"], 2.2)
text(1200 - 6, by - 11, "+", 12, "700", "end", COLORS["5v"])
text(1232, by - 4, "5V", 10.5, "700", "start", COLORS["5v"])

for name, y, label, fill, stroke in (
    ("GPIO19", 595, "Green LED: running", "#e8f5e9", "#2e7d32"),
    ("GPIO23", 660, "Red LED: fault", "#ffebee", "#c62828"),
):
    wire([(ex + ew, y), (740, y)], COLORS["sig"])
    resistor_h(740, y, "220", 50)
    wire([(790, y), (tx, y)], COLORS["sig"])
    rect(tx, y - 20, 190, 40, fill=fill, stroke=stroke)
    text(tx + 12, y + 5, label, 12.5, "700", "start", stroke)
    wire([(tx + 190, y), (tx + 216, y)], COLORS["gnd"], 2.2)
    text(tx + 221, y + 4, "GND", 10.5, "700", "start", COLORS["gnd"])

px, py = 130, 770
rect(px, py, 340, 92, fill="#fff8e1", stroke="#f9a825")
text(px + 12, py + 22, "Motor supply 6 to 12 V", 13, "700")
text(px + 12, py + 40, "battery pack or DC adapter, sized for stall current", 11, "400", "start", COLORS["muted"], True)
wire([(px + 340, py + 30), (px + 366, py + 30)], COLORS["vbat"], 2.4)
text(px + 371, py + 34, "VBAT (+)", 11, "700", "start", COLORS["vbat"])
wire([(px + 340, py + 66), (px + 366, py + 66)], COLORS["gnd"], 2.4)
text(px + 371, py + 70, "GND (-)", 11, "700", "start", COLORS["gnd"])

rect(560, 770, 300, 92, fill="#e3f2fd", stroke="#1565c0")
text(572, 792, "ESP32 supply", 13, "700")
text(572, 810, "USB cable (5 V) into the DevKit micro-USB", 11, "400", "start", COLORS["muted"], True)
text(572, 830, "The VIN pin then provides the 5V rail", 11, "400", "start", COLORS["muted"], True)
text(572, 848, "Join every GND: ESP32, sensors, driver, supply -", 11, "600")

rect(900, 770, 300, 92, fill="#fce4ec", stroke="#ad1457")
text(912, 792, "Current path (power)", 13, "700")
text(912, 812, "VBAT (+) -> ACS712 IP+ -> IP- -> VMOT", 11.5, "600", "start", COLORS["vmot"])
text(912, 830, "VMOT -> TB6612 VM -> AO1/AO2 -> motor", 11.5, "600", "start", COLORS["vmot"])
text(912, 848, "The sensor sits in series with the motor", 11, "400", "start", COLORS["muted"], True)

text(60, 908, "Legend", 12, "700")
legend = [("signal", "sig"), ("PWM / motor", "pwm"), ("3V3", "3v3"), ("5V", "5v"), ("GND", "gnd"), ("VBAT", "vbat"), ("VMOT", "vmot")]
lx = 60
for label, key in legend:
    wire([(lx, 928), (lx + 28, 928)], COLORS[key], 3)
    text(lx + 34, 932, label, 11.5, "400")
    lx += 34 + len(label) * 7 + 28

text(60, 968, "Never power the motor from the ESP32 3V3 or VIN pins. Keep E-stop and the motor driver pull-down resistors fitted: they keep the motor off while the ESP32 boots.", 11.5, "400", "start", COLORS["muted"])
text(60, 986, "Pin numbers match firmware/conveyor_esp32/config.h exactly.", 11.5, "400", "start", COLORS["muted"])

add("</svg>")
sys.stdout.write("\n".join(out))
