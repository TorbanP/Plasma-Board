"""frame_speed.py - ArcRunner setup pack (QtPlasmaC 2.9.10)

Adds an adjustable FRAME SPEED setting to the SETTINGS tab, in the empty
space at the bottom of the GUI SETTINGS column (left side). It controls how
fast BOX FRAME and BAND FRAME trace the outline.

  - / value / +   touch buttons, 44 px tall, steps of 500 mm/min
  - Range: 500 mm/min up to the machine maximum (TRAJ MAX_LINEAR_VELOCITY x 60,
    21000 mm/min on this table). Default 10000 mm/min.
  - Saved in <machine>.prefs as [ARCRUNNER] FRAME_SPEED (always in mm/min).
  - Shown in in/min while the DRO is in inches (G20).

QtPlasmaC reads the framing feed from the BOX FRAME button code
("framing f1000 usecurrentzheight") into self.frFeed. This module wraps
self.user_button_setup(), which QtPlasmaC calls at startup and again on every
SAVE or RELOAD of the user buttons, and sets self.frFeed from FRAME SPEED
afterwards. So the setting always wins over the f-value in the button code.
BAND FRAME runs the same frame_job(), so it uses the same speed.
It also forces self.defaultZ = True, so both frames always lift to safe Z
first and any "usecurrentzheight" in the button code is ignored. The
torch/laser framing modes are not touched.

No system .ui or handler file is modified.
"""

from __future__ import annotations

from typing import Any, Optional

PREFS_SECTION = "ARCRUNNER"
PREFS_KEY = "FRAME_SPEED"
DEFAULT_MM_MIN = 10000.0
MIN_MM_MIN = 500.0
STEP_MM_MIN = 500.0
FALLBACK_MAX_MM_MIN = 21000.0

C_BG = "#0A0F0D"
C_GREEN = "#00FF66"
C_GREEN_DIM = "#1f8f4d"
C_TEXT = "#e6f5ec"
C_DIM = "#8aa897"

WIDGET_QSS = f"""
QFrame#arcrunner_frame_speed {{
    background-color: {C_BG};
    border: 1px solid {C_GREEN_DIM};
    border-radius: 6px;
}}
QFrame#arcrunner_frame_speed QLabel {{
    background: transparent;
    border: none;
    color: {C_GREEN};
    font-family: 'IBM Plex Sans', 'DejaVu Sans', sans-serif;
}}
QLabel#arcrunner_frame_speed_title {{
    font-size: 12pt;
    font-weight: bold;
}}
QLabel#arcrunner_frame_speed_note {{
    color: {C_DIM};
    font-size: 9pt;
}}
QLabel#arcrunner_frame_speed_value {{
    background-color: #050906;
    border: 1px solid {C_GREEN_DIM};
    border-radius: 4px;
    color: {C_TEXT};
    font-family: 'IBM Plex Mono', 'DejaVu Sans Mono', monospace;
    font-size: 13pt;
    font-weight: bold;
}}
QFrame#arcrunner_frame_speed QPushButton {{
    background-color: #0f1f16;
    color: {C_GREEN};
    border: 1px solid {C_GREEN};
    border-radius: 4px;
    margin: 0px;
    padding: 0px;
    min-width: 46px;
    max-width: 46px;
    min-height: 44px;
    max-height: 44px;
    font-family: 'IBM Plex Sans', 'DejaVu Sans', sans-serif;
    font-size: 20pt;
    font-weight: bold;
}}
QFrame#arcrunner_frame_speed QPushButton:pressed {{
    background-color: {C_GREEN};
    color: {C_BG};
}}
QFrame#arcrunner_frame_speed QPushButton:disabled {{
    color: #2d7545;
    border-color: #2d7545;
}}
"""


def _fmt_num(v: float) -> str:
    if abs(v - round(v)) < 0.05:
        return "{:d}".format(int(round(v)))
    return "{:.1f}".format(v)


class FrameSpeedController:
    """FRAME SPEED setting: widget, prefs, and self.frFeed override."""

    def __init__(self, handler: Any, status_obj: Any = None):
        self.h = handler
        self.status = status_obj
        self.widget = None
        self.value_label = None
        self.minus_btn = None
        self.plus_btn = None
        self.max_mm_min = self._machine_max_mm_min()
        self.speed = self._read_pref()
        self._shown_inch: Optional[bool] = None
        self._wrap_user_button_setup()
        self.apply_feed()
        self._ensure_widget()

    # ---------- limits and prefs ----------
    def _machine_max_mm_min(self) -> float:
        """TRAJ MAX_LINEAR_VELOCITY (machine units per second) x 60, in mm/min."""
        try:
            ini = self.h.iniFile
            v = float(ini.find("TRAJ", "MAX_LINEAR_VELOCITY"))
            units = (ini.find("TRAJ", "LINEAR_UNITS") or "mm").strip().lower()
            if units.startswith("in"):
                v *= 25.4
            mx = v * 60.0
            if mx >= MIN_MM_MIN:
                return mx
        except Exception:
            pass
        return FALLBACK_MAX_MM_MIN

    def clamp(self, v: float) -> float:
        return max(MIN_MM_MIN, min(self.max_mm_min, float(v)))

    def _read_pref(self) -> float:
        prefs = getattr(self.h, "PREFS", None)
        raw = None
        if prefs is not None:
            try:
                raw = prefs.getpref(PREFS_KEY, DEFAULT_MM_MIN, float, PREFS_SECTION)
            except Exception:
                raw = None
        try:
            v = float(raw)
        except Exception:
            v = DEFAULT_MM_MIN
        if v != v or v <= 0:  # NaN or nonsense
            v = DEFAULT_MM_MIN
        return self.clamp(v)

    def _write_pref(self) -> None:
        prefs = getattr(self.h, "PREFS", None)
        if prefs is None:
            return
        try:
            prefs.putpref(PREFS_KEY, int(round(self.speed)), int, PREFS_SECTION)
        except Exception:
            pass

    # ---------- feed override ----------
    def machine_units_feed(self) -> float:
        """FRAME SPEED in the machine units, which is what frame_job() puts after F."""
        if getattr(self.h, "units", "mm") == "in":
            return self.speed / 25.4
        return self.speed

    def apply_feed(self) -> None:
        try:
            self.h.frFeed = float(self.machine_units_feed())
        except Exception:
            pass
        # Always frame at safe Z (owner, Dec 29 2026): ignore any
        # "usecurrentzheight" in the button code, so frame_job() first does
        # G53 G0 Z(zMax - THC max offset) before moving in X/Y.
        try:
            self.h.defaultZ = True
        except Exception:
            pass

    def _wrap_user_button_setup(self) -> None:
        h = self.h
        if getattr(h, "arcrunnerFrameSpeedWrapped", False):
            return
        orig = getattr(h, "user_button_setup", None)
        if not callable(orig):
            return
        ctrl = self

        def _ar_user_button_setup(*a, **k):
            result = orig(*a, **k)
            # Runs at startup and after every user button SAVE / RELOAD, so the
            # f-value just parsed from the BOX FRAME code is replaced here.
            ctrl.apply_feed()
            return result

        h.user_button_setup = _ar_user_button_setup
        h.arcrunnerFrameSpeedWrapped = True

    def set_speed(self, v: float) -> None:
        new = self.clamp(v)
        changed = abs(new - self.speed) > 1e-9
        self.speed = new
        if changed:
            self._write_pref()
        self.apply_feed()
        self.refresh(force=True)

    def step(self, direction: int) -> None:
        # Move by 500 mm/min; if the saved value is off the 500 grid, land on it.
        cur = self.speed
        if direction > 0:
            target = (int(cur // STEP_MM_MIN) + 1) * STEP_MM_MIN
        else:
            import math
            target = (math.ceil(cur / STEP_MM_MIN - 1e-9) - 1) * STEP_MM_MIN
        self.set_speed(target)

    # ---------- units ----------
    def display_inch(self) -> bool:
        try:
            return int(self.status.stat.program_units) == 1
        except Exception:
            return False

    def value_text(self) -> str:
        if self.display_inch():
            return "{} in/min".format(_fmt_num(self.speed / 25.4))
        return "{} mm/min".format(_fmt_num(self.speed))

    # ---------- widget ----------
    def _ensure_widget(self) -> None:
        if self.widget is not None:
            return
        w = getattr(self.h, "w", None)
        gui = getattr(w, "gui_frame", None) if w is not None else None
        if gui is None:
            return
        lay = gui.layout()
        if lay is None:
            return
        from PyQt5.QtWidgets import (QFrame, QLabel, QPushButton, QHBoxLayout,
                                     QVBoxLayout, QSizePolicy)
        from PyQt5.QtCore import Qt

        box = QFrame(gui)
        box.setObjectName("arcrunner_frame_speed")
        box.setStyleSheet(WIDGET_QSS)
        box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        outer = QVBoxLayout(box)
        outer.setContentsMargins(6, 6, 6, 8)
        outer.setSpacing(4)

        title = QLabel("FRAME SPEED", box)
        title.setObjectName("arcrunner_frame_speed_title")
        title.setAlignment(Qt.AlignCenter)
        outer.addWidget(title)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        minus = QPushButton("\u2212", box)
        minus.setObjectName("arcrunner_frame_speed_minus")
        plus = QPushButton("+", box)
        plus.setObjectName("arcrunner_frame_speed_plus")
        for b in (minus, plus):
            b.setFixedSize(46, 44)
            b.setFocusPolicy(Qt.NoFocus)
            b.setAutoRepeat(True)
            b.setAutoRepeatDelay(500)
            b.setAutoRepeatInterval(150)
        val = QLabel("", box)
        val.setObjectName("arcrunner_frame_speed_value")
        val.setAlignment(Qt.AlignCenter)
        val.setFixedHeight(44)
        val.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row.addWidget(minus)
        row.addWidget(val, 1)
        row.addWidget(plus)
        outer.addLayout(row)

        note = QLabel("BOX FRAME and BAND FRAME speed", box)
        note.setObjectName("arcrunner_frame_speed_note")
        note.setAlignment(Qt.AlignCenter)
        outer.addWidget(note)

        minus.clicked.connect(lambda _c=False: self.step(-1))
        plus.clicked.connect(lambda _c=False: self.step(+1))
        minus.setToolTip("Slower framing, 500 mm/min per tap")
        plus.setToolTip("Faster framing, 500 mm/min per tap")

        # Bottom of the GUI SETTINGS column, after the last spacer.
        lay.addWidget(box)
        self.widget = box
        self.value_label = val
        self.minus_btn = minus
        self.plus_btn = plus
        self.refresh(force=True)

    def refresh(self, force: bool = False) -> None:
        if self.widget is None:
            self._ensure_widget()
        if self.value_label is None:
            return
        inch = self.display_inch()
        if force or inch != self._shown_inch:
            self._shown_inch = inch
            self.value_label.setText(self.value_text())
            self.minus_btn.setEnabled(self.speed > MIN_MM_MIN + 1e-9)
            self.plus_btn.setEnabled(self.speed < self.max_mm_min - 1e-9)

    def tick(self) -> None:
        self.refresh()
        # Cheap safety net: keep frFeed on the setting even if something else
        # re-parsed the button code.
        try:
            want = float(self.machine_units_feed())
            if abs(float(getattr(self.h, "frFeed", want)) - want) > 1e-6:
                self.h.frFeed = want
            if getattr(self.h, "defaultZ", True) is not True:
                self.h.defaultZ = True
        except Exception:
            pass
