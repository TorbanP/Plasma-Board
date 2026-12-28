#!/usr/bin/env python3
"""
ArcRunner G-code Cheat Sheet - opened by the G-CODE REF user button (slot 19).

Shows a scrollable, searchable reference of the LinuxCNC G-codes in an on-top
PyQt5 window with the same phosphor green look as the ArcRunner manual viewer
(open_manual.py). The codes ArcRunner and QtPlasmaC actually use come first,
then the rest of the LinuxCNC G-code list grouped by purpose.

Reference only: the window does not talk to LinuxCNC, so it can stay open
while a job is running.

Only one window is kept open. If the button is pressed again while the sheet
is already open, the new copy asks the running one to come to the front and
then exits, so duplicate windows never pile up.
"""
import html
import os
import sys

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QFontDatabase, QKeySequence
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QShortcut,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

CFG_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_NAME = "arcrunner-gcode-ref-{}".format(os.getuid())

# ---------------------------------------------------------------------------
# Content. Each section is (anchor, title, intro, rows).
# Each row is (code, plain-language meaning, example or note).
# Meanings follow the LinuxCNC 2.9.10 documentation (G-code, M-code, O-code
# and QtPlasmaC chapters).
# ---------------------------------------------------------------------------
SECTIONS = [
    ("ar-motion", "ArcRunner / QtPlasmaC: motion",
     "The moves you will see in almost every plasma file.", [
        ("G0 X.. Y..", "Rapid move. Goes to the point as fast as the machine allows, with the torch off. Used to travel between cuts.", "G0 X30 Y20"),
        ("G1 X.. Y..", "Straight cut (or straight move) at the feed rate set by F.", "G1 X70 Y10"),
        ("G2 X.. Y.. I.. J..", "Clockwise arc at the feed rate. I and J are the arc centre measured from the start point (X and Y offsets).", "G2 X40 Y20 I5 J0"),
        ("G3 X.. Y.. I.. J..", "Counter-clockwise arc at the feed rate. A full circle ends where it started.", "G3 X30 Y20 I-6 J0  (a hole)"),
        ("G2 / G3 ... R..", "Radius format: R is the arc radius instead of I/J. A negative R picks the arc longer than 180 degrees.", "G2 X40 Y30 R10"),
        ("G4 P..", "Dwell. All axes stand still for P seconds.", "G4 P0.5"),
    ]),
    ("ar-torch", "ArcRunner / QtPlasmaC: torch, tools and materials",
     "QtPlasmaC uses LinuxCNC spindles as plasma tools. $0 is the cutting torch.", [
        ("M3 $0 S1", "Start the plasma cutting torch (begin a cut). QtPlasmaC probes, pierces and starts THC by itself. M3 S1 without $0 also works for cutting.", "M3 $0 S1"),
        ("M5 $0", "Stop the plasma cutting torch (end a cut). Plain M5 also works for cutting.", "M5 $0"),
        ("M3 $1 S1", "Start tool 1, the scribe. The $n tool number is required for scribe and spotting.", "M3 $1 S1"),
        ("M3 $2 S1", "Start tool 2, the plasma spotting tool (spot marking, for example centre marks for drilling).", "M3 $2 S1"),
        ("M5 $1 / M5 $2", "Stop the scribe / the spotting tool.", "M5 $2"),
        ("M5 $-1", "Stop all tools at once.", "M5 $-1"),
        ("M190 Pn", "Change to material number n from the material file. M190 P-1 goes back to the default material.", "M190 P0"),
        ("M66 P3 L3 Q1", "Wait for QtPlasmaC to confirm the material change (waits on digital input 3, up to Q seconds). Put it right after M190.", "M190 P2\nM66 P3 L3 Q1"),
        ("F#&lt;_hal[plasmac.cut-feed-rate]&gt;", "Set the feed rate to the Cut Feed Rate of the selected material, so the file follows the material table.", "F#&lt;_hal[plasmac.cut-feed-rate]&gt;"),
        ("F..", "Set the feed rate directly, in units per minute. If it does not match the material's Cut Feed Rate, QtPlasmaC warns when the file loads.", "F6000"),
        ("M2 / M30", "End of program.", "M2"),
    ]),
    ("ar-setup", "ArcRunner / QtPlasmaC: units, coordinates and path",
     "Usually found in the header (preamble) of a file.", [
        ("G20 / G21", "G20 = program in inches. G21 = program in millimetres.", "G21"),
        ("G90 / G91", "G90 = absolute positions (from the work zero). G91 = distances from the current position.", "G90"),
        ("G17", "Select the XY plane for arcs. This is the default and the plane a plasma table cuts in.", "G17"),
        ("G54 ... G59.3", "Select a work coordinate system (G54 is system 1, the usual one; G55-G59.3 are systems 2-9).", "G54"),
        ("G10 L20 P.. X.. Y..", "Set the work zero: makes the current position read as the given X/Y in coordinate system P (P1 = G54 ... P9 = G59.3, P0 = the active one).", "G10 L20 P1 X0 Y0"),
        ("G53 G0 X.. Y.. Z..", "Move in machine coordinates, ignoring the work offset. G53 counts for that one line only. Used by SAFE PARK and GOTO HOME.", "G90 G53 G0 X0 Y0"),
        ("G64 P..", "Path blending. Corners may be rounded by up to P (0.1 mm / 0.004 in if the file has no G64). G64 alone means maximum speed and rounds corners a lot.", "G64 P0.05"),
        ("G40", "Cutter (kerf) compensation off.", "G40"),
        ("G41.1 D.. / G42.1 D..", "Kerf compensation on, offset to the left (G41.1) or right (G42.1) of the programmed path by D. QtPlasmaC uses the material's kerf width.", "G41.1 D#&lt;_hal[plasmac.kerf-width]&gt;"),
    ]),
    ("ar-extra", "ArcRunner / QtPlasmaC: optional controls",
     "Less common codes that QtPlasmaC gives a special meaning.", [
        ("M62 P2 / M63 P2", "Disable / enable THC, synchronised with the next motion.", "M62 P2"),
        ("M64 P2 / M65 P2", "Disable / enable THC immediately (breaks blending).", "M65 P2"),
        ("M62 P3 / M64 P3", "Turn the torch off for over-cut at the end of a hole (M62 = with motion, M64 = immediate).", "M62 P3"),
        ("M63 P3 / M65 P3", "Allow the torch to be turned on again after an over-cut. QtPlasmaC does this itself at M5 if missing.", "M63 P3"),
        ("M52 P1 / M52 P0", "Adaptive feed on / off. M52 P1 in the preamble allows Paused Motion (moving along the cut path while paused).", "M52 P1"),
        ("M67 / M68 E3 Q..", "Set motion.analog-out-03 for velocity reduction (M67 = with motion, M68 = immediate). Q0 = no reduction.", "M68 E3 Q0"),
        ("#&lt;holes&gt; = 0..4", "QtPlasmaC hole sensing: 0 off, 1 slow small holes, 2 + over-cut, 3 also slow small arcs, 4 = 3 + over-cut.", "#&lt;holes&gt; = 1"),
        ("#&lt;pierce-only&gt; = 1", "Pierce Only mode for this file: pierce at each cut start without cutting.", "#&lt;pierce-only&gt; = 1"),
        ("M7 / M8 / M9", "Coolant on / off in milling. LightBurn plasma exports often contain M9 and M5 $0 before the first cut; on QtPlasmaC they just make sure the torch is off.", "M9"),
        ("o&lt;name&gt; call", "Call a subroutine file, for example the gamepad subroutines goto_torch and goto_laser.", "o&lt;goto_laser&gt; call"),
    ]),
    ("motion", "Other motion codes", "", [
        ("G5 X.. Y.. I.. J.. P.. Q..", "Cubic spline through points.", ""),
        ("G5.1 X.. Y.. I.. J..", "Quadratic B-spline.", ""),
        ("G5.2 / G5.3", "NURBS block: G5.2 opens it, each G5.3 adds a control point.", ""),
        ("G33 X.. Z.. K..", "Spindle-synchronised motion (thread cutting on a lathe).", ""),
        ("G33.1", "Rigid tapping.", ""),
        ("G38.2 ... G38.5", "Straight probe move: toward the work (.2 error if no contact, .3 no error) or away from it (.4 error, .5 no error).", "G38.2 Z-10"),
        ("G80", "Cancel motion modes (canned cycles). Often in the preamble.", "G80"),
    ]),
    ("coords", "Other coordinate system codes", "", [
        ("G10 L2 P.. X.. Y.. R..", "Set the origin of coordinate system P to the given machine coordinates. R rotates it about Z.", "G10 L2 P1 X100 Y50"),
        ("G28 / G30", "Go to the predefined position stored in parameters 5161-5166 (G28) or 5181-5186 (G30).", "G28"),
        ("G28.1 / G30.1", "Store the current machine position as the G28 / G30 position.", "G28.1"),
        ("G52 X.. Y..", "Local coordinate system offset, added on top of the current work offset.", "G52 X10"),
        ("G92 X.. Y..", "Shift the coordinate system so the current point reads as the given values.", "G92 X0 Y0"),
        ("G92.1 / G92.2", "Cancel G92 offsets (G92.1 also clears the stored values, G92.2 keeps them).", "G92.1"),
        ("G92.3", "Restore the G92 offsets that were stored.", "G92.3"),
        ("G90.1 / G91.1", "Arc centre offsets I, J, K absolute (G90.1) or relative to the start point (G91.1, the default).", "G91.1"),
    ]),
    ("comp", "Tool and cutter compensation", "", [
        ("G41 / G42", "Cutter compensation left / right, using the diameter from the tool table (D selects the tool).", "G41 D1"),
        ("G43 H..", "Use the tool length offset from the tool table.", "G43 H1"),
        ("G43.1 Z..", "Dynamic tool length offset: use the given value.", "G43.1 Z-2"),
        ("G43.2 H..", "Add another tool length offset.", ""),
        ("G49", "Cancel tool length offset. Common in a plasma preamble.", "G49"),
        ("G10 L0", "Reload tool table data.", ""),
        ("G10 L1 / L10 / L11", "Set a tool table entry (L1 directly, L10/L11 calculated from the workpiece / fixture).", ""),
    ]),
    ("path", "Path control", "", [
        ("G61", "Exact path mode: follow the programmed path exactly, slowing for corners.", "G61"),
        ("G61.1", "Exact stop mode: stop at the end of every programmed segment.", "G61.1"),
        ("G64 P.. Q..", "Q sets the naive CAM tolerance, which joins nearly straight short segments into one move.", "G64 P0.1 Q0.01"),
    ]),
    ("planes", "Planes, feed modes and units", "", [
        ("G18 / G19", "Select the ZX / YZ plane for arcs.", ""),
        ("G17.1 / G18.1 / G19.1", "Select the UV / WU / VW plane (no arcs in these planes).", ""),
        ("G93", "Inverse time feed mode: F means the move finishes in 1/F minutes.", ""),
        ("G94", "Units per minute feed mode (the normal one).", "G94"),
        ("G95", "Units per revolution feed mode.", ""),
        ("G7 / G8", "Lathe diameter mode / radius mode.", ""),
    ]),
    ("cycles", "Canned cycles (drilling, boring, tapping)", "", [
        ("G81", "Drilling cycle.", "G81 X10 Y10 Z-5 R2"),
        ("G82", "Drilling cycle with a dwell at the bottom.", ""),
        ("G83", "Peck drilling cycle.", ""),
        ("G73", "Drilling cycle with chip breaking.", ""),
        ("G84 / G74", "Right-hand / left-hand tapping cycle with dwell.", ""),
        ("G85 / G86 / G89", "Boring cycles: feed out; spindle stop and rapid out; dwell and feed out.", ""),
        ("G87 / G88", "Back boring / boring with manual out (not implemented in LinuxCNC).", ""),
        ("G98 / G99", "After a canned cycle, retract to the old Z (G98) or to the R level (G99).", ""),
    ]),
    ("lathe", "Lathe cycles and spindle modes", "", [
        ("G70", "Lathe finishing cycle.", ""),
        ("G71 / G72", "Lathe roughing cycles.", ""),
        ("G76", "Multi-pass threading cycle.", ""),
        ("G96 / G97", "Constant surface speed / constant spindle RPM.", "G97"),
    ]),
    ("mcodes", "Other M-codes", "", [
        ("M0 / M1", "Pause the program (M1 only if optional stop is on). Press resume to continue.", "M0"),
        ("M3 / M4 / M5", "Start spindle clockwise / counter-clockwise / stop the spindle. On QtPlasmaC, M3 starts the torch.", ""),
        ("M6 T..", "Tool change.", "M6 T1"),
        ("M19", "Orient the spindle.", ""),
        ("M48 / M49", "Enable / disable feed and speed overrides.", ""),
        ("M50 P.. / M51 P..", "Enable or disable the feed override / spindle speed override.", ""),
        ("M53 P..", "Enable or disable feed stop.", ""),
        ("M61 Q..", "Set the current tool number without changing tools.", ""),
        ("M62 - M65 P..", "Digital outputs: M62 on / M63 off with the next motion, M64 on / M65 off immediately.", "M64 P0"),
        ("M66 P.. | E.. L.. Q..", "Read or wait on a digital (P) or analog (E) input. L is the wait mode, Q the timeout. Result goes to #5399.", "M66 E0 L0"),
        ("M67 / M68 E.. Q..", "Set an analog output, with motion (M67) or immediately (M68).", ""),
        ("M70 / M71 / M72 / M73", "Save, invalidate, restore, and save-and-auto-restore the modal state (used inside subroutines).", ""),
        ("M60", "Pallet change pause.", ""),
        ("M100 - M199", "User defined M-codes: run the program file with that name (like M190 for materials).", "M190 P0"),
    ]),
    ("words", "Other words, O-codes and comments", "", [
        ("F..", "Feed rate.", "F3000"),
        ("S..", "Spindle speed. On QtPlasmaC, S1 with M3 starts the cut.", "M3 $0 S1"),
        ("T..", "Select a tool (usually followed by M6).", "T1 M6"),
        ("o&lt;name&gt; sub ... endsub", "Define a subroutine.", ""),
        ("o&lt;name&gt; if / elseif / else / endif", "Conditional blocks.", ""),
        ("o&lt;name&gt; while / endwhile, repeat / endrepeat, do / while", "Loops.", ""),
        ("#&lt;name&gt; = .. , #1 = ..", "Named and numbered parameters (variables).", "#&lt;scale&gt; = 1.0"),
        ("(comment)  ;comment", "Comments. Text in brackets or after a semicolon is ignored.", "(Part 1)"),
    ]),
]

CSS = """
body { background-color: #050906; color: #c8f7d6; font-family: "IBM Plex Sans", sans-serif; font-size: 12pt; }
h1 { color: #5cff8d; font-family: "Oxanium", "IBM Plex Sans", sans-serif; font-size: 20pt; margin-bottom: 2px; }
h2 { color: #5cff8d; font-family: "Oxanium", "IBM Plex Sans", sans-serif; font-size: 15pt; margin-top: 18px; margin-bottom: 2px; }
p.intro { color: #9fd8b0; margin-top: 0px; }
p.note { color: #9fd8b0; }
a { color: #5cff8d; }
table { border-collapse: collapse; }
td { padding: 5px 8px; border-bottom: 1px solid #1d3a26; vertical-align: top; }
td.code { color: #5cff8d; font-family: "IBM Plex Mono", monospace; font-weight: 600; white-space: nowrap; }
td.ex { color: #9fd8b0; font-family: "IBM Plex Mono", monospace; }
"""


def build_html(query=""):
    q = query.strip().lower()
    parts = ["<html><head><style>{}</style></head><body>".format(CSS)]
    parts.append("<h1>G-CODE CHEAT SHEET</h1>")
    parts.append('<p class="note">Reference only, for LinuxCNC 2.9.10 and QtPlasmaC. '
                 "ArcRunner and QtPlasmaC codes are listed first.</p>")
    if not q:
        links = " &nbsp;|&nbsp; ".join(
            '<a href="#{}">{}</a>'.format(a, html.escape(t.split(": ", 1)[-1] if t.startswith("ArcRunner") else t))
            for a, t, _i, _r in SECTIONS)
        parts.append('<p class="note">Jump to: {}</p>'.format(links))
    shown = 0
    for anchor, title, intro, rows in SECTIONS:
        keep = []
        for code, meaning, example in rows:
            text = " ".join([code, meaning, example, title]).lower()
            text = html.unescape(text)
            if not q or all(word in text for word in q.split()):
                keep.append((code, meaning, example))
        if not keep:
            continue
        shown += len(keep)
        parts.append('<h2><a name="{}"></a>{}</h2>'.format(anchor, html.escape(title)))
        if intro and not q:
            parts.append('<p class="intro">{}</p>'.format(html.escape(intro)))
        parts.append('<table width="100%">')
        for code, meaning, example in keep:
            ex = example.replace("\n", "<br>")
            m = html.escape(meaning)
            if ex:
                # Example goes under the explanation, so long examples never get squeezed
                # into a narrow third column.
                m += '<br><span class="ex">e.g.&nbsp; {}</span>'.format(ex)
            parts.append('<tr><td class="code" width="27%">{}</td><td width="73%">{}</td></tr>'.format(code, m))
        parts.append("</table>")
    if q and shown == 0:
        parts.append('<p>No codes match "{}".</p>'.format(html.escape(query)))
    parts.append("</body></html>")
    return "".join(parts), shown


class CheatSheetWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ArcRunner G-code Cheat Sheet")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)

        screen = QApplication.primaryScreen().availableGeometry()
        w = min(int(screen.width() * 0.70), 1300)
        h = int(screen.height() * 0.88)
        self.resize(w, h)
        self.move(screen.x() + (screen.width() - w) // 2,
                  screen.y() + (screen.height() - h) // 2)

        self.setStyleSheet("""
            QMainWindow, QWidget#bar { background-color: #050906; color: #5cff8d;
                font-family: "IBM Plex Sans", sans-serif; }
            QLabel#title { color: #5cff8d; font-family: "Oxanium", "IBM Plex Sans", sans-serif;
                font-size: 16pt; font-weight: 600; padding-left: 8px; }
            QLabel#count { color: #9fd8b0; font-size: 11pt; }
            QLineEdit { background-color: #0b140d; color: #5cff8d; border: 2px solid #2ee06b;
                border-radius: 4px; padding: 6px 10px; font-size: 13pt;
                font-family: "IBM Plex Sans", sans-serif; min-width: 380px; min-height: 30px;
                selection-background-color: #2ee06b; selection-color: #050906; }
            QPushButton { background-color: #0b140d; color: #5cff8d; border: 2px solid #2ee06b;
                border-radius: 4px; padding: 8px 18px; font-size: 12pt; font-weight: 600; min-height: 36px; }
            QPushButton:pressed { background-color: #2ee06b; color: #050906; }
            QPushButton#closeBtn { border-color: #ff4d4d; color: #ff8080; min-width: 110px; }
            QPushButton#closeBtn:pressed { background-color: #ff4d4d; color: #050906; }
            QTextBrowser { background-color: #050906; border: 0px; padding: 6px 14px; }
            QScrollBar:vertical { width: 38px; background: #0b140d; border: 0px; margin: 0px; }
            QScrollBar::handle:vertical { background: #5cff8d; border: 2px solid #5cff8d;
                border-radius: 6px; margin: 3px; min-height: 48px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: #0b140d; }
        """)

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("bar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 8, 10, 8)
        bl.setSpacing(10)
        title = QLabel("G-CODE REF")
        title.setObjectName("title")
        bl.addWidget(title)
        bl.addStretch(1)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search codes or words, e.g. G64 or torch")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        bl.addWidget(self.search)

        self.count = QLabel("")
        self.count.setObjectName("count")
        bl.addWidget(self.count)

        btn_top = QPushButton("TOP")
        btn_top.clicked.connect(lambda: self.view.scrollToAnchor("top") or self.view.verticalScrollBar().setValue(0))
        bl.addWidget(btn_top)

        btn_close = QPushButton("CLOSE")
        btn_close.setObjectName("closeBtn")
        btn_close.clicked.connect(self.close)
        bl.addWidget(btn_close)

        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self.jump)

        layout.addWidget(bar)
        layout.addWidget(self.view, 1)
        self.setCentralWidget(root)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("Escape"), self, activated=self.escape)
        self.refresh()

    def jump(self, url):
        self.view.scrollToAnchor(url.fragment() or url.toString().lstrip("#"))

    def escape(self):
        if self.search.text():
            self.search.clear()
        else:
            self.close()

    def refresh(self):
        pos = self.view.verticalScrollBar().value()
        text, shown = build_html(self.search.text())
        self.view.setHtml(text)
        if self.search.text().strip():
            self.count.setText("{} found".format(shown))
            self.view.verticalScrollBar().setValue(0)
        else:
            self.count.setText("")
            self.view.verticalScrollBar().setValue(pos)

    def bring_to_front(self):
        self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.raise_()
        self.activateWindow()


def already_running():
    """If another copy is open, ask it to come to the front and return True."""
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if sock.waitForConnected(300):
        sock.write(b"raise\n")
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    return False


def main():
    app = QApplication(sys.argv)
    if already_running():
        return 0
    # Remove a stale socket left behind if an earlier copy crashed.
    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    server.listen(SERVER_NAME)

    for name in ("IBMPlexSans-Regular.otf", "IBMPlexSans-SemiBold.otf", "IBMPlexMono-Regular.otf",
                 "IBMPlexMono-SemiBold.otf", "Oxanium-SemiBold.ttf"):
        path = os.path.join(CFG_DIR, "fonts", name)
        if os.path.isfile(path):
            QFontDatabase.addApplicationFont(path)
    app.setFont(QFont("IBM Plex Sans", 11))

    win = CheatSheetWindow()
    win.bring_to_front()

    def on_new_connection():
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.readyRead.connect(conn.readAll)
            conn.disconnected.connect(conn.deleteLater)
        win.bring_to_front()

    server.newConnection.connect(on_new_connection)
    # Keep references alive.
    win._server = server
    QTimer.singleShot(0, win.bring_to_front)
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
