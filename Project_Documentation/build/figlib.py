import html
import os
import subprocess

SRC = "/home/user/esp32-smart-conveyor/.claude/tmp/figsrc"
OUT = "/home/user/esp32-smart-conveyor/Project_Documentation/images"

PALETTE = {
    "blue": ("#dbeafe", "#1d4ed8"),
    "amber": ("#fef3c7", "#b45309"),
    "green": ("#dcfce7", "#15803d"),
    "red": ("#fee2e2", "#b91c1c"),
    "grey": ("#f3f4f6", "#4b5563"),
    "white": ("#ffffff", "#4b5563"),
}
INK = "#111827"
LINE = {"blue": "#1d4ed8", "amber": "#b45309", "green": "#15803d", "red": "#b91c1c", "grey": "#374151"}

CSS = """
html,body{margin:0;padding:0;background:#fff;font-family:'Noto Sans','DejaVu Sans',sans-serif;color:%s}
.canvas{position:relative;overflow:hidden;background:#fff}
.box{position:absolute;box-sizing:border-box;border-width:2px;border-style:solid;border-radius:10px;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;padding:6px 10px}
.box.top{justify-content:flex-start;padding-top:10px}
.box .t{font-weight:700;line-height:1.25}
.box .b{line-height:1.3;margin-top:4px}
.lbl{position:absolute;box-sizing:border-box;line-height:1.25;white-space:nowrap}
.lbl.wrap{white-space:normal}
svg{position:absolute;left:0;top:0}
""" % INK


class Fig:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.parts = []
        self.svg = []
        self.defs = []
        self.markers = set()

    def marker(self, color):
        if color in self.markers:
            return
        self.markers.add(color)
        c = LINE.get(color, color)
        self.defs.append(
            f"<marker id='m_{color}' markerWidth='10' markerHeight='10' refX='8.5' refY='5' orient='auto-start-reverse' markerUnits='userSpaceOnUse' viewBox='0 0 10 10'><path d='M0,0 L10,5 L0,10 z' fill='{c}'/></marker>"
        )

    def box(self, x, y, w, h, title, body="", color="blue", tfs=17, bfs=14, top=False, dashed=False, extra=""):
        bg, ec = PALETTE[color]
        st = f"left:{x}px;top:{y}px;width:{w}px;height:{h}px;background:{bg};border-color:{ec};"
        if dashed:
            st += "border-style:dashed;"
        st += extra
        inner = f"<div class='t' style='font-size:{tfs}px'>{title}</div>" if title else ""
        if body:
            inner += f"<div class='b' style='font-size:{bfs}px'>{body}</div>"
        self.parts.append(f"<div class='box{' top' if top else ''}' style='{st}'>{inner}</div>")

    def text(self, x, y, txt, size=14, color=INK, weight=400, align="left", w=None, bg=False, italic=False, wrap=False, mono=False):
        st = f"top:{y}px;font-size:{size}px;color:{color};font-weight:{weight};"
        if w:
            st += f"width:{w}px;"
        if align == "center":
            st += f"left:{x - (w or 0) / 2}px;text-align:center;" if w else f"left:{x}px;transform:translateX(-50%);"
        elif align == "right":
            st += f"left:{x - (w or 0)}px;text-align:right;" if w else f"right:{self.w - x}px;"
        else:
            st += f"left:{x}px;"
        if bg:
            st += "background:#fff;padding:1px 6px;"
        if italic:
            st += "font-style:italic;"
        if mono:
            st += "font-family:'DejaVu Sans Mono',monospace;"
        self.parts.append(f"<div class='lbl{' wrap' if wrap else ''}' style='{st}'>{txt}</div>")

    def line(self, pts, color="grey", width=3, dashed=False, start=False, end=True):
        self.marker(color)
        c = LINE.get(color, color)
        d = " ".join(f"{x},{y}" for x, y in pts)
        extra = ""
        if dashed:
            extra += " stroke-dasharray='9 7'"
        if end:
            extra += f" marker-end='url(#m_{color})'"
        if start:
            extra += f" marker-start='url(#m_{color})'"
        self.svg.append(f"<polyline points='{d}' fill='none' stroke='{c}' stroke-width='{width}' stroke-linejoin='round'{extra}/>")

    def rect(self, x, y, w, h, color="#374151", fill="none", rx=0, width=2, dashed=False):
        extra = " stroke-dasharray='9 7'" if dashed else ""
        self.svg.append(f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='{rx}' fill='{fill}' stroke='{color}' stroke-width='{width}'{extra}/>")

    def html(self):
        svg = f"<svg width='{self.w}' height='{self.h}' viewBox='0 0 {self.w} {self.h}'><defs>{''.join(self.defs)}</defs>{''.join(self.svg)}</svg>"
        return f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body><div class='canvas' style='width:{self.w}px;height:{self.h}px'>{svg}{''.join(self.parts)}</div></body></html>"

    def render(self, name, scale=2):
        os.makedirs(SRC, exist_ok=True)
        path = f"{SRC}/{name}.html"
        open(path, "w").write(self.html())
        out = f"{OUT}/{name}.png"
        subprocess.run(
            ["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files",
             f"--force-device-scale-factor={scale}", f"--window-size={self.w},{self.h}", f"--screenshot={out}", f"file://{path}"],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return out


def esc(t):
    return html.escape(t)
