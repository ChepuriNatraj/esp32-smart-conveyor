# Project documentation: ESP32 Smart Conveyor (V2, two motors, OLED display)

| File | What it is |
| --- | --- |
| `ESP32_Smart_Conveyor_Project_Report.docx` / `.pdf` | B.Tech project report, 6 chapters, 12 figures, 8 tables, 18 references (59 pages) |
| `ESP32_Smart_Conveyor_IEEE_Paper.docx` / `.pdf` | IEEE-style two-column paper (5 pages, 4 figures, 2 tables, 18 references) |
| `images/` | Every figure as PNG, the module photographs in `images/photos/` (with `CREDITS.md`), and the two dashboard screenshots (simulation mode) |
| `evidence/` | Raw output of the 54 Python tests and the 44 firmware logic checks. Run on 22 Nov 2026 and again on 27 Nov 2026 (`*_2026-11-27.txt`), same result |
| `build/` | Section texts (`sections/`), reference list, figure generators, assembler (`build_docs.py`), PDF step (`make_pdfs.py`) |

## What changed in this revision
- Figures redrawn as HTML and rendered with Chrome, with larger text so they stay readable at page width: block diagram, pin diagram (no crossing wires), power and E-stop drawing (no overflowing text), state diagram, firmware flowchart, MQTT diagram.
- Real images added: representative photographs of the ESP32, TB6612FNG, ACS712, DHT22, OLED module and E-stop button (Wikimedia Commons, credited in the report), and renderings of the real test output (last lines of each run, test names shortened, full logs in `evidence/`) replacing the two bar charts.
- Paper figures are separate compact versions so their text is legible in a single column.
- Captioned tables cut from 11 to 8 in the report and from 3 to 2 in the paper. Removed: the pin table (Fig. 3.4 shows the same), the network-outage table (now three bullets), the analytics-parameter table (already in the text). Simplified to fewer columns: Tables 2.1, 3.1, 3.2, 3.3, 3.4, 4.1, 4.2 and both paper tables. Table numbers are now unique and in order.
- The display is now an I2C OLED (SSD1306, 128x64, address 0x3C, 3.3 V) instead of the 16x2 LCD. The firmware was ported to match (Adafruit_GFX and Adafruit_SSD1306 in `displayTask`), and `docs/DOCUMENTATION.md`, `docs/UPGRADE_V2.md` and `docs/two_motor_power_and_estop.svg` were updated.

## Before you submit
1. Replace the placeholders: `[STUDENT NAME n]`, `[ROLL NUMBER]`, `[GUIDE NAME]`, `[HOD NAME]`, `[AUTHOR n]`. College name and department are set to GPCET ECE, as in the sample documents. Change them if they are wrong.
2. Add photos of your own build: save them as `images/prototype_photo.jpg` and run the build. The report then shows an extra figure "The assembled prototype" after the module photographs. Until the file exists the figure is skipped. The module photographs are not of your hardware.
3. In the Word file, right-click the Contents and the List of Figures and Tables, choose Update Field (or accept the prompt on open). The PDF already has page numbers.
4. Confirm the exact OLED module (size, controller, I2C address). If it is not a 128x64 SSD1306 at 0x3C, change `OLED_WIDTH`, `OLED_HEIGHT` and `OLED_ADDR` in `firmware/conveyor_esp32/config.h` and edit the report text and components table to match.
5. Read it. The report text was drafted by Gemini 3.8 Flash and spot-checked against the repo. The paper (`build/sections/s09_paper.md`) was rewritten on 28 Nov 2026 by Claude in plain first-person engineering prose, and Section II (Related Work) was then rewritten by ChatGPT (gpt-6.2-sol) and checked against the original (same title, facts, tables and references; the earlier Gemini version is in `.claude/tmp/paper_rw/before/`). Statements about hardware are limited to what the repo supports. AI-assisted writing may still be flagged by AI-detection tools, and no rewrite can guarantee otherwise: check your college's rules on AI assistance, disclose it if they require that, and edit the text in your own words before submitting.

## What the documents do and do not claim
- Verified: 54 unit tests, 44 firmware-logic checks on a PC, a 16/16 broker run, simulator results (300 normal runs with no false alarm, 60/60 early warnings), dashboard run in simulation.
- Not done and stated as such: ESP32 compile and flash, any bench or stall test, real Gemini API call, Mosquitto run, certified E-stop. No measured accuracy, response time or downtime figures are given.
- The OLED driver was written and checked on a PC only: the existing 44 firmware checks still pass, and 16 new display checks (separate from the 44) cover the text layout against a stub SSD1306 library. It has never run on a real module or been compiled with the ESP32 core. The I2C address (0x3C), the 400 kHz bus clock, the 6144-byte display task stack and the look of the screen are untested (Sections 3.6, 3.11 and 4.6).
- The DOCX files were checked structurally (table widths and image sizes against the page, files open in python-docx). They could not be rendered here because LibreOffice Writer is not installed. Open them in Word once and look through them.

## Rebuilding
Needs `python-docx`, `weasyprint` 70, `pillow` and Google Chrome.
1. `python3 build/make_figures3.py` renders the diagrams, test-output renderings, photo grid and paper figures. `make_figures.py` now makes only the ACS712 divider figure. Do not run `make_figures2.py`: it is an old pin and MQTT drawing and would bring back the LCD-era figures. The dashboard screenshots are fixed files.
2. `python3 build/build_docs.py` writes both DOCX files and the HTML.
3. `python3 build/make_pdfs.py` writes both PDFs.

## Plagiarism check (local, not Turnitin)
- 6-word overlap against the drone report, the two ESP32 documents you sent, and this repo's own docs: 0.10% to 0.38%. The longest shared runs are cover and certificate boilerplate (college name, degree line). This was measured on the earlier text; the tables were shortened since and no new prose was copied from elsewhere.
- 43 sentences sampled from both documents, searched as exact phrases on the web: no result snippet shared a 7-word run with them.
- This does not replace the college's Turnitin or Urkund run.
