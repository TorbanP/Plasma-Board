# axis_goto.py - ArcRunner per-axis GO buttons for the QtPlasmaC DRO (2.9.10)
#
# Adds a small GO button on each visible axis row of the DRO (X, Y, Z, and A/B
# only if those rows are shown), immediately left of that axis's 0 button
# (touch_x, touch_y, ...). The DRO grid gets a new column for the GO buttons,
# and the 0 buttons move one column to the right, so the space comes out of the
# readout. Row height and the DRO column width stay the same.
#
# Pressing GO opens a touch number pad (the machine has no keyboard):
#   - title "GO TO X (mm)" (or "(in)" when the DRO shows inches)
#   - the current readout of that axis and the value being typed
#   - 0-9, decimal point, +/- sign toggle, backspace, CLEAR, GO and CANCEL
#
# GO moves only that axis with an absolute rapid in the active work coordinate
# system:  G90 G0 <axis><value>
# The value is in the units the DRO readout shows. QtPlasmaC can switch the DRO
# to a loaded file's units without changing G20/G21, so the target is converted
# into the interpreter's current units before it is sent.
#
# Laser mode: the DRO readout is NOT shifted in LASER MODE. dro_units.py only
# switches G20/G21, and neither qtplasmac_custom.py nor user_periodic.py changes
# the DRO text; the laser position is only drawn as a crosshair in the preview.
# So the entered value is the torch work position, as the readout shows it.
# As a safeguard the module compares the readout text with the computed torch
# work position each time; only if the readout ever showed something else (for
# example the laser position) would it shift the target by that difference, so
# the readout still ends at the entered value.
#
# Limits: the target is converted to machine coordinates (G5x, G92, tool offset
# and XY rotation) and refused, with a short message in the dialog, if any axis
# that would move ends up outside its soft limits.
#
# The GO buttons are enabled only while the machine is on, all axes are homed
# and the interpreter is idle. This is checked again when GO is pressed.
# The move is sent with ACTION.CALL_MDI, like QtPlasmaC's own user buttons.
# Afterwards the task mode that was active before (MANUAL, or AUTO with a
# program loaded) is restored once the move has finished, and G91 is restored
# if it was active before.
#
# Loaded from qtplasmac_custom.py at startup; user_periodic.py calls
# self.arcrunnerAxisGoto.tick() about every 100 ms. Both files are exec()'d
# with their own globals, so all state lives on self / this controller.

import math

AXES = (('x', 0), ('y', 1), ('z', 2), ('a', 3), ('b', 4))
AXIS_INDEX = dict(AXES)

FG = '#5cff8d'
HL = '#00ff66'
BG = '#050906'
BG_ALT = '#0b140d'
FRAME = '#2ee06b'
ESTOP = '#ff4d4d'

GO_BUTTON_QSS = '''
QPushButton {{
    color: {fg};
    background-color: {bg};
    border: 1px solid {frame};
    border-radius: 3px;
    font-family: "IBM Plex Sans", sans-serif;
    font-weight: 600;
    font-size: {pt}pt;
    padding: 0px;
}}
QPushButton:pressed {{ background-color: {hl}; color: {bg}; }}
QPushButton:disabled {{ color: #2a6b40; border-color: #1d4a2c; }}
'''.format(fg=FG, hl=HL, bg=BG, frame=FRAME, pt=10)

PAD_QSS = '''
QDialog {{ background-color: {bg}; }}
QLabel {{ color: {fg}; background: transparent; font-family: "IBM Plex Sans", sans-serif; }}
QLabel#ag_title {{ font-family: "Oxanium", "IBM Plex Sans", sans-serif; font-size: 20pt; font-weight: 600; }}
QLabel#ag_caption {{ color: #9fd8b0; font-size: 12pt; }}
QLabel#ag_current {{ font-family: "IBM Plex Mono", monospace; font-size: 18pt; }}
QLabel#ag_entry {{ font-family: "IBM Plex Mono", monospace; font-size: 30pt; font-weight: 600;
    color: {hl}; background-color: {bgalt}; border: 2px solid {frame}; border-radius: 4px; padding: 4px 12px; }}
QLabel#ag_msg {{ color: {estop}; font-size: 13pt; font-weight: 600; }}
QPushButton {{
    color: {fg}; background-color: {bgalt}; border: 2px solid {frame}; border-radius: 6px;
    font-family: "IBM Plex Mono", monospace; font-size: 24pt; font-weight: 600;
    /* 112px content width: QtPlasmaC's app stylesheet adds margin: 4 to every
       dialog button, and CANCEL (18pt) needs about 96px, so the old 84px
       minimum let the label run into the button border. */
    min-width: 112px; min-height: 64px;
}}
QPushButton:pressed {{ background-color: {hl}; color: {bg}; }}
/* The pad's GO starts a machine move, so it is amber with black text. */
QPushButton#ag_go {{ background-color: #FFB000; color: #0A0F0D; border-color: #FFB000;
    font-family: "IBM Plex Sans", sans-serif; }}
QPushButton#ag_go:pressed {{ background-color: #CC8D00; border-color: #CC8D00; color: #0A0F0D; }}
QPushButton#ag_cancel {{ color: {estop}; border-color: {estop}; font-family: "IBM Plex Sans", sans-serif; font-size: 18pt; }}
QPushButton#ag_fn {{ font-family: "IBM Plex Sans", sans-serif; font-size: 16pt; }}
'''.format(fg=FG, hl=HL, bg=BG, bgalt=BG_ALT, frame=FRAME, estop=ESTOP)


def parse_entry(text):
    """Typed text -> float, or None if it is not a complete number."""
    t = (text or '').strip()
    if t in ('', '-', '.', '-.', '+'):
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v


def work_to_machine(work, g5x, g92, tool, rotation_xy):
    """Inverse of GStat.get_position()'s relative position (machine units).

    relative = rotate(-(p - g5x - tool), rotation_xy) - g92
    so p = rotate(relative + g92, -rotation_xy) + g5x + tool
    """
    p = [work[i] + g92[i] for i in range(9)]
    if rotation_xy:
        t = math.radians(rotation_xy)
        x, y = p[0], p[1]
        p[0] = x * math.cos(t) - y * math.sin(t)
        p[1] = x * math.sin(t) + y * math.cos(t)
    return [p[i] + g5x[i] + tool[i] for i in range(9)]


def fmt(v, inch):
    return ('{:.4f}' if inch else '{:.3f}').format(v)


class NumberPad:
    """Factory holder so PyQt5 is only imported inside the GUI."""


def _make_dialog_class():
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QLabel,
                                 QPushButton, QVBoxLayout)

    class AxisGotoDialog(QDialog):
        def __init__(self, controller, axis, parent=None):
            super().__init__(parent)
            self.ctl = controller
            self.axis = axis
            self.entry = ''
            self.setObjectName('arcrunner_axis_goto_dialog')
            self.setWindowTitle('GO TO {}'.format(axis.upper()))
            self.setModal(True)
            self.setStyleSheet(PAD_QSS)
            self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

            outer = QVBoxLayout(self)
            outer.setContentsMargins(16, 12, 16, 16)
            outer.setSpacing(10)

            self.title = QLabel(self)
            self.title.setObjectName('ag_title')
            self.title.setAlignment(Qt.AlignCenter)
            outer.addWidget(self.title)

            cur_row = QHBoxLayout()
            cap = QLabel('CURRENT', self)
            cap.setObjectName('ag_caption')
            self.current = QLabel('', self)
            self.current.setObjectName('ag_current')
            self.current.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            cur_row.addWidget(cap)
            cur_row.addStretch(1)
            cur_row.addWidget(self.current)
            outer.addLayout(cur_row)

            self.entry_lbl = QLabel('', self)
            self.entry_lbl.setObjectName('ag_entry')
            self.entry_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.entry_lbl.setMinimumHeight(64)
            outer.addWidget(self.entry_lbl)

            self.msg = QLabel('', self)
            self.msg.setObjectName('ag_msg')
            self.msg.setAlignment(Qt.AlignCenter)
            self.msg.setWordWrap(True)
            self.msg.setMinimumHeight(26)
            outer.addWidget(self.msg)

            grid = QGridLayout()
            grid.setSpacing(8)
            keys = [('7', 0, 0), ('8', 0, 1), ('9', 0, 2),
                    ('4', 1, 0), ('5', 1, 1), ('6', 1, 2),
                    ('1', 2, 0), ('2', 2, 1), ('3', 2, 2),
                    ('+/-', 3, 0), ('0', 3, 1), ('.', 3, 2)]
            for text, r, c in keys:
                b = QPushButton(text, self)
                b.setFocusPolicy(Qt.NoFocus)
                if text in ('+/-',):
                    b.setObjectName('ag_fn')
                b.clicked.connect(lambda _=False, t=text: self.key(t))
                grid.addWidget(b, r, c)
            bs = QPushButton('\u232b', self)      # backspace symbol
            bs.setObjectName('ag_fn')
            bs.setFocusPolicy(Qt.NoFocus)
            bs.clicked.connect(lambda _=False: self.key('BS'))
            grid.addWidget(bs, 0, 3)
            clr = QPushButton('CLEAR', self)
            clr.setObjectName('ag_fn')
            clr.setFocusPolicy(Qt.NoFocus)
            clr.clicked.connect(lambda _=False: self.key('CLEAR'))
            grid.addWidget(clr, 1, 3)
            cancel = QPushButton('CANCEL', self)
            cancel.setObjectName('ag_cancel')
            cancel.setFocusPolicy(Qt.NoFocus)
            cancel.clicked.connect(self.reject)
            grid.addWidget(cancel, 2, 3)
            go = QPushButton('GO', self)
            go.setObjectName('ag_go')
            go.setFocusPolicy(Qt.NoFocus)
            go.clicked.connect(self.go_pressed)
            grid.addWidget(go, 3, 3)
            outer.addLayout(grid)
            self.refresh_labels()

        # ---- display ----
        def refresh_labels(self):
            inch = self.ctl.display_inch()
            self.inch = inch
            unit = 'deg' if self.axis in 'abc' else ('in' if inch else 'mm')
            self.title.setText('GO TO {} ({})'.format(self.axis.upper(), unit))
            cur = self.ctl.displayed_position(self.axis)
            self.current.setText('{} {}'.format(fmt(cur, inch), unit) if cur is not None else '--')
            self.entry_lbl.setText(self.entry if self.entry else ' ')

        def say(self, text):
            self.msg.setText(text)

        # ---- keys ----
        def key(self, t):
            self.say('')
            if t == 'BS':
                self.entry = self.entry[:-1]
            elif t == 'CLEAR':
                self.entry = ''
            elif t == '+/-':
                if self.entry.startswith('-'):
                    self.entry = self.entry[1:]
                else:
                    self.entry = '-' + self.entry
            elif t == '.':
                if '.' not in self.entry:
                    self.entry = (self.entry or '') + '.'
                    if self.entry in ('.', '-.'):
                        self.entry = self.entry[:-1] + '0.'
            elif t.isdigit():
                if len(self.entry.replace('-', '').replace('.', '')) < 10:
                    self.entry += t
            self.entry_lbl.setText(self.entry if self.entry else ' ')

        def go_pressed(self):
            value = parse_entry(self.entry)
            if value is None:
                self.say('Enter a {} position first.'.format(self.axis.upper()))
                return
            if self.ctl.display_inch() != self.inch:
                self.refresh_labels()
                self.entry = ''
                self.entry_lbl.setText(' ')
                self.say('Units changed. Enter the position again.')
                return
            ok, why = self.ctl.request_move(self.axis, value)
            if ok:
                self.accept()
            else:
                self.say(why)
                self.refresh_current_only()

        def refresh_current_only(self):
            inch = self.ctl.display_inch()
            unit = 'deg' if self.axis in 'abc' else ('in' if inch else 'mm')
            cur = self.ctl.displayed_position(self.axis)
            self.current.setText('{} {}'.format(fmt(cur, inch), unit) if cur is not None else '--')

    return AxisGotoDialog


class AxisGotoController:
    """QtPlasmaC screen integration for the per-axis GO buttons."""

    def __init__(self, handler, hal_mod, status_obj, linuxcnc_mod, action_obj=None):
        self.h = handler
        self.hal = hal_mod
        self.status = status_obj
        self.linuxcnc = linuxcnc_mod
        self.action = action_obj
        self.buttons = {}          # axis letter -> QPushButton
        self.dialog = None
        self._dialog_cls = None
        self._built = False
        self._pending = None       # restore info after a move
        self._enabled_shown = None

    # ---------- helpers ----------
    def _stat(self):
        s = self.status.stat
        s.poll()
        return s

    def display_inch(self):
        try:
            dro = self.h.w['dro_x']
            if hasattr(dro, 'display_units_mm'):
                return not dro.display_units_mm
        except Exception:
            pass
        try:
            return self._stat().program_units == 1      # 1 = inch, 2 = mm
        except Exception:
            return False

    def _display_per_machine(self):
        """Factor: machine units -> displayed units."""
        s = self._stat()
        lu = s.linear_units or 1.0          # machine units per mm
        per_mm = 1.0 / lu
        return per_mm / 25.4 if self.display_inch() else per_mm

    def _machine_per_display(self):
        f = self._display_per_machine()
        return 1.0 / f if f else 1.0

    def work_positions(self):
        """Torch work position of each axis, in displayed units."""
        _abs, rel, _dtg = self.status.get_position()
        f = self._display_per_machine()
        return [rel[i] * (f if i < 3 or i > 5 else 1.0) for i in range(9)]

    def displayed_position(self, axis):
        """What the DRO readout for this axis shows, as a number (displayed units)."""
        idx = AXIS_INDEX[axis]
        try:
            text = self.h.w['dro_{}'.format(axis)].text().strip().replace(',', '.')
            return float(text)
        except Exception:
            try:
                return self.work_positions()[idx]
            except Exception:
                return None

    def display_shift(self, axis):
        """readout - torch work position, in displayed units (0 unless the readout is shifted)."""
        idx = AXIS_INDEX[axis]
        shown = self.displayed_position(axis)
        if shown is None:
            return 0.0
        try:
            torch = self.work_positions()[idx]
        except Exception:
            return 0.0
        diff = shown - torch
        tol = 0.0006 if self.display_inch() else 0.0015    # readout rounding
        if idx in (3, 4, 5):
            tol = 0.006
        return diff if abs(diff) > tol else 0.0

    def ready(self):
        try:
            st = self.status
            return bool(st.machine_is_on() and st.is_all_homed() and st.is_on_and_idle()
                        and not st.is_interp_running())
        except Exception:
            return False

    # ---------- layout ----------
    def build(self):
        from PyQt5.QtWidgets import QGridLayout, QPushButton, QSizePolicy
        from PyQt5.QtCore import Qt
        w = self.h.w
        place = w['dro_place']
        grid = place.layout()
        if not isinstance(grid, QGridLayout):
            return False
        rows = []
        for axis, _idx in AXES:
            try:
                touch = w['touch_{}'.format(axis)]
            except Exception:
                continue
            if touch is None or touch.isHidden():
                continue
            i = grid.indexOf(touch)
            if i < 0:
                continue
            r, c, rs, cs = grid.getItemPosition(i)
            rows.append((axis, touch, r, c, rs, cs))
        if not rows:
            return False
        # Move every 0 button one column right, then put GO in the freed column.
        for axis, touch, r, c, rs, cs in rows:
            grid.removeWidget(touch)
        for axis, touch, r, c, rs, cs in rows:
            grid.addWidget(touch, r, c + 1, rs, cs)
        # Keep X0Y0 above the 0 buttons and let the top button row span over GO.
        col = rows[0][3]
        for name in ('touch_xy', 'touch_a', 'touch_b'):
            try:
                other = w[name]
                i = grid.indexOf(other)
                if i < 0:
                    continue
                r, c, rs, cs = grid.getItemPosition(i)
                if c == col:
                    grid.removeWidget(other)
                    grid.addWidget(other, r, c + 1, rs, cs)
            except Exception:
                pass
        try:
            top = w['frame_10']
            i = grid.indexOf(top)
            if i >= 0:
                r, c, rs, cs = grid.getItemPosition(i)
                if c + cs == col:
                    grid.removeWidget(top)
                    grid.addWidget(top, r, c, rs, cs + 1)
        except Exception:
            pass
        for axis, touch, r, c, rs, cs in rows:
            b = QPushButton('GO', place)
            b.setObjectName('arcrunner_goto_{}'.format(axis))
            b.setFocusPolicy(Qt.NoFocus)
            try:
                b.setFixedSize(touch.size() if touch.width() > 0 else touch.minimumSize())
                if touch.minimumWidth() > 0 and touch.maximumWidth() < 16777215:
                    b.setFixedSize(touch.maximumWidth(), touch.maximumHeight())
            except Exception:
                b.setFixedSize(40, 40)
            try:
                f = touch.font()
                b.setFont(f)
            except Exception:
                pass
            b.setStyleSheet(GO_BUTTON_QSS)
            b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            b.setToolTip('Go to a typed {} position'.format(axis.upper()))
            b.clicked.connect(lambda _=False, a=axis: self.open_pad(a))
            b.setEnabled(False)
            grid.addWidget(b, r, c, rs, cs, Qt.AlignCenter)
            self.buttons[axis] = b
            try:
                w[b.objectName()] = b
            except Exception:
                pass
        # Give spare width to the DRO readouts so GO and 0 sit snugly together.
        try:
            dro_col = grid.getItemPosition(grid.indexOf(w['dro_{}'.format(rows[0][0])]))[1]
            for c in range(grid.columnCount()):
                grid.setColumnStretch(c, 1 if c == dro_col else 0)
            for axis, _t, _r, _c, _rs, _cs in rows:
                dro = w['dro_{}'.format(axis)]
                dro.setSizePolicy(QSizePolicy.Expanding, dro.sizePolicy().verticalPolicy())
                i = grid.indexOf(dro)
                r, c, rs, cs = grid.getItemPosition(i)
                grid.removeWidget(dro)
                grid.addWidget(dro, r, c, rs, cs)
        except Exception:
            pass
        self._built = True
        return True

    # ---------- dialog ----------
    def open_pad(self, axis):
        if not self.ready():
            return
        if self._dialog_cls is None:
            self._dialog_cls = _make_dialog_class()
        parent = self.h.w
        dlg = self._dialog_cls(self, axis, parent)
        self.dialog = dlg
        try:
            dlg.adjustSize()
            # Centre over the DRO panel.
            anchor = self.h.w['dro_frame']
            c = anchor.mapToGlobal(anchor.rect().center())
            dlg.move(c.x() - dlg.width() // 2, c.y() - dlg.height() // 2)
        except Exception:
            pass
        dlg.exec_()
        self.dialog = None

    # ---------- moving ----------
    def _limits(self, idx):
        s = self._stat()
        a = s.axis[idx]
        return float(a['min_position_limit']), float(a['max_position_limit'])

    def check_limits(self, axis, target_work_disp):
        """Return '' if OK, else a short message. target in displayed units."""
        s = self._stat()
        idx = AXIS_INDEX[axis]
        _abs, rel, _dtg = self.status.get_position()
        work = list(rel[:9])                          # machine units
        angular = idx in (3, 4, 5)
        work[idx] = target_work_disp * (1.0 if angular else self._machine_per_display())
        mach = work_to_machine(work, list(s.g5x_offset), list(s.g92_offset),
                               list(s.tool_offset), float(s.rotation_xy or 0.0))
        now = list(s.actual_position[:9])
        inch = self.display_inch()
        unit = 'deg' if angular else ('in' if inch else 'mm')
        k = 1.0 if angular else self._display_per_machine()
        eps = 1e-4
        names = {0: 'X', 1: 'Y', 2: 'Z', 3: 'A', 4: 'B'}
        for j in range(9):
            if j not in names:
                continue
            if j != idx and abs(mach[j] - now[j]) < 1e-6:
                continue        # axis does not move (no XY rotation)
            try:
                lo, hi = self._limits(j)
            except Exception:
                continue
            if mach[j] < lo - eps or mach[j] > hi + eps:
                # Show the allowed range for the requested axis in readout units.
                if j == idx and not (idx in (0, 1) and s.rotation_xy):
                    base = mach[j] - work[j]          # machine = work + base
                    return '{} outside {} limits ({} to {} {}).'.format(
                        axis.upper(), axis.upper(), fmt((lo - base) * k, inch),
                        fmt((hi - base) * k, inch), unit)
                return 'Move would put {} outside its limits.'.format(names[j])
        return ''

    def request_move(self, axis, value):
        if not self.ready():
            return False, 'Machine must be on, homed and idle.'
        idx = AXIS_INDEX[axis]
        shift = self.display_shift(axis)
        target_work = value - shift
        why = self.check_limits(axis, target_work)
        if why:
            return False, why
        s = self._stat()
        lc = self.linuxcnc
        prev_mode = s.task_mode
        g91 = 910 in tuple(s.gcodes)
        inch = self.display_inch()
        interp_inch = s.program_units == 1
        if idx in (3, 4, 5):
            num = '{:.3f}'.format(target_work)
        elif inch == interp_inch:
            num = ('{:.4f}' if inch else '{:.3f}').format(target_work)
        elif inch:
            num = '{:.4f}'.format(target_work * 25.4)
        else:
            num = '{:.5f}'.format(target_work / 25.4)
        cmd = '{} G90 G0 {}{}'.format('G20' if interp_inch else 'G21', axis.upper(), num)
        action = self.action
        if action is None:
            from qtvcp.core import Action
            action = Action()
            self.action = action
        try:
            action.CALL_MDI(cmd)
        except Exception as err:
            return False, 'Could not send move: {}'.format(err)
        self._pending = {'mode': prev_mode, 'g91': g91, 'seen_busy': False, 'ticks': 0}
        try:
            self.status.emit('update-machine-log',
                             'GO TO {}: {}'.format(axis.upper(), cmd), 'TIME')
        except Exception:
            pass
        return True, ''

    def _finish_pending(self):
        p = self._pending
        if p is None:
            return
        st = self.status
        p['ticks'] += 1
        if not st.is_interp_idle():
            p['seen_busy'] = True
            return
        s = self._stat()
        if not s.inpos and p['ticks'] < 6000:
            p['seen_busy'] = True
            return
        # Give the interpreter a moment to start on the very first ticks.
        if not p['seen_busy'] and p['ticks'] < 3:
            return
        self._pending = None
        action = self.action
        lc = self.linuxcnc
        try:
            if p['g91']:
                action.CALL_MDI('G91')
                for _ in range(50):
                    if st.is_interp_idle():
                        break
                    import time
                    time.sleep(0.01)
            if p['mode'] == lc.MODE_MANUAL:
                action.SET_MANUAL_MODE()
            elif p['mode'] == lc.MODE_AUTO:
                action.SET_AUTO_MODE()
            # MODE_MDI: leave it in MDI, which is where it was.
        except Exception:
            pass

    # ---------- periodic ----------
    def tick(self):
        if not self._built:
            try:
                self.build()
            except Exception as err:
                self._built = True
                try:
                    self.status.emit('update-machine-log',
                                     'Axis GO buttons error: {}'.format(err), 'TIME')
                except Exception:
                    pass
        ok = self.ready() and self._pending is None
        for axis, b in self.buttons.items():
            if b.isEnabled() != ok:
                b.setEnabled(ok)
        try:
            self._finish_pending()
        except Exception:
            self._pending = None
        if self.dialog is not None:
            try:
                self.dialog.refresh_current_only()
            except Exception:
                pass
