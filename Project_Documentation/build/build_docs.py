#!/usr/bin/env python3
"""Assembles the project report (DOCX + PDF) and the IEEE-style paper (DOCX + PDF) from the section files."""
import os, re, html, copy, sys, json
from docx import Document
from docx.shared import Pt, Inches, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from PIL import Image

ROOT = "/home/user/esp32-smart-conveyor/Project_Documentation"
SEC = ROOT + "/build/sections"
IMG = ROOT + "/images"
OUT = ROOT

TITLE = "ESP32-Based Smart Conveyor Monitoring and Control System with MQTT and a Real-Time Web Dashboard"
COLLEGE = "G. PULLAIAH COLLEGE OF ENGINEERING AND TECHNOLOGY"
DEPT = "DEPARTMENT OF ELECTRONICS AND COMMUNICATION ENGINEERING"

FIGS = {
    "3.1": ("fig3_1_architecture.png", "Block diagram of the ESP32 smart conveyor system", 6.1),
    "3.2": ("fig3_2_pin_connections.png", "ESP32 pin connection diagram", 6.1),
    "3.3": ("fig3_3_power_estop.png", "Motor power path and hardware emergency stop (design drawing)", 6.1),
    "3.4": ("fig3_4_acs712_divider.png", "ACS712 output voltage divider", 5.2),
    "3.5": ("fig3_5_control_loop.png", "Firmware control loop flowchart", 5.0),
    "3.6": ("fig3_6_state_fault_latch.png", "Conveyor state and fault-latch diagram", 6.0),
    "3.7": ("fig3_7_mqtt_flow.png", "MQTT topics and message flow", 5.8),
    "3.8": ("fig3_8_dashboard_running.png", "Web dashboard with both motors running (simulation mode)", 5.0),
    "3.9": ("fig3_9_dashboard_fault.png", "Web dashboard with a latched over-current fault on motor 2 (simulation mode)", 5.0),
    "3.10": ("fig3_10_modules.png", "Representative photographs of the main modules (credits in the Image credits section)", 6.1),
    "3.11": ("prototype_photo.jpg", "The assembled prototype", 5.5),
    "4.1": ("fig4_1_unit_tests.png", "Last lines of the Python unit-test run, test names shortened (full log in the evidence folder)", 6.1),
    "4.2": ("fig4_2_firmware_checks.png", "Last lines of the firmware logic check run (full log in the evidence folder)", 6.1),
}

PAPER_FIGS = {
    "3.1": ("paper_fig_arch.png", 3.25),
    "3.3": ("paper_fig_power.png", 3.25),
    "3.5": ("paper_fig_flow.png", 2.9),
    "3.8": ("fig_dashboard_crop.png", 3.25),
}

PHOTO_LABELS = [
    ("esp32", "ESP32 DevKit board"), ("tb6612", "TB6612FNG driver board"), ("acs712", "ACS712 current sensor breakout"),
    ("dht22", "AM2302 (DHT22) sensor"), ("oled", "0.96-inch I2C OLED module"), ("estop", "Emergency-stop pushbutton"),
]


def fig_exists(fid):
    return fid in FIGS and os.path.exists(f"{IMG}/{FIGS[fid][0]}")


def credits():
    meta = json.load(open(f"{IMG}/photos/meta.json"))
    out = []
    for k, label in PHOTO_LABELS:
        m = meta[k]
        out.append((label, f"\u201c{m['title']}\u201d by {m['artist']}, {m['license']} ({m['licurl']}), {m['page']}. Cropped and resized for this document."))
    return out


TCOUNT = {}


def renumber_tables(text):
    mp = {}
    for m in re.finditer(r"^\*\*Table (\d+)\.(\d+):", text, flags=re.M):
        ch = m.group(1)
        TCOUNT[ch] = TCOUNT.get(ch, 0) + 1
        mp[f"{m.group(1)}.{m.group(2)}"] = f"{ch}.{TCOUNT[ch]}"
    return re.sub(r"Table (\d+\.\d+)", lambda m: "Table " + mp.get(m.group(1), m.group(1)), text)


def col_fracs(cells):
    n = max(len(r) for r in cells)
    w = []
    for j in range(n):
        col = [len(re.sub(r"[`*]", "", r[j])) if j < len(r) else 0 for r in cells]
        words = [len(x) for r in cells for x in re.sub(r"[`*]", "", r[j] if j < len(r) else "").split()]
        w.append(min(max(0.55 * max(col) + 0.45 * (sum(col) / len(col)), 6, 2.3 * max(words or [1])), 55))
    t = sum(w)
    return [x / t for x in w]


REFS = [l for l in re.split(r"\n(?=\[\d+\] )", open(ROOT + "/build/refs.md").read().strip())]
REFTXT = {}
for r in REFS:
    m = re.match(r"\[(\d+)\] (.*?)(?:\n\s+\(.*)?$", r, flags=re.S)
    REFTXT[int(m.group(1))] = re.sub(r"\s+", " ", m.group(2)).strip()


# ------------------------------------------------------------------ markdown parsing
def clean_math(t):
    # two equations with LaTeX "cases" are replaced by plain-text statements
    t = re.sub(r"\$\$[^$]*MAX\\*_DUTY[^$]*\$\$", "MAX_DUTY_FRACTION = 1.0 if MOTOR_RATED_V \u2265 MOTOR_SUPPLY_V, otherwise MOTOR_RATED_V / MOTOR_SUPPLY_V.", t, flags=re.S)
    t = re.sub(r"\$\$[^$]*begin\{cases\}[^$]*ln[^$]*\$\$", "\u0394t = (T_limit \u2212 T) / d\u2082 \u00d7 \u0394t_seg when r \u2265 0.95 (near-linear rise); otherwise \u0394t = ln(1 \u2212 (T_limit \u2212 T)(1 \u2212 r) / (d\u2082 r)) / ln(r) \u00d7 \u0394t_seg, provided the argument of the logarithm is positive.", t, flags=re.S)
    rep = {"\\times": "\u00d7", "\\pm": "\u00b1", "\\approx": "\u2248", "\\geq": "\u2265", "\\ge": "\u2265", "\\leq": "\u2264", "\\le": "\u2264",
           "\\Omega": "\u03a9", "\\mu": "\u00b5", "\\sigma": "\u03c3", "\\alpha": "\u03b1", "\\Delta": "\u0394", "\\cdot": "\u00b7",
           "\\rightarrow": "\u2192", "\\leftarrow": "\u2190", "\\to": "\u2192", "\\%": "%", "\\,": " ", "\\ ": " ", "\\max": "max", "\\min": "min",
           "\\ln": "ln", "\\left": "", "\\right": "", "\\circ": "\u00b0", "\\_": "_"}

    def fix(m):
        s = m.group(1)
        s = s.replace("\\\\", "\\")  # doubled backslashes -> single
        s = re.sub(r"\\text\{([^}]*)\}", r"\1", s)
        s = re.sub(r"\\mathrm\{([^}]*)\}", r"\1", s)
        s = re.sub(r"\^\{?2\}?", "\u00b2", s)
        s = re.sub(r"\^\{?3\}?", "\u00b3", s)
        s = re.sub(r"_\{([^}]*)\}", r"_\1", s)
        s = re.sub(r"\\frac\{([^}]*)\}\{([^}]*)\}", r"(\1)/(\2)", s)
        for k in sorted(rep, key=len, reverse=True):
            s = s.replace(k, rep[k])
        return s.replace("{", "").replace("}", "").replace("\\", "").replace("^", "")
    t = re.sub(r"\$\$(.+?)\$\$", fix, t, flags=re.S)
    t = re.sub(r"\$([^$\n]+?)\$", fix, t)
    return t


def parse_md(text):
    text = clean_math(text)
    lines = text.split("\n")
    blocks = []
    i = 0
    pending_caption = None
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            i += 1; continue
        if s.startswith("```"):
            j = i + 1; buf = []
            while j < len(lines) and not lines[j].strip().startswith("```"):
                buf.append(lines[j]); j += 1
            blocks.append(("code", "\n".join(buf))); i = j + 1; continue
        m = re.match(r"\[\[FIG ([\d.]+)\]\]", s)
        if m:
            blocks.append(("fig", m.group(1))); i += 1; continue
        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            lvl = len(m.group(1)); blocks.append((f"h{lvl}", m.group(2).strip())); i += 1; continue
        m = re.match(r"^\*\*\s*(Table\s+[\dIVX.]+[:.]?)\s*(.*?)\*\*\s*$", s) or re.match(r"^\*\*\s*(TABLE\s+[\dIVX.]+)\s*[:.]?\s*(.*?)\*\*\s*$", s) or re.match(r"^(Table\s+[\d.]+:\s+.*)$", s) and None
        if m:
            pending_caption = (m.group(1).rstrip(":."), m.group(2).strip()); i += 1; continue
        if s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i].strip()); i += 1
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            cells = [c for c in cells if not all(re.fullmatch(r":?-{2,}:?", x) or x == "" for x in c) or any(x for x in c if not re.fullmatch(r":?-{2,}:?", x))]
            cells = [c for c in cells if not all(re.fullmatch(r":?-{2,}:?", x) for x in c)]
            blocks.append(("table", pending_caption, cells)); pending_caption = None; continue
        if re.match(r"^[-*]\s+", s):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i]).strip()); i += 1
            blocks.append(("ul", items)); continue
        if re.match(r"^\d+[.)]\s+", s):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+[.)]\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+[.)]\s+", "", lines[i]).strip()); i += 1
            blocks.append(("ol", items)); continue
        buf = [s]; i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#{1,4}\s|\||```|[-*]\s|\d+[.)]\s|\[\[FIG|\*\*\s*(Table|TABLE))", lines[i].strip()):
            buf.append(lines[i].strip()); i += 1
        blocks.append(("p", " ".join(buf)))
    return blocks


def load(name):
    t = open(f"{SEC}/{name}.md").read()
    t = re.sub(r"^# .*\n", "", t, flags=re.M)  # drop chapter title lines; assembler adds them
    return parse_md(renumber_tables(t))


# ------------------------------------------------------------------ numbering helpers
def renumber(blocks_by_unit, mode):
    """Renumber figures (and citations) by order of first appearance. blocks_by_unit: list of (chapter_no, blocks)."""
    # figures
    figmap = {}; counters = {}
    for ch, blocks in blocks_by_unit:
        for b in blocks:
            if b[0] == "fig" and b[1] not in figmap:
                if mode == "paper":
                    figmap[b[1]] = str(len(figmap) + 1)
                else:
                    counters[ch] = counters.get(ch, 0) + 1
                    figmap[b[1]] = f"{ch}.{counters[ch]}"
    return figmap


def walk_text(b):
    t = b[0]
    if t in ("h1", "h2", "h3", "h4", "p", "code"): yield b[1]
    elif t in ("ul", "ol"): yield from b[1]
    elif t == "table":
        if b[1]: yield b[1][1]
        for r in b[2]:
            yield from r


def map_text(b, fn):
    t = b[0]
    if t in ("h1", "h2", "h3", "h4", "p"): return (t, fn(b[1]))
    if t == "code": return b
    if t in ("ul", "ol"): return (t, [fn(x) for x in b[1]])
    if t == "table":
        cap = (b[1][0], fn(b[1][1])) if b[1] else None
        return ("table", cap, [[fn(c) for c in r] for r in b[2]])
    return b


def apply_numbering(units, mode):
    figmap = renumber(units, mode)
    # citations by first appearance
    order = []
    cite_re = re.compile(r"\[(\d{1,2})\]")
    for ch, blocks in units:
        for b in blocks:
            for t in walk_text(b):
                for m in cite_re.finditer(t):
                    n = int(m.group(1))
                    if n in REFTXT and n not in order: order.append(n)
    cmap = {n: i + 1 for i, n in enumerate(order)}

    def fn(t):
        t = cite_re.sub(lambda m: f"[{cmap[int(m.group(1))]}]" if int(m.group(1)) in cmap else m.group(0), t)
        # figure references: Fig. 3.4 / Figure 3.4
        def fr(m):
            old = m.group(2)
            if old in figmap:
                return f"{m.group(1)} {figmap[old]}" if mode == "report" else f"{m.group(1)} {figmap[old]}"
            return m.group(0)
        t = re.sub(r"(Fig\.|Figure)\s+(\d+\.\d+)", fr, t)
        return t
    new_units = []
    for ch, blocks in units:
        nb = []
        for b in blocks:
            if b[0] == "fig": nb.append(("fig", b[1], figmap.get(b[1])))
            else: nb.append(map_text(b, fn))
        new_units.append((ch, nb))
    return new_units, figmap, order


# ------------------------------------------------------------------ inline formatting
INL = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\*[^*\s][^*]*?\*)")


def inline_runs(text):
    out = []
    pos = 0
    for m in INL.finditer(text):
        if m.start() > pos: out.append((text[pos:m.start()], ""))
        tok = m.group(0)
        if tok.startswith("**"): out.append((tok[2:-2], "b"))
        elif tok.startswith("`"): out.append((tok[1:-1], "c"))
        else: out.append((tok[1:-1], "i"))
        pos = m.end()
    if pos < len(text): out.append((text[pos:], ""))
    return out


def inline_html(text):
    s = ""
    for t, f in inline_runs(text):
        e = html.escape(t)
        s += {"b": f"<b>{e}</b>", "i": f"<i>{e}</i>", "c": f"<code>{e}</code>", "": e}[f]
    return s


# ------------------------------------------------------------------ docx helpers
def set_cell_bg(cell, color):
    tcPr = cell._tc.get_or_add_tcPr(); shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), color); tcPr.append(shd)


def add_field(par, instr, placeholder="", size=None, bold=False):
    r = par.add_run()
    fc = OxmlElement("w:fldChar"); fc.set(qn("w:fldCharType"), "begin"); r._r.append(fc)
    r2 = par.add_run(); it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = f" {instr} "; r2._r.append(it)
    r3 = par.add_run(); fc2 = OxmlElement("w:fldChar"); fc2.set(qn("w:fldCharType"), "separate"); r3._r.append(fc2)
    r4 = par.add_run(placeholder)
    r5 = par.add_run(); fc3 = OxmlElement("w:fldChar"); fc3.set(qn("w:fldCharType"), "end"); r5._r.append(fc3)
    for r_ in (r, r2, r3, r4, r5):
        r_.font.name = "Times New Roman"
        if size: r_.font.size = Pt(size)
        r_.bold = bold


def style_font(style, name="Times New Roman", size=12, bold=None, italic=None, color=RGBColor(0, 0, 0)):
    style.font.name = name; style.font.size = Pt(size)
    rpr = style.element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rpr.append(rf)
    for a in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"): rf.set(qn(a), name)
    if bold is not None: style.font.bold = bold
    if italic is not None: style.font.italic = italic
    style.font.color.rgb = color


def add_runs(par, text, size=None, base_bold=False, base_italic=False, mono_size=None):
    for t, f in inline_runs(text):
        r = par.add_run(t)
        r.bold = base_bold or f == "b"; r.italic = base_italic or f == "i"
        r.font.name = "Courier New" if f == "c" else "Times New Roman"
        if f == "c":
            r._r.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "Courier New")
        if f == "c" and mono_size: r.font.size = Pt(mono_size)
        elif size: r.font.size = Pt(size)


def para_fmt(p, align=None, before=0, after=6, line=None, keep_next=False, first_indent=None):
    pf = p.paragraph_format
    pf.space_before = Pt(before); pf.space_after = Pt(after)
    if line: pf.line_spacing = line
    if align is not None: p.alignment = align
    pf.keep_with_next = keep_next
    if first_indent is not None: pf.first_line_indent = first_indent


def set_cols(section, n, space_twips=360):
    sectPr = section._sectPr
    for c in sectPr.findall(qn("w:cols")): sectPr.remove(c)
    cols = OxmlElement("w:cols"); cols.set(qn("w:num"), str(n)); cols.set(qn("w:space"), str(space_twips)); sectPr.append(cols)


def set_pgnum(section, fmt=None, start=None):
    sectPr = section._sectPr
    for c in sectPr.findall(qn("w:pgNumType")): sectPr.remove(c)
    pg = OxmlElement("w:pgNumType")
    if fmt: pg.set(qn("w:fmt"), fmt)
    if start is not None: pg.set(qn("w:start"), str(start))
    sectPr.append(pg)


def footer_text_page(section, left_text, size=10):
    section.footer.is_linked_to_previous = False
    f = section.footer
    for p in list(f.paragraphs): p._element.getparent().remove(p._element)
    p = f.add_paragraph()
    pPr = p._p.get_or_add_pPr(); tabs = OxmlElement("w:tabs"); tab = OxmlElement("w:tab")
    tab.set(qn("w:val"), "right"); tab.set(qn("w:pos"), "8800"); tabs.append(tab); pPr.append(tabs)
    r = p.add_run(left_text + "\t"); r.font.size = Pt(size); r.font.name = "Times New Roman"
    add_field(p, "PAGE", "1", size=size)
    # top border line
    pbdr = OxmlElement("w:pBdr"); top = OxmlElement("w:top")
    for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "4"), ("w:color", "000000")): top.set(qn(k), v)
    pbdr.append(top); pPr.append(pbdr)


def clear_footer(section):
    section.footer.is_linked_to_previous = False
    for p in list(section.footer.paragraphs): p._element.getparent().remove(p._element)
    section.footer.add_paragraph()


def keep_table_header(row):
    trPr = row._tr.get_or_add_trPr(); h = OxmlElement("w:tblHeader"); h.set(qn("w:val"), "true"); trPr.append(h)


def no_split(row):
    trPr = row._tr.get_or_add_trPr(); h = OxmlElement("w:cantSplit"); h.set(qn("w:val"), "true"); trPr.append(h)


def add_table(doc, cells, font_size=10, widths=None, col_width_in=None, bold_first_col=False, shade="D9D9D9", total_cm=16.0):
    ncols = max(len(r) for r in cells)
    rows = [r + [""] * (ncols - len(r)) for r in cells]
    t = doc.add_table(rows=len(rows), cols=ncols)
    t.style = "Table Grid"; t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    fr = col_fracs(rows)
    for j, col in enumerate(t.columns):
        col.width = Cm(total_cm * fr[j])
    for i, r in enumerate(rows):
        no_split(t.rows[i])
        for j, c in enumerate(r):
            cell = t.cell(i, j); cell.text = ""
            cell.width = Cm(total_cm * fr[j])
            p = cell.paragraphs[0]; para_fmt(p, after=2, before=2, line=1.0, align=WD_ALIGN_PARAGRAPH.LEFT)
            add_runs(p, c, size=font_size, base_bold=(i == 0), mono_size=font_size - 1)
            if i == 0: set_cell_bg(cell, shade)
    keep_table_header(t.rows[0])
    return t


# ------------------------------------------------------------------ report (DOCX)
def build_report_docx(units, figmap, order, path):
    doc = Document()
    for s in doc.sections:
        s.page_width = Cm(21.0); s.page_height = Cm(29.7)
        s.top_margin = Cm(2.0); s.bottom_margin = Cm(1.9); s.left_margin = Cm(2.5); s.right_margin = Cm(2.3)
    st = doc.styles
    style_font(st["Normal"], size=12)
    st["Normal"].paragraph_format.line_spacing = 1.3
    for name, size in (("Heading 1", 18), ("Heading 2", 14), ("Heading 3", 12.5)):
        style_font(st[name], size=size, bold=True)
    style_font(st["Caption"], size=11, bold=True, italic=False)
    st["Heading 1"].paragraph_format.space_before = Pt(0)
    st["Heading 1"].paragraph_format.space_after = Pt(14)
    st["Heading 1"].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    st["Heading 2"].paragraph_format.space_before = Pt(14); st["Heading 2"].paragraph_format.space_after = Pt(6)
    st["Heading 3"].paragraph_format.space_before = Pt(10); st["Heading 3"].paragraph_format.space_after = Pt(4)
    for n in ("Heading 1", "Heading 2", "Heading 3"): st[n].paragraph_format.keep_with_next = True

    def centered(text, size=12, bold=False, italic=False, before=0, after=6, upper=False):
        p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.CENTER, before, after, 1.15)
        r = p.add_run(text.upper() if upper else text); r.bold = bold; r.italic = italic; r.font.size = Pt(size); r.font.name = "Times New Roman"
        return p

    def pagebreak():
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ---- cover
    centered("A Project Report on", 14, before=10, after=14)
    centered(TITLE, 20, bold=True, after=18)
    centered("submitted in partial fulfilment of the requirement for the award of the degree of", 12, after=6)
    centered("BACHELOR OF TECHNOLOGY", 16, bold=True, after=14)
    centered("in", 12, after=6)
    centered("ELECTRONICS AND COMMUNICATION ENGINEERING", 13, bold=True, after=14)
    centered("by", 12, after=10)
    for n in ("[STUDENT NAME 1]  ([ROLL NUMBER])", "[STUDENT NAME 2]  ([ROLL NUMBER])", "[STUDENT NAME 3]  ([ROLL NUMBER])"):
        centered(n, 13, bold=True, after=4)
    centered("Under the guidance of", 12, before=14, after=4)
    centered("[GUIDE NAME, QUALIFICATION]", 13, bold=True, after=2)
    centered("[Designation], Department of ECE", 12, after=18)
    centered(DEPT, 13, bold=True, after=2)
    centered(COLLEGE, 13, bold=True, after=2)
    centered("(Autonomous)", 11, after=2)
    centered("Kurnool, Andhra Pradesh", 11, after=10)
    centered("2025 - 2026", 13, bold=True)
    # ---- certificate (new section: no footer)
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    clear_footer(doc.sections[0])
    centered(COLLEGE, 14, bold=True, after=2)
    centered("(Autonomous)", 11, after=2)
    centered(DEPT, 12, bold=True, after=28)
    centered("CERTIFICATE", 16, bold=True, after=14)
    p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 10, 1.5)
    add_runs(p, f"This is to certify that the project report entitled \u201c{TITLE}\u201d, being submitted by [STUDENT NAME 1] ([ROLL NUMBER]), [STUDENT NAME 2] ([ROLL NUMBER]) and [STUDENT NAME 3] ([ROLL NUMBER]) as part of the requirements for the Bachelor of Technology degree in Electronics and Communication Engineering, is a bonafide record of the project work done by them under my supervision.")
    p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 40, 1.5)
    add_runs(p, "The work reported here has not been submitted elsewhere for any other degree or diploma.")
    t = doc.add_table(rows=1, cols=2)
    for c, txt in zip(t.rows[0].cells, ("[GUIDE NAME]\nProject Supervisor", "[HOD NAME]\nHead of the Department")):
        c.text = ""; pp = c.paragraphs[0]; r = pp.add_run(txt); r.bold = True; r.font.name = "Times New Roman"; r.font.size = Pt(12)
    p = doc.add_paragraph(); para_fmt(p, before=30, after=30); add_runs(p, "Date of Viva-Voce: ____________________")
    t = doc.add_table(rows=1, cols=2)
    for c, txt in zip(t.rows[0].cells, ("INTERNAL EXAMINER", "EXTERNAL EXAMINER")):
        c.text = ""; pp = c.paragraphs[0]; r = pp.add_run(txt); r.bold = True; r.font.name = "Times New Roman"; r.font.size = Pt(12)
    # ---- front matter section (roman)
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    set_pgnum(sec, "lowerRoman", 1)
    footer_text_page(sec, "DEPARTMENT OF ECE, GPCET, KURNOOL")
    centered("ACKNOWLEDGEMENT", 16, bold=True, after=14)
    for txt in ["We express our sincere gratitude to our project guide, [GUIDE NAME], for the guidance, suggestions and encouragement that helped us complete this project.",
                "We thank the Head of the Department, [HOD NAME], the Principal and the management of the college for providing the laboratory facilities and a supportive environment for project work.",
                "We are also grateful to the faculty and technical staff of our department, and to our families and friends, for their support during this work."]:
        p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 8, 1.5); add_runs(p, txt)
    p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.RIGHT, 24, 2); add_runs(p, "Project Associates", base_bold=True)
    for n in ("[STUDENT NAME 1]  ([ROLL NUMBER])", "[STUDENT NAME 2]  ([ROLL NUMBER])", "[STUDENT NAME 3]  ([ROLL NUMBER])"):
        p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.RIGHT, 0, 2); add_runs(p, n)
    pagebreak()
    centered("ABSTRACT", 16, bold=True, after=14)
    ab = load("s00_abstract")
    for b in ab:
        if b[0] == "p":
            if b[1].isupper() or b[1].startswith("ESP32,"):
                pass
    abs_txt = [b[1] for b in ab if b[0] == "p"]
    for j, txt in enumerate(abs_txt):
        p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 8, 1.5)
        if j == len(abs_txt) - 1:
            add_runs(p, "Keywords: ", base_bold=True); add_runs(p, txt, base_italic=True)
        else:
            add_runs(p, txt)
    pagebreak()
    centered("CONTENTS", 16, bold=True, after=10)
    p = doc.add_paragraph(); add_field(p, 'TOC \\o "1-2" \\h \\z \\u', "Right-click here and choose Update Field to build the table of contents.", size=11)
    pagebreak()
    centered("LIST OF FIGURES AND TABLES", 16, bold=True, after=10)
    p = doc.add_paragraph(); add_field(p, 'TOC \\h \\z \\t "Caption,1"', "Right-click here and choose Update Field to build the list of figures and tables.", size=11)
    # ---- body section (arabic restart)
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    set_pgnum(sec, "decimal", 1)
    footer_text_page(sec, "DEPARTMENT OF ECE, GPCET, KURNOOL")

    chapter_titles = {1: "INTRODUCTION", 2: "LITERATURE REVIEW", 3: "PROPOSED METHOD", 4: "EXPERIMENTAL RESULTS AND VALIDATION",
                      5: "APPLICATIONS AND ADVANTAGES", 6: "CONCLUSIONS AND FUTURE SCOPE"}
    first = True
    shown_ch = set()
    for ch, blocks in units:
        if ch not in shown_ch:
            shown_ch.add(ch)
            if not first: pagebreak()
            first = False
            h = doc.add_heading(level=1)
            h.add_run(f"CHAPTER {ch}"); h.add_run().add_break(); h.add_run(chapter_titles[ch])
        for b in blocks:
            kind = b[0]
            if kind in ("h1", "h2"):
                doc.add_heading(b[1], level=2)
            elif kind in ("h3", "h4"):
                doc.add_heading(b[1], level=3)
            elif kind == "p":
                p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 8, 1.3); add_runs(p, b[1])
            elif kind in ("ul", "ol"):
                for k, it in enumerate(b[1]):
                    p = doc.add_paragraph(style="List Bullet" if kind == "ul" else "List Number")
                    para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 3, 1.2)
                    if kind == "ol":
                        p.style = doc.styles["Normal"]; p.paragraph_format.left_indent = Cm(1.0); p.paragraph_format.first_line_indent = Cm(-0.6)
                        add_runs(p, f"{k + 1}.  " + it)
                    else:
                        add_runs(p, it)
                    for r in p.runs:
                        if r.font.name == "Times New Roman": r.font.size = Pt(12)
            elif kind == "code":
                p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.LEFT, 2, 8, 1.0)
                r = p.add_run(b[1]); r.font.name = "Courier New"; r.font.size = Pt(8.5)
            elif kind == "table":
                cap = b[1]
                if cap:
                    p = doc.add_paragraph(style="Caption"); para_fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 8, 4, 1.0, keep_next=True)
                    add_runs(p, f"{cap[0]}: {cap[1]}".replace("::", ":"), base_bold=True)
                add_table(doc, b[2], font_size=10, total_cm=16.1)
                p = doc.add_paragraph(); para_fmt(p, after=6)
            elif kind == "fig":
                fid, newid = b[1], b[2]
                f = FIGS.get(fid)
                if not f: continue
                p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 6, 4, 1.0, keep_next=True)
                w = f[2]
                p.add_run().add_picture(f"{IMG}/{f[0]}", width=Inches(w))
                c = doc.add_paragraph(style="Caption"); para_fmt(c, WD_ALIGN_PARAGRAPH.CENTER, 0, 10, 1.0)
                add_runs(c, f"Figure {newid}: {f[1]}", base_bold=True)
    # ---- bibliography
    pagebreak()
    h = doc.add_heading(level=1); h.add_run("BIBLIOGRAPHY")
    for i, n in enumerate(order):
        p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 6, 1.2)
        p.paragraph_format.left_indent = Cm(1.1); p.paragraph_format.first_line_indent = Cm(-1.1)
        add_runs(p, f"[{i + 1}]\t" + REFTXT[n], size=11.5)
    pagebreak()
    h = doc.add_heading(level=1); h.add_run("IMAGE CREDITS")
    p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 8, 1.3)
    add_runs(p, f"The photographs in Figure {figmap.get('3.10', '')} come from Wikimedia Commons and are reused under the licences shown. They show representative modules, not this project's own hardware. All other figures, the dashboard screenshots and the renderings of the test output were made for this project.")
    for label, txt in credits():
        p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 6, 1.2)
        p.paragraph_format.left_indent = Cm(0.6)
        add_runs(p, f"**{label}.** " + txt, size=11)
    pagebreak()
    h = doc.add_heading(level=1); h.add_run("PUBLICATION MANUSCRIPT")
    for txt in ["A conference-format paper based on this project is provided as a separate file in this folder (ESP32_Smart_Conveyor_IEEE_Paper.docx and .pdf).",
                "Source code, firmware, backend, simulator and automated tests are in the project repository (https://github.com/ChepuriNatraj/esp32-smart-conveyor)."]:
        p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 8, 1.3); add_runs(p, txt)
    # update fields on open
    settings = doc.settings.element
    uf = OxmlElement("w:updateFields"); uf.set(qn("w:val"), "true"); settings.append(uf)
    doc.save(path)


# ------------------------------------------------------------------ report (HTML/PDF)
CSS_REPORT = """
@page { size: A4; margin: 20mm 19mm 20mm 24mm; }
@page cover { margin: 20mm; @bottom-center { content: none } }
@page front { @bottom-left { content: "DEPARTMENT OF ECE, GPCET, KURNOOL"; font: 9.5pt 'Times New Roman', serif; border-top: 0.6pt solid #000; padding-top: 4pt; width: 100% }
              @bottom-right { content: counter(page, lower-roman); font: 9.5pt 'Times New Roman', serif; } }
@page body { @bottom-left { content: "DEPARTMENT OF ECE, GPCET, KURNOOL"; font: 9.5pt 'Times New Roman', serif; border-top: 0.6pt solid #000; padding-top: 4pt; width: 100% }
             @bottom-right { content: counter(page); font: 9.5pt 'Times New Roman', serif; } }
body { font-family: 'Times New Roman', 'Liberation Serif', serif; font-size: 12pt; line-height: 1.4; color: #000; }
.cover { page: cover; text-align: center; page-break-after: always; }
.cover h1 { font-size: 21pt; margin: 14pt 0 18pt; }
.cover .big { font-size: 16pt; font-weight: bold; margin: 8pt 0; }
.front { page: front; }
.bodypage { page: body; }
h1.ch { text-align: center; font-size: 18pt; margin: 0 0 14pt; page-break-before: always; line-height: 1.25; }
h1.first { page-break-before: auto; }
h1.plain { text-align: center; font-size: 16pt; page-break-before: always; }
h2 { font-size: 14pt; margin: 16pt 0 6pt; page-break-after: avoid; }
h3 { font-size: 12.5pt; margin: 10pt 0 4pt; page-break-after: avoid; }
p { text-align: justify; margin: 0 0 8pt; }
ul, ol { text-align: justify; margin: 0 0 8pt 18pt; padding-left: 8pt; }
li { margin-bottom: 3pt; }
code { font-family: 'Courier New', 'Liberation Mono', monospace; font-size: 10pt; }
pre { font-family: 'Courier New', 'Liberation Mono', monospace; font-size: 8pt; line-height: 1.15; white-space: pre-wrap; margin: 4pt 0 8pt; page-break-inside: avoid; }
table { border-collapse: collapse; width: 100%; table-layout: fixed; margin: 2pt 0 10pt; font-size: 10pt; line-height: 1.25; }
th, td { border: 0.7pt solid #000; padding: 3pt 4pt; vertical-align: top; text-align: left; overflow-wrap: anywhere; word-break: break-word; }
code { overflow-wrap: anywhere; }
th { background: #d9d9d9; }
tr { page-break-inside: avoid; }
.cap { text-align: center; font-weight: bold; font-size: 11pt; margin: 8pt 0 4pt; page-break-after: avoid; }
figure { margin: 6pt 0 10pt; text-align: center; page-break-inside: avoid; }
figure img { max-width: 100%; }
figcaption { font-weight: bold; font-size: 11pt; margin-top: 4pt; }
.toc a { color: #000; text-decoration: none; }
.toc div { display: flex; margin-bottom: 3pt; font-size: 11.5pt; }
.toc .t { flex: 0 1 auto; }
.toc .d { flex: 1 1 auto; border-bottom: 1pt dotted #444; margin: 0 4pt 4pt; }
.toc .l2 { margin-left: 22pt; font-size: 11pt; }
.toc .pg::after { content: target-counter(attr(data-href), page); }
.right { text-align: right; }
.refs p { text-indent: -28pt; margin-left: 28pt; font-size: 11.5pt; }
"""


def build_report_html(units, figmap, order, path):
    H = ["<html><head><meta charset='utf-8'><style>" + CSS_REPORT + "</style></head><body>"]
    stud = "".join(f"<div class='big' style='font-size:13pt'>[STUDENT NAME {i}]&nbsp; ([ROLL NUMBER])</div>" for i in (1, 2, 3))
    H.append(f"""<div class='cover'><p style='text-align:center;font-size:14pt;margin-top:14pt'>A Project Report on</p><h1>{html.escape(TITLE)}</h1>
<p style='text-align:center'>submitted in partial fulfilment of the requirement for the award of the degree of</p>
<div class='big'>BACHELOR OF TECHNOLOGY</div><p style='text-align:center'>in</p><div class='big' style='font-size:13pt'>ELECTRONICS AND COMMUNICATION ENGINEERING</div>
<p style='text-align:center'>by</p>{stud}
<p style='text-align:center;margin-top:16pt'>Under the guidance of</p><div class='big' style='font-size:13pt'>[GUIDE NAME, QUALIFICATION]</div>
<p style='text-align:center'>[Designation], Department of ECE</p>
<div class='big' style='font-size:13pt;margin-top:22pt'>{DEPT}</div><div class='big' style='font-size:13pt'>{COLLEGE}</div>
<p style='text-align:center'>(Autonomous) &middot; Kurnool, Andhra Pradesh</p><div class='big' style='font-size:13pt'>2025 - 2026</div></div>""")
    H.append(f"""<div class='cover' style='text-align:center'><div class='big' style='font-size:14pt;margin-top:10pt'>{COLLEGE}</div><p style='text-align:center'>(Autonomous)</p>
<div class='big' style='font-size:12pt;margin-bottom:30pt'>{DEPT}</div><div class='big'>CERTIFICATE</div>
<p style='line-height:1.6'>This is to certify that the project report entitled &ldquo;{html.escape(TITLE)}&rdquo;, being submitted by [STUDENT NAME 1] ([ROLL NUMBER]), [STUDENT NAME 2] ([ROLL NUMBER]) and [STUDENT NAME 3] ([ROLL NUMBER]) as part of the requirements for the Bachelor of Technology degree in Electronics and Communication Engineering, is a bonafide record of the project work done by them under my supervision.</p>
<p style='line-height:1.6'>The work reported here has not been submitted elsewhere for any other degree or diploma.</p>
<table style='border:none;margin-top:50pt'><tr><td style='border:none;font-weight:bold'>[GUIDE NAME]<br>Project Supervisor</td><td style='border:none;font-weight:bold;text-align:right'>[HOD NAME]<br>Head of the Department</td></tr></table>
<p style='text-align:left;margin-top:40pt'>Date of Viva-Voce: ____________________</p>
<table style='border:none;margin-top:30pt'><tr><td style='border:none;font-weight:bold'>INTERNAL EXAMINER</td><td style='border:none;font-weight:bold;text-align:right'>EXTERNAL EXAMINER</td></tr></table></div>""")
    # front matter
    ab = [b[1] for b in load("s00_abstract") if b[0] == "p"]
    H.append("<div class='front'>")
    H.append("<h1 class='plain' style='page-break-before:auto'>ACKNOWLEDGEMENT</h1>")
    for txt in ["We express our sincere gratitude to our project guide, [GUIDE NAME], for the guidance, suggestions and encouragement that helped us complete this project.",
                "We thank the Head of the Department, [HOD NAME], the Principal and the management of the college for providing the laboratory facilities and a supportive environment for project work.",
                "We are also grateful to the faculty and technical staff of our department, and to our families and friends, for their support during this work."]:
        H.append(f"<p style='line-height:1.6'>{txt}</p>")
    H.append("<p class='right' style='margin-top:24pt'><b>Project Associates</b><br>[STUDENT NAME 1] ([ROLL NUMBER])<br>[STUDENT NAME 2] ([ROLL NUMBER])<br>[STUDENT NAME 3] ([ROLL NUMBER])</p>")
    H.append("<h1 class='plain'>ABSTRACT</h1>")
    for j, txt in enumerate(ab):
        H.append(f"<p style='line-height:1.6'>{'<b>Keywords: </b><i>' + html.escape(txt) + '</i>' if j == len(ab) - 1 else inline_html(txt)}</p>")
    # TOC
    toc_items = []; figs_items = []
    body = []
    shown = set(); first = True; hid = 0; tid = 0; fid_ = 0
    chapter_titles = {1: "INTRODUCTION", 2: "LITERATURE REVIEW", 3: "PROPOSED METHOD", 4: "EXPERIMENTAL RESULTS AND VALIDATION",
                      5: "APPLICATIONS AND ADVANTAGES", 6: "CONCLUSIONS AND FUTURE SCOPE"}
    for ch, blocks in units:
        if ch not in shown:
            shown.add(ch); hid += 1
            cls = "ch first" if first else "ch"; first = False
            body.append(f"<h1 class='{cls}' id='c{ch}'>CHAPTER {ch}<br>{chapter_titles[ch]}</h1>")
            toc_items.append((1, f"CHAPTER {ch}   {chapter_titles[ch]}", f"c{ch}"))
        for b in blocks:
            k = b[0]
            if k in ("h1", "h2"):
                hid += 1; body.append(f"<h2 id='h{hid}'>{inline_html(b[1])}</h2>"); toc_items.append((2, b[1], f"h{hid}"))
            elif k in ("h3", "h4"): body.append(f"<h3>{inline_html(b[1])}</h3>")
            elif k == "p": body.append(f"<p>{inline_html(b[1])}</p>")
            elif k in ("ul", "ol"):
                tag = k; body.append(f"<{tag}>" + "".join(f"<li>{inline_html(x)}</li>" for x in b[1]) + f"</{tag}>")
            elif k == "code": body.append(f"<pre>{html.escape(b[1])}</pre>")
            elif k == "table":
                cap = b[1]
                if cap:
                    tid += 1; i_ = f"t{tid}"
                    body.append(f"<div class='cap' id='{i_}'>{html.escape(cap[0])}: {inline_html(cap[1])}</div>")
                    figs_items.append((f"{cap[0]}: {cap[1]}", i_))
                rows = b[2]
                th = "".join(f"<th>{inline_html(c)}</th>" for c in rows[0])
                trs = "".join("<tr>" + "".join(f"<td>{inline_html(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
                cg = "<colgroup>" + "".join(f"<col style='width:{x * 100:.1f}%'>" for x in col_fracs(rows)) + "</colgroup>"
                body.append(f"<table>{cg}<thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>")
            elif k == "fig":
                f = FIGS.get(b[1])
                if not f: continue
                fid_ += 1; i_ = f"f{fid_}"
                w = int(f[2] / 6.1 * 100)
                body.append(f"<figure id='{i_}'><img src='file://{IMG}/{f[0]}' style='width:{min(w,100)}%'><figcaption>Figure {b[2]}: {html.escape(f[1])}</figcaption></figure>")
                figs_items.append((f"Figure {b[2]}: {f[1]}", i_))
    H.append("<h1 class='plain'>CONTENTS</h1><div class='toc'>")
    for lvl, t, hrefid in toc_items:
        H.append(f"<div class='l{lvl}'><a class='t' href='#{hrefid}'>{html.escape(t)}</a><span class='d'></span><a class='pg' data-href='#{hrefid}' href='#{hrefid}'></a></div>")
    H.append("</div><h1 class='plain'>LIST OF FIGURES AND TABLES</h1><div class='toc'>")
    for t, hrefid in figs_items:
        H.append(f"<div class='l2' style='margin-left:0;font-size:10.5pt'><a class='t' href='#{hrefid}'>{html.escape(t)}</a><span class='d'></span><a class='pg' data-href='#{hrefid}' href='#{hrefid}'></a></div>")
    H.append("</div></div><div class='bodypage' style='counter-reset: page 1'>")
    H.extend(body)
    H.append("<h1 class='plain'>BIBLIOGRAPHY</h1><div class='refs'>")
    for i, n in enumerate(order):
        H.append(f"<p>[{i + 1}]&nbsp;&nbsp;{html.escape(REFTXT[n])}</p>")
    H.append(f"</div><h1 class='plain'>IMAGE CREDITS</h1><p>The photographs in Figure {figmap.get('3.10', '')} come from Wikimedia Commons and are reused under the licences shown. They show representative modules, not this project's own hardware. All other figures, the dashboard screenshots and the renderings of the test output were made for this project.</p>" + "".join(f"<p style='font-size:11pt'><b>{html.escape(l)}.</b> {html.escape(t)}</p>" for l, t in credits()))
    H.append("<h1 class='plain'>PUBLICATION MANUSCRIPT</h1><p>A conference-format paper based on this project is provided as a separate file in this folder (ESP32_Smart_Conveyor_IEEE_Paper.docx and .pdf).</p><p>Source code, firmware, backend, simulator and automated tests are in the project repository (https://github.com/ChepuriNatraj/esp32-smart-conveyor).</p></div></body></html>")
    open(path, "w").write("\n".join(H))


# ------------------------------------------------------------------ paper (DOCX)
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII"]


def paper_structure(blocks):
    """Split paper blocks into abstract, keywords, and main body."""
    abstract = keywords = None; body = []; mode = None
    for b in blocks:
        if b[0] in ("h1", "h2") and b[1].strip().upper().startswith("ABSTRACT"): mode = "abs"; continue
        if b[0] in ("h1", "h2") and b[1].strip().upper().startswith("KEYWORDS"): mode = "kw"; continue
        if mode == "abs" and b[0] == "p": abstract = b[1]; mode = None; continue
        if mode == "kw" and b[0] == "p": keywords = b[1]; mode = None; continue
        if mode in ("abs", "kw"): continue
        body.append(b)
    return abstract, keywords, body


def build_paper_docx(blocks, figmap, order, path, abstract, keywords):
    doc = Document()
    s0 = doc.sections[0]
    s0.page_width = Cm(21.0); s0.page_height = Cm(29.7)
    s0.top_margin = Cm(1.9); s0.bottom_margin = Cm(2.0); s0.left_margin = Cm(1.8); s0.right_margin = Cm(1.8)
    st = doc.styles
    style_font(st["Normal"], size=10); st["Normal"].paragraph_format.line_spacing = 1.0
    style_font(st["Heading 1"], size=10, bold=False); style_font(st["Heading 2"], size=10, bold=False, italic=True)
    style_font(st["Caption"], size=9, bold=False, italic=False)
    st["Heading 1"].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    st["Heading 1"].paragraph_format.space_before = Pt(10); st["Heading 1"].paragraph_format.space_after = Pt(4)
    st["Heading 2"].paragraph_format.space_before = Pt(6); st["Heading 2"].paragraph_format.space_after = Pt(3)
    for n in ("Heading 1", "Heading 2"): st[n].paragraph_format.keep_with_next = True

    def c(text, size=10, bold=False, italic=False, before=0, after=2):
        p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.CENTER, before, after, 1.0)
        r = p.add_run(text); r.bold = bold; r.italic = italic; r.font.size = Pt(size); r.font.name = "Times New Roman"; return p
    c(TITLE, 20, bold=True, after=8)
    c("[AUTHOR 1]      [AUTHOR 2]      [AUTHOR 3]", 11, after=2)
    c("Department of Electronics and Communication Engineering", 10, italic=True, after=0)
    c("G. Pullaiah College of Engineering and Technology", 10, italic=True, after=0)
    c("Kurnool, Andhra Pradesh, India", 10, italic=True, after=10)
    sec = doc.add_section(WD_SECTION.CONTINUOUS); set_cols(sec, 2, 360)
    p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 4)
    add_runs(p, "Abstract \u2014 ", base_bold=True, base_italic=True); add_runs(p, abstract, base_bold=True)
    p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 6)
    add_runs(p, "Keywords \u2014 ", base_bold=True, base_italic=True); add_runs(p, keywords, base_italic=True)
    h1n = 0
    for b in blocks:
        k = b[0]
        if k in ("h1", "h2"):
            doc.add_heading(b[1].upper(), level=1)
        elif k in ("h3", "h4"):
            doc.add_heading(b[1], level=2)
        elif k == "p":
            p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 4, 1.0, first_indent=Cm(0.45)); add_runs(p, b[1], mono_size=9)
        elif k in ("ul", "ol"):
            for j, it in enumerate(b[1]):
                p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 2, 1.0)
                p.paragraph_format.left_indent = Cm(0.6); p.paragraph_format.first_line_indent = Cm(-0.4)
                add_runs(p, ("\u2022  " if k == "ul" else f"{j + 1}. ") + it, mono_size=9)
        elif k == "code":
            p = doc.add_paragraph(); r = p.add_run(b[1]); r.font.name = "Courier New"; r.font.size = Pt(7)
        elif k == "table":
            cap = b[1]
            if cap:
                p = doc.add_paragraph(style="Caption"); para_fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 6, 3, 1.0, keep_next=True)
                label = cap[0].upper().replace("TABLE ", "TABLE ")
                add_runs(p, f"{label}\n{cap[1].upper()}" if False else f"{label}  {cap[1].upper()}", size=8)
            add_table(doc, b[2], font_size=8, total_cm=8.3)
            p = doc.add_paragraph(); para_fmt(p, after=4)
        elif k == "fig":
            f = FIGS.get(b[1])
            if not f: continue
            fn, pw = PAPER_FIGS.get(b[1], (f[0], 3.25))
            p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.CENTER, 4, 2, 1.0, keep_next=True)
            p.add_run().add_picture(f"{IMG}/{fn}", width=Inches(pw))
            cp = doc.add_paragraph(style="Caption"); para_fmt(cp, WD_ALIGN_PARAGRAPH.CENTER, 0, 6, 1.0)
            add_runs(cp, f"Fig. {b[2]}. {f[1]}.", size=8.5)
    doc.add_heading("REFERENCES", level=1)
    for i, n in enumerate(order):
        p = doc.add_paragraph(); para_fmt(p, WD_ALIGN_PARAGRAPH.JUSTIFY, 0, 2, 1.0)
        p.paragraph_format.left_indent = Cm(0.8); p.paragraph_format.first_line_indent = Cm(-0.8)
        add_runs(p, f"[{i + 1}]  " + REFTXT[n], size=8)
    doc.save(path)


CSS_PAPER = """
@page { size: A4; margin: 19mm 18mm 20mm 18mm; }
body { font-family: 'Times New Roman','Liberation Serif',serif; font-size: 9.6pt; line-height: 1.18; color:#000 }
h1.title { text-align:center; font-size: 20pt; margin: 0 0 8pt; line-height:1.15 }
.auth { text-align:center; font-size: 11pt; margin-bottom: 2pt } .aff { text-align:center; font-style: italic; margin: 0 }
.cols { column-count: 2; column-gap: 7mm; margin-top: 10pt; text-align: justify }
h2 { font-size: 9.6pt; font-weight: normal; text-align:center; text-transform: uppercase; margin: 9pt 0 4pt; break-after: avoid }
h3 { font-size: 9.6pt; font-weight: normal; font-style: italic; margin: 6pt 0 3pt; break-after: avoid }
p { margin: 0 0 4pt; text-indent: 4mm; text-align: justify; hyphens: auto }
p.abs { text-indent: 0; font-weight: bold }
code { font-family: 'Courier New','Liberation Mono',monospace; font-size: 8pt }
ul, ol { margin: 0 0 4pt 12pt; padding-left: 6pt } li { margin-bottom: 1.5pt }
table { border-collapse: collapse; width: 100%; table-layout: fixed; font-size: 8pt; margin: 2pt 0 6pt; line-height:1.15 }
th, td { border: 0.5pt solid #000; padding: 1.5pt 2.5pt; vertical-align: top; text-align: left; overflow-wrap: anywhere } th { background: #ddd }
tr { break-inside: avoid }
.cap { text-align:center; font-size: 8pt; margin: 5pt 0 2pt; text-transform: uppercase; break-after: avoid }
figure { margin: 4pt 0 6pt; text-align:center; break-inside: avoid } figure img { width: 100% } figcaption { font-size: 8.3pt }
.refs p { text-indent: -6mm; margin-left: 6mm; font-size: 7.8pt }
"""


def build_paper_html(blocks, figmap, order, path, abstract, keywords):
    H = [f"<html><head><meta charset='utf-8'><style>{CSS_PAPER}</style></head><body>",
         f"<h1 class='title'>{html.escape(TITLE)}</h1><div class='auth'>[AUTHOR 1] &nbsp;&nbsp; [AUTHOR 2] &nbsp;&nbsp; [AUTHOR 3]</div>",
         "<div class='aff'>Department of Electronics and Communication Engineering</div><div class='aff'>G. Pullaiah College of Engineering and Technology</div><div class='aff'>Kurnool, Andhra Pradesh, India</div>",
         "<div class='cols'>",
         f"<p class='abs'><i>Abstract \u2014 </i>{inline_html(abstract)}</p><p style='text-indent:0'><b><i>Keywords \u2014 </i></b><i>{html.escape(keywords)}</i></p>"]
    for b in blocks:
        k = b[0]
        if k in ("h1", "h2"): H.append(f"<h2>{html.escape(b[1])}</h2>")
        elif k in ("h3", "h4"): H.append(f"<h3>{html.escape(b[1])}</h3>")
        elif k == "p": H.append(f"<p>{inline_html(b[1])}</p>")
        elif k in ("ul", "ol"): H.append(f"<{k}>" + "".join(f"<li>{inline_html(x)}</li>" for x in b[1]) + f"</{k}>")
        elif k == "code": H.append(f"<pre style='font-size:6.5pt'>{html.escape(b[1])}</pre>")
        elif k == "table":
            if b[1]: H.append(f"<div class='cap'>{html.escape(b[1][0].upper())} &nbsp; {html.escape(b[1][1])}</div>")
            rows = b[2]
            H.append("<table><colgroup>" + "".join(f"<col style='width:{x * 100:.1f}%'>" for x in col_fracs(rows)) + "</colgroup><thead><tr>" + "".join(f"<th>{inline_html(c)}</th>" for c in rows[0]) + "</tr></thead><tbody>" +
                     "".join("<tr>" + "".join(f"<td>{inline_html(c)}</td>" for c in r) + "</tr>" for r in rows[1:]) + "</tbody></table>")
        elif k == "fig":
            f = FIGS.get(b[1])
            if not f: continue
            fn, pw = PAPER_FIGS.get(b[1], (f[0], 3.25))
            H.append(f"<figure><img src='file://{IMG}/{fn}' style='width:{pw / 3.25 * 100:.0f}%'><figcaption>Fig. {b[2]}. {html.escape(f[1])}.</figcaption></figure>")
    H.append("<h2>References</h2><div class='refs'>")
    for i, n in enumerate(order):
        H.append(f"<p>[{i + 1}] &nbsp;{html.escape(REFTXT[n])}</p>")
    H.append("</div></div></body></html>")
    open(path, "w").write("\n".join(H))


# ------------------------------------------------------------------ main
def main():
    # crop dashboard for the paper
    im = Image.open(f"{IMG}/fig3_8_dashboard_running.png"); im.crop((0, 0, 1440, 1120)).save(f"{IMG}/fig_dashboard_crop.png")
    chapters = [(1, ["s01_ch1"]), (2, ["s02_ch2"]), (3, ["s03_ch3a", "s04_ch3b", "s05_ch3c"]), (4, ["s06_ch4"]), (5, ["s07_ch5"]), (6, ["s08_ch6"])]
    units = []
    for ch, names in chapters:
        for n in names: units.append((ch, load(n)))
    # make sure every figure is used once: append missing at the end of its chapter
    for _, bl in units:
        bl[:] = [b for b in bl if not (b[0] == "fig" and not fig_exists(b[1]))]
    used = {b[1] for _, bl in units for b in bl if b[0] == "fig"}
    for fid in FIGS:
        if fid not in used and fig_exists(fid):
            ch = int(fid.split(".")[0]); idx = max(i for i, (c, _) in enumerate(units) if c == ch)
            units[idx][1].append(("fig", fid)); print("appended missing figure", fid)
    home = {}
    for ch, bl in units:
        for b in bl:
            if b[0] == "fig" and int(b[1].split(".")[0]) == ch and b[1] not in home: home[b[1]] = True
    seen = set(); keep = []
    for ch, bl in units:
        nb = []
        for b in bl:
            if b[0] == "fig":
                if b[1] in seen or (b[1] in home and int(b[1].split(".")[0]) != ch): continue
                seen.add(b[1])
            nb.append(b)
        keep.append((ch, nb))
    units, figmap, order = apply_numbering(keep, "report")
    print("report figmap", figmap, "refs cited", len(order))
    build_report_docx(units, figmap, order, f"{OUT}/ESP32_Smart_Conveyor_Project_Report.docx")
    build_report_html(units, figmap, order, f"{ROOT}/build/report.html")
    # paper
    pb = load("s09_paper")
    abstract, keywords, body = paper_structure(pb)
    pu, pfig, porder = apply_numbering([(0, body)], "paper")
    print("paper figmap", pfig, "refs", len(porder))
    build_paper_docx(pu[0][1], pfig, porder, f"{OUT}/ESP32_Smart_Conveyor_IEEE_Paper.docx", abstract, keywords)
    build_paper_html(pu[0][1], pfig, porder, f"{ROOT}/build/paper.html", abstract, keywords)


if __name__ == "__main__":
    main()
